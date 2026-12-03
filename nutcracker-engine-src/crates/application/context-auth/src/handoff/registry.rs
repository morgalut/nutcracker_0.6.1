use super::{HandoffReceipt, HandoffRequest, VersionPin, MAX_GRANT_TTL_MS, MAX_LIVE_GRANTS};
use crate::error::AccessError;
use context_application::ports::ContextReadRepository;
use context_domain::{
    ids::{HandoffId, TenantId},
    scope::{Actor, ContextScope, PrincipalKind},
};
use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
};

#[derive(Clone, Debug)]
struct Grant {
    request: HandoffRequest,
    remaining: u32,
    revoked: bool,
    policy_revision: u64,
}
#[derive(Default)]
struct State {
    grants: HashMap<HandoffId, Grant>,
    policy_revision: HashMap<TenantId, u64>,
}
#[derive(Clone, Default)]
pub struct HandoffRegistry {
    inner: Arc<Mutex<State>>,
}
impl HandoffRegistry {
    pub fn new() -> Self {
        Self::default()
    }
    /// Trusted service must authenticate this authorizer; arbitrary callers must not receive this handle.
    pub fn authorize<R: ContextReadRepository>(
        &self,
        authorizer: &Actor,
        source_actor: &Actor,
        request: HandoffRequest,
        now_ms: i64,
        repository: &R,
    ) -> Result<HandoffId, AccessError> {
        validate_request(authorizer, source_actor, &request, now_ms)?;
        // Snapshot the policy revision BEFORE verifying pins. If the policy is invalidated
        // while verification runs, the grant carries the older revision and `consume` fails
        // closed. (Reading it afterwards would let a grant silently survive an invalidation.)
        let revision = self.policy_revision_of(request.source.tenant_id());
        // Verify every pin against the source's immutable history before issuing the grant.
        for pin in &request.versions {
            let versions = repository
                .list_versions(source_actor, pin.item_id)
                .map_err(|_| AccessError::Denied)?;
            if !versions.iter().any(|v| v.id() == pin.version_id) {
                return Err(AccessError::Denied);
            }
            let item = repository
                .get_item(source_actor, pin.item_id)
                .map_err(|_| AccessError::Denied)?;
            if item.as_ref().is_none_or(|i| i.scope() != &request.source) {
                return Err(AccessError::Denied);
            }
        }
        let mut s = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        if s.grants.len() >= MAX_LIVE_GRANTS {
            return Err(AccessError::Unavailable);
        }
        let id = HandoffId::new();
        s.grants.insert(
            id,
            Grant {
                remaining: request.max_consumptions,
                request,
                revoked: false,
                policy_revision: revision,
            },
        );
        Ok(id)
    }
    fn policy_revision_of(&self, tenant: TenantId) -> u64 {
        let s = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        s.policy_revision.get(&tenant).copied().unwrap_or(0)
    }
    /// Removes expired or revoked grants; returns how many were dropped. Callers should run
    /// this periodically so the registry cannot grow without bound.
    pub fn purge_expired(&self, now_ms: i64) -> usize {
        let mut s = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let before = s.grants.len();
        s.grants
            .retain(|_, g| !g.revoked && now_ms < g.request.expires_at_ms);
        before - s.grants.len()
    }
    pub fn live_grants(&self) -> usize {
        self.inner
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .grants
            .len()
    }
    /// Re-validates a previously consumed receipt at payload-resolution time and returns the
    /// SOURCE scope the pinned item must belong to. Checks, atomically under one lock:
    /// revocation, tenant policy revision, expiry, destination binding and pin membership.
    pub fn resolve(
        &self,
        destination_actor: &Actor,
        destination: &ContextScope,
        receipt: &HandoffReceipt,
        pin: &VersionPin,
        now_ms: i64,
    ) -> Result<ContextScope, AccessError> {
        let s = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let grant = s
            .grants
            .get(&receipt.handoff_id)
            .ok_or(AccessError::Unavailable)?;
        let current = s
            .policy_revision
            .get(&grant.request.source.tenant_id())
            .copied()
            .unwrap_or(0);
        if grant.revoked {
            return Err(AccessError::Revoked);
        }
        if current != grant.policy_revision {
            return Err(AccessError::Conflict);
        }
        if now_ms >= grant.request.expires_at_ms {
            return Err(AccessError::Expired);
        }
        if !destination_matches(&grant.request.destination, destination_actor, destination)
            || !receipt.versions.contains(pin)
            || !grant.request.versions.contains(pin)
        {
            return Err(AccessError::Denied);
        }
        Ok(grant.request.source.clone())
    }
    /// No payload is exposed. The returned immutable version pins must be resolved by an
    /// authorized read service, never by direct unrestricted repository access.
    pub fn consume(
        &self,
        destination_actor: &Actor,
        destination: &ContextScope,
        id: HandoffId,
        now_ms: i64,
    ) -> Result<HandoffReceipt, AccessError> {
        let mut s = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let Some(grant) = s.grants.get(&id) else {
            return Err(AccessError::Unavailable);
        };
        let current_revision = *s
            .policy_revision
            .get(&grant.request.source.tenant_id())
            .unwrap_or(&0);
        let grant = s.grants.get_mut(&id).expect("grant exists under lock");
        if grant.revoked {
            return Err(AccessError::Revoked);
        }
        if current_revision != grant.policy_revision {
            return Err(AccessError::Conflict);
        }
        if now_ms >= grant.request.expires_at_ms {
            return Err(AccessError::Expired);
        }
        if grant.remaining == 0 {
            return Err(AccessError::Consumed);
        }
        if !destination_matches(&grant.request.destination, destination_actor, destination) {
            return Err(AccessError::Denied);
        }
        grant.remaining -= 1;
        Ok(HandoffReceipt {
            handoff_id: id,
            versions: grant.request.versions.clone(),
            remaining: grant.remaining,
        })
    }
    pub fn revoke(&self, authorizer: &Actor, id: HandoffId) -> Result<(), AccessError> {
        let mut s = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let grant = s.grants.get_mut(&id).ok_or(AccessError::Unavailable)?;
        if authorizer.kind() != PrincipalKind::Service
            || authorizer.authenticated_tenant() != grant.request.source.tenant_id()
        {
            return Err(AccessError::Denied);
        }
        grant.revoked = true;
        Ok(())
    }
    /// Invalidates all existing grants in a tenant, including grants awaiting consumption.
    pub fn invalidate_policy(&self, authorizer: &Actor) -> Result<(), AccessError> {
        if authorizer.kind() != PrincipalKind::Service {
            return Err(AccessError::Denied);
        }
        let mut s = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let revision = s
            .policy_revision
            .entry(authorizer.authenticated_tenant())
            .or_default();
        *revision = revision.checked_add(1).ok_or(AccessError::Conflict)?;
        Ok(())
    }
}
fn destination_matches(granted: &ContextScope, actor: &Actor, presented: &ContextScope) -> bool {
    granted == presented
        && actor.authenticated_tenant() == presented.tenant_id()
        && actor.kind() == PrincipalKind::Agent
        && presented
            .agent_id()
            .is_some_and(|a| actor.principal_id() == a.to_string())
}
fn validate_request(
    authorizer: &Actor,
    source_actor: &Actor,
    req: &HandoffRequest,
    now: i64,
) -> Result<(), AccessError> {
    let tenant = req.source.tenant_id();
    if authorizer.kind() != PrincipalKind::Service
        || authorizer.authenticated_tenant() != tenant
        || source_actor.authenticated_tenant() != tenant
        || source_actor.kind() != PrincipalKind::Agent
        || req.destination.tenant_id() != tenant
        || req.source.application_id() != req.destination.application_id()
        || req.source.session_id() != req.destination.session_id()
        || req.source.namespace() != req.destination.namespace()
        || req
            .source
            .agent_id()
            .is_none_or(|a| source_actor.principal_id() != a.to_string())
        || req.destination.agent_id().is_none()
        || req.source.agent_id() == req.destination.agent_id()
        || req.versions.is_empty()
        || req.versions.len() > 256
        || req.purpose.trim().is_empty()
        || req.purpose.len() > 256
        || req.max_consumptions == 0
        || req.expires_at_ms <= now
        || req.expires_at_ms.saturating_sub(now) > MAX_GRANT_TTL_MS
    {
        return Err(AccessError::Denied);
    }
    let mut unique = std::collections::HashSet::new();
    if !req.versions.iter().all(|v| unique.insert(v.version_id)) {
        return Err(AccessError::Denied);
    }
    Ok(())
}
