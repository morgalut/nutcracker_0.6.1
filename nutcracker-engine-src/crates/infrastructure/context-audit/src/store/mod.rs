use crate::{
    codec::{decode, encode},
    error::AuditError,
    record::{AppendReceipt, AuditEvent, Delivery, DeliveryState},
    snapshot::{composite, Snapshot},
};
use std::{
    ffi::OsStr,
    fs::{self, File, OpenOptions, TryLockError},
    io::{self, Write},
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
};

mod outbox;
#[cfg(all(test, unix))]
mod tests;

fn field_ok(v: &str) -> bool {
    !v.trim().is_empty() && v.len() <= 256 && !v.chars().any(char::is_control)
}

fn validate_name(name: &OsStr) -> Result<(), AuditError> {
    let name = name.to_string_lossy().to_ascii_lowercase();
    if [".lock", ".tmp", ".ctxlock", ".ctxtmp", ".", " "]
        .iter()
        .any(|suffix| name.ends_with(suffix))
    {
        return Err(AuditError::InvalidPath);
    }
    Ok(())
}

fn resolve_path(path: &Path) -> Result<PathBuf, AuditError> {
    let name = path.file_name().ok_or(AuditError::InvalidPath)?;
    validate_name(name)?;
    let parent = path.parent().filter(|p| !p.as_os_str().is_empty());
    let parent = parent.unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent).map_err(|_| AuditError::Storage)?;
    let path = fs::canonicalize(parent)
        .map_err(|_| AuditError::Storage)?
        .join(name);

    match fs::symlink_metadata(&path) {
        Ok(metadata) if metadata.is_file() => {
            let path = fs::canonicalize(path).map_err(|_| AuditError::Storage)?;
            validate_name(path.file_name().ok_or(AuditError::InvalidPath)?)?;
            Ok(path)
        }
        Ok(_) => Err(AuditError::InvalidPath),
        Err(err) if err.kind() == io::ErrorKind::NotFound => Ok(path),
        Err(_) => Err(AuditError::Storage),
    }
}

fn side_path(path: &Path, suffix: &str) -> PathBuf {
    let mut name = path.as_os_str().to_os_string();
    name.push(suffix);
    name.into()
}

fn open_lock(path: &Path, shared: bool) -> Result<File, AuditError> {
    let file = OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(path)
        .map_err(|_| AuditError::Storage)?;
    let result = if shared {
        file.try_lock_shared()
    } else {
        file.try_lock()
    };
    match result {
        Ok(()) => Ok(file),
        Err(TryLockError::WouldBlock) => Err(AuditError::Locked),
        Err(TryLockError::Error(_)) => Err(AuditError::Storage),
    }
}

struct State {
    snapshot: Snapshot,
    poisoned: bool,
}

struct Owned {
    path: PathBuf,
    inner: Mutex<State>,
    #[cfg(test)]
    fail_next_dir_sync: std::sync::atomic::AtomicBool,
    // Held for the lifetime of the store; the OS releases the lock when it drops.
    _lock: File,
    _legacy_lock: File,
}

#[derive(Clone)]
pub struct AuditStore {
    shared: Arc<Owned>,
}
impl AuditStore {
    /// Opens and reconciles the snapshot on a local Unix filesystem.
    /// Other platforms return `AuditError::Storage` before creating any files.
    pub fn open(path: impl AsRef<Path>) -> Result<Self, AuditError> {
        if !cfg!(unix) {
            return Err(AuditError::Storage);
        }
        let path = resolve_path(path.as_ref())?;
        let lock = open_lock(&side_path(&path, ".ctxlock"), false)?;
        // Older versions lock this name exclusively. Siblings can share it.
        let legacy_lock = open_lock(&path.with_extension("lock"), true)?;

        let snapshot = match fs::read(&path) {
            Ok(bytes) => decode(&bytes)?,
            Err(err) if err.kind() == io::ErrorKind::NotFound => Snapshot::default(),
            Err(_) => return Err(AuditError::Storage),
        };
        Self::open_parent(&path)?
            .sync_all()
            .map_err(|_| AuditError::Storage)?;
        Ok(Self {
            shared: Arc::new(Owned {
                path,
                inner: Mutex::new(State {
                    snapshot,
                    poisoned: false,
                }),
                #[cfg(test)]
                fail_next_dir_sync: std::sync::atomic::AtomicBool::new(false),
                _lock: lock,
                _legacy_lock: legacy_lock,
            }),
        })
    }

    fn change<T>(
        &self,
        f: impl FnOnce(&mut Snapshot) -> Result<T, AuditError>,
    ) -> Result<T, AuditError> {
        let mut guard = self.shared.inner.lock().unwrap_or_else(|e| e.into_inner());
        if guard.poisoned {
            return Err(AuditError::Uncertain);
        }
        let mut next = guard.snapshot.clone();
        let result = f(&mut next)?;
        self.persist(&next, &mut guard.poisoned)?;
        guard.snapshot = next;
        guard.poisoned = false;
        Ok(result)
    }

    fn open_parent(path: &Path) -> Result<File, AuditError> {
        File::open(path.parent().ok_or(AuditError::Storage)?).map_err(|_| AuditError::Storage)
    }

    fn persist(&self, next: &Snapshot, poisoned: &mut bool) -> Result<(), AuditError> {
        let path = &self.shared.path;
        let bytes = encode(next)?;
        let directory = Self::open_parent(path)?;
        // We hold the exclusive file lock, so a leftover temp file is ours from a crash.
        let tmp = side_path(path, ".ctxtmp");
        match fs::remove_file(&tmp) {
            Ok(()) => {}
            Err(err) if err.kind() == io::ErrorKind::NotFound => {}
            Err(_) => return Err(AuditError::Storage),
        }
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&tmp)
            .map_err(|_| AuditError::Storage)?;
        let write = file.write_all(&bytes).and_then(|()| file.sync_all());
        drop(file);
        if write.is_err() {
            let _ = fs::remove_file(&tmp);
            return Err(AuditError::Storage);
        }

        // Keep the last confirmed snapshot and block further writes until reconciliation.
        *poisoned = true;
        if fs::rename(&tmp, path).is_err() {
            *poisoned = false;
            let _ = fs::remove_file(&tmp);
            return Err(AuditError::Storage);
        }
        #[cfg(test)]
        if self
            .shared
            .fail_next_dir_sync
            .swap(false, std::sync::atomic::Ordering::Relaxed)
        {
            return Err(AuditError::Uncertain);
        }
        directory.sync_all().map_err(|_| AuditError::Uncertain)
    }

    /// Whether this handle and its clones require reopening before any further mutation.
    /// Reads continue to reflect the last confirmed snapshot until then.
    pub fn needs_reopen(&self) -> bool {
        self.shared
            .inner
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .poisoned
    }

    /// Appends an audit event and its outbox entry atomically.
    /// Idempotent per (tenant, principal, key): the same key with the same digest returns the original
    /// receipt (the digest fingerprints the request, so a retry may carry a fresh event id);
    /// the same key with a different digest is a conflict.
    pub fn append(
        &self,
        event: AuditEvent,
        key: &str,
        digest: &str,
    ) -> Result<AppendReceipt, AuditError> {
        self.change(|s| {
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
            let tenant = event.tenant_id.clone();
            let scoped_key = composite(&event.principal_id, key);
            let mut storage_key = key.to_owned();
            if let Some(keys) = s.keys.get(&tenant) {
                let existing = if let Some(scoped) = keys.get(&scoped_key) {
                    Some(scoped)
                } else if let Some(bare) = keys.get(key) {
                    let owner = s
                        .audit
                        .get(&composite(&tenant, &bare.1.event_id))
                        .ok_or(AuditError::Corrupt)?;
                    if owner.principal_id == event.principal_id {
                        Some(bare)
                    } else {
                        storage_key = scoped_key;
                        None
                    }
                } else {
                    None
                };
                if let Some((prior, receipt)) = existing {
                    return if prior == digest {
                        Ok(receipt.clone())
                    } else {
                        Err(AuditError::Conflict)
                    };
                }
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
                .insert(storage_key, (digest.to_owned(), receipt.clone()));
            Ok(receipt)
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
    pub(crate) fn event_matches(&self, tenant: &str, id: &str, subject: &str, kind: &str) -> bool {
        self.with(|s| {
            s.audit
                .get(&composite(tenant, id))
                .is_some_and(|event| event.subject_id == subject && event.kind == kind)
        })
    }

    fn with<T>(&self, f: impl FnOnce(&Snapshot) -> T) -> T {
        f(&self
            .shared
            .inner
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .snapshot)
    }
}
