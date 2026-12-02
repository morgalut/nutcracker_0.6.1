use super::{ContextManager, EntryStore};
use crate::error::Error;
use crate::model::{Op, Policy};
use context_domain::{digest::DigestBuilder, ids::TenantId};
use std::path::Path;

pub const SESSION_FORMAT: &str = "context-engine.session.v1";

impl ContextManager {
    /// The whole session as JSON: the policy and the journal. Contains the text of every entry.
    pub fn save(&self) -> Result<String, Error> {
        #[derive(serde::Serialize)]
        struct Out<'a> {
            format: &'static str,
            policy: &'a Policy,
            #[serde(skip_serializing_if = "Option::is_none")]
            tenant_id: Option<TenantId>,
            ops: &'a [Op],
            /// SHA-256 of the serialized ops: detects a truncated, edited or bit-flipped file on load.
            checksum: String,
        }
        let tenant_id = self.store.saved_tenant();
        let checksum = Self::ops_checksum(&self.journal, tenant_id)?;
        serde_json::to_string(&Out {
            format: SESSION_FORMAT,
            policy: &self.policy,
            tenant_id,
            ops: &self.journal,
            checksum,
        })
        .map_err(|_| Error::Storage("could not serialize the session"))
    }

    fn ops_checksum(ops: &[Op], tenant_id: Option<TenantId>) -> Result<String, Error> {
        let bytes = serde_json::to_vec(ops)
            .map_err(|_| Error::Storage("could not serialize the session"))?;
        Ok(match tenant_id {
            Some(tenant) => DigestBuilder::new("context.session")
                .field(tenant.as_uuid().as_bytes())
                .field(&bytes)
                .finish(),
            None => context_domain::version::payload_digest(&bytes),
        }
        .to_hex())
    }

    /// Rebuild an engine by replaying a saved journal. Every op is re-validated.
    pub fn load(json: &str) -> Result<Self, Error> {
        Self::load_session(json, None)
    }

    /// Replay and validate the journal, then record the load and audit subsequent content writes.
    /// Audit configuration is not saved. Pass the audit path on every load.
    pub fn load_with_audit_file(json: &str, path: impl AsRef<Path>) -> Result<Self, Error> {
        Self::load_session(json, Some(path.as_ref()))
    }

    fn load_session(json: &str, audit_path: Option<&Path>) -> Result<Self, Error> {
        #[derive(serde::Deserialize)]
        struct In {
            format: String,
            policy: Policy,
            tenant_id: Option<TenantId>,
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
        let verified = parsed.checksum.is_some();
        if parsed.tenant_id.is_some() && !verified {
            return Err(Error::BadSession(
                "tenant identity requires a checksum".into(),
            ));
        }
        let checksum = if verified || audit_path.is_some() {
            Self::ops_checksum(&parsed.ops, parsed.tenant_id)?
        } else {
            String::new()
        };
        if parsed.checksum.is_some_and(|want| want != checksum) {
            return Err(Error::BadSession(
                "checksum mismatch: the session file was modified, truncated or corrupted".into(),
            ));
        }
        let mut m =
            Self::with_store(parsed.policy, EntryStore::new(parsed.tenant_id)?).map_err(|e| {
                if audit_path.is_some() {
                    Error::BadSession(e.to_string())
                } else {
                    e
                }
            })?;
        for (i, op) in parsed.ops.into_iter().enumerate() {
            m.apply(op).map_err(|e| {
                Error::BadSession(format!("operation {i} was rejected ({})", e.code()))
            })?;
        }
        if let Some(path) = audit_path {
            let sink = Self::open_audit_file(path)?;
            m.store
                .audit_session_load(sink, checksum, m.journal.len(), verified)?;
        }
        Ok(m)
    }
}
