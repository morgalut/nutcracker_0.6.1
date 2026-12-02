use super::MemoryRepository;
use context_application::ports::{ContextReadRepository, RepoError};
use context_domain::{
    head::ContextHead, ids::ContextItemId, item::ContextItem, scope::Actor, version::ContextVersion,
};

impl ContextReadRepository for MemoryRepository {
    fn get_item(&self, actor: &Actor, id: ContextItemId) -> Result<Option<ContextItem>, RepoError> {
        let state = self.lock_state()?;
        let Some(item) = state.items.get(&id) else {
            return Ok(None);
        };
        if actor.require_scope(item.scope()).is_err() {
            return Ok(None); // concealed: same as absent
        }
        Ok(Some(item.clone()))
    }

    fn read_current(
        &self,
        actor: &Actor,
        id: ContextItemId,
    ) -> Result<Option<(ContextHead, ContextVersion)>, RepoError> {
        let state = self.lock_state()?;
        let Some(item) = state.items.get(&id) else {
            return Ok(None);
        };
        if actor.require_scope(item.scope()).is_err() {
            return Ok(None);
        }
        let head = state.heads.get(&id).ok_or(RepoError::Integrity)?;
        if head.item_id() != id {
            return Err(RepoError::Integrity);
        }
        let version = state
            .versions
            .get(&head.version_id())
            .ok_or(RepoError::Integrity)?;
        if version.item_id() != id
            || version.revision() != head.revision()
            || version.verify_integrity().is_err()
        {
            return Err(RepoError::Integrity);
        }
        Ok(Some((head.clone(), version.clone())))
    }

    fn list_versions(
        &self,
        actor: &Actor,
        id: ContextItemId,
    ) -> Result<Vec<ContextVersion>, RepoError> {
        let state = self.lock_state()?;
        let Some(item) = state.items.get(&id) else {
            return Ok(Vec::new());
        };
        if actor.require_scope(item.scope()).is_err() {
            return Ok(Vec::new());
        }
        let mut versions: Vec<_> = state
            .versions
            .values()
            .filter(|v| v.item_id() == id)
            .cloned()
            .collect();
        versions.sort_by_key(|v| v.revision());
        let head = state.heads.get(&id).ok_or(RepoError::Integrity)?;
        if head.item_id() != id
            || versions
                .last()
                .is_none_or(|v| v.id() != head.version_id() || v.revision() != head.revision())
            || versions.iter().any(|v| v.verify_integrity().is_err())
        {
            return Err(RepoError::Integrity);
        }
        Ok(versions)
    }
}
