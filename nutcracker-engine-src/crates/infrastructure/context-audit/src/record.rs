use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct AuditEvent {
    pub event_id: String,
    pub tenant_id: String,
    pub kind: String,
    pub correlation_id: String,
    pub occurred_at_ms: i64,
    #[serde(default)]
    pub principal_id: String,
    #[serde(default)]
    pub subject_id: String,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum DeliveryState {
    Pending,
    Leased,
    Delivered,
    DeadLetter,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Delivery {
    pub event: AuditEvent,
    pub state: DeliveryState,
    pub attempts: u32,
    pub lease_token: u64,
    pub lease_until_ms: i64,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct AppendReceipt {
    pub event_id: String,
}
