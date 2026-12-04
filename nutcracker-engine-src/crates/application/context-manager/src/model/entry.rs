use super::vocabulary::{Kind, Role, Trust};
use serde::Serialize;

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
