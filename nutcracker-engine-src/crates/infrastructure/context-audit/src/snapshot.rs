use crate::record::{AppendReceipt, AuditEvent, Delivery};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Clone, Default, Serialize, Deserialize)]
pub(super) struct Snapshot {
    /// Keyed by `tenant\0event_id`.
    pub(super) audit: BTreeMap<String, AuditEvent>,
    pub(super) outbox: BTreeMap<String, Delivery>,
    /// Per tenant, the first principal uses the bare key and later principals use
    /// `principal\0key`. The bare key's owner is resolved from its audit receipt.
    pub(super) keys: BTreeMap<String, BTreeMap<String, (String, AppendReceipt)>>,
    pub(super) next_token: u64,
}

pub(super) fn composite(tenant: &str, event_id: &str) -> String {
    format!("{tenant}\0{event_id}")
}
