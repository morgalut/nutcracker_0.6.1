//! # context-manager
//!
//! Lossless, poisoning-aware management of a model's context window.
//!
//! The idea in one paragraph: **your history is never edited.** Every message is stored once,
//! immutably, and can always be restored. What you send to the model is a *view* computed from that
//! history under a token budget. Old tool results are replaced by short placeholders, old turns can
//! be replaced by summaries, suspicious entries can be quarantined, and `View::explain()` tells you
//! exactly what happened and why. Nothing in the view is ever gone, only not currently shown.
//!
//! Start at [`ContextManager`]: `add` entries, call `build`, send `view.items` to your model.
mod engine;
mod error;
mod model;
mod redundancy;
mod search;
pub mod tail_metrics;
mod tokenizer;
mod tokens;
mod view;

pub use engine::{
    BatchError, ContextManager, SearchHit, TokenizerSpec, VersionInfo, MAX_ENTRIES, SESSION_FORMAT,
};
pub use error::Error;
pub use model::{
    ClearToolResults, EntryInfo, Focus, Kind, NewEntry, Op, Policy, Role, Trust, MAX_ENTRY_TOKENS,
    MAX_MESSAGE_OVERHEAD_TOKENS,
};
pub use tokenizer::{count_tokens, ENCODINGS};
pub use tokens::estimate_tokens;
pub use view::{
    ClearingOutcome, ExcludedItem, ExclusionReason, FocusReport, ItemState, Report, View, ViewItem,
};
