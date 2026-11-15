use crate::{
    digest::{ContentDigest, DigestBuilder},
    errors::DomainError,
    ids::{ContextItemId, ContextVersionId},
};

/// Maximum payload size accepted for a single version.
pub const MAX_PAYLOAD_BYTES: usize = 1024 * 1024;

/// Digest of payload content only (domain `version.content`), so identical content
/// has an identical digest regardless of item or revision.
pub fn payload_digest(payload: &[u8]) -> ContentDigest {
    DigestBuilder::new("version.content")
        .field(payload)
        .finish()
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ContextVersion {
    id: ContextVersionId,
    item_id: ContextItemId,
    revision: u64,
    predecessor_id: Option<ContextVersionId>,
    payload: Vec<u8>,
    digest: ContentDigest,
}
impl ContextVersion {
    pub fn try_new(
        id: ContextVersionId,
        item_id: ContextItemId,
        revision: u64,
        predecessor_id: Option<ContextVersionId>,
        payload: Vec<u8>,
    ) -> Result<Self, DomainError> {
        if revision == 0 || (revision == 1) != predecessor_id.is_none() {
            return Err(DomainError::InvalidTransition);
        }
        if payload.is_empty() || payload.len() > MAX_PAYLOAD_BYTES {
            return Err(DomainError::InvalidContent);
        }
        let digest = payload_digest(&payload);
        Ok(Self {
            id,
            item_id,
            revision,
            predecessor_id,
            payload,
            digest,
        })
    }
    pub fn id(&self) -> ContextVersionId {
        self.id
    }
    pub fn item_id(&self) -> ContextItemId {
        self.item_id
    }
    pub fn revision(&self) -> u64 {
        self.revision
    }
    pub fn predecessor_id(&self) -> Option<ContextVersionId> {
        self.predecessor_id
    }
    pub fn payload(&self) -> &[u8] {
        &self.payload
    }
}
impl ContextVersion {
    pub fn digest(&self) -> ContentDigest {
        self.digest
    }
    /// Recomputes the payload digest; detects in-memory or storage corruption.
    pub fn verify_integrity(&self) -> Result<(), DomainError> {
        if payload_digest(&self.payload) == self.digest {
            Ok(())
        } else {
            Err(DomainError::IntegrityViolation)
        }
    }
}
