mod clearing;
pub(super) mod memory;
mod planning;
mod relevance;
mod report;
mod visibility;

use super::ContextManager;
use crate::error::Error;
use crate::model::Focus;
use crate::view::View;
use clearing::Clearing;
use visibility::Visibility;

impl ContextManager {
    /// Build the view to send to the model. Takes `&mut self` because clearing is sticky
    /// (once a result is cleared it stays cleared) and the cache-prefix report compares with the
    /// previous build.
    pub fn build(&mut self) -> Result<View, Error> {
        self.build_with(None)
    }

    /// Like [`build`](Self::build), but ranks what competes for the budget by relevance to `focus` (the agent's task
    /// and current step) instead of recency alone, clears the least relevant tool results first, ranks superseded
    /// entries down, and (with `min_relevance > 0`) leaves out entries that do not bear on the task at all.
    /// Pinned and required-recent entries are unaffected. Explicit `importance` still outranks relevance.
    pub fn build_with(&mut self, focus: Option<&Focus>) -> Result<View, Error> {
        let available = self.policy.available_input_tokens();
        let mut visibility = self.resolve_visibility();
        let required = self.required_entries(&visibility);
        let relevance = self.focus_relevance(focus, &visibility);
        let mut clearing =
            self.clear_tool_results(&visibility, &required, relevance.as_deref(), available);
        self.select_units(
            &mut visibility,
            &required,
            &mut clearing,
            focus,
            relevance.as_deref(),
            available,
        )?;
        self.assemble_view(
            &visibility,
            clearing,
            focus,
            relevance.as_deref(),
            available,
        )
    }
}
