//! Safe, stable domain error codes. No payloads or identifiers in Display.
use thiserror::Error;
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum DomainError {
    #[error("invalid identifier")]
    InvalidId,
    #[error("invalid scope")]
    InvalidScope,
    #[error("invalid content")]
    InvalidContent,
    #[error("access denied")]
    AuthorizationDenied,
    #[error("tenant mismatch")]
    TenantMismatch,
    #[error("invalid state transition")]
    InvalidTransition,
    #[error("integrity validation failed")]
    IntegrityViolation,
}
impl DomainError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::InvalidId => "INVALID_ID",
            Self::InvalidScope => "INVALID_SCOPE",
            Self::InvalidContent => "INVALID_CONTENT",
            Self::AuthorizationDenied => "AUTHORIZATION_DENIED",
            Self::TenantMismatch => "TENANT_MISMATCH",
            Self::InvalidTransition => "INVALID_TRANSITION",
            Self::IntegrityViolation => "INTEGRITY_VIOLATION",
        }
    }
}
