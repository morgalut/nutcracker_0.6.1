//! Errors carry stable machine-readable codes and never include content.
use thiserror::Error;

#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum Error {
    #[error("entry #{0} does not exist")]
    UnknownEntry(u64),
    #[error("invalid entry: {0}")]
    InvalidEntry(&'static str),
    #[error("invalid policy: {0}")]
    InvalidPolicy(&'static str),
    #[error("content is empty")]
    EmptyContent,
    #[error("content is {size} bytes; the limit per entry is {limit} bytes (split large documents into several entries)")]
    ContentTooLarge { size: usize, limit: usize },
    #[error("untrusted content cannot be a system instruction or a pinned entry")]
    UntrustedInstruction,
    #[error("tool call id is already used by another entry of the same kind")]
    DuplicateToolCallId,
    #[error(
        "the entries that must stay in the context need {required_tokens} tokens but only \
         {available_tokens} are available; raise max_input_tokens, lower keep_recent, or unpin entries"
    )]
    BudgetExceeded {
        required_tokens: u64,
        available_tokens: u64,
    },
    #[error("entry #{0} is already covered by an active summary")]
    AlreadyCovered(u64),
    #[error("stored content failed its integrity check")]
    Integrity,
    #[error("durable audit is unavailable, so the change was not applied")]
    AuditUnavailable,
    #[error("the change was not applied, but the audit file may already record it; if you have an open engine, save the session and call close_audit(); check the storage and reload with the same audit path to reconcile")]
    AuditUncertain,
    #[error("storage error ({0})")]
    Storage(&'static str),
    #[error("could not read the saved session: {0}")]
    BadSession(String),
}

impl Error {
    pub fn code(&self) -> &'static str {
        match self {
            Self::UnknownEntry(_) => "UNKNOWN_ENTRY",
            Self::InvalidEntry(_) => "INVALID_ENTRY",
            Self::InvalidPolicy(_) => "INVALID_POLICY",
            Self::EmptyContent => "EMPTY_CONTENT",
            Self::ContentTooLarge { .. } => "CONTENT_TOO_LARGE",
            Self::UntrustedInstruction => "UNTRUSTED_INSTRUCTION",
            Self::DuplicateToolCallId => "DUPLICATE_TOOL_CALL_ID",
            Self::BudgetExceeded { .. } => "BUDGET_EXCEEDED",
            Self::AlreadyCovered(_) => "ALREADY_COVERED",
            Self::Integrity => "INTEGRITY",
            Self::AuditUnavailable => "AUDIT_UNAVAILABLE",
            Self::AuditUncertain => "AUDIT_UNCERTAIN",
            Self::Storage(_) => "STORAGE",
            Self::BadSession(_) => "BAD_SESSION",
        }
    }
}
