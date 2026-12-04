/// Prices are nonnegative USD micros per million tokens; calculations round up.
/// The caller must supply a trusted, versioned price schedule.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PriceSchedule {
    pub version: String,
    pub input_micros_per_million: u64,
    pub output_micros_per_million: u64,
    pub cached_input_micros_per_million: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct UsageReport {
    pub tenant: String,
    pub provider: String,
    pub model: String,
    pub request_id: String,
    pub attempt_id: String,
    pub estimated_input_tokens: Option<u64>,
    pub reported_input_tokens: Option<u64>,
    pub reported_output_tokens: Option<u64>,
    pub reported_cached_input_tokens: Option<u64>,
}

/// How trustworthy a receipt's numbers are. Unknown is never reported as zero.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum UsageStatus {
    /// Neither provider usage nor an estimate was supplied.
    Unknown,
    /// Only a local estimate exists; no amount is computed from it.
    Estimated,
    /// Provider-reported input and output tokens; amount computed.
    Reported,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct UsageReceipt {
    pub tenant: String,
    pub provider: String,
    pub model: String,
    pub status: UsageStatus,
    /// Local estimate retained next to the provider figure so drift stays visible.
    pub estimated_input_tokens: Option<u64>,
    /// `reported_input - estimated_input` when both exist (negative = over-estimated).
    pub estimate_error_tokens: Option<i64>,
    pub request_id: String,
    pub attempt_id: String,
    pub price_version: String,
    pub amount_usd_micros: Option<u64>,
    pub reported_input_tokens: Option<u64>,
    pub reported_output_tokens: Option<u64>,
    pub reported_cached_input_tokens: Option<u64>,
}
