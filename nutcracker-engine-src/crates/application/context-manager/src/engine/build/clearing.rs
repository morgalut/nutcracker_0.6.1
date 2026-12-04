use super::{ContextManager, Visibility};
use crate::engine::Slot;
use crate::model::{ClearToolResults, Kind};
use crate::view::ClearingOutcome;
use rustc_hash::FxHashSet;

pub(super) struct Clearing {
    pub(super) ids: FxHashSet<u64>,
    pub(super) outcome: ClearingOutcome,
}

pub(super) fn can_clear(config: &ClearToolResults, slot: &Slot) -> bool {
    (slot.kind == Kind::ToolResult || (slot.kind == Kind::ToolCall && config.clear_inputs))
        && !slot
            .tool_name
            .as_ref()
            .is_some_and(|name| config.exclude_tools.contains(name))
}

impl ContextManager {
    pub(super) fn clear_tool_results(
        &mut self,
        visibility: &Visibility,
        required: &FxHashSet<u64>,
        rel: Option<&[f64]>,
        available: u64,
    ) -> Clearing {
        let mut cleared_now = FxHashSet::default();
        let mut clearing = ClearingOutcome::Disabled;
        if let Some(cfg) = self.policy.clear_tool_results.clone() {
            cleared_now.extend(self.build_memory.cleared_ids().filter(|id| {
                visibility.vis_set.contains(id)
                    && !required.contains(id)
                    && can_clear(&cfg, &self.slots[(*id - 1) as usize])
            }));
            let total: u64 = visibility
                .visible
                .iter()
                .map(|id| self.cost_of(*id, &cleared_now))
                .sum();
            let trigger = cfg.trigger_tokens.unwrap_or(available);
            clearing = ClearingOutcome::NotNeeded;
            if total > trigger {
                let mut tool_results: Vec<u64> = visibility
                    .ordered
                    .iter()
                    .copied()
                    .filter(|id| self.slots[(*id - 1) as usize].kind == Kind::ToolResult)
                    .collect();
                let protected: FxHashSet<u64> = tool_results
                    .iter()
                    .rev()
                    .take(cfg.keep_last)
                    .copied()
                    .collect();
                if let Some(r) = rel {
                    // with a focus, the least relevant results are cleared first (ties: oldest first)
                    tool_results.sort_by(|a, b| {
                        r[(*a - 1) as usize]
                            .partial_cmp(&r[(*b - 1) as usize])
                            .unwrap_or(std::cmp::Ordering::Equal)
                            .then(a.cmp(b))
                    });
                }
                let mut would = Vec::new();
                let mut saved = 0_u64;
                let goal = trigger / 100 * u64::from(cfg.clear_down_to_percent.min(100));
                for id in &tool_results {
                    if saved > 0 && total.saturating_sub(saved) <= goal {
                        break; // enough: keep the newer results in full
                    }
                    let s = &self.slots[(*id - 1) as usize];
                    if protected.contains(id)
                        || required.contains(id)
                        || cleared_now.contains(id)
                        || !can_clear(&cfg, s)
                    {
                        continue;
                    }
                    let (full, small) = (self.full_cost(s), self.cleared_cost(s));
                    if small < full {
                        saved += full - small;
                        would.push(*id);
                    }
                    // The call that produced this result: its arguments are cleared with it.
                    if cfg.clear_inputs {
                        if let Some(p) = visibility.partner_of(*id) {
                            let c = &self.slots[(p - 1) as usize];
                            if c.kind == Kind::ToolCall
                                && can_clear(&cfg, c)
                                && !required.contains(&p)
                                && !cleared_now.contains(&p)
                                && self.cleared_cost(c) < self.full_cost(c)
                            {
                                saved += self.full_cost(c) - self.cleared_cost(c);
                                would.push(p);
                            }
                        }
                    }
                }
                if !would.is_empty() && saved >= cfg.clear_at_least_tokens {
                    clearing = ClearingOutcome::Applied {
                        count: would.len(),
                        tokens_saved: saved,
                    };
                    for id in would {
                        cleared_now.insert(id);
                        self.build_memory.mark_cleared(id);
                    }
                } else if !would.is_empty() {
                    clearing = ClearingOutcome::SkippedBelowMinimum { would_save: saved };
                }
            }
        }

        Clearing {
            ids: cleared_now,
            outcome: clearing,
        }
    }

    pub(super) fn cost_of(&self, id: u64, cleared: &FxHashSet<u64>) -> u64 {
        let s = &self.slots[(id - 1) as usize];
        if cleared.contains(&id) {
            self.cleared_cost(s)
        } else {
            self.full_cost(s)
        }
    }
}
