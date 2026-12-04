//! In-process, fail-closed authorization and explicitly pinned agent handoffs.
//! This module is a trusted application boundary, not an authentication provider.

mod denial;
mod error;
mod handoff;
mod reader;

pub use denial::{Denial, DenialSink, InMemoryDenialLog};
pub use error::AccessError;
pub use handoff::{
    HandoffReceipt, HandoffRegistry, HandoffRequest, VersionPin, MAX_GRANT_TTL_MS, MAX_LIVE_GRANTS,
};
pub use reader::{AuthorizedReader, AuthorizedVersion, ReadBasis};
