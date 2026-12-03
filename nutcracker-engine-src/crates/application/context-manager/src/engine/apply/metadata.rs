use super::MAX_REASON_LEN;
use crate::engine::{ContextManager, MAX_ENTRIES};
use crate::error::Error;
use crate::model::{Kind, Trust};

impl ContextManager {
    pub(super) fn apply_quarantine(&mut self, id: u64, reason: &str) -> Result<u64, Error> {
        let idx = self.slot_index(id)?;
        if reason.trim().is_empty() || reason.len() > MAX_REASON_LEN {
            return Err(Error::InvalidEntry(
                "a quarantine reason of 1-500 characters is required",
            ));
        }
        self.slots[idx].quarantined = Some(reason.to_owned());
        Ok(id)
    }

    pub(super) fn apply_release(&mut self, id: u64) -> Result<u64, Error> {
        let idx = self.slot_index(id)?;
        self.slots[idx].quarantined = None;
        Ok(id)
    }

    pub(super) fn apply_pin(&mut self, id: u64) -> Result<u64, Error> {
        let idx = self.slot_index(id)?;
        if self.slots[idx].trust == Trust::Untrusted {
            return Err(Error::UntrustedInstruction);
        }
        if self.slots[idx].kind == Kind::Summary {
            return Err(Error::InvalidEntry("summaries cannot be pinned"));
        }
        self.slots[idx].pinned = true;
        Ok(id)
    }

    pub(super) fn apply_unpin(&mut self, id: u64) -> Result<u64, Error> {
        let idx = self.slot_index(id)?;
        self.slots[idx].pinned = false;
        Ok(id)
    }

    pub(super) fn apply_supersede(&mut self, id: u64, by: u64) -> Result<u64, Error> {
        let idx = self.slot_index(id)?;
        self.slot(by)?;
        if id == by {
            return Err(Error::InvalidEntry("an entry cannot supersede itself"));
        }
        if self.slots[idx].kind == Kind::Summary
            || self.slots[(by - 1) as usize].kind == Kind::Summary
        {
            return Err(Error::InvalidEntry(
                "summaries cannot supersede or be superseded",
            ));
        }
        // no cycles: following `by`'s chain must not lead back to `id`
        let mut cur = Some(by);
        let mut steps = 0;
        while let Some(c) = cur {
            if c == id {
                return Err(Error::InvalidEntry("supersede would create a cycle"));
            }
            cur = self.slots[(c - 1) as usize].superseded_by;
            steps += 1;
            if steps > MAX_ENTRIES {
                break;
            }
        }
        self.slots[idx].superseded_by = Some(by);
        Ok(id)
    }

    pub(super) fn apply_add_keys(&mut self, id: u64, keys: &[String]) -> Result<u64, Error> {
        let idx = self.slot_index(id)?;
        if keys.is_empty() {
            return Err(Error::InvalidEntry("add_keys needs at least one key"));
        }
        Self::check_keys(self.slots[idx].keys.len(), keys)?;
        if self.slots[idx].kind == Kind::Summary {
            return Err(Error::InvalidEntry(
                "summaries are not searchable; add keys to the originals",
            ));
        }
        self.slots[idx].keys.extend(keys.iter().cloned());
        Ok(id)
    }
}
