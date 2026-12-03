use crate::model::Kind;
use std::collections::HashSet;

/// Tool-call and tool-result ids already in use.
#[derive(Default)]
pub(super) struct ToolPairRegistry {
    calls: HashSet<String>,
    results: HashSet<String>,
}

impl ToolPairRegistry {
    pub(super) fn is_taken(&self, kind: Kind, id: &str) -> bool {
        if kind == Kind::ToolCall {
            self.calls.contains(id)
        } else {
            self.results.contains(id)
        }
    }

    pub(super) fn register(&mut self, kind: Kind, id: &str) {
        if kind == Kind::ToolCall {
            self.calls.insert(id.to_owned());
        } else {
            self.results.insert(id.to_owned());
        }
    }
}
