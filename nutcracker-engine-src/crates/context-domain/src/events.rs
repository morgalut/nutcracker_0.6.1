use crate::ids::{ContextEventId, ContextItemId};
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ContextEvent {
    id: ContextEventId,
    item_id: ContextItemId,
    action: String,
}
impl ContextEvent {
    pub fn new(id: ContextEventId, item_id: ContextItemId, action: &str) -> Self {
        Self {
            id,
            item_id,
            action: action.into(),
        }
    }
    pub fn id(&self) -> ContextEventId {
        self.id
    }
    pub fn item_id(&self) -> ContextItemId {
        self.item_id
    }
    pub fn action(&self) -> &str {
        &self.action
    }
}
