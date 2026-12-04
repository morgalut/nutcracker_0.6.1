use crate::{errors::DomainError, ids::ContextItemId, scope::ContextScope};
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ContextItem {
    id: ContextItemId,
    scope: ContextScope,
    kind: String,
}
impl ContextItem {
    pub fn try_new(
        id: ContextItemId,
        scope: ContextScope,
        kind: &str,
    ) -> Result<Self, DomainError> {
        if kind.is_empty()
            || kind.len() > 128
            || !kind
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_'))
        {
            return Err(DomainError::InvalidContent);
        }
        Ok(Self {
            id,
            scope,
            kind: kind.into(),
        })
    }
    pub fn id(&self) -> ContextItemId {
        self.id
    }
    pub fn scope(&self) -> &ContextScope {
        &self.scope
    }
    pub fn kind(&self) -> &str {
        &self.kind
    }
}
