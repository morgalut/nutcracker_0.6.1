use crate::error::Error;
use crate::model::{Kind, Role};

/// One ranked result of [`super::ContextManager::search`].
#[derive(Debug, Clone, serde::Serialize)]
pub struct SearchHit {
    pub id: u64,
    pub kind: Kind,
    pub role: Role,
    pub tool_name: Option<String>,
    pub score: f64,
    /// Which rankers found it, with the rank in each (`keywords#1`, `cosine#2`, `graph:62%`).
    pub channels: Vec<String>,
    pub snippet: String,
}

/// Tokenizer used by [`super::ContextManager::add_many`].
#[derive(Debug, Clone, PartialEq)]
pub struct TokenizerSpec {
    pub name: String,
    /// Multiplier applied to the count (over-count to cover a different vendor's tokenizer).
    pub scale: f64,
    /// False when the count is only an approximation for the target model.
    pub exact: bool,
}
impl TokenizerSpec {
    pub fn exact(name: &str) -> Self {
        Self {
            name: name.into(),
            scale: 1.0,
            exact: true,
        }
    }
    pub(super) fn scaled(&self, n: u64) -> u64 {
        if (self.scale - 1.0).abs() < f64::EPSILON {
            n
        } else {
            (n as f64 * self.scale).ceil() as u64
        }
    }
}

/// Failure of [`super::ContextManager::add_many`]: entries before `index` were added and are kept.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BatchError {
    pub index: usize,
    pub added: Vec<u64>,
    pub error: Error,
}

/// Version history entry returned by [`super::ContextManager::versions`].
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize)]
pub struct VersionInfo {
    pub revision: u64,
    pub digest: String,
}
