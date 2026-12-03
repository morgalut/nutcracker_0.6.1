use crate::{
    AssemblyError, AssemblyManifest, AssemblyPolicy, Candidate, Exclusion, ExclusionReason,
    MAX_CANDIDATES, MAX_DEPENDENCIES_PER_CANDIDATE, MAX_LABEL_LEN,
};
use context_domain::{
    digest::{ContentDigest, DigestBuilder},
    ids::ContextVersionId,
};
use rustc_hash::{FxHashMap as HashMap, FxHashSet as HashSet};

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
