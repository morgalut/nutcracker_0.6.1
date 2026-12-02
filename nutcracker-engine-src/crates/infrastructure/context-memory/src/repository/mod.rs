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
    ports::{AuditSink, CommitReceipt, RepoError},
};
use context_domain::{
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

mod read;
mod transaction;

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
