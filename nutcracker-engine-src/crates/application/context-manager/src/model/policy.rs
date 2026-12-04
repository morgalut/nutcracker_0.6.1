use crate::error::Error;
use serde::{Deserialize, Serialize};

// Each rendered entry adds fewer than 2^20 tokens for wrappers, headers or a
// cleared placeholder (summary ranges, names and hints are capped). Even at
// MAX_ENTRIES = 100,000, the sum of 2^32 + 2^20 + 2^20 per entry fits in u64.
/// Maximum accepted token count for an entry, including a correction or summary.
pub const MAX_ENTRY_TOKENS: u64 = 1 << 32;
/// Maximum per-message framing cost allowed in a policy.
pub const MAX_MESSAGE_OVERHEAD_TOKENS: u64 = 1 << 20;

/// Everything about how the view is built lives here, so behavior is never hidden.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct Policy {
    /// The model's context window for INPUT.
    pub max_input_tokens: u64,
    /// Tokens kept free for the model's answer.
    pub reserved_output_tokens: u64,
    /// Estimated per-message framing cost added to every message in the view.
    pub per_message_overhead_tokens: u64,
    /// The newest N entries are always kept in full (never cleared, never dropped).
    pub keep_recent: usize,
    /// `None` disables clearing entirely.
    pub clear_tool_results: Option<ClearToolResults>,
    /// Wrap untrusted content in `<untrusted ...>` tags so the model can tell it from instructions.
    pub wrap_untrusted: bool,
    /// Leave out a document whose text is identical to an earlier document (repeated retrieval hits).
    /// Only documents are deduplicated; tool results are not, because they travel with their call.
    pub dedupe_documents: bool,
    /// Tag name of the wrapper around untrusted content: `<{wrap_label} source=.. id=..>`. Default `untrusted`.
    /// Benchmarks (V4/V5) showed that a model told content is "untrusted" may also stop *believing* data it asked
    /// for (it kept its own wrong guess over a wrapped calculator result). A neutral label such as `data` keeps
    /// the separation (content still cannot close or forge the wrapper) without casting doubt on the facts.
    /// 1-32 characters, lowercase ASCII letters, digits or `_`, starting with a letter.
    pub wrap_label: String,
    /// Cap, in tokens, on what `keep_recent` may force into the view. `None` = no cap (previous behaviour).
    /// The newest entry is always kept; older "recent" entries beyond the cap compete like any other entry.
    pub keep_recent_max_tokens: Option<u64>,
}

/// Mirrors the knobs of Anthropic's tool-result clearing, with the same meaning.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct ClearToolResults {
    /// The newest N tool results are kept in full.
    pub keep_last: usize,
    /// Only clear if at least this many tokens would be saved. Clearing changes the prompt
    /// prefix and so invalidates provider prompt caches; this makes sure it is worth it.
    pub clear_at_least_tokens: u64,
    /// Start clearing once the full view exceeds this many tokens (default: the budget).
    pub trigger_tokens: Option<u64>,
    /// Results of these tools are never cleared.
    pub exclude_tools: Vec<String>,
    /// Also clear the ARGUMENTS of the tool call that produced a cleared result (like Anthropic's
    /// `clear_tool_inputs`). In coding agents the arguments (whole files written, long patches) are often
    /// larger than the results. The call stays in the view with a placeholder, so the pair is intact;
    /// `restore(id)` returns the arguments.
    pub clear_inputs: bool,
    /// When clearing starts, clear the OLDEST results first and stop once the view is at most this percent
    /// of the trigger (70 = leave 30% headroom). `0` clears every eligible result (the previous behaviour).
    /// Clearing less keeps recent detail in full; headroom keeps the cleared prefix stable for caching.
    pub clear_down_to_percent: u32,
    /// A placeholder says what the cleared entry began with (first line, at most this many characters), so a
    /// reader knows which entry to restore. For results the hint is inside the `<untrusted>` wrapper. `0` = no hint.
    pub gist_chars: u32,
    /// A placeholder also says how the cleared result ENDED (first error-like line + last lines, at most this
    /// many characters), so an agent knows the outcome without restoring or re-running. `0` = off (default,
    /// for compatibility).
    pub outcome_chars: u32,
}
impl Default for ClearToolResults {
    fn default() -> Self {
        Self {
            keep_last: 3,
            clear_at_least_tokens: 0,
            trigger_tokens: None,
            exclude_tools: Vec::new(),
            clear_inputs: true,
            clear_down_to_percent: 70,
            gist_chars: 96,
            outcome_chars: 0,
        }
    }
}
impl Default for Policy {
    fn default() -> Self {
        Self {
            max_input_tokens: 8_000,
            reserved_output_tokens: 1_024,
            per_message_overhead_tokens: 4,
            keep_recent: 4,
            clear_tool_results: Some(ClearToolResults::default()),
            wrap_untrusted: true,
            dedupe_documents: true,
            wrap_label: "untrusted".to_string(),
            keep_recent_max_tokens: None,
        }
    }
}
impl Policy {
    pub fn validate(&self) -> Result<(), Error> {
        if self.max_input_tokens == 0 {
            return Err(Error::InvalidPolicy("max_input_tokens must be positive"));
        }
        if self.reserved_output_tokens >= self.max_input_tokens {
            return Err(Error::InvalidPolicy(
                "reserved_output_tokens must be smaller than max_input_tokens",
            ));
        }
        if self.per_message_overhead_tokens > MAX_MESSAGE_OVERHEAD_TOKENS {
            return Err(Error::InvalidPolicy(
                "per_message_overhead_tokens exceeds MAX_MESSAGE_OVERHEAD_TOKENS",
            ));
        }
        let l = self.wrap_label.as_bytes();
        if l.is_empty()
            || l.len() > 32
            || !l[0].is_ascii_lowercase()
            || !l
                .iter()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_')
        {
            return Err(Error::InvalidPolicy(
                "wrap_label must be 1-32 characters: lowercase letters, digits or _, starting with a letter",
            ));
        }
        Ok(())
    }
    pub fn available_input_tokens(&self) -> u64 {
        self.max_input_tokens
            .saturating_sub(self.reserved_output_tokens)
    }
}
