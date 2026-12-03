use super::{BatchError, ContextManager, TokenizerSpec};
use crate::error::Error;
use crate::model::{Kind, NewEntry, Op, Trust};
use crate::tokens::estimate_tokens;

impl ContextManager {
    /// Add many entries. If `tokenizer` is given, entries without an explicit token count are counted
    /// in parallel (all cores) before being added in order. Not atomic: on failure, the entries before
    /// the failing one stay added (reported in [`BatchError`]).
    pub fn add_many(
        &mut self,
        mut entries: Vec<NewEntry>,
        tokenizer: Option<&TokenizerSpec>,
    ) -> Result<Vec<u64>, BatchError> {
        use rayon::prelude::*;
        if let Some(spec) = tokenizer {
            crate::tokenizer::count_tokens(&spec.name, "").map_err(|error| BatchError {
                index: 0,
                added: Vec::new(),
                error,
            })?;
            entries.par_iter_mut().for_each(|e| {
                if e.tokens.is_none() {
                    if let Ok(n) = crate::tokenizer::count_tokens(&spec.name, &e.content) {
                        e.tokens = Some(spec.scaled(n));
                        e.approx = !spec.exact;
                    }
                }
            });
        }
        let mut added = Vec::with_capacity(entries.len());
        for (index, e) in entries.into_iter().enumerate() {
            match self.add(e) {
                Ok(id) => added.push(id),
                Err(error) => {
                    return Err(BatchError {
                        index,
                        added,
                        error,
                    })
                }
            }
        }
        Ok(added)
    }

    pub fn add(&mut self, e: NewEntry) -> Result<u64, Error> {
        let trust = e.trust.unwrap_or(match e.kind {
            Kind::ToolResult | Kind::Document => Trust::Untrusted,
            _ => Trust::Trusted,
        });
        let (tokens, exact) = match e.tokens {
            Some(t) => (t, true),
            None => (estimate_tokens(&e.content), false),
        };
        let exact = exact && !e.approx;
        self.apply(Op::Add {
            role: e.role,
            kind: e.kind,
            content: e.content,
            tool_name: e.tool_name,
            tool_call_id: e.tool_call_id,
            trust,
            pinned: e.pinned,
            importance: e.importance,
            tokens,
            exact,
            derived_from: e.derived_from,
            timestamp: e.timestamp,
            version_key: e.version_key,
            keys: e.keys,
        })
    }

    /// Add search keys to an entry (facts or keyphrases extracted from it, normalised names). Keys are indexed with
    /// the entry for `search` and relevance-ranked builds, and are never sent to the model. Journaled.
    pub fn add_keys(&mut self, id: u64, keys: Vec<String>) -> Result<(), Error> {
        self.apply(Op::AddKeys { id, keys }).map(|_| ())
    }

    /// Replace an entry's text with a new revision. The old revision stays retrievable.
    pub fn correct(&mut self, id: u64, content: String, tokens: Option<u64>) -> Result<(), Error> {
        let (tokens, exact) = match tokens {
            Some(t) => (t, true),
            None => (estimate_tokens(&content), false),
        };
        self.apply(Op::Correct {
            id,
            content,
            tokens,
            exact,
        })
        .map(|_| ())
    }
    /// Remove an entry (and everything derived from it) from every future view.
    pub fn quarantine(&mut self, id: u64, reason: &str) -> Result<(), Error> {
        self.apply(Op::Quarantine {
            id,
            reason: reason.to_string(),
        })
        .map(|_| ())
    }
    pub fn release(&mut self, id: u64) -> Result<(), Error> {
        self.apply(Op::Release { id }).map(|_| ())
    }
    pub fn pin(&mut self, id: u64) -> Result<(), Error> {
        self.apply(Op::Pin { id }).map(|_| ())
    }
    /// Record that entry `by` replaces entry `id` (a newer version of the same fact). `id` stays stored and may
    /// still appear, ranked down and labelled `[SUPERSEDED by entry #by]`. Replay-safe (journaled).
    pub fn supersede(&mut self, id: u64, by: u64) -> Result<(), Error> {
        self.apply(Op::Supersede { id, by }).map(|_| ())
    }
    pub fn unpin(&mut self, id: u64) -> Result<(), Error> {
        self.apply(Op::Unpin { id }).map(|_| ())
    }
    /// Replace `covers` in the view with `summary`. The originals stay stored and restorable.
    /// The summary is derived from them: if any covered entry is later quarantined, the summary
    /// is dropped too and the surviving originals come back.
    pub fn compact(
        &mut self,
        covers: Vec<u64>,
        summary: String,
        tokens: Option<u64>,
        importance: i32,
    ) -> Result<u64, Error> {
        let (tokens, exact) = match tokens {
            Some(t) => (t, true),
            None => (estimate_tokens(&summary), false),
        };
        self.apply(Op::Compact {
            covers,
            content: summary,
            tokens,
            exact,
            importance,
        })
    }
}
