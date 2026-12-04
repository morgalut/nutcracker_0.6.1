use super::{KeyScope, MemoryRepository, StoredEvent};
use context_application::ports::{
    AuditSinkError, CommitReceipt, ContextTransaction, DurableAuditRecord, IdempotencyOutcome,
    RepoError, UnitOfWork,
};
use context_domain::{
    events::ContextEvent, head::ContextHead, ids::ContextItemId, item::ContextItem, scope::Actor,
    version::ContextVersion,
};

mod validation;

use validation::safe_action;

const MAX_KEY_LEN: usize = 128;
const MAX_DIGEST_LEN: usize = 256;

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
                AuditSinkError::Uncertain => RepoError::AuditUncertain,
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
