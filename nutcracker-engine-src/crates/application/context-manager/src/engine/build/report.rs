use super::{Clearing, ContextManager, Visibility};
use crate::error::Error;
use crate::model::{Focus, Kind, Role, Trust};
use crate::view::{
    ClearingOutcome, ExcludedItem, ExclusionReason, FocusReport, ItemState, Report, View, ViewItem,
};
use context_domain::digest::DigestBuilder;

impl ContextManager {
    pub(super) fn assemble_view(
        &mut self,
        visibility: &Visibility,
        clearing: Clearing,
        focus: Option<&Focus>,
        rel: Option<&[f64]>,
        available: u64,
    ) -> Result<View, Error> {
        let overhead = self.policy.per_message_overhead_tokens;
        let mut included: Vec<u64> = visibility
            .ordered
            .iter()
            .copied()
            .filter(|id| !visibility.reason.contains_key(id))
            .collect();
        included.sort_by_key(|id| {
            let s = &self.slots[(*id - 1) as usize];
            (!s.pinned, s.order_key, *id)
        });
        let mut items = Vec::with_capacity(included.len());
        let mut view_hash = DigestBuilder::new("context.view");
        let mut digests: Vec<([u8; 32], u64)> = Vec::with_capacity(included.len());
        let (mut in_view, mut estimate_only) = (0_u64, false);
        for id in &included {
            let s = &self.slots[(*id - 1) as usize];
            let is_cleared = clearing.ids.contains(id);
            let content = self.render(s, is_cleared)?;
            let tokens = self.cost_of(*id, &clearing.ids);
            in_view += tokens;
            estimate_only |= !s.exact && !is_cleared;
            let d = DigestBuilder::new("context.msg")
                .field(s.role.as_str().as_bytes())
                .field(content.as_bytes())
                .finish();
            view_hash = view_hash
                .u64(s.id)
                .field(s.role.as_str().as_bytes())
                .field(content.as_bytes());
            digests.push((*d.as_bytes(), tokens));
            items.push(ViewItem {
                id: s.id,
                role: s.role,
                kind: s.kind,
                state: if is_cleared {
                    ItemState::Cleared
                } else if s.kind == Kind::Summary {
                    ItemState::Summary
                } else {
                    ItemState::Full
                },
                trust: s.trust,
                pinned: s.pinned,
                tokens,
                content,
                tool_name: s.tool_name.clone(),
                tool_call_id: s.tool_call_id.clone(),
                timestamp: s.eff_time,
            });
        }
        let (reused_prefix_items, reused_prefix_tokens) = self.build_memory.replace_prefix(digests);

        let mut excluded = Vec::new();
        for s in &self.slots {
            if let Some(r) = visibility.reason.get(&s.id) {
                excluded.push(ExcludedItem {
                    id: s.id,
                    role: s.role,
                    kind: s.kind,
                    tokens: s.tokens + overhead,
                    reason: r.clone(),
                });
            }
        }

        let tokens_full: u64 = self
            .slots
            .iter()
            .filter(|s| s.kind != Kind::Summary)
            .map(|s| s.tokens + overhead)
            .sum();
        let mut warnings = Vec::new();
        if estimate_only {
            warnings.push(
                "Some token counts are approximate (another vendor's tokenizer, or ~4 characters per token). Use NutCracker.check(view, client) or calibrate() before relying on a tight budget."
                    .to_string(),
            );
        }
        let budget_percent = (u128::from(in_view) * 100)
            .checked_div(u128::from(available))
            .unwrap_or_default();
        if budget_percent >= 90 {
            warnings.push(format!(
                "The view uses {budget_percent}% of the available budget."
            ));
        }
        if let ClearingOutcome::SkippedBelowMinimum { would_save } = &clearing.outcome {
            warnings.push(format!(
                "Tool-result clearing was skipped: it would save {would_save} tokens, below clear_at_least_tokens."
            ));
        }
        let repetitive: Vec<u64> = items
            .iter()
            .filter(|i| i.state == ItemState::Full && self.slots[(i.id - 1) as usize].repetitive)
            .map(|i| i.id)
            .collect();
        if !repetitive.is_empty() {
            let shown: Vec<String> = repetitive.iter().take(5).map(|i| format!("#{i}")).collect();
            warnings.push(format!(
                "{} entries are large and highly repetitive ({}{}). Consider compact() to summarize them; the originals stay stored.",
                repetitive.len(),
                shown.join(", "),
                if repetitive.len() > 5 { ", ..." } else { "" }
            ));
        }
        let opaque: Vec<u64> = items
            .iter()
            .filter(|i| i.trust == Trust::Untrusted && self.slots[(i.id - 1) as usize].opaque)
            .map(|i| i.id)
            .collect();
        if !opaque.is_empty() {
            let shown: Vec<String> = opaque.iter().take(5).map(|i| format!("#{i}")).collect();
            warnings.push(format!(
                "{} untrusted entries contain large opaque blobs that look like encoded or encrypted data ({}). Review them or quarantine().",
                opaque.len(),
                shown.join(", ")
            ));
        }
        let dropped_user = excluded
            .iter()
            .filter(|e| {
                e.role == Role::User
                    && e.kind == Kind::Message
                    && e.reason == ExclusionReason::Budget
            })
            .count();
        if dropped_user > 0 {
            warnings.push(format!(
                "{dropped_user} user message(s) were left out for budget. Pin the ones that define the task (pinned=True), or give them importance."
            ));
        }
        let orphans = visibility
            .reason
            .values()
            .filter(|r| matches!(r, ExclusionReason::OrphanedToolPair { .. }))
            .count();
        if orphans > 0 {
            warnings.push(format!(
                "{orphans} tool call/result entries were left out because their partner is not in the view."
            ));
        }
        let report = Report {
            max_input_tokens: self.policy.max_input_tokens,
            reserved_output_tokens: self.policy.reserved_output_tokens,
            available_input_tokens: available,
            tokens_full,
            tokens_in_view: in_view,
            tokens_saved: tokens_full.saturating_sub(in_view),
            remaining_tokens: available.saturating_sub(in_view),
            entries_total: self.slots.len(),
            entries_in_view: items.len(),
            entries_excluded: excluded.len(),
            reused_prefix_tokens,
            reused_prefix_items,
            clearing: clearing.outcome,
            estimate_only,
            view_digest: view_hash.finish().to_hex(),
            warnings,
            focus: None,
        };
        let mut report = report;
        if let (Some(f), Some(r)) = (focus, rel) {
            let in_view: Vec<u32> = items.iter().map(|i| (i.id - 1) as u32).collect();
            let fr = self.focus_report(f, r, &in_view);
            if fr.terms_in_history + 1 > 1 && fr.coverage < 0.5 {
                report.warnings.push(format!(
                    "Only {:.0}% of what the task asks about is in the view ({} of {} informative terms). The answer may not be in the context: search_context, ask, or say you do not know.",
                    fr.coverage * 100.0,
                    fr.terms_in_view,
                    fr.terms_in_history
                ));
            }
            report.focus = Some(fr);
        }
        Ok(View {
            items,
            excluded,
            report,
        })
    }

    fn focus_report(&self, f: &Focus, rel: &[f64], in_view: &[u32]) -> FocusReport {
        let task = if f.task.trim().is_empty() {
            self.slots
                .iter()
                .filter(|s| s.pinned && s.role == Role::User)
                .filter_map(|s| self.restore(s.id).ok())
                .collect::<Vec<_>>()
                .join("\n")
        } else {
            f.task.clone()
        };
        let pinned: Vec<u32> = self
            .slots
            .iter()
            .filter(|s| s.pinned)
            .map(|s| (s.id - 1) as u32)
            .collect();
        let (in_hist, in_v, coverage) =
            self.index
                .coverage(&format!("{task}\n{}", f.query), in_view, &pinned);
        let strong_in_history = rel.iter().filter(|x| **x >= 0.5).count();
        let strong_in_view = in_view
            .iter()
            .filter(|d| rel.get(**d as usize).is_some_and(|x| *x >= 0.5))
            .count();
        FocusReport {
            terms_in_history: in_hist,
            terms_in_view: in_v,
            coverage,
            strong_in_view,
            strong_in_history,
        }
    }
}
