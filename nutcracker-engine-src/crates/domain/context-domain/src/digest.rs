//! Frozen binary digest profile `ctxeng.digest.v1`.
//!
//! Layout hashed with SHA-256:
//! `"ctxeng.digest.v1" 0x00 | u64be(len(domain)) domain | { u64be(len(field)) field }*`
//!
//! Every field is length-prefixed, so field boundaries are unambiguous. The `domain`
//! string separates digests of different object kinds so identical bytes never collide
//! across kinds. This profile covers byte payloads and manifests that exist today.
//! JSON canonicalization (for `json` content parts) is a separate, still-unfrozen profile.
use crate::errors::DomainError;
use sha2::{Digest, Sha256};
use std::fmt;

const PROFILE: &[u8] = b"ctxeng.digest.v1\0";

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
pub struct ContentDigest([u8; 32]);

impl ContentDigest {
    pub fn as_bytes(&self) -> &[u8; 32] {
        &self.0
    }
    pub fn to_hex(&self) -> String {
        self.0.iter().map(|b| format!("{b:02x}")).collect()
    }
    pub fn from_hex(value: &str) -> Result<Self, DomainError> {
        if value.len() != 64 || !value.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(DomainError::IntegrityViolation);
        }
        let mut out = [0_u8; 32];
        for (i, byte) in out.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&value[i * 2..i * 2 + 2], 16)
                .map_err(|_| DomainError::IntegrityViolation)?;
        }
        Ok(Self(out))
    }
}
impl fmt::Debug for ContentDigest {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "ContentDigest({})", self.to_hex())
    }
}
impl fmt::Display for ContentDigest {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.to_hex())
    }
}

pub struct DigestBuilder {
    hasher: Sha256,
}
impl DigestBuilder {
    pub fn new(domain: &str) -> Self {
        let mut hasher = Sha256::new();
        hasher.update(PROFILE);
        hasher.update((domain.len() as u64).to_be_bytes());
        hasher.update(domain.as_bytes());
        Self { hasher }
    }
    pub fn field(mut self, bytes: &[u8]) -> Self {
        self.hasher.update((bytes.len() as u64).to_be_bytes());
        self.hasher.update(bytes);
        self
    }
    pub fn u64(self, value: u64) -> Self {
        self.field(&value.to_be_bytes())
    }
    pub fn finish(self) -> ContentDigest {
        ContentDigest(self.hasher.finalize().into())
    }
}
