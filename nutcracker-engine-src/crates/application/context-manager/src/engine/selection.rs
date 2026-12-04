use crate::model::Policy;
use context_planner::Candidate;
use rustc_hash::FxHashSet;

/// The fast path is exact only for dependency-free candidates with non-zero cost, a sane budget and a candidate
/// count the planner itself would accept; anything else goes through `plan()` so its validation still applies.
pub(super) fn can_select_fast(cands: &[Candidate], policy: &Policy) -> bool {
    policy.max_input_tokens > 0
        && policy.reserved_output_tokens <= policy.max_input_tokens
        && cands.len() <= 100_000
        && cands
            .iter()
            .all(|c| c.token_estimate > 0 && c.requires.is_empty())
}

/// `plan()` restricted to candidates without dependencies: required ones first, then the rest by priority
/// (descending, ties by version id ascending), each taken if it still fits.
pub(super) fn select_independent(cands: &[Candidate], available: u64) -> FxHashSet<usize> {
    let mut chosen: FxHashSet<usize> = FxHashSet::default();
    let mut used = 0_u64;
    for (i, c) in cands.iter().enumerate() {
        if c.required {
            used = used.saturating_add(c.token_estimate);
            chosen.insert(i);
        }
    }
    let mut order: Vec<usize> = (0..cands.len()).filter(|i| !chosen.contains(i)).collect();
    order.sort_by(|a, b| {
        cands[*b]
            .priority
            .cmp(&cands[*a].priority)
            .then_with(|| cands[*a].version_id.cmp(&cands[*b].version_id))
    });
    for i in order {
        let next = used.saturating_add(cands[i].token_estimate);
        if next <= available {
            used = next;
            chosen.insert(i);
        }
    }
    chosen
}

#[cfg(test)]
mod fast_plan_tests {
    use super::*;
    use context_domain::ids::{ContextItemId, ContextVersionId};
    use context_planner::{plan, AssemblyPolicy};

    #[test]
    fn fast_selection_matches_the_planner() {
        let mut state = 0x9E3779B97F4A7C15_u64;
        let mut rnd = move |m: u64| {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            state % m
        };
        let mut compared = 0;
        for case in 0..600 {
            let n = 1 + rnd(80) as usize;
            let cands: Vec<Candidate> = (0..n)
                .map(|_| Candidate {
                    item_id: ContextItemId::new(),
                    version_id: ContextVersionId::new(),
                    token_estimate: 1 + rnd(60),
                    required: rnd(9) == 0,
                    priority: rnd(5) as i64 - 2, // few distinct values: many ties
                    requires: vec![],
                })
                .collect();
            let req: u64 = cands
                .iter()
                .filter(|c| c.required)
                .map(|c| c.token_estimate)
                .sum();
            let budget = req + rnd(400);
            let manifest = plan(
                &cands,
                &AssemblyPolicy {
                    policy_version: "t".into(),
                    tokenizer_version: "t".into(),
                    max_input_tokens: budget + 10,
                    reserved_output_tokens: 10,
                    framing_margin_tokens: 0,
                },
            )
            .unwrap_or_else(|e| panic!("case {case}: {e:?}"));
            let want: FxHashSet<ContextVersionId> = manifest.selected.iter().copied().collect();
            let got: FxHashSet<ContextVersionId> = select_independent(&cands, budget)
                .into_iter()
                .map(|i| cands[i].version_id)
                .collect();
            assert_eq!(got, want, "case {case}");
            compared += 1;
        }
        assert_eq!(compared, 600);
    }
}
