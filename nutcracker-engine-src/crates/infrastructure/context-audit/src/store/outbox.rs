use super::AuditStore;
use crate::{
    error::AuditError,
    record::{Delivery, DeliveryState},
    snapshot::composite,
};

impl AuditStore {
    pub fn lease(
        &self,
        now_ms: i64,
        duration_ms: i64,
        max_attempts: u32,
    ) -> Result<Vec<Delivery>, AuditError> {
        self.change(|s| {
            if duration_ms <= 0 || max_attempts == 0 {
                return Err(AuditError::Invalid);
            }
            let until = now_ms.checked_add(duration_ms).ok_or(AuditError::Invalid)?;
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
}
