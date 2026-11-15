//! In-memory transactional repository.
//!
//! Guarantees (single process, single `MemoryRepository` instance family):
//! * all-or-nothing publication: validation and the durable-audit append happen BEFORE any
//!   state mutation, and the mutation itself is infallible;
//! * every write is authorized against the authenticated actor bound at `begin`;
//! * idempotency keys are scoped by (tenant, principal) and never cross tenants;
//! * reads by an unauthorized actor are indistinguishable from "absent".
//!
//! NOT provided: crash durability of context state, cross-process consistency.
//! When an `AuditSink` is configured, the audit record is durable before commit returns;
//! the lock is intentionally held across that call so audit order equals commit order.
use context_application::{
    clock::{Clock, SystemClock},
    ports::{
        AuditSink, AuditSinkError, CommitReceipt, ContextReadRepository, ContextTransaction,
        DurableAuditRecord, IdempotencyOutcome, RepoError, UnitOfWork,
    },
};
use context_domain::{
    errors::DomainError,
    events::ContextEvent,
    head::ContextHead,
    ids::{ContextEventId, ContextItemId, ContextVersionId, TenantId},
    item::ContextItem,
    scope::Actor,
    version::ContextVersion,
};
use std::{
    collections::{HashMap, HashSet},
    sync::{Arc, Mutex, MutexGuard},
};

const MAX_KEY_LEN: usize = 128;
const MAX_DIGEST_LEN: usize = 256;

type KeyScope = (TenantId, String, String);

#[derive(Default)]
struct State {
    items: HashMap<ContextItemId, ContextItem>,
    versions: HashMap<ContextVersionId, ContextVersion>,
    heads: HashMap<ContextItemId, ContextHead>,
    events: Vec<StoredEvent>,
    event_ids: HashSet<ContextEventId>,
    keys: HashMap<KeyScope, (String, CommitReceipt)>,
}

#[derive(Clone, Debug)]
struct StoredEvent {
    event: ContextEvent,
    tenant: TenantId,
    principal: String,
    occurred_at_ms: i64,
}

/// Read-only audit projection returned to authorized callers.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AuditView {
    pub event_id: ContextEventId,
    pub action: String,
    pub principal_id: String,
    pub occurred_at_ms: i64,
}

#[derive(Clone)]
pub struct MemoryRepository {
    state: Arc<Mutex<State>>,
    audit: Option<Arc<dyn AuditSink>>,
    clock: Arc<dyn Clock>,
}

impl Default for MemoryRepository {
    fn default() -> Self {
        Self {
            state: Arc::default(),
            audit: None,
            clock: Arc::new(SystemClock),
        }
    }
}

impl MemoryRepository {
    pub fn new() -> Self {
        Self::default()
    }
    pub fn with_clock(mut self, clock: Arc<dyn Clock>) -> Self {
        self.clock = clock;
        self
    }
    /// Makes audit mandatory and durable: a commit fails closed if the sink fails.
    pub fn with_audit_sink(mut self, sink: Arc<dyn AuditSink>) -> Self {
        self.audit = Some(sink);
        self
    }
    pub fn has_durable_audit(&self) -> bool {
        self.audit.is_some()
    }
    fn lock_state(&self) -> Result<MutexGuard<'_, State>, RepoError> {
        self.state.lock().map_err(|_| RepoError::Integrity)
    }
    pub fn audit_count(&self) -> usize {
        self.state
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .events
            .len()
    }
    /// Audit history of one item; empty when absent OR not visible to the actor.
    pub fn audit_events(
        &self,
        actor: &Actor,
        id: ContextItemId,
    ) -> Result<Vec<AuditView>, RepoError> {
        let state = self.lock_state()?;
        let Some(item) = state.items.get(&id) else {
            return Ok(Vec::new());
        };
        if actor.require_scope(item.scope()).is_err() {
            return Ok(Vec::new());
        }
        Ok(state
            .events
            .iter()
            .filter(|e| e.event.item_id() == id && e.tenant == actor.authenticated_tenant())
            .map(|e| AuditView {
                event_id: e.event.id(),
                action: e.event.action().to_owned(),
                principal_id: e.principal.clone(),
                occurred_at_ms: e.occurred_at_ms,
            })
            .collect())
    }
}

impl ContextReadRepository for MemoryRepository {
    fn get_item(&self, actor: &Actor, id: ContextItemId) -> Result<Option<ContextItem>, RepoError> {
        let state = self.lock_state()?;
        let Some(item) = state.items.get(&id) else {
            return Ok(None);
        };
        if actor.require_scope(item.scope()).is_err() {
            return Ok(None); // concealed: same as absent
        }
        Ok(Some(item.clone()))
    }

    fn read_current(
        &self,
        actor: &Actor,
        id: ContextItemId,
    ) -> Result<Option<(ContextHead, ContextVersion)>, RepoError> {
        let state = self.lock_state()?;
        let Some(item) = state.items.get(&id) else {
            return Ok(None);
        };
        if actor.require_scope(item.scope()).is_err() {
            return Ok(None);
        }
        let head = state.heads.get(&id).ok_or(RepoError::Integrity)?;
        if head.item_id() != id {
            return Err(RepoError::Integrity);
        }
        let version = state
            .versions
            .get(&head.version_id())
            .ok_or(RepoError::Integrity)?;
        if version.item_id() != id
            || version.revision() != head.revision()
            || version.verify_integrity().is_err()
        {
            return Err(RepoError::Integrity);
        }
        Ok(Some((head.clone(), version.clone())))
    }

    fn list_versions(
        &self,
        actor: &Actor,
        id: ContextItemId,
    ) -> Result<Vec<ContextVersion>, RepoError> {
        let state = self.lock_state()?;
        let Some(item) = state.items.get(&id) else {
            return Ok(Vec::new());
        };
        if actor.require_scope(item.scope()).is_err() {
            return Ok(Vec::new());
        }
        let mut versions: Vec<_> = state
            .versions
            .values()
            .filter(|v| v.item_id() == id)
            .cloned()
            .collect();
        versions.sort_by_key(|v| v.revision());
        let head = state.heads.get(&id).ok_or(RepoError::Integrity)?;
        if head.item_id() != id
            || versions
                .last()
                .is_none_or(|v| v.id() != head.version_id() || v.revision() != head.revision())
            || versions.iter().any(|v| v.verify_integrity().is_err())
        {
            return Err(RepoError::Integrity);
        }
        Ok(versions)
    }
}

enum TransactionStatus {
    Active,
    Reserved { key: String, digest: String },
    Replayed(CommitReceipt),
}

struct Tx<'a> {
    repo: &'a MemoryRepository,
    actor: Actor,
    items: Vec<ContextItem>,
    versions: Vec<ContextVersion>,
    cas: Vec<(ContextItemId, Option<u64>, ContextHead)>,
    events: Vec<ContextEvent>,
    status: TransactionStatus,
}

fn safe_action(action: &str) -> bool {
    !action.is_empty()
        && action.len() <= 128
        && action
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}

impl Tx<'_> {
    fn ensure_writable(&self) -> Result<(), RepoError> {
        match self.status {
            TransactionStatus::Replayed(_) => Err(RepoError::Conflict),
            _ => Ok(()),
        }
    }

    fn key_scope(&self, key: &str) -> KeyScope {
        (
            self.actor.authenticated_tenant(),
            self.actor.principal_id().to_owned(),
            key.to_owned(),
        )
    }

    fn validate_shape(&self) -> Result<(), RepoError> {
        if self.items.len() > 1
            || self.versions.len() != 1
            || self.cas.len() != 1
            || self.events.len() != 1
            || !matches!(self.status, TransactionStatus::Reserved { .. })
        {
            return Err(RepoError::Integrity);
        }
        Ok(())
    }

    /// Authorization runs FIRST so a foreign actor can learn nothing (revisions, conflicts)
    /// about items it cannot see.
    fn authorize(&self, state: &State) -> Result<(), RepoError> {
        let (id, _, _) = &self.cas[0];
        let scope = match self.items.first() {
            Some(item) => item.scope(),
            None => state.items.get(id).ok_or(RepoError::NotFound)?.scope(),
        };
        self.actor.require_scope(scope).map_err(|e| match e {
            DomainError::AuthorizationDenied => RepoError::AccessDenied,
            _ => RepoError::NotFound, // cross-tenant writes look like absent items
        })
    }

    fn validate_commit(&self, state: &State) -> Result<(), RepoError> {
        self.validate_shape()?;
        self.authorize(state)?;

        let (id, expected, head) = &self.cas[0];
        let version = &self.versions[0];
        let event = &self.events[0];

        if let Some(item) = self.items.first() {
            if item.id() != *id {
                return Err(RepoError::Integrity);
            }
            if state.items.contains_key(id) {
                return Err(RepoError::Conflict);
            }
            if expected.is_some() {
                return Err(RepoError::Integrity);
            }
        }
        if head.item_id() != *id {
            return Err(RepoError::Integrity);
        }
        let current_head = state.heads.get(id);
        if current_head.map(|h| h.revision()) != *expected {
            return Err(RepoError::Conflict);
        }
        let next_revision = expected
            .unwrap_or(0)
            .checked_add(1)
            .ok_or(RepoError::Integrity)?;
        if head.revision() != next_revision {
            return Err(RepoError::Integrity);
        }
        if state.versions.contains_key(&version.id()) {
            return Err(RepoError::Conflict);
        }
        if version.item_id() != *id
            || version.id() != head.version_id()
            || version.revision() != next_revision
            || version.verify_integrity().is_err()
        {
            return Err(RepoError::Integrity);
        }
        match current_head {
            Some(prev) => {
                if version.predecessor_id() != Some(prev.version_id()) {
                    return Err(RepoError::Integrity);
                }
            }
            None => {
                if version.predecessor_id().is_some() || self.items.len() != 1 {
                    return Err(RepoError::Integrity);
                }
            }
        }
        if !safe_action(event.action()) || event.item_id() != *id {
            return Err(RepoError::AuditRejected);
        }
        if state.event_ids.contains(&event.id()) {
            return Err(RepoError::Integrity);
        }
        Ok(())
    }
}

impl UnitOfWork for MemoryRepository {
    fn begin(&self, actor: &Actor) -> Result<Box<dyn ContextTransaction + '_>, RepoError> {
        Ok(Box::new(Tx {
            repo: self,
            actor: actor.clone(),
            items: Vec::new(),
            versions: Vec::new(),
            cas: Vec::new(),
            events: Vec::new(),
            status: TransactionStatus::Active,
        }))
    }
}

impl ContextTransaction for Tx<'_> {
    fn insert_item(&mut self, item: ContextItem) -> Result<(), RepoError> {
        self.ensure_writable()?;
        if !self.items.is_empty() {
            return Err(RepoError::Integrity);
        }
        self.items.push(item);
        Ok(())
    }

    fn insert_version(&mut self, version: ContextVersion) -> Result<(), RepoError> {
        self.ensure_writable()?;
        if !self.versions.is_empty() {
            return Err(RepoError::Integrity);
        }
        self.versions.push(version);
        Ok(())
    }

    fn compare_and_swap_head(
        &mut self,
        id: ContextItemId,
        expected: Option<u64>,
        head: ContextHead,
    ) -> Result<(), RepoError> {
        self.ensure_writable()?;
        if !self.cas.is_empty() || head.item_id() != id {
            return Err(RepoError::Integrity);
        }
        self.cas.push((id, expected, head));
        Ok(())
    }

    fn append_audit_event(&mut self, event: ContextEvent) -> Result<(), RepoError> {
        self.ensure_writable()?;
        if !safe_action(event.action()) {
            return Err(RepoError::AuditRejected);
        }
        if !self.events.is_empty() {
            return Err(RepoError::Integrity);
        }
        self.events.push(event);
        Ok(())
    }

    fn reserve_idempotency_key(
        &mut self,
        key: &str,
        digest: &str,
    ) -> Result<IdempotencyOutcome, RepoError> {
        if key.is_empty()
            || key.len() > MAX_KEY_LEN
            || digest.is_empty()
            || digest.len() > MAX_DIGEST_LEN
            || key.chars().any(char::is_control)
        {
            return Err(RepoError::Integrity);
        }
        if !matches!(self.status, TransactionStatus::Active) {
            return Err(RepoError::Conflict);
        }
        let scope = self.key_scope(key);
        let state = self.repo.lock_state()?;
        if let Some((previous_digest, receipt)) = state.keys.get(&scope) {
            if previous_digest != digest {
                return Err(RepoError::Conflict);
            }
            let receipt = receipt.clone();
            drop(state);
            self.status = TransactionStatus::Replayed(receipt.clone());
            return Ok(IdempotencyOutcome::Replay(receipt));
        }
        drop(state);
        self.status = TransactionStatus::Reserved {
            key: key.to_owned(),
            digest: digest.to_owned(),
        };
        Ok(IdempotencyOutcome::Reserved)
    }

    fn commit(self: Box<Self>) -> Result<CommitReceipt, RepoError> {
        // A replayed transaction commits to the ORIGINAL receipt and publishes nothing.
        if let TransactionStatus::Replayed(receipt) = &self.status {
            return Ok(receipt.clone());
        }
        self.validate_shape()?;
        let TransactionStatus::Reserved {
            ref key,
            ref digest,
        } = self.status
        else {
            return Err(RepoError::Integrity);
        };
        let scope = self.key_scope(key);
        let mut state = self.repo.lock_state()?;

        // A concurrent commit may have used this key since `reserve_idempotency_key`.
        if let Some((existing_digest, receipt)) = state.keys.get(&scope) {
            return if existing_digest == digest {
                Ok(receipt.clone())
            } else {
                Err(RepoError::Conflict)
            };
        }

        self.validate_commit(&state)?;

        let (id, _, head) = &self.cas[0];
        let event = &self.events[0];
        let now = self.repo.clock.now_ms();

        // Mandatory durable audit BEFORE publication: failure leaves state untouched.
        if let Some(sink) = &self.repo.audit {
            let record = DurableAuditRecord {
                event_id: event.id().to_string(),
                tenant_id: self.actor.authenticated_tenant().to_string(),
                principal_id: self.actor.principal_id().to_owned(),
                kind: format!("context.{}", event.action()),
                subject_id: id.to_string(),
                occurred_at_ms: now,
                idempotency_key: key.clone(),
                request_digest: digest.clone(),
            };
            sink.append(&record).map_err(|e| match e {
                AuditSinkError::Rejected => RepoError::AuditRejected,
                AuditSinkError::Unavailable => RepoError::AuditUnavailable,
            })?;
        }

        let receipt = CommitReceipt {
            item_id: *id,
            version_id: head.version_id(),
            revision: head.revision(),
        };

        // Everything below is infallible: publication is atomic under the lock.
        for item in &self.items {
            state.items.insert(item.id(), item.clone());
        }
        for version in &self.versions {
            state.versions.insert(version.id(), version.clone());
        }
        state.heads.insert(*id, head.clone());
        state.event_ids.insert(event.id());
        state.events.push(StoredEvent {
            event: event.clone(),
            tenant: self.actor.authenticated_tenant(),
            principal: self.actor.principal_id().to_owned(),
            occurred_at_ms: now,
        });
        state.keys.insert(scope, (digest.clone(), receipt.clone()));
        Ok(receipt)
    }

    fn rollback(self: Box<Self>) {
        // Everything is staged locally; dropping discards it.
    }
}
