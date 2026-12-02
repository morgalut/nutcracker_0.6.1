use crate::{AuditError, AuditEvent, AuditStore};
use context_application::ports::{AuditSink, AuditSinkError, DurableAuditRecord};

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
        let receipt = AuditStore::append(self, event, &r.idempotency_key, &r.request_digest)
            .map_err(|e| match e {
                AuditError::Invalid | AuditError::Conflict => AuditSinkError::Rejected,
                AuditError::Uncertain => AuditSinkError::Uncertain,
                _ => AuditSinkError::Unavailable,
            })?;
        if !self.event_matches(&r.tenant_id, &receipt.event_id, &r.subject_id, &r.kind) {
            return Err(AuditSinkError::Rejected);
        }
        Ok(())
    }
}
