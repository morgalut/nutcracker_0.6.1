//! Local persistent audit/outbox store.
//!
//! * One exclusive owner per file: `open` takes an advisory OS lock (`<path>.lock`) that is
//!   released automatically on drop or process death, so a second handle fails with
//!   [`AuditError::Locked`] instead of silently overwriting the first.
//! * Audit records and their outbox entries are written in ONE atomic snapshot replacement
//!   (write temp, fsync, rename, fsync directory) and the snapshot is integrity-checked on open.
//! * Event ids and idempotency keys are scoped per tenant.
//! * Implements [`AuditSink`], so a repository can make audit mandatory inside its commit.
//!
//! Still NOT provided: multi-process sharing, append-only tamper evidence (the digest detects
//! corruption, not an attacker who can rewrite the file), compaction/retention, or an exporter.
//! Snapshot rewrites are O(total history); use a database backend for large deployments.
use context_application::ports::{AuditSink, AuditSinkError, DurableAuditRecord};
use context_domain::digest::DigestBuilder;
use serde::{Deserialize, Serialize};
use std::{
    collections::BTreeMap,
    fs::{self, File, OpenOptions, TryLockError},
    io::Write,
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
};
use thiserror::Error;

const FORMAT_HEADER: &str = "ctxaudit.v2 ";

#[derive(Debug, Error, PartialEq, Eq)]
pub enum AuditError {
    #[error("invalid audit record")]
    Invalid,
    #[error("audit idempotency or lease conflict")]
    Conflict,
    #[error("audit store is corrupt")]
    Corrupt,
    #[error("audit storage unavailable")]
    Storage,
    #[error("audit store is owned by another handle or process")]
    Locked,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct AuditEvent {
    pub event_id: String,
    pub tenant_id: String,
    pub kind: String,
    pub correlation_id: String,
    pub occurred_at_ms: i64,
    #[serde(default)]
    pub principal_id: String,
    #[serde(default)]
    pub subject_id: String,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum DeliveryState {
    Pending,
    Leased,
    Delivered,
    DeadLetter,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Delivery {
    pub event: AuditEvent,
    pub state: DeliveryState,
    pub attempts: u32,
    pub lease_token: u64,
    pub lease_until_ms: i64,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct AppendReceipt {
    pub event_id: String,
}
#[derive(Clone, Default, Serialize, Deserialize)]
struct Snapshot {
    /// Keyed by `tenant\0event_id`.
    audit: BTreeMap<String, AuditEvent>,
    outbox: BTreeMap<String, Delivery>,
    keys: BTreeMap<String, BTreeMap<String, (String, AppendReceipt)>>,
    next_token: u64,
}

fn composite(tenant: &str, event_id: &str) -> String {
    format!("{tenant}\0{event_id}")
}
fn field_ok(v: &str) -> bool {
    !v.trim().is_empty() && v.len() <= 256 && !v.chars().any(char::is_control)
}

struct Owned {
    path: PathBuf,
    inner: Mutex<Snapshot>,
    // Held for the lifetime of the store; the OS releases the lock when it drops.
    _lock: File,
}

#[derive(Clone)]
pub struct AuditStore {
    shared: Arc<Owned>,
}
impl AuditStore {
    pub fn open(path: impl AsRef<Path>) -> Result<Self, AuditError> {
        let path = path.as_ref().to_path_buf();
        let parent = path.parent().ok_or(AuditError::Storage)?;
        fs::create_dir_all(parent).map_err(|_| AuditError::Storage)?;

        let lock = OpenOptions::new()
            .create(true)
            .truncate(false)
            .write(true)
            .open(path.with_extension("lock"))
            .map_err(|_| AuditError::Storage)?;
        match lock.try_lock() {
            Ok(()) => {}
            Err(TryLockError::WouldBlock) => return Err(AuditError::Locked),
            Err(TryLockError::Error(_)) => return Err(AuditError::Storage),
        }

        let snapshot = if path.exists() {
            decode(&fs::read(&path).map_err(|_| AuditError::Storage)?)?
        } else {
            Snapshot::default()
        };
        Ok(Self {
            shared: Arc::new(Owned {
                path,
                inner: Mutex::new(snapshot),
                _lock: lock,
            }),
        })
    }

    fn change<T>(
        &self,
        f: impl FnOnce(&mut Snapshot) -> Result<T, AuditError>,
    ) -> Result<T, AuditError> {
        let mut guard = self.shared.inner.lock().unwrap_or_else(|e| e.into_inner());
        let mut next = guard.clone();
        let result = f(&mut next)?;
        self.persist(&next)?; // a failed write leaves the in-memory state untouched
        *guard = next;
        Ok(result)
    }

    fn persist(&self, next: &Snapshot) -> Result<(), AuditError> {
        let path = &self.shared.path;
        let parent = path.parent().ok_or(AuditError::Storage)?;
        let bytes = encode(next)?;
        // We hold the exclusive file lock, so a leftover temp file is ours from a crash.
        let tmp = path.with_extension("tmp");
        let _ = fs::remove_file(&tmp);
        let result = (|| {
            let mut file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&tmp)
                .map_err(|_| AuditError::Storage)?;
            file.write_all(&bytes).map_err(|_| AuditError::Storage)?;
            file.sync_all().map_err(|_| AuditError::Storage)?;
            fs::rename(&tmp, path).map_err(|_| AuditError::Storage)?;
            File::open(parent)
                .and_then(|d| d.sync_all())
                .map_err(|_| AuditError::Storage)?;
            Ok(())
        })();
        if result.is_err() {
            let _ = fs::remove_file(&tmp);
        }
        result
    }

    /// Appends an audit event and its outbox entry atomically.
    /// Idempotent per (tenant, key): the same key with the same digest returns the original
    /// receipt (the digest fingerprints the request, so a retry may carry a fresh event id);
    /// the same key with a different digest is a conflict.
    pub fn append(
        &self,
        event: AuditEvent,
        key: &str,
        digest: &str,
    ) -> Result<AppendReceipt, AuditError> {
        let optional_ok = |v: &str| v.len() <= 256 && !v.chars().any(char::is_control);
        if ![
            event.event_id.as_str(),
            event.tenant_id.as_str(),
            event.kind.as_str(),
            event.correlation_id.as_str(),
            key,
            digest,
        ]
        .iter()
        .all(|v| field_ok(v))
            || !optional_ok(&event.principal_id)
            || !optional_ok(&event.subject_id)
        {
            return Err(AuditError::Invalid);
        }
        self.change(|s| {
            let tenant = event.tenant_id.clone();
            if let Some((prior, receipt)) = s.keys.get(&tenant).and_then(|keys| keys.get(key)) {
                return if prior == digest {
                    Ok(receipt.clone())
                } else {
                    Err(AuditError::Conflict)
                };
            }
            let ck = composite(&tenant, &event.event_id);
            if s.audit.contains_key(&ck) {
                return Err(AuditError::Conflict);
            }
            let receipt = AppendReceipt {
                event_id: event.event_id.clone(),
            };
            s.outbox.insert(
                ck.clone(),
                Delivery {
                    event: event.clone(),
                    state: DeliveryState::Pending,
                    attempts: 0,
                    lease_token: 0,
                    lease_until_ms: 0,
                },
            );
            s.audit.insert(ck, event);
            s.keys
                .entry(tenant)
                .or_default()
                .insert(key.to_owned(), (digest.to_owned(), receipt.clone()));
            Ok(receipt)
        })
    }

    pub fn lease(
        &self,
        now_ms: i64,
        duration_ms: i64,
        max_attempts: u32,
    ) -> Result<Vec<Delivery>, AuditError> {
        if duration_ms <= 0 || max_attempts == 0 {
            return Err(AuditError::Invalid);
        }
        let until = now_ms.checked_add(duration_ms).ok_or(AuditError::Invalid)?;
        self.change(|s| {
            let mut result = Vec::new();
            for d in s.outbox.values_mut() {
                if d.state == DeliveryState::Pending
                    || (d.state == DeliveryState::Leased && d.lease_until_ms <= now_ms)
                {
                    if d.attempts >= max_attempts {
                        d.state = DeliveryState::DeadLetter;
                        continue;
                    }
                    s.next_token = s.next_token.checked_add(1).ok_or(AuditError::Conflict)?;
                    d.lease_token = s.next_token;
                    d.attempts = d.attempts.checked_add(1).ok_or(AuditError::Conflict)?;
                    d.lease_until_ms = until;
                    d.state = DeliveryState::Leased;
                    result.push(d.clone());
                }
            }
            Ok(result)
        })
    }
    /// Acknowledge downstream delivery. Tenant-scoped: another tenant's event id never matches.
    pub fn ack(&self, tenant: &str, id: &str, token: u64) -> Result<(), AuditError> {
        self.transition(tenant, id, token, DeliveryState::Delivered)
    }
    /// Release a lease after a failed delivery so it can be retried.
    pub fn fail(&self, tenant: &str, id: &str, token: u64) -> Result<(), AuditError> {
        self.transition(tenant, id, token, DeliveryState::Pending)
    }
    fn transition(
        &self,
        tenant: &str,
        id: &str,
        token: u64,
        next: DeliveryState,
    ) -> Result<(), AuditError> {
        self.change(|s| {
            let d = s
                .outbox
                .get_mut(&composite(tenant, id))
                .ok_or(AuditError::Conflict)?;
            if d.state != DeliveryState::Leased || d.lease_token != token {
                return Err(AuditError::Conflict);
            }
            d.state = next;
            Ok(())
        })
    }
    /// Operator action: return a dead-lettered event to the pending queue with attempts reset.
    pub fn requeue_dead_letter(&self, tenant: &str, id: &str) -> Result<(), AuditError> {
        self.change(|s| {
            let d = s
                .outbox
                .get_mut(&composite(tenant, id))
                .ok_or(AuditError::Conflict)?;
            if d.state != DeliveryState::DeadLetter {
                return Err(AuditError::Conflict);
            }
            d.state = DeliveryState::Pending;
            d.attempts = 0;
            Ok(())
        })
    }
    pub fn audit_count(&self) -> usize {
        self.with(|s| s.audit.len())
    }
    pub fn pending_count(&self) -> usize {
        self.with(|s| {
            s.outbox
                .values()
                .filter(|d| {
                    d.state != DeliveryState::Delivered && d.state != DeliveryState::DeadLetter
                })
                .count()
        })
    }
    pub fn dead_letter_count(&self) -> usize {
        self.with(|s| {
            s.outbox
                .values()
                .filter(|d| d.state == DeliveryState::DeadLetter)
                .count()
        })
    }
    pub fn status(&self, tenant: &str, id: &str) -> Option<DeliveryState> {
        self.with(|s| s.outbox.get(&composite(tenant, id)).map(|d| d.state))
    }
    pub fn events_for_tenant(&self, tenant: &str) -> Vec<AuditEvent> {
        self.with(|s| {
            s.audit
                .values()
                .filter(|e| e.tenant_id == tenant)
                .cloned()
                .collect()
        })
    }
    fn with<T>(&self, f: impl FnOnce(&Snapshot) -> T) -> T {
        f(&self.shared.inner.lock().unwrap_or_else(|e| e.into_inner()))
    }
}

impl AuditSink for AuditStore {
    fn append(&self, r: &DurableAuditRecord) -> Result<(), AuditSinkError> {
        let event = AuditEvent {
            event_id: r.event_id.clone(),
            tenant_id: r.tenant_id.clone(),
            kind: r.kind.clone(),
            correlation_id: r.idempotency_key.clone(),
            occurred_at_ms: r.occurred_at_ms,
            principal_id: r.principal_id.clone(),
            subject_id: r.subject_id.clone(),
        };
        AuditStore::append(self, event, &r.idempotency_key, &r.request_digest)
            .map(|_| ())
            .map_err(|e| match e {
                AuditError::Invalid | AuditError::Conflict => AuditSinkError::Rejected,
                _ => AuditSinkError::Unavailable,
            })
    }
}

fn digest_of(body: &[u8]) -> String {
    DigestBuilder::new("audit.snapshot")
        .field(body)
        .finish()
        .to_hex()
}
fn encode(snapshot: &Snapshot) -> Result<Vec<u8>, AuditError> {
    let body = serde_json::to_vec(snapshot).map_err(|_| AuditError::Storage)?;
    let mut out = format!("{FORMAT_HEADER}{}\n", digest_of(&body)).into_bytes();
    out.extend_from_slice(&body);
    Ok(out)
}
fn decode(bytes: &[u8]) -> Result<Snapshot, AuditError> {
    if let Some(rest) = bytes.strip_prefix(FORMAT_HEADER.as_bytes()) {
        let nl = rest
            .iter()
            .position(|b| *b == b'\n')
            .ok_or(AuditError::Corrupt)?;
        let (header, body) = (&rest[..nl], &rest[nl + 1..]);
        if header != digest_of(body).as_bytes() {
            return Err(AuditError::Corrupt);
        }
        return serde_json::from_slice(body).map_err(|_| AuditError::Corrupt);
    }
    // Legacy (pre-v2) snapshot: plain JSON keyed by bare event id. Migrate in memory; the next
    // write persists the v2 format.
    if bytes.first() == Some(&b'{') {
        let mut legacy: Snapshot =
            serde_json::from_slice(bytes).map_err(|_| AuditError::Corrupt)?;
        let audit = std::mem::take(&mut legacy.audit);
        let outbox = std::mem::take(&mut legacy.outbox);
        legacy.audit = audit
            .into_values()
            .map(|e| (composite(&e.tenant_id, &e.event_id), e))
            .collect();
        legacy.outbox = outbox
            .into_values()
            .map(|d| (composite(&d.event.tenant_id, &d.event.event_id), d))
            .collect();
        return Ok(legacy);
    }
    Err(AuditError::Corrupt)
}
