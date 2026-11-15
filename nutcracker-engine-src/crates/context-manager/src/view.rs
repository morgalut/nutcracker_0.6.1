//! What `build()` returns: the messages to send, plus a complete account of every decision.
use crate::model::{Kind, Role, Trust};
use serde::Serialize;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ItemState {
    /// Sent exactly as stored (untrusted content is wrapped, but not altered).
    Full,
    /// A tool result replaced by a short placeholder; `restore(id)` returns the original.
    Cleared,
    /// A summary standing in for older entries.
    Summary,
}

/// Why an entry is not in the view. Every one of these entries is still stored and restorable.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum ExclusionReason {
    /// Did not fit the token budget after clearing; lowest priority (oldest, least important) went first.
    Budget,
    /// You quarantined it.
    Quarantined { reason: String },
    /// Derived from (or summarizing) a quarantined entry, so it is removed too (taint propagation).
    DerivedFromQuarantined { source: u64 },
    /// An active summary stands in for it.
    CoveredBySummary { summary: u64 },
    /// Its tool call or tool result is not in the view, and a lone half would be rejected by model APIs.
    OrphanedToolPair { partner: u64 },
    /// A document with identical text appeared earlier and is already in the view.
    Duplicate { of: u64 },
    /// `build_with(focus)` scored it below `min_relevance` for the task and query, and nothing required it.
    NotRelevant,
}
impl ExclusionReason {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Budget => "BUDGET",
            Self::Quarantined { .. } => "QUARANTINED",
            Self::DerivedFromQuarantined { .. } => "DERIVED_FROM_QUARANTINED",
            Self::CoveredBySummary { .. } => "COVERED_BY_SUMMARY",
            Self::OrphanedToolPair { .. } => "ORPHANED_TOOL_PAIR",
            Self::Duplicate { .. } => "DUPLICATE",
            Self::NotRelevant => "NOT_RELEVANT",
        }
    }
    pub fn describe(&self) -> String {
        match self {
            Self::Budget => "did not fit the token budget".into(),
            Self::Quarantined { reason } => format!("quarantined: {reason}"),
            Self::DerivedFromQuarantined { source } => {
                format!("derived from quarantined #{source}")
            }
            Self::CoveredBySummary { summary } => format!("replaced by summary #{summary}"),
            Self::Duplicate { of } => format!("identical to document #{of}"),
            Self::NotRelevant => "below min_relevance for the focus of this build".into(),
            Self::OrphanedToolPair { partner } => {
                format!("its tool call/result partner #{partner} is not in the view")
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum ClearingOutcome {
    /// `clear_tool_results` is off.
    Disabled,
    /// The view was under the trigger, so nothing new was cleared.
    NotNeeded,
    /// Newly cleared in this build.
    Applied { count: usize, tokens_saved: u64 },
    /// Clearing would have saved less than `clear_at_least_tokens`, so it was skipped to protect the cache.
    SkippedBelowMinimum { would_save: u64 },
    /// The entries that must stay did not fit the budget, so the largest recent tool results/arguments were
    /// shortened for this build only (not sticky; still restorable). Without this the build would have failed.
    Degraded { count: usize, tokens_saved: u64 },
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct ViewItem {
    pub id: u64,
    pub role: Role,
    pub kind: Kind,
    pub state: ItemState,
    pub trust: Trust,
    pub pinned: bool,
    /// Tokens this item costs in the view (content + framing), not the original size.
    pub tokens: u64,
    /// The exact text to send to the model.
    pub content: String,
    pub tool_name: Option<String>,
    pub tool_call_id: Option<String>,
    /// Effective time of the entry (Unix seconds), if any.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub timestamp: Option<i64>,
}

/// How well the view covers the focus of a `build_with(focus)`: a cheap signal that evidence may be missing, so an
/// agent can search, ask, or answer "I don't know" instead of guessing.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct FocusReport {
    /// Distinct informative task+query terms (stop words removed) that occur somewhere in the stored history.
    pub terms_in_history: usize,
    /// Of those, how many occur in the view.
    pub terms_in_view: usize,
    /// idf-weighted share of the informative focus terms present in the view (0..1). Terms never seen in the
    /// history count against it, so a question about something never mentioned scores low.
    pub coverage: f64,
    /// Entries whose relevance is at least 0.5, in the view / in the history.
    pub strong_in_view: usize,
    pub strong_in_history: usize,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct ExcludedItem {
    pub id: u64,
    pub role: Role,
    pub kind: Kind,
    /// What it would cost if it were included in full.
    pub tokens: u64,
    pub reason: ExclusionReason,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Report {
    pub max_input_tokens: u64,
    pub reserved_output_tokens: u64,
    pub available_input_tokens: u64,
    /// Everything ever added, in full (what an unmanaged context would send).
    pub tokens_full: u64,
    pub tokens_in_view: u64,
    pub tokens_saved: u64,
    pub remaining_tokens: u64,
    pub entries_total: usize,
    pub entries_in_view: usize,
    pub entries_excluded: usize,
    /// Leading tokens identical to the previous `build()`: what a provider prompt cache can reuse.
    pub reused_prefix_tokens: u64,
    /// How many leading items that is. Put a provider cache breakpoint after this many items.
    pub reused_prefix_items: usize,
    pub clearing: ClearingOutcome,
    /// True if any included entry used the built-in estimate instead of a count you supplied.
    pub estimate_only: bool,
    /// Fingerprint of the exact messages (SHA-256, domain `context.view`). Equal digest = equal view.
    pub view_digest: String,
    pub warnings: Vec<String>,
    /// Present only for `build_with(Some(focus))`.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub focus: Option<FocusReport>,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct View {
    pub items: Vec<ViewItem>,
    pub excluded: Vec<ExcludedItem>,
    pub report: Report,
}

/// Rows shown per section by `explain()`; the rest are summarized in one line (a 100k-entry session
/// must stay readable and cheap to render).
pub const EXPLAIN_MAX_ROWS: usize = 200;

fn thousands(n: u64) -> String {
    let digits = n.to_string();
    let mut out: Vec<char> = Vec::new();
    for (count, c) in digits.chars().rev().enumerate() {
        if count > 0 && count % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    out.iter().rev().collect()
}

impl View {
    /// A plain-text account of what is in the view and why, for logs and debugging.
    /// Never includes message content.
    pub fn explain(&self) -> String {
        let r = &self.report;
        let mut s = String::new();
        let pct = (r.tokens_saved * 100)
            .checked_div(r.tokens_full)
            .unwrap_or(0);
        s.push_str(&format!(
            "Context view: {} of {} input tokens used ({} remaining){}\n",
            thousands(r.tokens_in_view),
            thousands(r.available_input_tokens),
            thousands(r.remaining_tokens),
            if r.estimate_only { " [estimated]" } else { "" }
        ));
        s.push_str(&format!(
            "Saved {} of {} tokens ({pct}%). Reusable cache prefix: {} tokens.\n",
            thousands(r.tokens_saved),
            thousands(r.tokens_full),
            thousands(r.reused_prefix_tokens)
        ));
        match &r.clearing {
            ClearingOutcome::Disabled => s.push_str("Tool-result clearing: off\n"),
            ClearingOutcome::NotNeeded => s.push_str("Tool-result clearing: not needed\n"),
            ClearingOutcome::Applied {
                count,
                tokens_saved,
            } => s.push_str(&format!(
                "Tool-result clearing: cleared {count} results, saved {} tokens\n",
                thousands(*tokens_saved)
            )),
            ClearingOutcome::SkippedBelowMinimum { would_save } => s.push_str(&format!(
                "Tool-result clearing: skipped (would save only {} tokens)\n",
                thousands(*would_save)
            )),
            ClearingOutcome::Degraded {
                count,
                tokens_saved,
            } => s.push_str(&format!(
                "Budget overflow: the recent entries did not fit, so {count} recent tool entries were shortened for this view only (saved {} tokens). Raise the budget or lower keep_recent.\n",
                thousands(*tokens_saved)
            )),
        }
        s.push_str("\nIn the view:\n");
        for i in self.items.iter().take(EXPLAIN_MAX_ROWS) {
            s.push_str(&format!(
                "  #{:<5} {:<9} {:<11} {:<8} {:>7} tok{}\n",
                i.id,
                i.role.as_str(),
                i.kind.as_str(),
                match i.state {
                    ItemState::Full => "full",
                    ItemState::Cleared => "cleared",
                    ItemState::Summary => "summary",
                },
                i.tokens,
                if i.pinned { "  pinned" } else { "" }
            ));
        }
        if self.items.len() > EXPLAIN_MAX_ROWS {
            s.push_str(&format!(
                "  ... and {} more\n",
                self.items.len() - EXPLAIN_MAX_ROWS
            ));
        }
        if !self.excluded.is_empty() {
            s.push_str("\nLeft out (all still stored; restore(id) returns them):\n");
            for e in self.excluded.iter().take(EXPLAIN_MAX_ROWS) {
                s.push_str(&format!(
                    "  #{:<5} {:<9} {:<11} {:>7} tok  {}\n",
                    e.id,
                    e.role.as_str(),
                    e.kind.as_str(),
                    e.tokens,
                    e.reason.describe()
                ));
            }
        }
        if self.excluded.len() > EXPLAIN_MAX_ROWS {
            s.push_str(&format!(
                "  ... and {} more\n",
                self.excluded.len() - EXPLAIN_MAX_ROWS
            ));
        }
        if !r.warnings.is_empty() {
            s.push_str("\nWarnings:\n");
            for w in &r.warnings {
                s.push_str(&format!("  - {w}\n"));
            }
        }
        s
    }
}
