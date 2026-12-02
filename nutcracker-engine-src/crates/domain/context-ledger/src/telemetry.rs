use crate::error::LedgerError;
use std::{
    collections::VecDeque,
    sync::{Arc, Mutex},
};

/// Telemetry fields are identifiers, not free text: this makes it structurally hard to smuggle
/// raw prompts, documents or secrets through them. `allow_empty` for optional fields.
fn safe_token(value: &str, allow_empty: bool) -> bool {
    (allow_empty || !value.is_empty())
        && value.len() <= 128
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b':' | b'/'))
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
