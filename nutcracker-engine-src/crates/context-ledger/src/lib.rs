//! M5 process-local, bounded, deterministic usage ledger and best-effort telemetry.
//! Neither component is a durable audit store or an actual billing provider.

use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex};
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

type UsageKey = (String, String, String, String);

#[derive(Default)]
struct LedgerState {
    receipts: HashMap<UsageKey, (UsageReport, PriceSchedule, UsageReceipt)>,
}

/// Default bound on retained receipts; the ledger is in-memory and must not grow forever.
pub const DEFAULT_LEDGER_CAPACITY: usize = 100_000;

#[derive(Clone)]
pub struct UsageLedger {
    inner: Arc<Mutex<LedgerState>>,
    capacity: usize,
}
impl Default for UsageLedger {
    fn default() -> Self {
        Self::with_capacity(DEFAULT_LEDGER_CAPACITY)
    }
}

/// Aggregate for one tenant. Records with unknown cost are COUNTED, never treated as zero.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct TenantTotals {
    pub records: u64,
    pub known_amount_usd_micros: u64,
    pub unknown_cost_records: u64,
}

impl UsageLedger {
    pub fn new() -> Self {
        Self::default()
    }
    pub fn with_capacity(capacity: usize) -> Self {
        Self {
            inner: Arc::default(),
            capacity,
        }
    }
    pub fn tenant_totals(&self, tenant: &str) -> Result<TenantTotals, LedgerError> {
        let state = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let mut totals = TenantTotals {
            records: 0,
            known_amount_usd_micros: 0,
            unknown_cost_records: 0,
        };
        for ((t, _, _, _), (_, _, receipt)) in &state.receipts {
            if t != tenant {
                continue;
            }
            totals.records += 1;
            match receipt.amount_usd_micros {
                Some(a) => {
                    totals.known_amount_usd_micros = totals
                        .known_amount_usd_micros
                        .checked_add(a)
                        .ok_or(LedgerError::Overflow)?;
                }
                None => totals.unknown_cost_records += 1,
            }
        }
        Ok(totals)
    }

    pub fn len(&self) -> usize {
        self.inner
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .receipts
            .len()
    }

    pub fn is_empty(&self) -> bool {
        self.inner
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .receipts
            .is_empty()
    }

    /// Atomic in this process: exact retries return the original receipt.
    /// Different attempts are distinct; aggregation across attempts is not assumed.
    pub fn record(
        &self,
        usage: UsageReport,
        price: PriceSchedule,
    ) -> Result<UsageReceipt, LedgerError> {
        if [
            &usage.tenant,
            &usage.provider,
            &usage.model,
            &usage.request_id,
            &usage.attempt_id,
            &price.version,
        ]
        .iter()
        .any(|value| value.trim().is_empty() || value.len() > 256)
        {
            return Err(LedgerError::Invalid);
        }

        match (
            usage.reported_cached_input_tokens,
            usage.reported_input_tokens,
        ) {
            (Some(cached), Some(input)) if cached > input => {
                return Err(LedgerError::Invalid);
            }
            (Some(_), None) => return Err(LedgerError::Invalid),
            _ => {}
        }

        let key = (
            usage.tenant.clone(),
            usage.provider.clone(),
            usage.request_id.clone(),
            usage.attempt_id.clone(),
        );

        let mut state = self.inner.lock().unwrap_or_else(|e| e.into_inner());

        if let Some((previous, previous_price, receipt)) = state.receipts.get(&key) {
            return if previous == &usage && previous_price == &price {
                Ok(receipt.clone())
            } else {
                Err(LedgerError::Conflict)
            };
        }

        if state.receipts.len() >= self.capacity {
            return Err(LedgerError::CapacityExceeded);
        }

        let amount = match (usage.reported_input_tokens, usage.reported_output_tokens) {
            (Some(input), Some(output)) => {
                let cached = usage.reported_cached_input_tokens.unwrap_or(0);
                let uncached = input.checked_sub(cached).ok_or(LedgerError::Invalid)?;

                let input_cost = token_cost(uncached, price.input_micros_per_million)?;
                let cached_cost = token_cost(cached, price.cached_input_micros_per_million)?;
                let output_cost = token_cost(output, price.output_micros_per_million)?;

                Some(
                    input_cost
                        .checked_add(cached_cost)
                        .and_then(|value| value.checked_add(output_cost))
                        .ok_or(LedgerError::Overflow)?,
                )
            }
            _ => None, // Missing provider usage is unknown, not zero.
        };

        let status = match (
            usage.reported_input_tokens,
            usage.reported_output_tokens,
            usage.estimated_input_tokens,
        ) {
            (Some(_), Some(_), _) => UsageStatus::Reported,
            (_, _, Some(_)) => UsageStatus::Estimated,
            _ => UsageStatus::Unknown,
        };
        let estimate_error_tokens =
            match (usage.reported_input_tokens, usage.estimated_input_tokens) {
                (Some(reported), Some(estimated)) => Some(
                    i64::try_from(i128::from(reported) - i128::from(estimated))
                        .map_err(|_| LedgerError::Overflow)?,
                ),
                _ => None,
            };
        let receipt = UsageReceipt {
            tenant: usage.tenant.clone(),
            provider: usage.provider.clone(),
            model: usage.model.clone(),
            status,
            estimated_input_tokens: usage.estimated_input_tokens,
            estimate_error_tokens,
            request_id: usage.request_id.clone(),
            attempt_id: usage.attempt_id.clone(),
            price_version: price.version.clone(),
            amount_usd_micros: amount,
            reported_input_tokens: usage.reported_input_tokens,
            reported_output_tokens: usage.reported_output_tokens,
            reported_cached_input_tokens: usage.reported_cached_input_tokens,
        };

        state.receipts.insert(key, (usage, price, receipt.clone()));
        Ok(receipt)
    }
}

/// Telemetry fields are identifiers, not free text: this makes it structurally hard to smuggle
/// raw prompts, documents or secrets through them. `allow_empty` for optional fields.
fn safe_token(value: &str, allow_empty: bool) -> bool {
    (allow_empty || !value.is_empty())
        && value.len() <= 128
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b':' | b'/'))
}

fn token_cost(tokens: u64, rate: u64) -> Result<u64, LedgerError> {
    let product = u128::from(tokens) * u128::from(rate);
    let rounded = product.checked_add(999_999).ok_or(LedgerError::Overflow)? / 1_000_000;
    u64::try_from(rounded).map_err(|_| LedgerError::Overflow)
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TelemetryEvent {
    pub trace_id: String,
    pub stage: String,
    pub reason_code: String,
    /// Safe structured fields only: raw context and prompts are forbidden by contract.
    pub count: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum OverflowPolicy {
    DropNewest,
    Reject,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct QueueStats {
    pub pending: usize,
    pub accepted: u64,
    pub dropped: u64,
}

struct QueueState {
    queue: VecDeque<TelemetryEvent>,
    accepted: u64,
    dropped: u64,
}

#[derive(Clone)]
pub struct BoundedTelemetry {
    capacity: usize,
    policy: OverflowPolicy,
    inner: Arc<Mutex<QueueState>>,
}

impl BoundedTelemetry {
    pub fn new(capacity: usize, policy: OverflowPolicy) -> Result<Self, LedgerError> {
        if capacity == 0 {
            return Err(LedgerError::Invalid);
        }

        Ok(Self {
            capacity,
            policy,
            inner: Arc::new(Mutex::new(QueueState {
                queue: VecDeque::new(),
                accepted: 0,
                dropped: 0,
            })),
        })
    }

    pub fn enqueue(&self, event: TelemetryEvent) -> Result<(), LedgerError> {
        if !safe_token(&event.trace_id, true)
            || !safe_token(&event.stage, false)
            || !safe_token(&event.reason_code, true)
        {
            return Err(LedgerError::Invalid);
        }

        let mut state = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        if state.queue.len() == self.capacity {
            return match self.policy {
                OverflowPolicy::DropNewest => {
                    state.dropped = state.dropped.saturating_add(1);
                    Ok(())
                }
                OverflowPolicy::Reject => Err(LedgerError::Backpressure),
            };
        }

        state.accepted = state.accepted.saturating_add(1);
        state.queue.push_back(event);
        Ok(())
    }

    /// Puts events back at the FRONT of the queue after a failed export, preserving order.
    /// Capacity still binds: anything that no longer fits is counted as dropped, never grown.
    /// Returns how many were re-queued.
    pub fn requeue_front(&self, events: Vec<TelemetryEvent>) -> usize {
        let mut state = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let room = self.capacity.saturating_sub(state.queue.len());
        let keep = room.min(events.len());
        let lost = (events.len() - keep) as u64;
        state.dropped = state.dropped.saturating_add(lost);
        for event in events.into_iter().take(keep).rev() {
            state.queue.push_front(event);
        }
        keep
    }

    pub fn drain(&self, max: usize) -> Vec<TelemetryEvent> {
        let mut state = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let count = max.min(state.queue.len());
        state.queue.drain(..count).collect()
    }

    pub fn stats(&self) -> QueueStats {
        let state = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        QueueStats {
            pending: state.queue.len(),
            accepted: state.accepted,
            dropped: state.dropped,
        }
    }
}
