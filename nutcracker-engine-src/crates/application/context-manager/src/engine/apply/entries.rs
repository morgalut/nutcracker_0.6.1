use super::{GIST_MAX, OUTCOME_MAX};
use crate::engine::{store::op_digest, ContextManager, Slot, MAX_ENTRIES};
use crate::error::Error;
use crate::model::{Kind, Role, Trust, MAX_ENTRY_TOKENS};
use std::collections::HashSet;

pub(super) struct AddEntry<'a> {
    pub(super) role: Role,
    pub(super) kind: Kind,
    pub(super) content: &'a str,
    pub(super) tool_name: Option<&'a str>,
    pub(super) tool_call_id: Option<&'a str>,
    pub(super) trust: Trust,
    pub(super) pinned: bool,
    pub(super) importance: i32,
    pub(super) tokens: u64,
    pub(super) exact: bool,
    pub(super) derived_from: &'a [u64],
    pub(super) timestamp: Option<i64>,
    pub(super) version_key: Option<&'a str>,
    pub(super) keys: &'a [String],
}

impl ContextManager {
    fn check_entry_tokens(tokens: u64) -> Result<(), Error> {
        if tokens > MAX_ENTRY_TOKENS {
            return Err(Error::InvalidEntry("tokens exceeds MAX_ENTRY_TOKENS"));
        }
        Ok(())
    }

    pub(super) fn apply_add(&mut self, entry: AddEntry<'_>) -> Result<u64, Error> {
        let AddEntry {
            role,
            kind,
            content,
            tool_name,
            tool_call_id,
            mut trust,
            pinned,
            importance,
            tokens,
            exact,
            derived_from,
            timestamp,
            version_key,
            keys,
        } = entry;
        Self::check_content(content)?;
        Self::check_entry_tokens(tokens)?;
        Self::check_keys(0, keys)?;
        if let Some(vk) = version_key {
            if vk.is_empty() || vk.len() > 256 || vk.chars().any(char::is_control) {
                return Err(Error::InvalidEntry(
                    "version_key must be 1-256 printable characters",
                ));
            }
        }
        if self.slots.len() >= MAX_ENTRIES {
            return Err(Error::Storage("session entry limit (100000) reached"));
        }
        let ok = matches!(
            (role, kind),
            (Role::System, Kind::Message)
                | (Role::User, Kind::Message)
                | (Role::User, Kind::Document)
                | (Role::Assistant, Kind::Message)
                | (Role::Assistant, Kind::ToolCall)
                | (Role::Tool, Kind::ToolResult)
        );
        if !ok {
            return Err(Error::InvalidEntry(
                "unsupported role/kind combination (tool results use role=tool, tool calls use role=assistant)",
            ));
        }
        match kind {
            Kind::ToolCall if tool_name.is_none() || tool_call_id.is_none() => {
                return Err(Error::InvalidEntry(
                    "a tool call needs tool_name and tool_call_id",
                ))
            }
            Kind::ToolResult if tool_call_id.is_none() => {
                return Err(Error::InvalidEntry("a tool result needs tool_call_id"))
            }
            Kind::ToolCall | Kind::ToolResult => {}
            _ if tool_call_id.is_some() || tool_name.is_some() => {
                return Err(Error::InvalidEntry(
                    "tool_name/tool_call_id only apply to tool calls and tool results",
                ))
            }
            _ => {}
        }
        for n in tool_name.iter().chain(tool_call_id.iter()) {
            if n.is_empty() || n.len() > 256 || n.chars().any(char::is_control) {
                return Err(Error::InvalidEntry(
                    "tool names and ids must be 1-256 printable characters",
                ));
            }
        }
        let mut seen = HashSet::new();
        for src in derived_from {
            if self.slot(*src)?.trust == Trust::Untrusted {
                trust = Trust::Untrusted;
            }
            if !seen.insert(*src) {
                return Err(Error::InvalidEntry("derived_from contains a duplicate"));
            }
        }
        if (pinned || role == Role::System) && trust == Trust::Untrusted {
            return Err(Error::UntrustedInstruction);
        }
        if tool_call_id
            .as_ref()
            .is_some_and(|cid| self.tool_pairs.is_taken(kind, cid))
        {
            return Err(Error::DuplicateToolCallId);
        }
        let id = self.slots.len() as u64 + 1;
        let digest = context_domain::version::payload_digest(content.as_bytes()).to_hex();
        let (item_id, version_id) =
            self.store
                .insert(id, content, &op_digest("add", self.journal.len(), &digest))?;
        if let Some(cid) = tool_call_id {
            self.tool_pairs.register(kind, cid);
        }
        self.slots.push(Slot {
            id,
            item_id,
            version_id,
            revision: 1,
            role,
            kind,
            trust,
            pinned,
            importance,
            tokens,
            exact,
            tool_name: tool_name.map(str::to_owned),
            tool_call_id: tool_call_id.map(str::to_owned),
            derived_from: derived_from.to_vec(),
            covers: Vec::new(),
            quarantined: None,
            superseded_by: None,
            eff_time: timestamp.or_else(|| self.slots.last().and_then(|p| p.eff_time)),
            version_key: version_key.map(str::to_owned),
            keys: keys.to_vec(),
            digest,
            repetitive: crate::redundancy::looks_repetitive(content),
            opaque: crate::redundancy::looks_opaque(content),
            gist: crate::redundancy::gist(content, GIST_MAX),
            outcome: crate::redundancy::outcome(content, OUTCOME_MAX),
            cleared_memo: std::cell::Cell::new(0),
            order_key: id,
        });
        if let Some(vk) = version_key {
            // knowledge update: the newest earlier entry with the same key (not already replaced) is superseded
            let last = self.slots.len() - 1;
            if let Some(prev) = self.slots[..last].iter_mut().rev().find(|p| {
                p.version_key.as_deref() == Some(vk)
                    && p.superseded_by.is_none()
                    && p.kind != Kind::Summary
            }) {
                prev.superseded_by = Some(id);
            }
        }
        Ok(id)
    }

    pub(super) fn apply_correct(
        &mut self,
        id: u64,
        content: &str,
        tokens: u64,
        exact: bool,
    ) -> Result<u64, Error> {
        Self::check_content(content)?;
        Self::check_entry_tokens(tokens)?;
        let idx = self.slot_index(id)?;
        let (new_version, digest) =
            self.store
                .correct(&self.slots[idx], content, self.journal.len())?;
        let s = &mut self.slots[idx];
        s.version_id = new_version;
        s.revision += 1;
        s.tokens = tokens;
        s.exact = exact;
        s.digest = digest;
        s.repetitive = crate::redundancy::looks_repetitive(content);
        s.opaque = crate::redundancy::looks_opaque(content);
        s.cleared_memo.set(0);
        s.gist = crate::redundancy::gist(content, GIST_MAX);
        s.outcome = crate::redundancy::outcome(content, OUTCOME_MAX);
        Ok(id)
    }

    pub(super) fn apply_compact(
        &mut self,
        covers: &[u64],
        content: &str,
        tokens: u64,
        exact: bool,
        importance: i32,
    ) -> Result<u64, Error> {
        Self::check_content(content)?;
        Self::check_entry_tokens(tokens)?;
        if self.slots.len() >= MAX_ENTRIES {
            return Err(Error::Storage("session entry limit (100000) reached"));
        }
        if covers.is_empty() {
            return Err(Error::InvalidEntry(
                "compact needs at least one entry to cover",
            ));
        }
        let mut seen = HashSet::new();
        let mut untrusted = false;
        let mut order_key = u64::MAX;
        let already: HashSet<u64> = self
            .slots
            .iter()
            .filter(|o| o.kind == Kind::Summary)
            .flat_map(|o| o.covers.iter().copied())
            .collect();
        for c in covers {
            let s = self.slot(*c)?;
            if !seen.insert(*c) {
                return Err(Error::InvalidEntry("covers contains a duplicate"));
            }
            if s.pinned {
                return Err(Error::InvalidEntry(
                    "pinned entries cannot be summarized; unpin them first",
                ));
            }
            if already.contains(c) {
                return Err(Error::AlreadyCovered(*c));
            }
            untrusted |= s.trust == Trust::Untrusted;
            order_key = order_key.min(s.order_key);
        }
        let trust = if untrusted {
            Trust::Untrusted
        } else {
            Trust::Trusted
        };
        let id = self.slots.len() as u64 + 1;
        let digest = context_domain::version::payload_digest(content.as_bytes()).to_hex();
        let (item_id, version_id) = self.store.insert(
            id,
            content,
            &op_digest("compact", self.journal.len(), &digest),
        )?;
        self.slots.push(Slot {
            id,
            item_id,
            version_id,
            revision: 1,
            role: Role::User,
            kind: Kind::Summary,
            trust,
            pinned: false,
            importance,
            tokens,
            exact,
            tool_name: None,
            tool_call_id: None,
            derived_from: covers.to_vec(),
            covers: covers.to_vec(),
            quarantined: None,
            superseded_by: None,
            eff_time: covers
                .iter()
                .filter_map(|c| self.slots[(*c - 1) as usize].eff_time)
                .min(),
            version_key: None,
            keys: Vec::new(),
            digest,
            repetitive: crate::redundancy::looks_repetitive(content),
            opaque: crate::redundancy::looks_opaque(content),
            gist: crate::redundancy::gist(content, GIST_MAX),
            outcome: crate::redundancy::outcome(content, OUTCOME_MAX),
            cleared_memo: std::cell::Cell::new(0),
            order_key,
        });
        Ok(id)
    }
}
