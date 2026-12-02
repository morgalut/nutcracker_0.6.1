use crate::{
    errors::DomainError,
    ids::{ContextItemId, ContextVersionId},
};
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ContextHead {
    item_id: ContextItemId,
    version_id: ContextVersionId,
    revision: u64,
}
impl ContextHead {
    pub fn try_new(
        item_id: ContextItemId,
        version_id: ContextVersionId,
        revision: u64,
    ) -> Result<Self, DomainError> {
        if revision == 0 {
            return Err(DomainError::InvalidTransition);
        }
        Ok(Self {
            item_id,
            version_id,
            revision,
        })
    }
    pub fn item_id(&self) -> ContextItemId {
        self.item_id
    }
    pub fn version_id(&self) -> ContextVersionId {
        self.version_id
    }
    pub fn revision(&self) -> u64 {
        self.revision
    }
}
