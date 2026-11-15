//! Trusted actor boundary and tenant-scoped context identity.
use crate::{
    errors::DomainError,
    ids::{AgentId, TenantId},
};
use serde::{Deserialize, Serialize};

fn valid_segment(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 128
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct ContextScope {
    tenant_id: TenantId,
    application_id: String,
    session_id: String,
    namespace: String,
    agent_id: Option<AgentId>,
}
impl ContextScope {
    pub fn try_new(
        tenant_id: TenantId,
        application_id: &str,
        session_id: &str,
        namespace: &str,
        agent_id: Option<AgentId>,
    ) -> Result<Self, DomainError> {
        if ![application_id, session_id, namespace]
            .iter()
            .all(|v| valid_segment(v))
        {
            return Err(DomainError::InvalidScope);
        }
        Ok(Self {
            tenant_id,
            application_id: application_id.into(),
            session_id: session_id.into(),
            namespace: namespace.into(),
            agent_id,
        })
    }
    pub fn tenant_id(&self) -> TenantId {
        self.tenant_id
    }
    pub fn application_id(&self) -> &str {
        &self.application_id
    }
    pub fn session_id(&self) -> &str {
        &self.session_id
    }
    pub fn namespace(&self) -> &str {
        &self.namespace
    }
    pub fn agent_id(&self) -> Option<AgentId> {
        self.agent_id
    }
}
// Deserialize through checked constructor: never bypass validation via serde.
impl<'de> Deserialize<'de> for ContextScope {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        #[derive(Deserialize)]
        struct Raw {
            tenant_id: TenantId,
            application_id: String,
            session_id: String,
            namespace: String,
            agent_id: Option<AgentId>,
        }
        let raw = Raw::deserialize(deserializer)?;
        Self::try_new(
            raw.tenant_id,
            &raw.application_id,
            &raw.session_id,
            &raw.namespace,
            raw.agent_id,
        )
        .map_err(serde::de::Error::custom)
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum PrincipalKind {
    User,
    Agent,
    Service,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Actor {
    principal_id: String,
    kind: PrincipalKind,
    authenticated_tenant: TenantId,
}
impl Actor {
    /// Must be called only by the trusted authentication boundary.
    pub fn from_trusted_boundary(
        principal_id: &str,
        kind: PrincipalKind,
        authenticated_tenant: TenantId,
    ) -> Result<Self, DomainError> {
        if !valid_segment(principal_id) {
            return Err(DomainError::InvalidScope);
        }
        Ok(Self {
            principal_id: principal_id.into(),
            kind,
            authenticated_tenant,
        })
    }
    pub fn principal_id(&self) -> &str {
        &self.principal_id
    }
    pub fn kind(&self) -> PrincipalKind {
        self.kind
    }
    pub fn authenticated_tenant(&self) -> TenantId {
        self.authenticated_tenant
    }
    /// Tenant isolation plus agent privacy.
    ///
    /// - tenant must match;
    /// - an agent-private scope (`agent_id = Some(a)`) is readable only by agent `a`
    ///   or by a service principal of the same tenant;
    /// - a scope without an agent is shared by every principal of the tenant.
    ///
    /// Handoff grants are NOT evaluated here; they are mediated by `context-auth`.
    pub fn require_scope(&self, scope: &ContextScope) -> Result<(), DomainError> {
        if self.authenticated_tenant != scope.tenant_id {
            return Err(DomainError::TenantMismatch);
        }
        match scope.agent_id {
            None => Ok(()),
            Some(agent) => {
                if self.kind == PrincipalKind::Service
                    || (self.kind == PrincipalKind::Agent && self.principal_id == agent.to_string())
                {
                    Ok(())
                } else {
                    Err(DomainError::AuthorizationDenied)
                }
            }
        }
    }
}
