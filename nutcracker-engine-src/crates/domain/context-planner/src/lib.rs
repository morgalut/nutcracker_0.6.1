//! Deterministic assembly planner over caller-supplied candidates.
//! No repository access, authorization, model calls, or raw payload logging.

mod planner;

pub use planner::plan;

use context_domain::{
    digest::ContentDigest,
    ids::{ContextItemId, ContextVersionId},
};
use thiserror::Error;

pub const MAX_CANDIDATES: usize = 100_000;
pub const MAX_DEPENDENCIES_PER_CANDIDATE: usize = 256;
pub const MAX_LABEL_LEN: usize = 256;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Candidate {
    pub item_id: ContextItemId,
    pub version_id: ContextVersionId,
    pub token_estimate: u64,
    pub required: bool,
    pub priority: i64,
    /// Required version dependencies must be supplied as authorized candidates.
    pub requires: Vec<ContextVersionId>,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AssemblyPolicy {
    pub policy_version: String,
    pub tokenizer_version: String,
    pub max_input_tokens: u64,
    pub reserved_output_tokens: u64,
    pub framing_margin_tokens: u64,
}
impl ExclusionReason {
    pub fn code(&self) -> &'static str {
        match self {
            Self::DuplicateVersion => "DUPLICATE",
            Self::SupersededItem => "SUPERSEDED_VERSION",
            Self::Budget => "TOKEN_BUDGET",
            Self::NotSelected => "NOT_SELECTED",
        }
    }
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ExclusionReason {
    DuplicateVersion,
    SupersededItem,
    Budget,
    NotSelected,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Exclusion {
    pub version_id: ContextVersionId,
    pub reason: ExclusionReason,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AssemblyManifest {
    pub policy_version: String,
    pub tokenizer_version: String,
    pub selected: Vec<ContextVersionId>,
    pub excluded: Vec<Exclusion>,
    pub estimated_input_tokens: u64,
    pub available_input_tokens: u64,
    pub remaining_input_tokens: u64,
    pub estimate_only: bool,
    /// Domain-separated SHA-256 over policy labels, budget accounting and the ordered
    /// selection/exclusion lists (profile `ctxeng.digest.v1`, domain `assembly.manifest`).
    pub digest: ContentDigest,
}
#[derive(Clone, Debug, PartialEq, Eq, Error)]
pub enum AssemblyError {
    #[error("invalid assembly configuration or candidate")]
    InvalidInput,
    #[error("insufficient context budget")]
    InsufficientContextBudget,
    #[error("required evidence dependency missing")]
    MissingDependency,
    #[error("dependency cycle")]
    CyclicDependency,
    #[error("ambiguous versions for one logical item")]
    ConflictingVersions,
    #[error("arithmetic overflow")]
    Overflow,
}
impl AssemblyError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::InvalidInput => "INVALID_ASSEMBLY_INPUT",
            Self::InsufficientContextBudget => "INSUFFICIENT_CONTEXT_BUDGET",
            Self::MissingDependency => "MISSING_EVIDENCE_DEPENDENCY",
            Self::CyclicDependency => "CYCLIC_EVIDENCE_DEPENDENCY",
            Self::ConflictingVersions => "CONFLICTING_VERSIONS",
            Self::Overflow => "ASSEMBLY_OVERFLOW",
        }
    }
}
