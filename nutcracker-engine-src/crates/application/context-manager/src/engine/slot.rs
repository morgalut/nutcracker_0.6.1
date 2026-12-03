use crate::model::{EntryInfo, Kind, Role, Trust};
use context_domain::ids::{ContextItemId, ContextVersionId};

/// Metadata for one entry. The immutable store owns its text.
#[derive(Clone, Debug)]
pub(super) struct Slot {
    pub(super) id: u64,
    pub(super) item_id: ContextItemId,
    pub(super) version_id: ContextVersionId,
    pub(super) revision: u64,
    pub(super) role: Role,
    pub(super) kind: Kind,
    pub(super) trust: Trust,
    pub(super) pinned: bool,
    pub(super) importance: i32,
    pub(super) tokens: u64,
    pub(super) exact: bool,
    pub(super) tool_name: Option<String>,
    pub(super) tool_call_id: Option<String>,
    pub(super) derived_from: Vec<u64>,
    pub(super) covers: Vec<u64>,
    pub(super) quarantined: Option<String>,
    /// A later entry that replaces this one (`supersede`, or a later entry with the same `version_key`).
    pub(super) superseded_by: Option<u64>,
    /// Effective time: the entry's own timestamp, else the nearest earlier dated entry's (journal keeps the own one).
    pub(super) eff_time: Option<i64>,
    pub(super) version_key: Option<String>,
    /// Extra search keys: indexed, never rendered.
    pub(super) keys: Vec<String>,
    pub(super) digest: String,
    pub(super) repetitive: bool,
    pub(super) opaque: bool,
    /// Safe first-line hint (see `redundancy::gist`), used in cleared placeholders.
    pub(super) gist: String,
    /// Safe "how it ended" hint (see `redundancy::outcome`), used in cleared result placeholders.
    pub(super) outcome: String,
    /// Position in the conversation. Equals `id`, except a summary takes its first covered entry's.
    pub(super) order_key: u64,
    /// Memo of `cleared_cost` (0 = not computed). Everything it depends on is fixed per slot except the policy,
    /// which resets it in `set_policy`. Recomputing it for every cleared entry on every build dominated `build()`.
    pub(super) cleared_memo: std::cell::Cell<u64>,
}

impl Slot {
    pub(super) fn info(&self) -> EntryInfo {
        EntryInfo {
            id: self.id,
            role: self.role,
            kind: self.kind,
            trust: self.trust,
            pinned: self.pinned,
            importance: self.importance,
            tokens: self.tokens,
            exact_tokens: self.exact,
            tool_name: self.tool_name.clone(),
            tool_call_id: self.tool_call_id.clone(),
            revisions: self.revision,
            quarantined: self.quarantined.clone(),
            derived_from: self.derived_from.clone(),
            covers: self.covers.clone(),
            superseded_by: self.superseded_by,
            timestamp: self.eff_time,
            version_key: self.version_key.clone(),
            keys: self.keys.len(),
            content_digest: self.digest.clone(),
            repetitive: self.repetitive,
            opaque: self.opaque,
        }
    }
}
