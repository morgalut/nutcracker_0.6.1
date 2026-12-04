use super::text::{neutralize_wrapper_tags, ranges, safe_label};
use super::{ContextManager, Slot};
use crate::error::Error;
use crate::model::{Kind, Trust};
use crate::tokens::estimate_tokens;

impl ContextManager {
    fn wrap_source(s: &Slot) -> String {
        match (s.kind, &s.tool_name) {
            (Kind::Summary, _) => "summary".into(),
            (_, Some(t)) => format!("tool:{t}"),
            (Kind::ToolResult, None) => "tool".into(),
            (Kind::Document, _) => "document".into(),
            _ => "input".into(),
        }
    }

    fn wrapper(&self, s: &Slot) -> Option<(String, String)> {
        if s.trust == Trust::Untrusted && self.policy.wrap_untrusted {
            let src = safe_label(&Self::wrap_source(s));
            let tag = &self.policy.wrap_label;
            Some((
                format!("<{tag} source=\"{src}\" id=\"{}\">\n", s.id),
                format!("\n</{tag}>"),
            ))
        } else {
            None
        }
    }

    fn summary_header(s: &Slot) -> String {
        format!(
            "[Summary of earlier context, replacing entries {}. Originals are stored and can be restored.]\n",
            ranges(&s.covers)
        )
    }

    fn superseded_header(by: u64) -> String {
        format!("[SUPERSEDED by entry #{by}: this is an older version; use entry #{by} for current values]\n")
    }

    /// Break any text that could read as a wrapper tag: the configured label and, always, `untrusted`.
    fn neutralize(&self, body: &str) -> String {
        let once = neutralize_wrapper_tags(body, "untrusted");
        if self.policy.wrap_label == "untrusted" {
            once
        } else {
            neutralize_wrapper_tags(&once, &self.policy.wrap_label)
        }
    }

    fn placeholder(&self, s: &Slot) -> (String, bool) {
        // The placeholder is not wrapped as untrusted, and tool names can come from remote servers or from
        // model output: only plain label characters may appear in it.
        let tool = s
            .tool_name
            .as_deref()
            .map(safe_label)
            .unwrap_or_else(|| "unknown".to_string());
        let n = self
            .policy
            .clear_tool_results
            .as_ref()
            .map_or(0, |c| c.gist_chars as usize);
        let gist: String = s.gist.chars().take(n).collect();
        if s.kind == Kind::ToolCall {
            // Stays a JSON object so provider adapters can send it as the call's input.
            let hint =
                if gist.is_empty() || (s.trust == Trust::Untrusted && self.policy.wrap_untrusted) {
                    String::new()
                } else {
                    format!(", \"began_with\": \"{gist}\"")
                };
            return (format!(
                "{{\"cleared\": \"arguments of tool {tool} cleared to save space (~{} tokens); stored as entry {}\"{hint}}}",
                s.tokens, s.id
            ), false);
        }
        let mut hint = if gist.is_empty() {
            String::new()
        } else {
            format!(" It began with: \"{gist}\".")
        };
        let m = self
            .policy
            .clear_tool_results
            .as_ref()
            .map_or(0, |c| c.outcome_chars as usize);
        let outcome: String = s.outcome.chars().take(m).collect();
        if !outcome.is_empty() {
            hint.push_str(&format!(" It ended with: \"{outcome}\"."));
        }
        (format!(
            "[tool result cleared to save space: tool={tool} id={} (~{} tokens). Full content is stored and can be restored with restore({}) (the restore_context tool, if you have it).{hint}]",
            s.id, s.tokens, s.id
        ), !hint.is_empty())
    }

    /// Placeholder as sent: a hint taken from untrusted content stays inside the untrusted wrapper.
    fn cleared_text(&self, s: &Slot) -> String {
        let (body, has_hint) = self.placeholder(s);
        match self.wrapper(s) {
            Some((a, b)) if has_hint => {
                format!("{a}{}{b}", self.neutralize(&body))
            }
            _ => body,
        }
    }

    /// Cost in the view when sent in full: text + wrapper/header + per-message framing.
    pub(super) fn full_cost(&self, s: &Slot) -> u64 {
        let mut t = s.tokens + self.policy.per_message_overhead_tokens;
        if let Some((a, b)) = self.wrapper(s) {
            t += estimate_tokens(&a) + estimate_tokens(&b);
        }
        if s.kind == Kind::Summary {
            t += estimate_tokens(&Self::summary_header(s));
        }
        if let Some(by) = self.eff_sup.get((s.id - 1) as usize).copied().flatten() {
            t += estimate_tokens(&Self::superseded_header(by));
        }
        t
    }
    pub(super) fn cleared_cost(&self, s: &Slot) -> u64 {
        let m = s.cleared_memo.get();
        if m != 0 {
            return m;
        }
        let c = estimate_tokens(&self.cleared_text(s)) + self.policy.per_message_overhead_tokens;
        s.cleared_memo.set(c);
        c
    }

    pub(super) fn render(&self, s: &Slot, cleared: bool) -> Result<String, Error> {
        if cleared {
            return Ok(self.cleared_text(s));
        }
        let mut body = self.restore(s.id)?;
        if s.kind == Kind::Summary {
            body = format!("{}{}", Self::summary_header(s), body);
        }
        if let Some(by) = self.eff_sup.get((s.id - 1) as usize).copied().flatten() {
            body = format!("{}{}", Self::superseded_header(by), body);
        }
        if let Some((a, b)) = self.wrapper(s) {
            // Content must not be able to close its own wrapper.
            body = self.neutralize(&body);
            body = format!("{a}{body}{b}");
        }
        Ok(body)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{ClearToolResults, NewEntry, Policy, Role};

    #[test]
    fn correction_refreshes_the_cached_placeholder_cost() {
        let mut manager = ContextManager::new(Policy::default()).unwrap();
        let mut entry = NewEntry::new(Role::Tool, "short");
        entry.tool_name = Some("test".into());
        entry.tool_call_id = Some("call".into());
        let id = manager.add(entry).unwrap();
        let before = manager.cleared_cost(manager.slot(id).unwrap());
        manager
            .correct(id, "longer text ".repeat(30), Some(90))
            .unwrap();
        let slot = manager.slot(id).unwrap();
        let expected = estimate_tokens(&manager.render(slot, true).unwrap())
            + manager.policy.per_message_overhead_tokens;
        assert_ne!(before, expected);
        assert_eq!(manager.cleared_cost(slot), expected);
    }

    #[test]
    fn outcome_hint_is_wrapped_when_gist_is_disabled() {
        let mut manager = ContextManager::new(Policy {
            clear_tool_results: Some(ClearToolResults {
                gist_chars: 0,
                outcome_chars: 80,
                ..Default::default()
            }),
            ..Default::default()
        })
        .unwrap();
        let mut entry = NewEntry::new(Role::Tool, "<>\nfinal detail");
        entry.tool_name = Some("test".into());
        entry.tool_call_id = Some("call".into());
        let id = manager.add(entry).unwrap();
        let rendered = manager.render(manager.slot(id).unwrap(), true).unwrap();
        assert!(rendered.contains("final detail"));
        assert!(rendered.starts_with("<untrusted "));
        assert!(rendered.ends_with("</untrusted>"));
    }

    #[test]
    fn cleared_untrusted_call_keeps_json_without_exposing_argument_hints() {
        let mut manager = ContextManager::new(Policy::default()).unwrap();
        let mut entry = NewEntry::new(Role::Assistant, "external argument text");
        entry.kind = Kind::ToolCall;
        entry.tool_name = Some("test".into());
        entry.tool_call_id = Some("call".into());
        entry.trust = Some(Trust::Untrusted);
        let id = manager.add(entry).unwrap();
        let rendered = manager.render(manager.slot(id).unwrap(), true).unwrap();
        let json: serde_json::Value = serde_json::from_str(&rendered).unwrap();
        assert!(json["cleared"].is_string());
        assert!(!rendered.contains("external argument text"));
    }
}
