use super::{Slot, VersionInfo};
use crate::error::Error;
use context_application::{
    clock::{Clock, SystemClock},
    ports::{
        AuditSink, AuditSinkError, ContextReadRepository, DurableAuditRecord, IdempotencyOutcome,
        RepoError, UnitOfWork,
    },
};
use context_domain::{
    digest::DigestBuilder,
    events::ContextEvent,
    head::ContextHead,
    ids::{ContextEventId, ContextItemId, ContextVersionId, TenantId},
    item::ContextItem,
    scope::{Actor, ContextScope, PrincipalKind},
    version::ContextVersion,
};
use context_memory::MemoryRepository;
use std::sync::Arc;

pub(super) struct EntryStore {
    repo: MemoryRepository,
    actor: Actor,
    scope: ContextScope,
    audit_open: bool,
    persist_identity: bool,
}

fn map_repo(e: RepoError) -> Error {
    match e {
        RepoError::AuditUncertain => Error::AuditUncertain,
        RepoError::AuditUnavailable | RepoError::AuditRejected => Error::AuditUnavailable,
        RepoError::Integrity => Error::Integrity,
        RepoError::Conflict => Error::Storage("revision conflict"),
        RepoError::NotFound => Error::Storage("not found"),
        RepoError::AccessDenied => Error::Storage("access denied"),
        RepoError::Closed => Error::Storage("transaction closed"),
    }
}

/// Digest the operation kind, sequence and content digest for idempotent writes.
pub(super) fn op_digest(kind: &str, sequence: usize, payload_digest: &str) -> String {
    DigestBuilder::new("context.op")
        .field(kind.as_bytes())
        .u64(sequence as u64)
        .field(payload_digest.as_bytes())
        .finish()
        .to_hex()
}

struct ClosedAudit;

impl AuditSink for ClosedAudit {
    fn append(&self, _: &DurableAuditRecord) -> Result<(), AuditSinkError> {
        Err(AuditSinkError::Unavailable)
    }
}

impl EntryStore {
    pub(super) fn new(saved_tenant: Option<TenantId>) -> Result<Self, Error> {
        let tenant = saved_tenant.unwrap_or_default();
        // The engine is the only caller of the store and acts as its own service principal.
        // This identity is never exposed through any public API.
        let actor = Actor::from_trusted_boundary("engine", PrincipalKind::Service, tenant)
            .map_err(|_| Error::Storage("actor"))?;
        let scope = ContextScope::try_new(tenant, "local", "session", "default", None)
            .map_err(|_| Error::Storage("scope"))?;
        Ok(Self {
            repo: MemoryRepository::new(),
            actor,
            scope,
            audit_open: false,
            persist_identity: saved_tenant.is_some(),
        })
    }

    pub(super) fn saved_tenant(&self) -> Option<TenantId> {
        self.persist_identity
            .then(|| self.actor.authenticated_tenant())
    }

    // The tenant is the session namespace. Replay and retry derive the same IDs from
    // journal inputs, including for a transaction whose audit committed before publication.
    fn identity(&self, domain: &str, id: u64, revision: u64, payload: &[u8]) -> uuid::Uuid {
        let tenant = self.actor.authenticated_tenant().as_uuid();
        let digest = DigestBuilder::new(domain)
            .field(tenant.as_bytes())
            .u64(id)
            .u64(revision)
            .field(payload)
            .finish();
        let mut timestamp = [0; 8];
        timestamp[2..].copy_from_slice(&tenant.as_bytes()[..6]);
        uuid::Builder::from_unix_timestamp_millis(
            u64::from_be_bytes(timestamp),
            digest.as_bytes()[..10].try_into().expect("10 bytes"),
        )
        .into_uuid()
    }

    pub(super) fn attach_audit(&mut self, sink: Arc<dyn AuditSink>) {
        self.repo = std::mem::take(&mut self.repo).with_audit_sink(sink);
        self.audit_open = true;
        self.persist_identity = true;
    }

    pub(super) fn close_audit(&mut self) {
        if self.audit_open {
            self.repo = std::mem::take(&mut self.repo).with_audit_sink(Arc::new(ClosedAudit));
            self.audit_open = false;
        }
    }

    pub(super) fn audit_session_load(
        &mut self,
        sink: Arc<dyn AuditSink>,
        checksum: String,
        op_count: usize,
        verified: bool,
    ) -> Result<(), Error> {
        let request_digest = DigestBuilder::new("context.session_loaded")
            .field(checksum.as_bytes())
            .u64(op_count as u64)
            .finish()
            .to_hex();
        let kind = if verified {
            "context.session_loaded"
        } else {
            "context.session_loaded_unverified"
        };
        let idempotency_key = if self.persist_identity {
            format!("{kind}:{checksum}")
        } else {
            "session-load".into()
        };
        sink.append(&DurableAuditRecord {
            event_id: ContextEventId::new().to_string(),
            tenant_id: self.actor.authenticated_tenant().to_string(),
            principal_id: self.actor.principal_id().to_owned(),
            kind: kind.into(),
            subject_id: checksum,
            occurred_at_ms: SystemClock.now_ms(),
            idempotency_key,
            request_digest,
        })
        .map_err(|e| match e {
            AuditSinkError::Uncertain => Error::AuditUncertain,
            AuditSinkError::Unavailable | AuditSinkError::Rejected => Error::AuditUnavailable,
        })?;
        self.attach_audit(sink);
        Ok(())
    }

    /// Store a brand-new entry (item + first version + head + audit event) atomically.
    pub(super) fn insert(
        &self,
        id: u64,
        content: &str,
        key_digest: &str,
    ) -> Result<(ContextItemId, ContextVersionId), Error> {
        let item_id = ContextItemId::try_from_uuid(self.identity("context.item_id", id, 0, b""))
            .map_err(|_| Error::Integrity)?;
        let version_id = ContextVersionId::try_from_uuid(self.identity(
            "context.version_id",
            id,
            1,
            content.as_bytes(),
        ))
        .map_err(|_| Error::Integrity)?;
        let mut tx = self.repo.begin(&self.actor).map_err(map_repo)?;
        let item = ContextItem::try_new(item_id, self.scope.clone(), "entry")
            .map_err(|_| Error::Storage("item"))?;
        let version =
            ContextVersion::try_new(version_id, item_id, 1, None, content.as_bytes().to_vec())
                .map_err(|_| Error::Storage("version"))?;
        let head =
            ContextHead::try_new(item_id, version_id, 1).map_err(|_| Error::Storage("head"))?;
        tx.insert_item(item).map_err(map_repo)?;
        tx.insert_version(version).map_err(map_repo)?;
        tx.compare_and_swap_head(item_id, None, head)
            .map_err(map_repo)?;
        tx.append_audit_event(ContextEvent::new(ContextEventId::new(), item_id, "create"))
            .map_err(map_repo)?;
        match tx
            .reserve_idempotency_key(&format!("add-{id}"), key_digest)
            .map_err(map_repo)?
        {
            IdempotencyOutcome::Reserved => {}
            IdempotencyOutcome::Replay(_) => return Err(Error::Storage("duplicate key")),
        }
        let receipt = tx.commit().map_err(map_repo)?;
        Ok((receipt.item_id, receipt.version_id))
    }

    pub(super) fn correct(
        &self,
        slot: &Slot,
        content: &str,
        sequence: usize,
    ) -> Result<(ContextVersionId, String), Error> {
        let (item_id, prior, rev) = (slot.item_id, slot.version_id, slot.revision);
        let new_payload = context_domain::version::payload_digest(content.as_bytes());
        let change = DigestBuilder::new("context.correction")
            .field(prior.as_uuid().as_bytes())
            .field(new_payload.as_bytes())
            .finish();
        let new_version = ContextVersionId::try_from_uuid(self.identity(
            "context.version_id",
            slot.id,
            rev + 1,
            change.as_bytes(),
        ))
        .map_err(|_| Error::Integrity)?;
        let mut tx = self.repo.begin(&self.actor).map_err(map_repo)?;
        let version = ContextVersion::try_new(
            new_version,
            item_id,
            rev + 1,
            Some(prior),
            content.as_bytes().to_vec(),
        )
        .map_err(|_| Error::Storage("version"))?;
        tx.insert_version(version).map_err(map_repo)?;
        tx.compare_and_swap_head(
            item_id,
            Some(rev),
            ContextHead::try_new(item_id, new_version, rev + 1)
                .map_err(|_| Error::Storage("head"))?,
        )
        .map_err(map_repo)?;
        tx.append_audit_event(ContextEvent::new(ContextEventId::new(), item_id, "correct"))
            .map_err(map_repo)?;
        let key = format!("correct-{sequence}");
        tx.reserve_idempotency_key(&key, &op_digest("correct", sequence, &change.to_hex()))
            .map_err(map_repo)?;
        let receipt = tx.commit().map_err(map_repo)?;
        Ok((receipt.version_id, new_payload.to_hex()))
    }

    pub(super) fn restore(&self, s: &Slot) -> Result<String, Error> {
        let (_, v) = self
            .repo
            .read_current(&self.actor, s.item_id)
            .map_err(map_repo)?
            .ok_or(Error::Integrity)?;
        v.verify_integrity().map_err(|_| Error::Integrity)?;
        if v.digest().to_hex() != s.digest {
            return Err(Error::Integrity);
        }
        String::from_utf8(v.payload().to_vec()).map_err(|_| Error::Integrity)
    }

    pub(super) fn versions(&self, s: &Slot) -> Result<Vec<VersionInfo>, Error> {
        let vs = self
            .repo
            .list_versions(&self.actor, s.item_id)
            .map_err(map_repo)?;
        Ok(vs
            .iter()
            .map(|v| VersionInfo {
                revision: v.revision(),
                digest: v.digest().to_hex(),
            })
            .collect())
    }

    pub(super) fn restore_revision(&self, s: &Slot, revision: u64) -> Result<String, Error> {
        let vs = self
            .repo
            .list_versions(&self.actor, s.item_id)
            .map_err(map_repo)?;
        let v = vs
            .iter()
            .find(|v| v.revision() == revision)
            .ok_or(Error::UnknownEntry(s.id))?;
        v.verify_integrity().map_err(|_| Error::Integrity)?;
        String::from_utf8(v.payload().to_vec()).map_err(|_| Error::Integrity)
    }
}
