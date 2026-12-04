use context_domain::{
    ids::{ContextItemId, ContextVersionId, HandoffId},
    scope::ContextScope,
};

mod registry;

pub use registry::HandoffRegistry;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct VersionPin {
    pub item_id: ContextItemId,
    pub version_id: ContextVersionId,
}
#[derive(Clone, Debug)]
pub struct HandoffRequest {
    pub source: ContextScope,
    pub destination: ContextScope,
    pub versions: Vec<VersionPin>,
    pub purpose: String,
    pub expires_at_ms: i64,
    pub max_consumptions: u32,
}
/// Proof that a handoff was consumed by the bound destination. Fields are private so a
/// receipt cannot be forged or widened by a caller; only `HandoffRegistry::consume` mints it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HandoffReceipt {
    handoff_id: HandoffId,
    versions: Vec<VersionPin>,
    remaining: u32,
}
impl HandoffReceipt {
    pub fn handoff_id(&self) -> HandoffId {
        self.handoff_id
    }
    pub fn versions(&self) -> &[VersionPin] {
        &self.versions
    }
    pub fn remaining(&self) -> u32 {
        self.remaining
    }
}

/// Upper bound on grant lifetime and on live grants held in memory.
pub const MAX_GRANT_TTL_MS: i64 = 24 * 60 * 60 * 1000;
pub const MAX_LIVE_GRANTS: usize = 100_000;
