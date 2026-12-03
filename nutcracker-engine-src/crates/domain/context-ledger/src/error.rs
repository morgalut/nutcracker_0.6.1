use thiserror::Error;

#[derive(Clone, Debug, PartialEq, Eq, Error)]
pub enum LedgerError {
    #[error("invalid usage record")]
    Invalid,
    #[error("idempotency conflict")]
    Conflict,
    #[error("arithmetic overflow")]
    Overflow,
    #[error("telemetry queue full")]
    Backpressure,
    #[error("usage ledger capacity exceeded")]
    CapacityExceeded,
}

impl LedgerError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::Invalid => "INVALID_USAGE",
            Self::Conflict => "IDEMPOTENCY_CONFLICT",
            Self::Overflow => "USAGE_OVERFLOW",
            Self::Backpressure => "TELEMETRY_BACKPRESSURE",
            Self::CapacityExceeded => "LEDGER_CAPACITY_EXCEEDED",
        }
    }
}
