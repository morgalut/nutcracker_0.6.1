mod entries;
mod metadata;

use super::ContextManager;
use crate::error::Error;
use crate::model::Op;
use context_domain::version::MAX_PAYLOAD_BYTES;
use entries::AddEntry;

const MAX_REASON_LEN: usize = 500;
const MAX_KEYS: usize = 64;
const MAX_KEY_BYTES: usize = 2000;

/// Longest hints stored per entry; the policy chooses how much of them a placeholder shows.
const GIST_MAX: usize = 160;
const OUTCOME_MAX: usize = 480;

impl ContextManager {
    fn check_keys(existing: usize, keys: &[String]) -> Result<(), Error> {
        if existing + keys.len() > MAX_KEYS {
            return Err(Error::InvalidEntry("at most 64 search keys per entry"));
        }
        for k in keys {
            if k.trim().is_empty() || k.len() > MAX_KEY_BYTES {
                return Err(Error::InvalidEntry(
                    "search keys must be 1-2000 bytes of text",
                ));
            }
        }
        Ok(())
    }

    fn index_text(content: &str, keys: &[String]) -> String {
        if keys.is_empty() {
            content.to_string()
        } else {
            format!("{content}\n{}", keys.join("\n"))
        }
    }

    fn check_content(content: &str) -> Result<(), Error> {
        if content.trim().is_empty() {
            return Err(Error::EmptyContent);
        }
        if content.len() > MAX_PAYLOAD_BYTES {
            return Err(Error::ContentTooLarge {
                size: content.len(),
                limit: MAX_PAYLOAD_BYTES,
            });
        }
        Ok(())
    }

    /// The single place where state changes.
    pub(super) fn apply(&mut self, op: Op) -> Result<u64, Error> {
        let result = match &op {
            Op::Add {
                role,
                kind,
                content,
                tool_name,
                tool_call_id,
                trust,
                pinned,
                importance,
                tokens,
                exact,
                derived_from,
                timestamp,
                version_key,
                keys,
            } => self.apply_add(AddEntry {
                role: *role,
                kind: *kind,
                content,
                tool_name: tool_name.as_deref(),
                tool_call_id: tool_call_id.as_deref(),
                trust: *trust,
                pinned: *pinned,
                importance: *importance,
                tokens: *tokens,
                exact: *exact,
                derived_from,
                timestamp: *timestamp,
                version_key: version_key.as_deref(),
                keys,
            }),
            Op::Correct {
                id,
                content,
                tokens,
                exact,
            } => self.apply_correct(*id, content, *tokens, *exact),
            Op::Quarantine { id, reason } => self.apply_quarantine(*id, reason),
            Op::Release { id } => self.apply_release(*id),
            Op::Pin { id } => self.apply_pin(*id),
            Op::Unpin { id } => self.apply_unpin(*id),
            Op::Supersede { id, by } => self.apply_supersede(*id, *by),
            Op::AddKeys { id, keys } => self.apply_add_keys(*id, keys),
            Op::Compact {
                covers,
                content,
                tokens,
                exact,
                importance,
            } => self.apply_compact(covers, content, *tokens, *exact, *importance),
        }?;
        match &op {
            Op::Add { content, keys, .. } => self
                .index
                .index((result - 1) as u32, &Self::index_text(content, keys)),
            Op::Correct { id, content, .. } => {
                let keys = self.slots[(*id - 1) as usize].keys.clone();
                self.index
                    .index((*id - 1) as u32, &Self::index_text(content, &keys))
            }
            Op::AddKeys { id, .. } => {
                let s = &self.slots[(*id - 1) as usize];
                let text = Self::index_text(&self.restore(*id)?, &s.keys);
                self.index.index((*id - 1) as u32, &text);
            }
            _ => {}
        }
        self.journal.push(op);
        Ok(result)
    }
}
