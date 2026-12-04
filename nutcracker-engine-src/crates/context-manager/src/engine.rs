//! The engine. One rule keeps it easy to follow: **every change goes through `apply(Op)`**.
//! `apply` validates, stores, then appends the op to the journal. `save`/`load` simply replay the
//! journal, so a session is always explainable as "these things happened, in this order".
use crate::error::Error;
use crate::model::*;
use crate::tokens::estimate_tokens;
use crate::view::*;
use context_application::ports::{
    ContextReadRepository, IdempotencyOutcome, RepoError, UnitOfWork,
};
use context_assembly::{plan, AssemblyError, AssemblyPolicy, Candidate};
use context_domain::{
    digest::DigestBuilder,
    events::ContextEvent,
    head::ContextHead,
    ids::{ContextEventId, ContextItemId, ContextVersionId, TenantId},
    item::ContextItem,
    scope::{Actor, ContextScope, PrincipalKind},
    version::{ContextVersion, MAX_PAYLOAD_BYTES},
};
use context_memory::MemoryRepository;
use rustc_hash::{FxHashMap, FxHashSet};
use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::sync::Arc;

pub const MAX_ENTRIES: usize = 100_000;
pub const SESSION_FORMAT: &str = "context-engine.session.v1";
const MAX_REASON_LEN: usize = 500;
const MAX_KEYS: usize = 64;
const MAX_KEY_BYTES: usize = 2000;

/// Longest hint stored per entry; the policy chooses how much of it a placeholder shows.
const GIST_MAX: usize = 160;
const OUTCOME_MAX: usize = 480;

/// Metadata for one entry. The text itself lives in the immutable store, not here.
#[derive(Clone, Debug)]
struct Slot {
    id: u64,
    item_id: ContextItemId,
    version_id: ContextVersionId,
    revision: u64,
    role: Role,
    kind: Kind,
    trust: Trust,
    pinned: bool,
    importance: i32,
    tokens: u64,
    exact: bool,
    tool_name: Option<String>,
    tool_call_id: Option<String>,
    derived_from: Vec<u64>,
    covers: Vec<u64>,
    quarantined: Option<String>,
    /// A later entry that replaces this one (`supersede`, or a later entry with the same `version_key`).
    superseded_by: Option<u64>,
    /// Effective time: the entry's own timestamp, else the nearest earlier dated entry's (journal keeps the own one).
    eff_time: Option<i64>,
    version_key: Option<String>,
    /// Extra search keys: indexed, never rendered.
    keys: Vec<String>,
    digest: String,
    repetitive: bool,
    opaque: bool,
    /// Safe first-line hint (see `redundancy::gist`), used in cleared placeholders.
    gist: String,
    /// Safe "how it ended" hint (see `redundancy::outcome`), used in cleared result placeholders.
    outcome: String,
    /// Position in the conversation. Equals `id`, except a summary takes its first covered entry's.
    order_key: u64,
    /// Memo of `cleared_cost` (0 = not computed). Everything it depends on is fixed per slot except the policy,
    /// which resets it in `set_policy`. Recomputing it for every cleared entry on every build dominated `build()`.
    cleared_memo: std::cell::Cell<u64>,
}

/// One ranked result of [`ContextManager::search`].
#[derive(Debug, Clone, serde::Serialize)]
pub struct SearchHit {
    pub id: u64,
    pub kind: Kind,
    pub role: Role,
    pub tool_name: Option<String>,
    pub score: f64,
    /// Which rankers found it, with the rank in each (`keywords#1`, `cosine#2`, `graph:62%`).
    pub channels: Vec<String>,
    pub snippet: String,
}

/// Tokenizer used by [`ContextManager::add_many`].
#[derive(Debug, Clone, PartialEq)]
pub struct TokenizerSpec {
    pub name: String,
    /// Multiplier applied to the count (over-count to cover a different vendor's tokenizer).
    pub scale: f64,
    /// False when the count is only an approximation for the target model.
    pub exact: bool,
}
impl TokenizerSpec {
    pub fn exact(name: &str) -> Self {
        Self {
            name: name.into(),
            scale: 1.0,
            exact: true,
        }
    }
    fn scaled(&self, n: u64) -> u64 {
        if (self.scale - 1.0).abs() < f64::EPSILON {
            n
        } else {
            (n as f64 * self.scale).ceil() as u64
        }
    }
}

/// Failure of [`ContextManager::add_many`]: entries before `index` were added and are kept.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BatchError {
    pub index: usize,
    pub added: Vec<u64>,
    pub error: Error,
}

/// Version history entry returned by [`ContextManager::versions`].
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize)]
pub struct VersionInfo {
    pub revision: u64,
    pub digest: String,
}

pub struct ContextManager {
    policy: Policy,
    repo: MemoryRepository,
    actor: Actor,
    scope: ContextScope,
    slots: Vec<Slot>,
    journal: Vec<Op>,
    /// Tool results already replaced by a placeholder. Once in, never out (keeps the prompt prefix stable).
    cleared: FxHashSet<u64>,
    /// (tool-call ids, tool-result ids) in use, to reject duplicates.
    call_ids: HashSet<String>,
    result_ids: HashSet<String>,
    /// Per-message digests of the previous build, for the cache-prefix report.
    last_build: Vec<([u8; 32], u64)>,
    /// Derived, rebuilt by replaying the journal. See `search.rs`.
    index: crate::search::SearchIndex,
    /// Per entry, the superseding entry *if that entry is visible in the current build* (set at the start of each
    /// build). A supersession by a quarantined or otherwise hidden entry must not demote or relabel the old one.
    eff_sup: Vec<Option<u64>>,
}

fn map_repo(e: RepoError) -> Error {
    match e {
        RepoError::AuditUnavailable | RepoError::AuditRejected => Error::AuditUnavailable,
        RepoError::Integrity => Error::Integrity,
        RepoError::Conflict => Error::Storage("revision conflict"),
        RepoError::NotFound => Error::Storage("not found"),
        RepoError::AccessDenied => Error::Storage("access denied"),
        RepoError::Closed => Error::Storage("transaction closed"),
    }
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
        Self::with_repo(policy, MemoryRepository::new())
    }

    /// Like [`new`](Self::new), and every content change is also recorded in a durable,
    /// tamper-evident audit file. If the file cannot be written, the change is refused.
    pub fn with_audit_file(policy: Policy, path: impl AsRef<Path>) -> Result<Self, Error> {
        let store = context_audit::AuditStore::open(path)
            .map_err(|_| Error::Storage("could not open the audit file"))?;
        Self::with_repo(
            policy,
            MemoryRepository::new().with_audit_sink(Arc::new(store)),
        )
    }

    fn with_repo(policy: Policy, repo: MemoryRepository) -> Result<Self, Error> {
        policy.validate()?;
        let tenant = TenantId::new();
        // The engine is the only caller of the store and acts as its own service principal.
        // This identity is never exposed through any public API.
        let actor = Actor::from_trusted_boundary("engine", PrincipalKind::Service, tenant)
            .map_err(|_| Error::Storage("actor"))?;
        let scope = ContextScope::try_new(tenant, "local", "session", "default", None)
            .map_err(|_| Error::Storage("scope"))?;
        Ok(Self {
            policy,
            repo,
            actor,
            scope,
            slots: Vec::new(),
            journal: Vec::new(),
            cleared: FxHashSet::default(),
            call_ids: HashSet::new(),
            result_ids: HashSet::new(),
            last_build: Vec::new(),
            index: crate::search::SearchIndex::default(),
            eff_sup: Vec::new(),
        })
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

    // ---------------------------------------------------------------- reading

    fn slot(&self, id: u64) -> Result<&Slot, Error> {
        id.checked_sub(1)
            .and_then(|i| self.slots.get(i as usize))
            .ok_or(Error::UnknownEntry(id))
    }
    fn slot_index(&self, id: u64) -> Result<usize, Error> {
        self.slot(id)?;
        Ok((id - 1) as usize)
    }

    fn info(&self, s: &Slot) -> EntryInfo {
        EntryInfo {
            id: s.id,
            role: s.role,
            kind: s.kind,
            trust: s.trust,
            pinned: s.pinned,
            importance: s.importance,
            tokens: s.tokens,
            exact_tokens: s.exact,
            tool_name: s.tool_name.clone(),
            tool_call_id: s.tool_call_id.clone(),
            revisions: s.revision,
            quarantined: s.quarantined.clone(),
            derived_from: s.derived_from.clone(),
            covers: s.covers.clone(),
            superseded_by: s.superseded_by,
            timestamp: s.eff_time,
            version_key: s.version_key.clone(),
            keys: s.keys.len(),
            content_digest: s.digest.clone(),
            repetitive: s.repetitive,
            opaque: s.opaque,
        }
    }
    pub fn get(&self, id: u64) -> Result<EntryInfo, Error> {
        Ok(self.info(self.slot(id)?))
    }
    pub fn entries(&self) -> Vec<EntryInfo> {
        self.slots.iter().map(|s| self.info(s)).collect()
    }
    /// The journal as one line per change. Never contains content.
    pub fn history(&self) -> Vec<String> {
        self.journal.iter().map(Op::describe).collect()
    }

    /// The stored text of an entry, exactly as added (or last corrected), verified against its digest.
    /// This works for every entry, including cleared, summarized, quarantined and over-budget ones.
    pub fn restore(&self, id: u64) -> Result<String, Error> {
        let s = self.slot(id)?;
        let (_, v) = self
            .repo
            .read_current(&self.actor, s.item_id)
            .map_err(map_repo)?
            .ok_or(Error::Integrity)?;
        v.verify_integrity().map_err(|_| Error::Integrity)?;
        if v.digest().to_hex() != s.digest {
            return Err(Error::Integrity);
        }
        String::from_utf8(v.payload().to_vec()).map_err(|_| Error::Integrity)
    }

    /// Every stored revision of an entry, oldest first.
    pub fn versions(&self, id: u64) -> Result<Vec<VersionInfo>, Error> {
        let s = self.slot(id)?;
        let vs = self
            .repo
            .list_versions(&self.actor, s.item_id)
            .map_err(map_repo)?;
        Ok(vs
            .iter()
            .map(|v| VersionInfo {
                revision: v.revision(),
                digest: v.digest().to_hex(),
            })
            .collect())
    }

    /// Text of one specific earlier revision (1 = original).
    pub fn restore_revision(&self, id: u64, revision: u64) -> Result<String, Error> {
        let s = self.slot(id)?;
        let vs = self
            .repo
            .list_versions(&self.actor, s.item_id)
            .map_err(map_repo)?;
        let v = vs
            .iter()
            .find(|v| v.revision() == revision)
            .ok_or(Error::UnknownEntry(id))?;
        v.verify_integrity().map_err(|_| Error::Integrity)?;
        String::from_utf8(v.payload().to_vec()).map_err(|_| Error::Integrity)
    }

    // ---------------------------------------------------------------- changing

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
        let trust = match e.trust {
            Some(t) => t,
            None => self.default_trust(&e)?,
        };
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

    fn default_trust(&self, e: &NewEntry) -> Result<Trust, Error> {
        let mut t = match e.kind {
            Kind::ToolResult | Kind::Document => Trust::Untrusted,
            _ => Trust::Trusted,
        };
        for src in &e.derived_from {
            if self.slot(*src)?.trust == Trust::Untrusted {
                t = Trust::Untrusted;
            }
        }
        Ok(t)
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

    /// Idempotency request digest: the operation kind, its sequence number and the content digest.
    /// (Hashing the content once for storage is enough; re-serializing the whole op doubled the cost.)
    fn op_digest(&self, kind: &str, payload_digest: &str) -> String {
        DigestBuilder::new("context.op")
            .field(kind.as_bytes())
            .u64(self.journal.len() as u64)
            .field(payload_digest.as_bytes())
            .finish()
            .to_hex()
    }

    /// Store a brand-new entry (item + first version + head + audit event) atomically.
    fn store_new(
        &self,
        id: u64,
        content: &str,
        key_digest: &str,
    ) -> Result<(ContextItemId, ContextVersionId), Error> {
        let item_id = ContextItemId::new();
        let version_id = ContextVersionId::new();
        let mut tx = self.repo.begin(&self.actor).map_err(map_repo)?;
        let item = ContextItem::try_new(item_id, self.scope.clone(), "entry")
            .map_err(|_| Error::Storage("item"))?;
        let version =
            ContextVersion::try_new(version_id, item_id, 1, None, content.as_bytes().to_vec())
                .map_err(|_| Error::Storage("version"))?;
        let head =
            ContextHead::try_new(item_id, version_id, 1).map_err(|_| Error::Storage("head"))?;
        tx.insert_item(item).map_err(map_repo)?;
        tx.insert_version(version).map_err(map_repo)?;
        tx.compare_and_swap_head(item_id, None, head)
            .map_err(map_repo)?;
        tx.append_audit_event(ContextEvent::new(ContextEventId::new(), item_id, "create"))
            .map_err(map_repo)?;
        match tx
            .reserve_idempotency_key(&format!("add-{id}"), key_digest)
            .map_err(map_repo)?
        {
            IdempotencyOutcome::Reserved => {}
            IdempotencyOutcome::Replay(_) => return Err(Error::Storage("duplicate key")),
        }
        tx.commit().map_err(map_repo)?;
        Ok((item_id, version_id))
    }

    /// The single place where state changes.
    fn apply(&mut self, op: Op) -> Result<u64, Error> {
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
            } => {
                Self::check_content(content)?;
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
                if (*pinned || *role == Role::System) && *trust == Trust::Untrusted {
                    return Err(Error::UntrustedInstruction);
                }
                let mut seen = HashSet::new();
                for src in derived_from {
                    self.slot(*src)?;
                    if !seen.insert(*src) {
                        return Err(Error::InvalidEntry("derived_from contains a duplicate"));
                    }
                }
                if let Some(cid) = tool_call_id {
                    let set = if *kind == Kind::ToolCall {
                        &self.call_ids
                    } else {
                        &self.result_ids
                    };
                    if set.contains(cid) {
                        return Err(Error::DuplicateToolCallId);
                    }
                }
                let id = self.slots.len() as u64 + 1;
                let digest = context_domain::version::payload_digest(content.as_bytes()).to_hex();
                let (item_id, version_id) =
                    self.store_new(id, content, &self.op_digest("add", &digest))?;
                if let Some(cid) = tool_call_id {
                    if *kind == Kind::ToolCall {
                        self.call_ids.insert(cid.clone());
                    } else {
                        self.result_ids.insert(cid.clone());
                    }
                }
                self.slots.push(Slot {
                    id,
                    item_id,
                    version_id,
                    revision: 1,
                    role: *role,
                    kind: *kind,
                    trust: *trust,
                    pinned: *pinned,
                    importance: *importance,
                    tokens: *tokens,
                    exact: *exact,
                    tool_name: tool_name.clone(),
                    tool_call_id: tool_call_id.clone(),
                    derived_from: derived_from.clone(),
                    covers: Vec::new(),
                    quarantined: None,
                    superseded_by: None,
                    eff_time: timestamp.or_else(|| self.slots.last().and_then(|p| p.eff_time)),
                    version_key: version_key.clone(),
                    keys: keys.clone(),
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
                        p.version_key.as_deref() == Some(vk.as_str())
                            && p.superseded_by.is_none()
                            && p.kind != Kind::Summary
                    }) {
                        prev.superseded_by = Some(id);
                    }
                }
                id
            }
            Op::Correct {
                id,
                content,
                tokens,
                exact,
            } => {
                Self::check_content(content)?;
                let idx = self.slot_index(*id)?;
                let (item_id, prior, rev) = {
                    let s = &self.slots[idx];
                    (s.item_id, s.version_id, s.revision)
                };
                let new_version = ContextVersionId::new();
                let mut tx = self.repo.begin(&self.actor).map_err(map_repo)?;
                let version = ContextVersion::try_new(
                    new_version,
                    item_id,
                    rev + 1,
                    Some(prior),
                    content.as_bytes().to_vec(),
                )
                .map_err(|_| Error::Storage("version"))?;
                tx.insert_version(version).map_err(map_repo)?;
                tx.compare_and_swap_head(
                    item_id,
                    Some(rev),
                    ContextHead::try_new(item_id, new_version, rev + 1)
                        .map_err(|_| Error::Storage("head"))?,
                )
                .map_err(map_repo)?;
                tx.append_audit_event(ContextEvent::new(ContextEventId::new(), item_id, "correct"))
                    .map_err(map_repo)?;
                let key = format!("correct-{}", self.journal.len());
                let new_digest =
                    context_domain::version::payload_digest(content.as_bytes()).to_hex();
                tx.reserve_idempotency_key(&key, &self.op_digest("correct", &new_digest))
                    .map_err(map_repo)?;
                tx.commit().map_err(map_repo)?;
                let s = &mut self.slots[idx];
                s.version_id = new_version;
                s.revision = rev + 1;
                s.tokens = *tokens;
                s.exact = *exact;
                s.digest = context_domain::version::payload_digest(content.as_bytes()).to_hex();
                s.repetitive = crate::redundancy::looks_repetitive(content);
                s.opaque = crate::redundancy::looks_opaque(content);
                s.gist = crate::redundancy::gist(content, GIST_MAX);
                s.outcome = crate::redundancy::outcome(content, OUTCOME_MAX);
                *id
            }
            Op::Quarantine { id, reason } => {
                let idx = self.slot_index(*id)?;
                if reason.trim().is_empty() || reason.len() > MAX_REASON_LEN {
                    return Err(Error::InvalidEntry(
                        "a quarantine reason of 1-500 characters is required",
                    ));
                }
                self.slots[idx].quarantined = Some(reason.clone());
                *id
            }
            Op::Release { id } => {
                let idx = self.slot_index(*id)?;
                self.slots[idx].quarantined = None;
                *id
            }
            Op::Pin { id } => {
                let idx = self.slot_index(*id)?;
                if self.slots[idx].trust == Trust::Untrusted {
                    return Err(Error::UntrustedInstruction);
                }
                if self.slots[idx].kind == Kind::Summary {
                    return Err(Error::InvalidEntry("summaries cannot be pinned"));
                }
                self.slots[idx].pinned = true;
                *id
            }
            Op::Unpin { id } => {
                let idx = self.slot_index(*id)?;
                self.slots[idx].pinned = false;
                *id
            }
            Op::Supersede { id, by } => {
                let idx = self.slot_index(*id)?;
                self.slot(*by)?;
                if id == by {
                    return Err(Error::InvalidEntry("an entry cannot supersede itself"));
                }
                if self.slots[idx].kind == Kind::Summary
                    || self.slots[(*by - 1) as usize].kind == Kind::Summary
                {
                    return Err(Error::InvalidEntry(
                        "summaries cannot supersede or be superseded",
                    ));
                }
                // no cycles: following `by`'s chain must not lead back to `id`
                let mut cur = Some(*by);
                let mut steps = 0;
                while let Some(c) = cur {
                    if c == *id {
                        return Err(Error::InvalidEntry("supersede would create a cycle"));
                    }
                    cur = self.slots[(c - 1) as usize].superseded_by;
                    steps += 1;
                    if steps > MAX_ENTRIES {
                        break;
                    }
                }
                self.slots[idx].superseded_by = Some(*by);
                *id
            }
            Op::AddKeys { id, keys } => {
                let idx = self.slot_index(*id)?;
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
                *id
            }
            Op::Compact {
                covers,
                content,
                tokens,
                exact,
                importance,
            } => {
                Self::check_content(content)?;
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
                let (item_id, version_id) =
                    self.store_new(id, content, &self.op_digest("compact", &digest))?;
                self.slots.push(Slot {
                    id,
                    item_id,
                    version_id,
                    revision: 1,
                    role: Role::User,
                    kind: Kind::Summary,
                    trust,
                    pinned: false,
                    importance: *importance,
                    tokens: *tokens,
                    exact: *exact,
                    tool_name: None,
                    tool_call_id: None,
                    derived_from: covers.clone(),
                    covers: covers.clone(),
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
                id
            }
        };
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

    // ---------------------------------------------------------------- search

    /// Find stored entries by meaning-ish keywords, without knowing the exact text: ranked keyword match,
    /// cosine similarity and a connection graph, fused. Looks inside cleared, summarized and over-budget entries.
    /// Quarantined entries, anything derived from them, and summaries are never returned.
    pub fn search(&self, query: &str, limit: usize) -> Vec<SearchHit> {
        self.search_with(query, limit, 15, None)
    }

    /// Store embedding vectors (one per chunk of text) for an entry, from the caller's embedder. Optional: without
    /// any, search is keywords + cosine + graph. The first vector fixes the dimension; mismatches are rejected.
    pub fn set_vectors(&mut self, id: u64, vectors: &[Vec<f32>]) -> Result<(), Error> {
        self.slot(id)?;
        self.index
            .set_vectors((id - 1) as u32, vectors)
            .map_err(Error::InvalidEntry)
    }

    /// Number of entries that have at least one stored vector.
    pub fn vector_count(&self) -> usize {
        self.index.vector_docs()
    }

    /// Like [`search`](Self::search), with rankers chosen by bitmask (1 keywords, 2 cosine, 4 graph, 8 dense vectors). For ablations.
    pub fn search_with(
        &self,
        query: &str,
        limit: usize,
        channels: u8,
        query_vector: Option<&[f32]>,
    ) -> Vec<SearchHit> {
        let mut tainted: FxHashSet<u64> = FxHashSet::default();
        for s in &self.slots {
            if s.quarantined.is_some() || s.derived_from.iter().any(|d| tainted.contains(d)) {
                tainted.insert(s.id);
            }
        }
        let mut by_cid: FxHashMap<&str, Vec<u32>> = FxHashMap::default();
        for (i, s) in self.slots.iter().enumerate() {
            if let Some(c) = &s.tool_call_id {
                by_cid.entry(c.as_str()).or_default().push(i as u32);
            }
        }
        struct L<'a> {
            slots: &'a [Slot],
            tainted: &'a FxHashSet<u64>,
            by_cid: &'a FxHashMap<&'a str, Vec<u32>>,
        }
        impl crate::search::Links for L<'_> {
            fn searchable(&self, doc: u32) -> bool {
                self.slots
                    .get(doc as usize)
                    .map(|s| s.kind != Kind::Summary && !self.tainted.contains(&s.id))
                    .unwrap_or(false)
            }
            fn neighbours(&self, doc: u32) -> Vec<(u32, f64)> {
                let mut out = Vec::new();
                let Some(s) = self.slots.get(doc as usize) else {
                    return out;
                };
                if let Some(c) = &s.tool_call_id {
                    for &o in self.by_cid.get(c.as_str()).into_iter().flatten() {
                        if o != doc {
                            out.push((o, 1.0));
                        }
                    }
                }
                for d in s.derived_from.iter().chain(s.covers.iter()) {
                    out.push(((*d - 1) as u32, 0.8));
                }
                if doc > 0 {
                    out.push((doc - 1, 0.15));
                }
                if (doc as usize) + 1 < self.slots.len() {
                    out.push((doc + 1, 0.15));
                }
                out
            }
        }
        let links = L {
            slots: &self.slots,
            tainted: &tainted,
            by_cid: &by_cid,
        };
        let limit = limit.clamp(1, 50);
        self.index
            .search(
                query,
                limit,
                &links,
                if channels & 15 == 0 { 15 } else { channels },
                query_vector,
            )
            .into_iter()
            .filter_map(|h| {
                let s = self.slots.get(h.doc as usize)?;
                let text = self.restore(s.id).ok()?;
                Some(SearchHit {
                    id: s.id,
                    kind: s.kind,
                    role: s.role,
                    tool_name: s.tool_name.clone(),
                    score: h.score,
                    channels: h
                        .channels
                        .iter()
                        .map(|(n, r)| {
                            if *n == "graph" {
                                format!("graph:{r}%")
                            } else {
                                format!("{n}#{r}")
                            }
                        })
                        .collect(),
                    snippet: crate::search::snippet(&text, &h.matched, 160),
                })
            })
            .collect()
    }

    /// (indexed entries, distinct terms, approximate bytes) of the search index.
    pub fn search_stats(&self) -> (usize, usize, usize) {
        self.index.stats()
    }

    // ---------------------------------------------------------------- save / load

    /// The whole session as JSON: the policy and the journal. Contains the text of every entry.
    pub fn save(&self) -> Result<String, Error> {
        #[derive(serde::Serialize)]
        struct Out<'a> {
            format: &'static str,
            policy: &'a Policy,
            ops: &'a [Op],
            /// SHA-256 of the serialized ops: detects a truncated, edited or bit-flipped file on load.
            checksum: String,
        }
        let checksum = Self::ops_checksum(&self.journal)?;
        serde_json::to_string(&Out {
            format: SESSION_FORMAT,
            policy: &self.policy,
            ops: &self.journal,
            checksum,
        })
        .map_err(|_| Error::Storage("could not serialize the session"))
    }

    fn ops_checksum(ops: &[Op]) -> Result<String, Error> {
        let bytes = serde_json::to_vec(ops)
            .map_err(|_| Error::Storage("could not serialize the session"))?;
        Ok(context_domain::version::payload_digest(&bytes).to_hex())
    }

    /// Rebuild an engine by replaying a saved journal. Every op is re-validated.
    pub fn load(json: &str) -> Result<Self, Error> {
        #[derive(serde::Deserialize)]
        struct In {
            format: String,
            policy: Policy,
            ops: Vec<Op>,
            /// Absent in files saved before checksums existed; those still load.
            #[serde(default)]
            checksum: Option<String>,
        }
        let parsed: In =
            serde_json::from_str(json).map_err(|e| Error::BadSession(e.to_string()))?;
        if parsed.format != SESSION_FORMAT {
            return Err(Error::BadSession(format!(
                "unknown format {:?}",
                parsed.format
            )));
        }
        if let Some(want) = &parsed.checksum {
            if &Self::ops_checksum(&parsed.ops)? != want {
                return Err(Error::BadSession(
                    "checksum mismatch: the session file was modified, truncated or corrupted"
                        .into(),
                ));
            }
        }
        let mut m = Self::new(parsed.policy)?;
        for (i, op) in parsed.ops.into_iter().enumerate() {
            m.apply(op).map_err(|e| {
                Error::BadSession(format!("operation {i} was rejected ({})", e.code()))
            })?;
        }
        Ok(m)
    }

    // ---------------------------------------------------------------- build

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

    fn placeholder(&self, s: &Slot) -> String {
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
            let hint = if gist.is_empty() {
                String::new()
            } else {
                format!(", \"began_with\": \"{gist}\"")
            };
            return format!(
                "{{\"cleared\": \"arguments of tool {tool} cleared to save space (~{} tokens); stored as entry {}\"{hint}}}",
                s.tokens, s.id
            );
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
        format!(
            "[tool result cleared to save space: tool={tool} id={} (~{} tokens). Full content is stored and can be restored with restore({}) (the restore_context tool, if you have it).{hint}]",
            s.id, s.tokens, s.id
        )
    }

    /// Placeholder as sent: a hint taken from untrusted content stays inside the untrusted wrapper.
    fn cleared_text(&self, s: &Slot) -> String {
        let body = self.placeholder(s);
        match self.wrapper(s) {
            Some((a, b)) if !s.gist.is_empty() && s.kind != Kind::ToolCall => {
                format!("{a}{}{b}", self.neutralize(&body))
            }
            _ => body,
        }
    }

    /// Cost in the view when sent in full: text + wrapper/header + per-message framing.
    fn full_cost(&self, s: &Slot) -> u64 {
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
    fn cleared_cost(&self, s: &Slot) -> u64 {
        let m = s.cleared_memo.get();
        if m != 0 {
            return m;
        }
        let c = estimate_tokens(&self.cleared_text(s)) + self.policy.per_message_overhead_tokens;
        s.cleared_memo.set(c);
        c
    }

    fn render(&self, s: &Slot, cleared: bool) -> Result<String, Error> {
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

    /// Build the view to send to the model. Takes `&mut self` because clearing is sticky
    /// (once a result is cleared it stays cleared) and the cache-prefix report compares with the
    /// previous build.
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

    pub fn build(&mut self) -> Result<View, Error> {
        self.build_with(None)
    }

    /// Like [`build`](Self::build), but ranks what competes for the budget by relevance to `focus` (the agent's task
    /// and current step) instead of recency alone, clears the least relevant tool results first, ranks superseded
    /// entries down, and (with `min_relevance > 0`) leaves out entries that do not bear on the task at all.
    /// Pinned and required-recent entries are unaffected. Explicit `importance` still outranks relevance.
    pub fn build_with(&mut self, focus: Option<&Focus>) -> Result<View, Error> {
        let available = self.policy.available_input_tokens();
        let overhead = self.policy.per_message_overhead_tokens;
        let n = self.slots.len();

        // 1. Taint: quarantined, or derived from something tainted. Sources always have lower ids.
        let mut taint: FxHashMap<u64, ExclusionReason> = FxHashMap::default();
        for s in &self.slots {
            if let Some(r) = &s.quarantined {
                taint.insert(s.id, ExclusionReason::Quarantined { reason: r.clone() });
            } else if let Some(src) = s.derived_from.iter().find(|d| taint.contains_key(d)) {
                let root = match taint.get(src) {
                    Some(ExclusionReason::DerivedFromQuarantined { source }) => *source,
                    _ => *src,
                };
                taint.insert(
                    s.id,
                    ExclusionReason::DerivedFromQuarantined { source: root },
                );
            }
        }

        // 2. Summaries that survived taint hide what they cover.
        let mut covered_by: FxHashMap<u64, u64> = FxHashMap::default();
        for s in &self.slots {
            if s.kind == Kind::Summary && !taint.contains_key(&s.id) {
                for c in &s.covers {
                    covered_by.insert(*c, s.id);
                }
            }
        }

        // 3. Visibility, then the tool-pair rule.
        let mut reason: FxHashMap<u64, ExclusionReason> = FxHashMap::default();
        for s in &self.slots {
            if let Some(r) = taint.get(&s.id) {
                reason.insert(s.id, r.clone());
            } else if let Some(sum) = covered_by.get(&s.id) {
                reason.insert(s.id, ExclusionReason::CoveredBySummary { summary: *sum });
            }
        }
        if self.policy.dedupe_documents {
            let mut first: HashMap<&str, u64> = HashMap::new();
            for s in &self.slots {
                if s.kind != Kind::Document || s.pinned || reason.contains_key(&s.id) {
                    continue;
                }
                match first.get(s.digest.as_str()) {
                    Some(of) => {
                        reason.insert(s.id, ExclusionReason::Duplicate { of: *of });
                    }
                    None => {
                        first.insert(&s.digest, s.id);
                    }
                }
            }
        }
        let mut calls: FxHashMap<&str, u64> = FxHashMap::default();
        let mut results: FxHashMap<&str, u64> = FxHashMap::default();
        for s in &self.slots {
            if let Some(cid) = &s.tool_call_id {
                match s.kind {
                    Kind::ToolCall => calls.insert(cid, s.id),
                    Kind::ToolResult => results.insert(cid, s.id),
                    _ => None,
                };
            }
        }
        let mut orphaned: Vec<(u64, u64)> = Vec::new();
        for (cid, call) in &calls {
            if let Some(res) = results.get(cid) {
                match (reason.contains_key(call), reason.contains_key(res)) {
                    (true, false) => orphaned.push((*res, *call)),
                    (false, true) => orphaned.push((*call, *res)),
                    _ => {}
                }
            }
        }
        for (id, partner) in orphaned {
            reason.insert(id, ExclusionReason::OrphanedToolPair { partner });
        }
        let visible: Vec<u64> = self
            .slots
            .iter()
            .filter(|s| !reason.contains_key(&s.id))
            .map(|s| s.id)
            .collect();
        let vis_set: FxHashSet<u64> = visible.iter().copied().collect();
        // A supersession only counts while the superseding entry is itself visible: if the newer record is
        // quarantined, covered or a duplicate, the older one is the best we have and must not be labelled stale.
        self.eff_sup = self
            .slots
            .iter()
            .map(|s| s.superseded_by.filter(|by| vis_set.contains(by)))
            .collect();

        // 4. Required entries: pinned, plus the newest `keep_recent` (a call/result pair stays together).
        let mut ordered: Vec<u64> = visible.clone();
        ordered.sort_by_key(|id| (self.slots[(*id - 1) as usize].order_key, *id));
        // partner of every entry, resolved once (0 = none): the hot loops below must not hash strings
        let mut partner: Vec<u64> = vec![0; n];
        for (cid, call) in &calls {
            if let Some(res) = results.get(cid) {
                if vis_set.contains(call) && vis_set.contains(res) {
                    partner[(*call - 1) as usize] = *res;
                    partner[(*res - 1) as usize] = *call;
                }
            }
        }
        let partner_of = |id: u64| -> Option<u64> {
            match partner[(id - 1) as usize] {
                0 => None,
                p => Some(p),
            }
        };
        let mut required: FxHashSet<u64> = FxHashSet::default();
        for id in &visible {
            if self.slots[(*id - 1) as usize].pinned {
                required.insert(*id);
            }
        }
        let non_pinned: Vec<u64> = ordered
            .iter()
            .copied()
            .filter(|id| !self.slots[(*id - 1) as usize].pinned)
            .collect();
        let mut recent_tokens = 0_u64;
        for (k, id) in non_pinned
            .iter()
            .rev()
            .take(self.policy.keep_recent)
            .enumerate()
        {
            let s = &self.slots[(*id - 1) as usize];
            let c = self.full_cost(s)
                + partner_of(*id).map_or(0, |p| self.full_cost(&self.slots[(p - 1) as usize]));
            if let Some(cap) = self.policy.keep_recent_max_tokens {
                if k > 0 && recent_tokens + c > cap {
                    break; // the newest entry is always kept; older "recent" ones compete normally
                }
            }
            recent_tokens += c;
            required.insert(*id);
        }
        for id in required.clone() {
            if let Some(p) = partner_of(id) {
                required.insert(p);
            }
        }

        // 4b. Relevance to the focus (only with build_with(Some(focus))). Per entry, in [0, 1].
        let rel: Option<Vec<f64>> = focus.map(|f| {
            let eligible = |d: u32| -> bool {
                let i = d as usize;
                i < n && vis_set.contains(&(d as u64 + 1)) && !self.slots[i].pinned
            };
            // An empty task means: the pinned user entries (the task the developer pinned).
            let task_text = if f.task.trim().is_empty() {
                self.slots
                    .iter()
                    .filter(|s| s.pinned && s.role == Role::User && vis_set.contains(&s.id))
                    .filter_map(|s| self.restore(s.id).ok())
                    .collect::<Vec<_>>()
                    .join("\n")
            } else {
                f.task.clone()
            };
            let scores = self.index.relevance(
                &task_text,
                &f.query,
                f.query_weight.unwrap_or(0.6),
                2,
                0.7,
                &eligible,
            );
            let mut v = vec![0.0_f64; n];
            for (d, sc) in scores {
                v[d as usize] = sc;
            }
            // a call and its result share their best score
            for i in 0..n {
                let p = partner[i];
                if p != 0 {
                    let m = v[i].max(v[(p - 1) as usize]);
                    v[i] = m;
                }
            }
            for (x, sup) in v.iter_mut().zip(&self.eff_sup) {
                if sup.is_some() {
                    *x *= 0.15;
                }
            }
            if let Some([lo, hi]) = f.time_range {
                for (i, s) in self.slots.iter().enumerate() {
                    if let Some(t) = s.eff_time {
                        if t < lo || t > hi {
                            v[i] *= 0.1;
                        }
                    }
                }
            }
            v
        });

        // 5. Sticky tool-result clearing.
        let mut cleared_now: FxHashSet<u64> = self
            .cleared
            .iter()
            .copied()
            .filter(|id| vis_set.contains(id) && !required.contains(id))
            .collect();
        let cost_of = |this: &Self, id: u64, cleared: &FxHashSet<u64>| -> u64 {
            let s = &this.slots[(id - 1) as usize];
            if cleared.contains(&id) {
                this.cleared_cost(s)
            } else {
                this.full_cost(s)
            }
        };
        let mut clearing = ClearingOutcome::Disabled;
        if let Some(cfg) = self.policy.clear_tool_results.clone() {
            let total: u64 = visible
                .iter()
                .map(|id| cost_of(self, *id, &cleared_now))
                .sum();
            let trigger = cfg.trigger_tokens.unwrap_or(available);
            clearing = ClearingOutcome::NotNeeded;
            if total > trigger {
                let mut tool_results: Vec<u64> = ordered
                    .iter()
                    .copied()
                    .filter(|id| self.slots[(*id - 1) as usize].kind == Kind::ToolResult)
                    .collect();
                let protected: FxHashSet<u64> = tool_results
                    .iter()
                    .rev()
                    .take(cfg.keep_last)
                    .copied()
                    .collect();
                if let Some(r) = &rel {
                    // with a focus, the least relevant results are cleared first (ties: oldest first)
                    tool_results.sort_by(|a, b| {
                        r[(*a - 1) as usize]
                            .partial_cmp(&r[(*b - 1) as usize])
                            .unwrap_or(std::cmp::Ordering::Equal)
                            .then(a.cmp(b))
                    });
                }
                let mut would = Vec::new();
                let mut saved = 0_u64;
                let goal = trigger / 100 * u64::from(cfg.clear_down_to_percent.min(100));
                for id in &tool_results {
                    if saved > 0 && total.saturating_sub(saved) <= goal {
                        break; // enough: keep the newer results in full
                    }
                    let s = &self.slots[(*id - 1) as usize];
                    if protected.contains(id)
                        || required.contains(id)
                        || cleared_now.contains(id)
                        || s.tool_name
                            .as_ref()
                            .is_some_and(|t| cfg.exclude_tools.contains(t))
                    {
                        continue;
                    }
                    let (full, small) = (self.full_cost(s), self.cleared_cost(s));
                    if small < full {
                        saved += full - small;
                        would.push(*id);
                    }
                    // The call that produced this result: its arguments are cleared with it.
                    if cfg.clear_inputs {
                        if let Some(p) = partner_of(*id) {
                            let c = &self.slots[(p - 1) as usize];
                            if c.kind == Kind::ToolCall
                                && !required.contains(&p)
                                && !cleared_now.contains(&p)
                                && self.cleared_cost(c) < self.full_cost(c)
                            {
                                saved += self.full_cost(c) - self.cleared_cost(c);
                                would.push(p);
                            }
                        }
                    }
                }
                if !would.is_empty() && saved >= cfg.clear_at_least_tokens {
                    clearing = ClearingOutcome::Applied {
                        count: would.len(),
                        tokens_saved: saved,
                    };
                    for id in would {
                        cleared_now.insert(id);
                        self.cleared.insert(id);
                    }
                } else if !would.is_empty() {
                    clearing = ClearingOutcome::SkippedBelowMinimum { would_save: saved };
                }
            }
        }

        // 6. Units (a call and its result travel together), required check, then the planner.
        let mut unit_of: FxHashMap<u64, usize> = FxHashMap::default();
        let mut units: Vec<Vec<u64>> = Vec::new();
        for id in &ordered {
            if unit_of.contains_key(id) {
                continue;
            }
            let mut members = vec![*id];
            if let Some(p) = partner_of(*id) {
                if !unit_of.contains_key(&p) {
                    members.push(p);
                }
            }
            members.sort_by_key(|m| (self.slots[(*m - 1) as usize].order_key, *m));
            for m in &members {
                unit_of.insert(*m, units.len());
            }
            units.push(members);
        }
        let unit_required: Vec<bool> = units
            .iter()
            .map(|u| u.iter().any(|id| required.contains(id)))
            .collect();
        let required_sum = |this: &Self, cleared: &FxHashSet<u64>| -> u64 {
            units
                .iter()
                .zip(&unit_required)
                .filter(|(_, r)| **r)
                .map(|(u, _)| u.iter().map(|id| cost_of(this, *id, cleared)).sum::<u64>())
                .sum()
        };
        let mut required_tokens = required_sum(self, &cleared_now);
        if required_tokens > available && self.policy.clear_tool_results.is_some() {
            // Degrade instead of failing: shorten the largest *unpinned* required tool results/arguments for this
            // build only. System, pinned and user text are never touched; if that is not enough, fail as before.
            let mut options: Vec<(u64, u64)> = Vec::new(); // (saving, id)
            for id in &required {
                let s = &self.slots[(*id - 1) as usize];
                if s.pinned
                    || cleared_now.contains(id)
                    || !matches!(s.kind, Kind::ToolResult | Kind::ToolCall)
                {
                    continue;
                }
                let (full, small) = (self.full_cost(s), self.cleared_cost(s));
                if small < full {
                    options.push((full - small, *id));
                }
            }
            options.sort_by(|a, b| b.0.cmp(&a.0).then(b.1.cmp(&a.1)));
            let mut count = 0;
            let before = required_tokens;
            for (_, id) in options {
                if required_tokens <= available {
                    break;
                }
                cleared_now.insert(id);
                count += 1;
                required_tokens = required_sum(self, &cleared_now);
            }
            if required_tokens <= available {
                clearing = ClearingOutcome::Degraded {
                    count,
                    tokens_saved: before - required_tokens,
                };
            }
        }
        let unit_cost = |this: &Self, u: &[u64]| -> u64 {
            u.iter().map(|id| cost_of(this, *id, &cleared_now)).sum()
        };
        if required_tokens > available {
            return Err(Error::BudgetExceeded {
                required_tokens,
                available_tokens: available,
            });
        }
        let mut cands = Vec::with_capacity(units.len());
        let mut cand_unit: Vec<usize> = Vec::with_capacity(units.len());
        let mut by_version: FxHashMap<ContextVersionId, usize> = FxHashMap::default();
        let mean_cost = if units.is_empty() {
            1.0
        } else {
            (units.iter().map(|u| unit_cost(self, u)).sum::<u64>() as f64 / units.len() as f64)
                .max(1.0)
        };
        let n_units = units.len();
        for (i, u) in units.iter().enumerate() {
            let unit_rel = rel.as_ref().map(|r| {
                let direct = u
                    .iter()
                    .map(|id| r[(*id - 1) as usize])
                    .fold(0.0_f64, f64::max);
                // small recency prior keeps the conversation coherent among equally (ir)relevant units
                direct + 0.05 * (-((n_units - 1 - i) as f64) / 12.0).exp()
            });
            if let (Some(f), Some(r)) = (focus, unit_rel) {
                let out_of_time = f.time_strict
                    && f.time_range.is_some_and(|[lo, hi]| {
                        u.iter().all(|id| {
                            self.slots[(*id - 1) as usize]
                                .eff_time
                                .is_some_and(|t| t < lo || t > hi)
                        })
                    });
                if !unit_required[i]
                    && (out_of_time || (f.min_relevance > 0.0 && r < f.min_relevance))
                {
                    for id in u {
                        reason.insert(*id, ExclusionReason::NotRelevant);
                    }
                    continue;
                }
            }
            let lead = &self.slots[(u[0] - 1) as usize];
            let has_summary = u
                .iter()
                .any(|id| self.slots[(*id - 1) as usize].kind == Kind::Summary);
            let imp = u
                .iter()
                .map(|id| self.slots[(*id - 1) as usize].importance)
                .max()
                .unwrap_or(0);
            let priority = match unit_rel {
                None => {
                    i64::from(imp) * 1_000_000_000
                        + if has_summary { 500_000_000 } else { 0 }
                        + lead.order_key as i64
                }
                Some(r) => {
                    // value per token: rel / (cost / mean cost)^0.6, quantised; order_key breaks ties
                    let density = r / (unit_cost(self, u) as f64 / mean_cost).max(1e-6).powf(0.6);
                    let q = (density * 10_000.0).round().clamp(0.0, 9_999_999.0) as i64;
                    i64::from(imp.clamp(-1000, 1000)) * 1_000_000_000_000_000
                        + if has_summary { 100_000_000_000_000 } else { 0 }
                        + q * 10_000_000
                        + (lead.order_key as i64).min(9_999_999)
                }
            };
            by_version.insert(lead.version_id, cands.len());
            cand_unit.push(i);
            cands.push(Candidate {
                item_id: lead.item_id,
                version_id: lead.version_id,
                token_estimate: unit_cost(self, u),
                required: unit_required[i],
                priority,
                requires: vec![],
            });
        }
        let chosen_units: FxHashSet<usize> = if can_select_fast(&cands, &self.policy) {
            // Same result as `plan()` for candidates without dependencies, without its per-candidate allocation,
            // hashing and cycle checks (see the differential test `fast_selection_matches_the_planner`).
            select_independent(&cands, available)
        } else {
            let manifest = plan(
                &cands,
                &AssemblyPolicy {
                    policy_version: "ctxkeep-view-v1".into(),
                    tokenizer_version: "estimate-v1".into(),
                    max_input_tokens: self.policy.max_input_tokens,
                    reserved_output_tokens: self.policy.reserved_output_tokens,
                    framing_margin_tokens: 0,
                },
            )
            .map_err(|e| match e {
                AssemblyError::InsufficientContextBudget => Error::BudgetExceeded {
                    required_tokens,
                    available_tokens: available,
                },
                _ => Error::Storage("planner rejected the candidates"),
            })?;
            manifest
                .selected
                .iter()
                .filter_map(|v| by_version.get(v).copied())
                .collect()
        };
        let chosen_units: FxHashSet<usize> = chosen_units.iter().map(|c| cand_unit[*c]).collect();
        for (i, u) in units.iter().enumerate() {
            if !chosen_units.contains(&i) && !u.iter().any(|id| reason.contains_key(id)) {
                for id in u {
                    reason.insert(*id, ExclusionReason::Budget);
                }
            }
        }

        // 7. Output order: pinned first, then conversation order.
        let mut included: Vec<u64> = ordered
            .iter()
            .copied()
            .filter(|id| !reason.contains_key(id))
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
            let is_cleared = cleared_now.contains(id);
            let content = self.render(s, is_cleared)?;
            let tokens = cost_of(self, *id, &cleared_now);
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
        let (reused_prefix_items, reused_prefix_tokens) = digests
            .iter()
            .zip(&self.last_build)
            .take_while(|(a, b)| a.0 == b.0)
            .fold((0_usize, 0_u64), |(n, t), (a, _)| (n + 1, t + a.1));
        self.last_build = digests;

        let mut excluded = Vec::new();
        for s in &self.slots {
            if let Some(r) = reason.get(&s.id) {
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
        if available > 0 && in_view * 100 / available >= 90 {
            warnings.push(format!(
                "The view uses {}% of the available budget.",
                in_view * 100 / available
            ));
        }
        if let ClearingOutcome::SkippedBelowMinimum { would_save } = &clearing {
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
        let orphans = reason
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
            entries_total: n,
            entries_in_view: items.len(),
            entries_excluded: excluded.len(),
            reused_prefix_tokens,
            reused_prefix_items,
            clearing,
            estimate_only,
            view_digest: view_hash.finish().to_hex(),
            warnings,
            focus: None,
        };
        let mut report = report;
        if let (Some(f), Some(r)) = (focus, rel.as_ref()) {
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
}

/// "#1-#4, #7" style list used in summary headers. Capped so a huge compaction stays short.
fn ranges(ids: &[u64]) -> String {
    let mut v = ids.to_vec();
    v.sort_unstable();
    let mut parts: Vec<String> = Vec::new();
    let mut i = 0;
    while i < v.len() {
        let mut j = i;
        while j + 1 < v.len() && v[j + 1] == v[j] + 1 {
            j += 1;
        }
        parts.push(if j == i {
            format!("#{}", v[i])
        } else {
            format!("#{}-#{}", v[i], v[j])
        });
        i = j + 1;
    }
    if parts.len() > 12 {
        let extra = parts.len() - 12;
        parts.truncate(12);
        parts.push(format!("and {extra} more ranges"));
    }
    parts.join(", ")
}

/// Break any text that a model could read as our `<untrusted ...>` wrapper tag: `<untrusted`, `</untrusted`,
/// in any letter case and with optional whitespace after `<` and `/` (`</ UnTrusted >`). A backslash is inserted
/// after the `<`; nothing else changes, and the original stays restorable byte for byte.
fn neutralize_wrapper_tags(body: &str, word: &str) -> String {
    let tag = word.as_bytes();
    let b = body.as_bytes();
    let mut out = String::with_capacity(body.len() + 8);
    let mut last = 0;
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'<' {
            let mut j = i + 1;
            while j < b.len() && (b[j] as char).is_ascii_whitespace() {
                j += 1;
            }
            if j < b.len() && b[j] == b'/' {
                j += 1;
                while j < b.len() && (b[j] as char).is_ascii_whitespace() {
                    j += 1;
                }
            }
            if b.len() - j >= tag.len() && b[j..j + tag.len()].eq_ignore_ascii_case(tag) {
                out.push_str(&body[last..=i]);
                out.push('\\');
                last = i + 1;
            }
        }
        i += 1;
    }
    out.push_str(&body[last..]);
    out
}

/// Keep only characters that cannot change the meaning of surrounding markup or prose.
fn safe_label(s: &str) -> String {
    s.chars()
        .filter(|c| c.is_ascii_alphanumeric() || matches!(c, ':' | '_' | '-' | '.'))
        .collect()
}

/// The fast path is exact only for dependency-free candidates with non-zero cost, a sane budget and a candidate
/// count the planner itself would accept; anything else goes through `plan()` so its validation still applies.
fn can_select_fast(cands: &[Candidate], policy: &Policy) -> bool {
    policy.max_input_tokens > 0
        && policy.reserved_output_tokens <= policy.max_input_tokens
        && cands.len() <= 100_000
        && cands
            .iter()
            .all(|c| c.token_estimate > 0 && c.requires.is_empty())
}

/// `plan()` restricted to candidates without dependencies: required ones first, then the rest by priority
/// (descending, ties by version id ascending), each taken if it still fits.
fn select_independent(cands: &[Candidate], available: u64) -> FxHashSet<usize> {
    let mut chosen: FxHashSet<usize> = FxHashSet::default();
    let mut used = 0_u64;
    for (i, c) in cands.iter().enumerate() {
        if c.required {
            used = used.saturating_add(c.token_estimate);
            chosen.insert(i);
        }
    }
    let mut order: Vec<usize> = (0..cands.len()).filter(|i| !chosen.contains(i)).collect();
    order.sort_by(|a, b| {
        cands[*b]
            .priority
            .cmp(&cands[*a].priority)
            .then_with(|| cands[*a].version_id.cmp(&cands[*b].version_id))
    });
    for i in order {
        let next = used.saturating_add(cands[i].token_estimate);
        if next <= available {
            used = next;
            chosen.insert(i);
        }
    }
    chosen
}

#[cfg(test)]
mod fast_plan_tests {
    use super::*;
    use context_domain::ids::{ContextItemId, ContextVersionId};

    #[test]
    fn fast_selection_matches_the_planner() {
        let mut state = 0x9E3779B97F4A7C15_u64;
        let mut rnd = move |m: u64| {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            state % m
        };
        let mut compared = 0;
        for case in 0..600 {
            let n = 1 + rnd(80) as usize;
            let cands: Vec<Candidate> = (0..n)
                .map(|_| Candidate {
                    item_id: ContextItemId::new(),
                    version_id: ContextVersionId::new(),
                    token_estimate: 1 + rnd(60),
                    required: rnd(9) == 0,
                    priority: rnd(5) as i64 - 2, // few distinct values: many ties
                    requires: vec![],
                })
                .collect();
            let req: u64 = cands
                .iter()
                .filter(|c| c.required)
                .map(|c| c.token_estimate)
                .sum();
            let budget = req + rnd(400);
            let manifest = plan(
                &cands,
                &AssemblyPolicy {
                    policy_version: "t".into(),
                    tokenizer_version: "t".into(),
                    max_input_tokens: budget + 10,
                    reserved_output_tokens: 10,
                    framing_margin_tokens: 0,
                },
            )
            .unwrap_or_else(|e| panic!("case {case}: {e:?}"));
            let want: FxHashSet<ContextVersionId> = manifest.selected.iter().copied().collect();
            let got: FxHashSet<ContextVersionId> = select_independent(&cands, budget)
                .into_iter()
                .map(|i| cands[i].version_id)
                .collect();
            assert_eq!(got, want, "case {case}");
            compared += 1;
        }
        assert_eq!(compared, 600);
    }
}
