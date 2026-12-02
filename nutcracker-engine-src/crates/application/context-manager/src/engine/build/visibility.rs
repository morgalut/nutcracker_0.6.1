use super::ContextManager;
use crate::model::Kind;
use crate::view::ExclusionReason;
use rustc_hash::{FxHashMap, FxHashSet};
use std::collections::HashMap;

pub(super) struct Visibility {
    pub(super) reason: FxHashMap<u64, ExclusionReason>,
    pub(super) visible: Vec<u64>,
    pub(super) vis_set: FxHashSet<u64>,
    pub(super) ordered: Vec<u64>,
    pub(super) partner: Vec<u64>,
}

impl Visibility {
    pub(super) fn partner_of(&self, id: u64) -> Option<u64> {
        match self.partner[(id - 1) as usize] {
            0 => None,
            partner => Some(partner),
        }
    }
}

impl ContextManager {
    pub(super) fn resolve_visibility(&mut self) -> Visibility {
        let n = self.slots.len();
        // 1. Taint: quarantined, or derived from something tainted. Sources always have lower ids.
        let mut taint: FxHashMap<u64, ExclusionReason> = FxHashMap::default();
        for s in &self.slots {
            if let Some(r) = &s.quarantined {
                taint.insert(s.id, ExclusionReason::Quarantined { reason: r.clone() });
            } else if let Some(src) = s.derived_from.iter().find(|d| taint.contains_key(d)) {
                let root = match taint.get(src) {
                    Some(ExclusionReason::DerivedFromQuarantined { source }) => *source,
                    _ => *src,
                };
                taint.insert(
                    s.id,
                    ExclusionReason::DerivedFromQuarantined { source: root },
                );
            }
        }

        let mut calls: FxHashMap<&str, u64> = FxHashMap::default();
        let mut results: FxHashMap<&str, u64> = FxHashMap::default();
        for s in &self.slots {
            if let Some(cid) = &s.tool_call_id {
                match s.kind {
                    Kind::ToolCall => calls.insert(cid, s.id),
                    Kind::ToolResult => results.insert(cid, s.id),
                    _ => None,
                };
            }
        }
        // 2. Summaries that survived taint hide what they cover.
        let mut covered_by: FxHashMap<u64, u64> = FxHashMap::default();
        for s in &self.slots {
            if s.kind == Kind::Summary && !taint.contains_key(&s.id) {
                for c in &s.covers {
                    let covered = &self.slots[(*c - 1) as usize];
                    let partner =
                        covered
                            .tool_call_id
                            .as_deref()
                            .and_then(|cid| match covered.kind {
                                Kind::ToolCall => results.get(cid),
                                Kind::ToolResult => calls.get(cid),
                                _ => None,
                            });
                    if !covered.pinned
                        && !partner.is_some_and(|id| self.slots[(*id - 1) as usize].pinned)
                    {
                        covered_by.insert(*c, s.id);
                    }
                }
            }
        }

        // 3. Visibility, then the tool-pair rule.
        let mut reason: FxHashMap<u64, ExclusionReason> = FxHashMap::default();
        for s in &self.slots {
            if let Some(r) = taint.get(&s.id) {
                reason.insert(s.id, r.clone());
            } else if let Some(sum) = covered_by.get(&s.id) {
                reason.insert(s.id, ExclusionReason::CoveredBySummary { summary: *sum });
            }
        }
        if self.policy.dedupe_documents {
            let mut first: HashMap<&str, u64> = HashMap::new();
            for s in &self.slots {
                if s.kind != Kind::Document || s.pinned || reason.contains_key(&s.id) {
                    continue;
                }
                match first.get(s.digest.as_str()) {
                    Some(of) => {
                        reason.insert(s.id, ExclusionReason::Duplicate { of: *of });
                    }
                    None => {
                        first.insert(&s.digest, s.id);
                    }
                }
            }
        }
        let mut orphaned: Vec<(u64, u64)> = Vec::new();
        for (cid, call) in &calls {
            if let Some(res) = results.get(cid) {
                match (reason.contains_key(call), reason.contains_key(res)) {
                    (true, false) => orphaned.push((*res, *call)),
                    (false, true) => orphaned.push((*call, *res)),
                    _ => {}
                }
            }
        }
        for (id, partner) in orphaned {
            reason.insert(id, ExclusionReason::OrphanedToolPair { partner });
        }
        let visible: Vec<u64> = self
            .slots
            .iter()
            .filter(|s| !reason.contains_key(&s.id))
            .map(|s| s.id)
            .collect();
        let vis_set: FxHashSet<u64> = visible.iter().copied().collect();
        // A supersession only counts while the superseding entry is itself visible: if the newer record is
        // quarantined, covered or a duplicate, the older one is the best we have and must not be labelled stale.
        self.eff_sup = self
            .slots
            .iter()
            .map(|s| s.superseded_by.filter(|by| vis_set.contains(by)))
            .collect();

        // 4. Required entries: pinned, plus the newest `keep_recent` (a call/result pair stays together).
        let mut ordered = visible.clone();
        ordered.sort_by_key(|id| (self.slots[(*id - 1) as usize].order_key, *id));
        // partner of every entry, resolved once (0 = none): the hot loops below must not hash strings
        let mut partner: Vec<u64> = vec![0; n];
        for (cid, call) in &calls {
            if let Some(res) = results.get(cid) {
                if vis_set.contains(call) && vis_set.contains(res) {
                    partner[(*call - 1) as usize] = *res;
                    partner[(*res - 1) as usize] = *call;
                }
            }
        }
        Visibility {
            reason,
            visible,
            vis_set,
            ordered,
            partner,
        }
    }

    /// Pinned entries and the newest entries retained by policy, with their tool partners.
    pub(super) fn required_entries(&self, visibility: &Visibility) -> FxHashSet<u64> {
        let mut required: FxHashSet<u64> = FxHashSet::default();
        for id in &visibility.visible {
            if self.slots[(*id - 1) as usize].pinned {
                required.insert(*id);
            }
        }
        for id in required.clone() {
            if let Some(partner) = visibility.partner_of(id) {
                required.insert(partner);
            }
        }
        let mut recent_tokens = 0_u64;
        for (k, &id) in visibility
            .ordered
            .iter()
            .rev()
            .filter(|id| !self.slots[(**id - 1) as usize].pinned)
            .take(self.policy.keep_recent)
            .enumerate()
        {
            if required.contains(&id) {
                continue;
            }
            let partner = visibility.partner_of(id).filter(|p| !required.contains(p));
            let cost = self.full_cost(&self.slots[(id - 1) as usize])
                + partner.map_or(0, |p| self.full_cost(&self.slots[(p - 1) as usize]));
            if self
                .policy
                .keep_recent_max_tokens
                .is_some_and(|cap| k > 0 && recent_tokens + cost > cap)
            {
                break; // the newest entry is always kept; older "recent" ones compete normally
            }
            recent_tokens += cost;
            required.insert(id);
            required.extend(partner);
        }

        required
    }
}
