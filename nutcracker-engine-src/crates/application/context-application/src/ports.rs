use context_domain::{
    events::ContextEvent,
    head::ContextHead,
    ids::{ContextItemId, ContextVersionId},
    item::ContextItem,
    scope::Actor,
    version::ContextVersion,
};
use thiserror::Error;
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum RepoError {
    #[error("conflict")]
    Conflict,
    #[error("not found")]
    NotFound,
    #[error("access denied")]
    AccessDenied,
    #[error("integrity violation")]
    Integrity,
    #[error("audit rejected")]
    AuditRejected,
    #[error("audit persistence unavailable")]
    AuditUnavailable,
    #[error("audit commit outcome unknown")]
    AuditUncertain,
    #[error("transaction already closed")]
    Closed,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CommitReceipt {
    pub item_id: ContextItemId,
    pub version_id: ContextVersionId,
    pub revision: u64,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum IdempotencyOutcome {
    Reserved,
    Replay(CommitReceipt),
}
pub trait ContextReadRepository {
    fn read_current(
        &self,
        actor: &Actor,
        id: ContextItemId,
    ) -> Result<Option<(ContextHead, ContextVersion)>, RepoError>;
    fn list_versions(
        &self,
        actor: &Actor,
        id: ContextItemId,
    ) -> Result<Vec<ContextVersion>, RepoError>;
    fn get_item(&self, actor: &Actor, id: ContextItemId) -> Result<Option<ContextItem>, RepoError>;
}
pub trait ContextTransaction {
    fn insert_item(&mut self, item: ContextItem) -> Result<(), RepoError>;
    fn insert_version(&mut self, version: ContextVersion) -> Result<(), RepoError>;
    fn compare_and_swap_head(
        &mut self,
        item: ContextItemId,
        expected_revision: Option<u64>,
        new_head: ContextHead,
    ) -> Result<(), RepoError>;
    fn append_audit_event(&mut self, event: ContextEvent) -> Result<(), RepoError>;
    fn reserve_idempotency_key(
        &mut self,
        key: &str,
        request_digest: &str,
    ) -> Result<IdempotencyOutcome, RepoError>;
    fn commit(self: Box<Self>) -> Result<CommitReceipt, RepoError>;
    fn rollback(self: Box<Self>);
}
pub trait UnitOfWork {
    /// A transaction is bound to the authenticated actor. Every staged write is
    /// authorized against that actor at commit; the actor is stamped on the audit record.
    fn begin(&self, actor: &Actor) -> Result<Box<dyn ContextTransaction + '_>, RepoError>;
}

/// One mandatory audit record, handed to a durable sink inside the commit boundary.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DurableAuditRecord {
    pub event_id: String,
    pub tenant_id: String,
    pub principal_id: String,
    pub kind: String,
    pub subject_id: String,
    pub occurred_at_ms: i64,
    pub idempotency_key: String,
    pub request_digest: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum AuditSinkError {
    #[error("audit record rejected")]
    Rejected,
    #[error("audit persistence unavailable")]
    Unavailable,
    #[error("audit commit outcome unknown")]
    Uncertain,
}

/// Durable audit port. `append` must be idempotent for the same
/// (tenant, principal, idempotency_key, request_digest) and must only return `Ok` once the record is
/// durable. Repositories call it BEFORE publishing a commit and fail closed on error.
/// An uncertain append may have changed durable state and requires sink reconciliation.
pub trait AuditSink: Send + Sync {
    fn append(&self, record: &DurableAuditRecord) -> Result<(), AuditSinkError>;
}
