use std::sync::Mutex;

/// A denied access attempt. Contains identifiers and stable codes only, never content.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Denial {
    pub tenant: String,
    pub principal: String,
    pub operation: &'static str,
    pub code: &'static str,
}
pub trait DenialSink: Send + Sync {
    fn record_denial(&self, denial: &Denial);
}
#[derive(Default)]
pub struct InMemoryDenialLog(Mutex<Vec<Denial>>);
impl InMemoryDenialLog {
    pub fn snapshot(&self) -> Vec<Denial> {
        self.0.lock().unwrap_or_else(|e| e.into_inner()).clone()
    }
}
impl DenialSink for InMemoryDenialLog {
    fn record_denial(&self, denial: &Denial) {
        let mut log = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if log.len() < 10_000 {
            log.push(denial.clone()); // bounded: a flood cannot exhaust memory
        }
    }
}
