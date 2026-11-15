//! Deterministic assembly planner. No repository reads, model calls, or raw payload logging.
//!
//! Two entry points:
//! * [`plan`] is a pure function over caller-supplied [`Candidate`]s. Its inputs are trusted by
//!   contract (unattested) and it is suitable for tests and offline replay.
//! * [`plan_authorized`] accepts only [`AuthorizedCandidate`]s, which can only be built from an
//!   `AuthorizedVersion` minted by the `context-auth` facade. Production selection must use it.
use context_auth::AuthorizedVersion;
use context_domain::{
    digest::{ContentDigest, DigestBuilder},
    ids::{ContextItemId, ContextVersionId},
};
use rustc_hash::{FxHashMap as HashMap, FxHashSet as HashSet};

pub const MAX_CANDIDATES: usize = 100_000;
pub const MAX_DEPENDENCIES_PER_CANDIDATE: usize = 256;
pub const MAX_LABEL_LEN: usize = 256;
use thiserror::Error;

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
/// A candidate whose authorization is attested by the type system: it can only be built from
/// an [`AuthorizedVersion`] returned by the `context-auth` facade.
#[derive(Clone, Debug)]
pub struct AuthorizedCandidate(Candidate);
impl AuthorizedCandidate {
    pub fn new(
        authorized: &AuthorizedVersion,
        token_estimate: u64,
        required: bool,
        priority: i64,
        requires: Vec<ContextVersionId>,
    ) -> Self {
        Self(Candidate {
            item_id: authorized.item_id(),
            version_id: authorized.version_id(),
            token_estimate,
            required,
            priority,
            requires,
        })
    }
}
pub fn plan_authorized(
    candidates: &[AuthorizedCandidate],
    policy: &AssemblyPolicy,
) -> Result<AssemblyManifest, AssemblyError> {
    let plain: Vec<Candidate> = candidates.iter().map(|c| c.0.clone()).collect();
    plan(&plain, policy)
}

/// Stable tie-breaking: priority descending, then version UUID ascending.
/// Estimates are NOT provider-accurate token counts.
pub fn plan(
    candidates: &[Candidate],
    policy: &AssemblyPolicy,
) -> Result<AssemblyManifest, AssemblyError> {
    if policy.policy_version.trim().is_empty()
        || policy.tokenizer_version.trim().is_empty()
        || policy.policy_version.len() > MAX_LABEL_LEN
        || policy.tokenizer_version.len() > MAX_LABEL_LEN
        || policy.max_input_tokens == 0
        || candidates.len() > MAX_CANDIDATES
    {
        return Err(AssemblyError::InvalidInput);
    }
    let overhead = policy
        .reserved_output_tokens
        .checked_add(policy.framing_margin_tokens)
        .ok_or(AssemblyError::Overflow)?;
    let available = policy
        .max_input_tokens
        .checked_sub(overhead)
        .ok_or(AssemblyError::InsufficientContextBudget)?;

    let mut unique: HashMap<ContextVersionId, Candidate> = HashMap::default();
    let mut excluded = Vec::new();
    let mut item_versions = HashMap::default();
    for c in candidates {
        if c.token_estimate == 0
            || c.requires.contains(&c.version_id)
            || c.requires.len() > MAX_DEPENDENCIES_PER_CANDIDATE
        {
            return Err(AssemblyError::InvalidInput);
        }
        if let Some(existing) = unique.get(&c.version_id) {
            if existing != c {
                return Err(AssemblyError::InvalidInput);
            }
            excluded.push(Exclusion {
                version_id: c.version_id,
                reason: ExclusionReason::DuplicateVersion,
            });
            continue;
        }
        if let Some(previous) = item_versions.insert(c.item_id, c.version_id) {
            if previous != c.version_id {
                return Err(AssemblyError::ConflictingVersions);
            }
        }
        unique.insert(c.version_id, c.clone());
    }
    if unique
        .values()
        .any(|c| c.requires.iter().any(|r| !unique.contains_key(r)))
    {
        return Err(AssemblyError::MissingDependency);
    }
    reject_cycles(&unique)?;

    // From here the dependency graph is a DAG, so closure computation is a plain traversal.
    let mut required_roots: Vec<ContextVersionId> = unique
        .values()
        .filter(|c| c.required)
        .map(|c| c.version_id)
        .collect();
    required_roots.sort();
    let mut selected: HashSet<ContextVersionId> = HashSet::default();
    let mut used = 0_u64;
    for root in required_roots {
        for id in new_closure(root, &unique, &selected) {
            used = used
                .checked_add(unique[&id].token_estimate)
                .ok_or(AssemblyError::Overflow)?;
            selected.insert(id);
        }
    }
    if used > available {
        return Err(AssemblyError::InsufficientContextBudget);
    }

    let mut ordered: Vec<&Candidate> = unique.values().collect();
    ordered.sort_by(|a, b| {
        b.priority
            .cmp(&a.priority)
            .then_with(|| a.version_id.cmp(&b.version_id))
    });
    for candidate in ordered {
        if selected.contains(&candidate.version_id) {
            continue;
        }
        // Incremental closure: only ids not already selected, no cloning of the selection.
        // Fast path: a candidate without dependencies needs no traversal (no set or stack allocation).
        let additions = if candidate.requires.is_empty() {
            vec![candidate.version_id]
        } else {
            new_closure(candidate.version_id, &unique, &selected)
        };
        let mut increment = 0_u64;
        for id in &additions {
            increment = increment
                .checked_add(unique[id].token_estimate)
                .ok_or(AssemblyError::Overflow)?;
        }
        let next = used.checked_add(increment).ok_or(AssemblyError::Overflow)?;
        if next <= available {
            selected.extend(additions);
            used = next;
        } else {
            excluded.push(Exclusion {
                version_id: candidate.version_id,
                reason: ExclusionReason::Budget,
            });
        }
    }

    let mut chosen: Vec<_> = selected.into_iter().collect();
    chosen.sort_by(|a, b| {
        unique[b]
            .priority
            .cmp(&unique[a].priority)
            .then_with(|| a.cmp(b))
    });
    excluded.sort_by_key(|e| e.version_id);
    let remaining = available - used;
    let digest = manifest_digest(policy, available, used, &chosen, &excluded);
    Ok(AssemblyManifest {
        policy_version: policy.policy_version.clone(),
        tokenizer_version: policy.tokenizer_version.clone(),
        selected: chosen,
        excluded,
        estimated_input_tokens: used,
        available_input_tokens: available,
        remaining_input_tokens: remaining,
        estimate_only: true,
        digest,
    })
}

/// Iterative three-color DFS over the whole graph (no recursion, so depth cannot overflow
/// the stack). Any cycle, even among optional candidates, is rejected.
fn reject_cycles(map: &HashMap<ContextVersionId, Candidate>) -> Result<(), AssemblyError> {
    #[derive(Clone, Copy, PartialEq)]
    enum Color {
        Visiting,
        Done,
    }
    let mut color: HashMap<ContextVersionId, Color> =
        HashMap::with_capacity_and_hasher(map.len(), Default::default());
    // A cycle consists only of nodes that have dependencies, so dependency-free nodes are never roots.
    let mut roots: Vec<_> = map
        .values()
        .filter(|c| !c.requires.is_empty())
        .map(|c| c.version_id)
        .collect();
    roots.sort();
    for root in roots {
        if color.contains_key(&root) {
            continue;
        }
        let mut stack: Vec<(ContextVersionId, usize)> = vec![(root, 0)];
        color.insert(root, Color::Visiting);
        while let Some((node, next)) = stack.pop() {
            let deps = &map[&node].requires;
            if next < deps.len() {
                stack.push((node, next + 1));
                let dep = deps[next];
                match color.get(&dep) {
                    Some(Color::Visiting) => return Err(AssemblyError::CyclicDependency),
                    Some(Color::Done) => {}
                    None => {
                        color.insert(dep, Color::Visiting);
                        stack.push((dep, 0));
                    }
                }
            } else {
                color.insert(node, Color::Done);
            }
        }
    }
    Ok(())
}

/// Ids in the dependency closure of `root` that are not already `selected` (includes `root`).
fn new_closure(
    root: ContextVersionId,
    map: &HashMap<ContextVersionId, Candidate>,
    selected: &HashSet<ContextVersionId>,
) -> Vec<ContextVersionId> {
    let mut seen: HashSet<ContextVersionId> = HashSet::default();
    let mut out = Vec::new();
    let mut stack = vec![root];
    while let Some(id) = stack.pop() {
        if selected.contains(&id) || !seen.insert(id) {
            continue;
        }
        out.push(id);
        stack.extend(map[&id].requires.iter().copied());
    }
    out
}

fn manifest_digest(
    policy: &AssemblyPolicy,
    available: u64,
    used: u64,
    selected: &[ContextVersionId],
    excluded: &[Exclusion],
) -> ContentDigest {
    let mut b = DigestBuilder::new("assembly.manifest")
        .field(policy.policy_version.as_bytes())
        .field(policy.tokenizer_version.as_bytes())
        .u64(available)
        .u64(used)
        .u64(selected.len() as u64);
    for id in selected {
        b = b.field(id.as_uuid().as_bytes());
    }
    b = b.u64(excluded.len() as u64);
    for e in excluded {
        b = b
            .field(e.version_id.as_uuid().as_bytes())
            .field(e.reason.code().as_bytes());
    }
    b.finish()
}
