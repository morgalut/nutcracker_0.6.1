use super::{ContextManager, Slot, VersionInfo};
use crate::error::Error;
use crate::model::{EntryInfo, Op};

impl ContextManager {
    pub(super) fn slot(&self, id: u64) -> Result<&Slot, Error> {
        id.checked_sub(1)
            .and_then(|i| self.slots.get(i as usize))
            .ok_or(Error::UnknownEntry(id))
    }
    pub(super) fn slot_index(&self, id: u64) -> Result<usize, Error> {
        self.slot(id)?;
        Ok((id - 1) as usize)
    }

    pub fn get(&self, id: u64) -> Result<EntryInfo, Error> {
        Ok(self.slot(id)?.info())
    }
    pub fn entries(&self) -> Vec<EntryInfo> {
        self.slots.iter().map(Slot::info).collect()
    }
    /// The journal as one line per change. Never contains content.
    pub fn history(&self) -> Vec<String> {
        self.journal.iter().map(Op::describe).collect()
    }

    /// The stored text of an entry, exactly as added (or last corrected), verified against its digest.
    /// This works for every entry, including cleared, summarized, quarantined and over-budget ones.
    pub fn restore(&self, id: u64) -> Result<String, Error> {
        self.store.restore(self.slot(id)?)
    }

    /// Every stored revision of an entry, oldest first.
    pub fn versions(&self, id: u64) -> Result<Vec<VersionInfo>, Error> {
        self.store.versions(self.slot(id)?)
    }

    /// Text of one specific earlier revision (1 = original).
    pub fn restore_revision(&self, id: u64, revision: u64) -> Result<String, Error> {
        self.store.restore_revision(self.slot(id)?, revision)
    }

    /// Locate a literal substring in stored revisions. Each match is (entry ID, revision, current).
    pub fn locate(&self, needle: &str) -> Result<Vec<(u64, u64, bool)>, Error> {
        let mut hits = Vec::new();
        for entry in self.entries() {
            for revision in 1..=entry.revisions {
                if self.restore_revision(entry.id, revision)?.contains(needle) {
                    hits.push((entry.id, revision, revision == entry.revisions));
                }
            }
        }
        Ok(hits)
    }
}
