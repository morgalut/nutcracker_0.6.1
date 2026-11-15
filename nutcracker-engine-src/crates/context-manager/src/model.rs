//! The vocabulary a developer needs: who said it, what it is, whether to trust it.
use crate::error::Error;
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    System,
    User,
    Assistant,
    Tool,
}
impl Role {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::System => "system",
            Self::User => "user",
            Self::Assistant => "assistant",
            Self::Tool => "tool",
        }
    }
    pub fn parse(s: &str) -> Result<Self, Error> {
        match s {
            "system" => Ok(Self::System),
            "user" => Ok(Self::User),
            "assistant" => Ok(Self::Assistant),
            "tool" => Ok(Self::Tool),
            _ => Err(Error::InvalidEntry(
                "role must be system, user, assistant or tool",
            )),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    /// An ordinary conversation message.
    Message,
    /// An assistant request to run a tool. Pairs with the `ToolResult` that has the same id.
    ToolCall,
    /// Output of a tool. Large and usually stale soon: the first thing the engine clears.
    ToolResult,
    /// Retrieved or attached material (RAG chunk, file). Untrusted by default.
    Document,
    /// Produced by `compact`; stands in for the entries it covers.
    Summary,
}
impl Kind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Message => "message",
            Self::ToolCall => "tool_call",
            Self::ToolResult => "tool_result",
            Self::Document => "document",
            Self::Summary => "summary",
        }
    }
    pub fn parse(s: &str) -> Result<Self, Error> {
        match s {
            "message" => Ok(Self::Message),
            "tool_call" => Ok(Self::ToolCall),
            "tool_result" => Ok(Self::ToolResult),
            "document" => Ok(Self::Document),
            _ => Err(Error::InvalidEntry(
                "kind must be message, tool_call, tool_result or document",
            )),
        }
    }
}

/// Where the content came from, not how good it is. Untrusted content is wrapped in the view
/// and can never be a system instruction or be pinned.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Trust {
    Trusted,
    Untrusted,
}
impl Trust {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Trusted => "trusted",
            Self::Untrusted => "untrusted",
        }
    }
    pub fn parse(s: &str) -> Result<Self, Error> {
        match s {
            "trusted" => Ok(Self::Trusted),
            "untrusted" => Ok(Self::Untrusted),
            _ => Err(Error::InvalidEntry("trust must be trusted or untrusted")),
        }
    }
}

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

/// What you pass to `add`. Only `role` and `content` are required.
#[derive(Clone, Debug)]
pub struct NewEntry {
    pub role: Role,
    pub content: String,
    pub kind: Kind,
    pub tool_name: Option<String>,
    pub tool_call_id: Option<String>,
    /// `None` picks a safe default: tool results and documents are untrusted, the rest trusted.
    pub trust: Option<Trust>,
    /// Pinned entries (system prompt, task definition) are always in the view, first.
    pub pinned: bool,
    /// Higher survives longer when the budget is tight. Default 0.
    pub importance: i32,
    /// Exact token count if you have one; otherwise the engine estimates.
    pub tokens: Option<u64>,
    /// `tokens` is an approximation (for example another vendor's tokenizer). The report then keeps
    /// saying "estimated" instead of claiming exact counts.
    pub approx: bool,
    /// Entries this one was derived from. Quarantining any of them removes this one too.
    pub derived_from: Vec<u64>,
    /// When the content happened (Unix seconds). `None` inherits the nearest earlier entry's time, so a session
    /// date set once on its first entry dates every turn of that session. Used by `Focus::time_range`.
    pub timestamp: Option<i64>,
    /// Entries that state the *same* changing fact share a version key ("address", "rate:PRJ-412"). Adding one
    /// supersedes the previous entry with that key (knowledge update), exactly like `supersede(old, new)`.
    pub version_key: Option<String>,
    /// Extra search keys (facts, keyphrases, normalised names) indexed with the entry but never sent to the model.
    /// Retrieval improves when the words a question uses are not the words the entry uses ("key expansion").
    pub keys: Vec<String>,
}
impl NewEntry {
    pub fn new(role: Role, content: impl Into<String>) -> Self {
        let kind = if role == Role::Tool {
            Kind::ToolResult
        } else {
            Kind::Message
        };
        Self {
            role,
            content: content.into(),
            kind,
            tool_name: None,
            tool_call_id: None,
            trust: None,
            pinned: false,
            importance: 0,
            tokens: None,
            approx: false,
            derived_from: Vec::new(),
            timestamp: None,
            version_key: None,
            keys: Vec::new(),
        }
    }
}

/// Read-only description of one stored entry.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct EntryInfo {
    pub id: u64,
    pub role: Role,
    pub kind: Kind,
    pub trust: Trust,
    pub pinned: bool,
    pub importance: i32,
    pub tokens: u64,
    /// `false` when `tokens` is the engine's estimate rather than a count you supplied.
    pub exact_tokens: bool,
    pub tool_name: Option<String>,
    pub tool_call_id: Option<String>,
    /// Number of stored versions (1 + number of corrections).
    pub revisions: u64,
    pub quarantined: Option<String>,
    pub derived_from: Vec<u64>,
    pub covers: Vec<u64>,
    /// A later entry that replaces this one (see `supersede`).
    pub superseded_by: Option<u64>,
    /// Effective time (own timestamp, or inherited from the nearest earlier dated entry).
    pub timestamp: Option<i64>,
    pub version_key: Option<String>,
    /// Number of extra search keys (the keys themselves are not echoed).
    pub keys: usize,
    /// SHA-256 of the current content (profile `ctxeng.digest.v1`).
    pub content_digest: String,
    /// Large and highly repetitive (compresses 8:1 or better). A hint to `compact()` it, nothing more.
    pub repetitive: bool,
    /// Long, whitespace-free and uniformly random-looking (base64, encrypted data). Review untrusted ones.
    pub opaque: bool,
}

/// The journal: every change ever made, in order. Replaying it rebuilds the engine exactly,
/// which is how `save`/`load` work and how a developer audits "how did we get here?".
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Op {
    Add {
        role: Role,
        kind: Kind,
        content: String,
        tool_name: Option<String>,
        tool_call_id: Option<String>,
        trust: Trust,
        pinned: bool,
        importance: i32,
        tokens: u64,
        exact: bool,
        derived_from: Vec<u64>,
        // v0.4 fields: omitted from the journal when unused, so sessions saved by 0.3 keep their checksum.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        timestamp: Option<i64>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        version_key: Option<String>,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        keys: Vec<String>,
    },
    Correct {
        id: u64,
        content: String,
        tokens: u64,
        exact: bool,
    },
    Quarantine {
        id: u64,
        reason: String,
    },
    Release {
        id: u64,
    },
    Pin {
        id: u64,
    },
    Unpin {
        id: u64,
    },
    Compact {
        covers: Vec<u64>,
        content: String,
        tokens: u64,
        exact: bool,
        importance: i32,
    },
    /// `id` is an older version of the fact recorded in `by`: it stays stored and may still be shown, but it is
    /// ranked down and labelled `[SUPERSEDED by entry #by]` so a model cannot mistake it for the current value.
    Supersede {
        id: u64,
        by: u64,
    },
    /// Add search keys to an existing entry (for example facts extracted later by a model). Index-only.
    AddKeys {
        id: u64,
        keys: Vec<String>,
    },
}
impl Op {
    /// One human-readable line, never containing the content itself.
    pub fn describe(&self) -> String {
        match self {
            Self::Add {
                role,
                kind,
                tokens,
                pinned,
                ..
            } => format!(
                "add {} {} (~{tokens} tokens){}",
                role.as_str(),
                kind.as_str(),
                if *pinned { " pinned" } else { "" }
            ),
            Self::Correct { id, .. } => format!("correct #{id}"),
            Self::Quarantine { id, reason } => format!("quarantine #{id}: {reason}"),
            Self::Release { id } => format!("release #{id}"),
            Self::Pin { id } => format!("pin #{id}"),
            Self::Unpin { id } => format!("unpin #{id}"),
            Self::Compact { covers, .. } => {
                format!("compact {} entries into a summary", covers.len())
            }
            Self::Supersede { id, by } => format!("supersede #{id} by #{by}"),
            Self::AddKeys { id, keys } => format!("add {} search keys to #{id}", keys.len()),
        }
    }
}
