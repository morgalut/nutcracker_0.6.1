use super::{Clearing, ContextManager, Visibility};
use crate::engine::selection::{can_select_fast, select_independent};
use crate::error::Error;
use crate::model::{Focus, Kind};
use crate::view::{ClearingOutcome, ExclusionReason};
use context_domain::ids::ContextVersionId;
use context_planner::{plan, AssemblyError, AssemblyPolicy, Candidate};
use rustc_hash::{FxHashMap, FxHashSet};

impl ContextManager {
    pub(super) fn select_units(
        &self,
        visibility: &mut Visibility,
        required: &FxHashSet<u64>,
        clearing: &mut Clearing,
        focus: Option<&Focus>,
        rel: Option<&[f64]>,
        available: u64,
    ) -> Result<(), Error> {
        let mut unit_of: FxHashMap<u64, usize> = FxHashMap::default();
        let mut units: Vec<Vec<u64>> = Vec::new();
        for id in &visibility.ordered {
            if unit_of.contains_key(id) {
                continue;
            }
            let mut members = vec![*id];
            if let Some(p) = visibility.partner_of(*id) {
                if !unit_of.contains_key(&p) {
                    members.push(p);
                }
            }
            members.sort_by_key(|m| (self.slots[(*m - 1) as usize].order_key, *m));
            for m in &members {
                unit_of.insert(*m, units.len());
            }
            units.push(members);
        }
        let unit_required: Vec<bool> = units
            .iter()
            .map(|u| u.iter().any(|id| required.contains(id)))
            .collect();
        let required_sum = |this: &Self, cleared: &FxHashSet<u64>| -> u64 {
            units
                .iter()
                .zip(&unit_required)
                .filter(|(_, r)| **r)
                .map(|(u, _)| u.iter().map(|id| this.cost_of(*id, cleared)).sum::<u64>())
                .sum()
        };
        let mut required_tokens = required_sum(self, &clearing.ids);
        if let Some(config) = self
            .policy
            .clear_tool_results
            .as_ref()
            .filter(|_| required_tokens > available)
        {
            // Degrade instead of failing: shorten the largest *unpinned* required tool results/arguments for this
            // build only. System, pinned and user text are never touched; if that is not enough, fail as before.
            let mut options: Vec<(u64, u64)> = Vec::new(); // (saving, id)
            for id in required {
                let s = &self.slots[(*id - 1) as usize];
                if s.pinned || clearing.ids.contains(id) || !super::clearing::can_clear(config, s) {
                    continue;
                }
                let (full, small) = (self.full_cost(s), self.cleared_cost(s));
                if small < full {
                    options.push((full - small, *id));
                }
            }
            options.sort_by(|a, b| b.0.cmp(&a.0).then(b.1.cmp(&a.1)));
            let mut count = 0;
            let before = required_tokens;
            for (_, id) in options {
                if required_tokens <= available {
                    break;
                }
                clearing.ids.insert(id);
                count += 1;
                required_tokens = required_sum(self, &clearing.ids);
            }
            if required_tokens <= available {
                clearing.outcome = ClearingOutcome::Degraded {
                    count,
                    tokens_saved: before - required_tokens,
                };
            }
        }
        let unit_cost = |this: &Self, u: &[u64]| -> u64 {
            u.iter().map(|id| this.cost_of(*id, &clearing.ids)).sum()
        };
        if required_tokens > available {
            return Err(Error::BudgetExceeded {
                required_tokens,
                available_tokens: available,
            });
        }
        let mut cands = Vec::with_capacity(units.len());
        let mut cand_unit: Vec<usize> = Vec::with_capacity(units.len());
        let mut by_version: FxHashMap<ContextVersionId, usize> = FxHashMap::default();
        let mean_cost = if units.is_empty() {
            1.0
        } else {
            (units.iter().map(|u| unit_cost(self, u)).sum::<u64>() as f64 / units.len() as f64)
                .max(1.0)
        };
        let n_units = units.len();
        for (i, u) in units.iter().enumerate() {
            let unit_rel = rel.map(|r| {
                let direct = u
                    .iter()
                    .map(|id| r[(*id - 1) as usize])
                    .fold(0.0_f64, f64::max);
                // small recency prior keeps the conversation coherent among equally (ir)relevant units
                direct + 0.05 * (-((n_units - 1 - i) as f64) / 12.0).exp()
            });
            if let (Some(f), Some(r)) = (focus, unit_rel) {
                let out_of_time = f.time_strict
                    && f.time_range.is_some_and(|[lo, hi]| {
                        u.iter().all(|id| {
                            self.slots[(*id - 1) as usize]
                                .eff_time
                                .is_some_and(|t| t < lo || t > hi)
                        })
                    });
                if !unit_required[i]
                    && (out_of_time || (f.min_relevance > 0.0 && r < f.min_relevance))
                {
                    for id in u {
                        visibility.reason.insert(*id, ExclusionReason::NotRelevant);
                    }
                    continue;
                }
            }
            let lead = &self.slots[(u[0] - 1) as usize];
            let has_summary = u
                .iter()
                .any(|id| self.slots[(*id - 1) as usize].kind == Kind::Summary);
            let imp = u
                .iter()
                .map(|id| self.slots[(*id - 1) as usize].importance)
                .max()
                .unwrap_or(0);
            let priority = match unit_rel {
                None => {
                    i64::from(imp) * 1_000_000_000
                        + if has_summary { 500_000_000 } else { 0 }
                        + lead.order_key as i64
                }
                Some(r) => {
                    // value per token: rel / (cost / mean cost)^0.6, quantised; order_key breaks ties
                    let density = r / (unit_cost(self, u) as f64 / mean_cost).max(1e-6).powf(0.6);
                    let q = (density * 10_000.0).round().clamp(0.0, 9_999_999.0) as i64;
                    i64::from(imp.clamp(-1000, 1000)) * 1_000_000_000_000_000
                        + if has_summary { 100_000_000_000_000 } else { 0 }
                        + q * 10_000_000
                        + (lead.order_key as i64).min(9_999_999)
                }
            };
            by_version.insert(lead.version_id, cands.len());
            cand_unit.push(i);
            cands.push(Candidate {
                item_id: lead.item_id,
                version_id: lead.version_id,
                token_estimate: unit_cost(self, u),
                required: unit_required[i],
                priority,
                requires: vec![],
            });
        }
        let chosen_units: FxHashSet<usize> = if can_select_fast(&cands, &self.policy) {
            // Same result as `plan()` for candidates without dependencies, without its per-candidate allocation,
            // hashing and cycle checks (see the differential test `fast_selection_matches_the_planner`).
            select_independent(&cands, available)
        } else {
            let manifest = plan(
                &cands,
                &AssemblyPolicy {
                    policy_version: "ctxkeep-view-v1".into(),
                    tokenizer_version: "estimate-v1".into(),
                    max_input_tokens: self.policy.max_input_tokens,
                    reserved_output_tokens: self.policy.reserved_output_tokens,
                    framing_margin_tokens: 0,
                },
            )
            .map_err(|e| match e {
                AssemblyError::InsufficientContextBudget => Error::BudgetExceeded {
                    required_tokens,
                    available_tokens: available,
                },
                _ => Error::Storage("planner rejected the candidates"),
            })?;
            manifest
                .selected
                .iter()
                .filter_map(|v| by_version.get(v).copied())
                .collect()
        };
        let chosen_units: FxHashSet<usize> = chosen_units.iter().map(|c| cand_unit[*c]).collect();
        for (i, u) in units.iter().enumerate() {
            if !chosen_units.contains(&i) && !u.iter().any(|id| visibility.reason.contains_key(id))
            {
                for id in u {
                    visibility.reason.insert(*id, ExclusionReason::Budget);
                }
            }
        }

        Ok(())
    }
}
