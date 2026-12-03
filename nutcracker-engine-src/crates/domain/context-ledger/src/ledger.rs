use crate::{
    error::LedgerError,
    usage::{PriceSchedule, UsageReceipt, UsageReport, UsageStatus},
};
use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
};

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

fn token_cost(tokens: u64, rate: u64) -> Result<u64, LedgerError> {
    let product = u128::from(tokens) * u128::from(rate);
    let rounded = product.checked_add(999_999).ok_or(LedgerError::Overflow)? / 1_000_000;
    u64::try_from(rounded).map_err(|_| LedgerError::Overflow)
}
