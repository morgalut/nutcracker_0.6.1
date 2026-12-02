use thiserror::Error;

#[derive(Clone, Debug, PartialEq, Eq, Error)]
pub enum AccessError {
    #[error("access denied")]
    Denied,
    #[error("authorization expired")]
    Expired,
    #[error("authorization revoked")]
    Revoked,
    #[error("authorization exhausted")]
    Consumed,
    #[error("authorization state conflict")]
    Conflict,
    #[error("authorization record unavailable")]
    Unavailable,
}
impl AccessError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Denied => "ACCESS_DENIED",
            Self::Expired => "AUTHORIZATION_EXPIRED",
            Self::Revoked => "AUTHORIZATION_REVOKED",
            Self::Consumed => "AUTHORIZATION_CONSUMED",
            Self::Conflict => "AUTHORIZATION_CONFLICT",
            Self::Unavailable => "AUTHORIZATION_UNAVAILABLE",
        }
    }
}
