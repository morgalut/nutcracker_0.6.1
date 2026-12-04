use super::{TransactionStatus, Tx};
use crate::repository::State;
use context_application::ports::RepoError;
use context_domain::errors::DomainError;

pub(super) fn safe_action(action: &str) -> bool {
    !action.is_empty()
        && action.len() <= 128
        && action
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}

impl Tx<'_> {
    pub(super) fn validate_shape(&self) -> Result<(), RepoError> {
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

    pub(super) fn validate_commit(&self, state: &State) -> Result<(), RepoError> {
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
