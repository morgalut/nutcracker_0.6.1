use super::vocabulary::{Kind, Role, Trust};
use serde::{Deserialize, Serialize};

/// The journal: every change ever made, in order. Replaying it rebuilds the engine exactly,
/// which is how `save`/`load` work and how a developer audits "how did we get here?".
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Op {
    Add {
        role: Role,
        kind: Kind,
        content: String,
        tool_name: Option<String>,
        tool_call_id: Option<String>,
        trust: Trust,
        pinned: bool,
        importance: i32,
        tokens: u64,
        exact: bool,
        derived_from: Vec<u64>,
        // v0.4 fields: omitted from the journal when unused, so sessions saved by 0.3 keep their checksum.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        timestamp: Option<i64>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        version_key: Option<String>,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        keys: Vec<String>,
    },
    Correct {
        id: u64,
        content: String,
        tokens: u64,
        exact: bool,
    },
    Quarantine {
        id: u64,
        reason: String,
    },
    Release {
        id: u64,
    },
    Pin {
        id: u64,
    },
    Unpin {
        id: u64,
    },
    Compact {
        covers: Vec<u64>,
        content: String,
        tokens: u64,
        exact: bool,
        importance: i32,
    },
    /// `id` is an older version of the fact recorded in `by`: it stays stored and may still be shown, but it is
    /// ranked down and labelled `[SUPERSEDED by entry #by]` so a model cannot mistake it for the current value.
    Supersede {
        id: u64,
        by: u64,
    },
    /// Add search keys to an existing entry (for example facts extracted later by a model). Index-only.
    AddKeys {
        id: u64,
        keys: Vec<String>,
    },
}
impl Op {
    /// One human-readable line, never containing the content itself.
    pub fn describe(&self) -> String {
        match self {
            Self::Add {
                role,
                kind,
                tokens,
                pinned,
                ..
            } => format!(
                "add {} {} (~{tokens} tokens){}",
                role.as_str(),
                kind.as_str(),
                if *pinned { " pinned" } else { "" }
            ),
            Self::Correct { id, .. } => format!("correct #{id}"),
            Self::Quarantine { id, reason } => format!("quarantine #{id}: {reason}"),
            Self::Release { id } => format!("release #{id}"),
            Self::Pin { id } => format!("pin #{id}"),
            Self::Unpin { id } => format!("unpin #{id}"),
            Self::Compact { covers, .. } => {
                format!("compact {} entries into a summary", covers.len())
            }
            Self::Supersede { id, by } => format!("supersede #{id} by #{by}"),
            Self::AddKeys { id, keys } => format!("add {} search keys to #{id}", keys.len()),
        }
    }
}
