use thiserror::Error;

#[derive(Debug, Error, PartialEq, Eq)]
pub enum AuditError {
    #[error("invalid audit record")]
    Invalid,
    #[error("invalid audit store path")]
    InvalidPath,
    #[error("audit idempotency or lease conflict")]
    Conflict,
    #[error("audit store is corrupt")]
    Corrupt,
    #[error("audit storage unavailable")]
    Storage,
    #[error("audit commit outcome unknown; reopen the store")]
    Uncertain,
    #[error("audit store is owned by another handle or process")]
    Locked,
}
