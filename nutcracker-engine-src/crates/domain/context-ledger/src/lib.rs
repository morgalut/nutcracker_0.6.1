//! M5 process-local, bounded, deterministic usage ledger and best-effort telemetry.
//! Neither component is a durable audit store or an actual billing provider.

mod error;
mod ledger;
mod telemetry;
mod usage;

pub use error::LedgerError;
pub use ledger::{TenantTotals, UsageLedger, DEFAULT_LEDGER_CAPACITY};
pub use telemetry::{BoundedTelemetry, OverflowPolicy, QueueStats, TelemetryEvent};
pub use usage::{PriceSchedule, UsageReceipt, UsageReport, UsageStatus};
