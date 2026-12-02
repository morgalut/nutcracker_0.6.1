//! The engine. One rule keeps it easy to follow: **every change goes through `apply(Op)`**.
//! `apply` validates, stores, then appends the op to the journal. `save`/`load` simply replay the
//! journal, so a session is always explainable as "these things happened, in this order".
mod apply;
mod build;
mod commands;
mod dto;
mod lookup;
mod read;
mod render;
mod selection;
mod session;
mod slot;
mod store;
mod text;
mod tool_pairs;

#[cfg(test)]
mod audit_tests;

pub use dto::{BatchError, SearchHit, TokenizerSpec, VersionInfo};
pub use session::SESSION_FORMAT;

use crate::error::Error;
use crate::model::{Op, Policy};
use build::memory::BuildMemory;
use slot::Slot;
use std::path::Path;
use std::sync::Arc;
use store::EntryStore;
use tool_pairs::ToolPairRegistry;

pub const MAX_ENTRIES: usize = 100_000;

pub struct ContextManager {
    policy: Policy,
    store: EntryStore,
    slots: Vec<Slot>,
    journal: Vec<Op>,
    tool_pairs: ToolPairRegistry,
    build_memory: BuildMemory,
    /// Derived, rebuilt by replaying the journal. See the `search` module.
    index: crate::search::SearchIndex,
    /// Per entry, the superseding entry *if that entry is visible in the current build* (set at the start of each
    /// build). A supersession by a quarantined or otherwise hidden entry must not demote or relabel the old one.
    eff_sup: Vec<Option<u64>>,
}

impl std::fmt::Debug for ContextManager {
    /// Shows sizes only, never content.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("ContextManager")
            .field("entries", &self.slots.len())
            .field("journal_ops", &self.journal.len())
            .finish()
    }
}

impl ContextManager {
    /// An in-memory engine. Nothing is written to disk.
    pub fn new(policy: Policy) -> Result<Self, Error> {
        Self::with_store(policy, EntryStore::new(None)?)
    }

    fn with_store(policy: Policy, store: EntryStore) -> Result<Self, Error> {
        policy.validate()?;
        Ok(Self {
            policy,
            store,
            slots: Vec::new(),
            journal: Vec::new(),
            tool_pairs: ToolPairRegistry::default(),
            build_memory: BuildMemory::default(),
            index: crate::search::SearchIndex::default(),
            eff_sup: Vec::new(),
        })
    }

    /// Create an engine with durable audit on a local Unix filesystem.
    pub fn with_audit_file(policy: Policy, path: impl AsRef<Path>) -> Result<Self, Error> {
        let mut engine = Self::new(policy)?;
        engine.store.attach_audit(Self::open_audit_file(path)?);
        Ok(engine)
    }

    fn open_audit_file(path: impl AsRef<Path>) -> Result<Arc<context_audit::AuditStore>, Error> {
        context_audit::AuditStore::open(path)
            .map(Arc::new)
            .map_err(|_| Error::Storage("could not open the audit file"))
    }

    /// Release the audit file lock. Content writes on this audited engine will fail closed.
    /// This is idempotent and has no effect on an unaudited engine.
    pub fn close_audit(&mut self) {
        self.store.close_audit();
    }

    pub fn policy(&self) -> &Policy {
        &self.policy
    }
    pub fn set_policy(&mut self, policy: Policy) -> Result<(), Error> {
        policy.validate()?;
        self.policy = policy;
        for s in &self.slots {
            s.cleared_memo.set(0);
        }
        Ok(())
    }
    pub fn len(&self) -> usize {
        self.slots.len()
    }
    pub fn is_empty(&self) -> bool {
        self.slots.is_empty()
    }
}
