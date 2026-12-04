use serde::{Deserialize, Serialize};

/// What the agent is working on, for a relevance-ranked `build_with`. Not journaled: it describes one build.
#[derive(Clone, Debug, PartialEq, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct Focus {
    /// The task (usually the pinned user request). Weight 1.
    /// Empty = the text of the pinned user entries.
    pub task: String,
    /// The current step (latest assistant intent, pending tool call). Weight `query_weight`.
    pub query: String,
    /// Weight of `query` terms relative to `task` terms (default 0.6).
    pub query_weight: Option<f64>,
    /// Entries whose relevance stays below this (0..1) and that nothing else requires are left out with reason
    /// `NotRelevant` instead of filling the budget. `0` (default) = fill the budget as before, ranked by relevance.
    pub min_relevance: f64,
    /// Only entries whose effective time lies in `[start, end]` (Unix seconds, inclusive) are relevant. Entries
    /// outside keep 10% of their score (soft, default) or, with `time_strict`, are left out as `NotRelevant` unless
    /// required. Entries with no time at all are unaffected.
    pub time_range: Option<[i64; 2]>,
    pub time_strict: bool,
}
