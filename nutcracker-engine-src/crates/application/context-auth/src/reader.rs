use crate::{
    denial::{Denial, DenialSink},
    error::AccessError,
    handoff::{HandoffReceipt, HandoffRegistry, VersionPin},
};
use context_application::{clock::Clock, ports::ContextReadRepository};
use context_domain::{
    ids::{ContextItemId, ContextVersionId, HandoffId},
    scope::{Actor, ContextScope, PrincipalKind},
    version::ContextVersion,
};
use std::sync::Arc;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ReadBasis {
    /// The actor's own scope (tenant + agent privacy).
    Direct,
    /// An explicit, live handoff grant.
    Handoff(HandoffId),
}

/// An immutable version the caller was authorized to see. Fields are private and there is no
/// public constructor, so possessing one is evidence that this facade authorized the read.
#[derive(Clone, Debug)]
pub struct AuthorizedVersion {
    scope: ContextScope,
    version: ContextVersion,
    basis: ReadBasis,
}
impl AuthorizedVersion {
    pub fn scope(&self) -> &ContextScope {
        &self.scope
    }
    pub fn version(&self) -> &ContextVersion {
        &self.version
    }
    pub fn item_id(&self) -> ContextItemId {
        self.version.item_id()
    }
    pub fn version_id(&self) -> ContextVersionId {
        self.version.id()
    }
    pub fn basis(&self) -> ReadBasis {
        self.basis
    }
}

/// The only supported route from an identifier to payload bytes.
///
/// Every denial is reported uniformly as `AccessError::Denied` (absent, foreign and forbidden
/// are indistinguishable to the caller) and recorded to the denial sink. The facade owns the
/// repository handle and exposes no way to reach it.
pub struct AuthorizedReader<R: ContextReadRepository> {
    repository: R,
    registry: HandoffRegistry,
    service: Actor,
    clock: Arc<dyn Clock>,
    denials: Arc<dyn DenialSink>,
}
impl<R: ContextReadRepository> AuthorizedReader<R> {
    /// `service` is the trusted principal used to resolve grant-backed reads inside its tenant.
    pub fn new(
        repository: R,
        registry: HandoffRegistry,
        service: Actor,
        clock: Arc<dyn Clock>,
        denials: Arc<dyn DenialSink>,
    ) -> Result<Self, AccessError> {
        if service.kind() != PrincipalKind::Service {
            return Err(AccessError::Denied);
        }
        Ok(Self {
            repository,
            registry,
            service,
            clock,
            denials,
        })
    }
    fn deny<T>(
        &self,
        actor: &Actor,
        operation: &'static str,
        e: AccessError,
    ) -> Result<T, AccessError> {
        self.denials.record_denial(&Denial {
            tenant: actor.authenticated_tenant().to_string(),
            principal: actor.principal_id().to_owned(),
            operation,
            code: e.code(),
        });
        Err(e)
    }
    /// Current head of an item the actor may see directly.
    pub fn read_current(
        &self,
        actor: &Actor,
        id: ContextItemId,
    ) -> Result<AuthorizedVersion, AccessError> {
        let read = self.repository.read_current(actor, id);
        let item = self.repository.get_item(actor, id);
        match (read, item) {
            (Ok(Some((_, version))), Ok(Some(item))) => Ok(AuthorizedVersion {
                scope: item.scope().clone(),
                version,
                basis: ReadBasis::Direct,
            }),
            (Err(_), _) | (_, Err(_)) => self.deny(actor, "read_current", AccessError::Unavailable),
            _ => self.deny(actor, "read_current", AccessError::Denied),
        }
    }
    /// A specific pinned version the actor may see directly.
    pub fn read_pinned(
        &self,
        actor: &Actor,
        pin: &VersionPin,
    ) -> Result<AuthorizedVersion, AccessError> {
        let found = (|| {
            let item = self.repository.get_item(actor, pin.item_id).ok()??;
            let version = self
                .repository
                .list_versions(actor, pin.item_id)
                .ok()?
                .into_iter()
                .find(|v| v.id() == pin.version_id)?;
            Some(AuthorizedVersion {
                scope: item.scope().clone(),
                version,
                basis: ReadBasis::Direct,
            })
        })();
        match found {
            Some(v) => Ok(v),
            None => self.deny(actor, "read_pinned", AccessError::Denied),
        }
    }
    /// A pinned version made available by a consumed handoff. The grant is re-validated NOW
    /// (revocation, policy revision, expiry, destination binding, pin membership), so a
    /// revocation after `consume` still stops payload access.
    pub fn read_via_handoff(
        &self,
        destination_actor: &Actor,
        destination: &ContextScope,
        receipt: &HandoffReceipt,
        pin: &VersionPin,
    ) -> Result<AuthorizedVersion, AccessError> {
        let now = self.clock.now_ms();
        let source = match self
            .registry
            .resolve(destination_actor, destination, receipt, pin, now)
        {
            Ok(s) => s,
            Err(e) => return self.deny(destination_actor, "read_via_handoff", e),
        };
        let found = (|| {
            let item = self
                .repository
                .get_item(&self.service, pin.item_id)
                .ok()??;
            if item.scope() != &source {
                return None; // the pin must live in the grant's source scope
            }
            let version = self
                .repository
                .list_versions(&self.service, pin.item_id)
                .ok()?
                .into_iter()
                .find(|v| v.id() == pin.version_id)?;
            Some(AuthorizedVersion {
                scope: source.clone(),
                version,
                basis: ReadBasis::Handoff(receipt.handoff_id()),
            })
        })();
        match found {
            Some(v) => Ok(v),
            None => self.deny(destination_actor, "read_via_handoff", AccessError::Denied),
        }
    }
    pub fn registry(&self) -> &HandoffRegistry {
        &self.registry
    }
}
