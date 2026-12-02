//! Deterministic assembly planner. No repository reads, model calls, or raw payload logging.
//!
//! Two entry points:
//! * [`plan`] is a pure function over caller-supplied [`Candidate`]s. Its inputs are trusted by
//!   contract (unattested) and it is suitable for tests and offline replay.
//! * [`plan_authorized`] accepts only [`AuthorizedCandidate`]s, which can only be built from an
//!   `AuthorizedVersion` minted by the `context-auth` facade. Production selection must use it.

mod authorized;

pub use authorized::{plan_authorized, AuthorizedCandidate};
pub use context_planner::{
    plan, AssemblyError, AssemblyManifest, AssemblyPolicy, Candidate, Exclusion, ExclusionReason,
    MAX_CANDIDATES, MAX_DEPENDENCIES_PER_CANDIDATE, MAX_LABEL_LEN,
};
