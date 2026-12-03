use crate::{plan, AssemblyError, AssemblyManifest, AssemblyPolicy, Candidate};
use context_auth::AuthorizedVersion;
use context_domain::ids::ContextVersionId;

/// A candidate whose authorization is attested by the type system: it can only be built from
/// an [`AuthorizedVersion`] returned by the `context-auth` facade.
#[derive(Clone, Debug)]
pub struct AuthorizedCandidate(Candidate);
impl AuthorizedCandidate {
    pub fn new(
        authorized: &AuthorizedVersion,
        token_estimate: u64,
        required: bool,
        priority: i64,
        requires: Vec<ContextVersionId>,
    ) -> Self {
        Self(Candidate {
            item_id: authorized.item_id(),
            version_id: authorized.version_id(),
            token_estimate,
            required,
            priority,
            requires,
        })
    }
}
pub fn plan_authorized(
    candidates: &[AuthorizedCandidate],
    policy: &AssemblyPolicy,
) -> Result<AssemblyManifest, AssemblyError> {
    let plain: Vec<Candidate> = candidates.iter().map(|c| c.0.clone()).collect();
    plan(&plain, policy)
}
