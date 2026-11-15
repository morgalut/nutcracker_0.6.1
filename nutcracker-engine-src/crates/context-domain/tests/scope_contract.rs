use context_domain::{
    ids::{AgentId, TenantId},
    scope::{Actor, ContextScope, PrincipalKind},
};
#[test]
fn scope_001_reject_invalid_segments() {
    let tenant = TenantId::new();
    assert!(ContextScope::try_new(tenant, "", "s1", "default", None).is_err());
    assert!(ContextScope::try_new(tenant, "app", "bad session", "default", None).is_err());
}
#[test]
fn scope_002_actor_is_not_deserialized_from_untrusted_payload() {
    let tenant = TenantId::new();
    let actor = Actor::from_trusted_boundary("principal-1", PrincipalKind::User, tenant).unwrap();
    assert_eq!(actor.authenticated_tenant(), tenant);
}
#[test]
fn scope_003_cross_tenant_rejected() {
    let scope = ContextScope::try_new(
        TenantId::new(),
        "app",
        "session",
        "default",
        Some(AgentId::new()),
    )
    .unwrap();
    let actor =
        Actor::from_trusted_boundary("principal", PrincipalKind::Agent, TenantId::new()).unwrap();
    assert!(actor.require_scope(&scope).is_err());
}
#[test]
fn scope_004_serde_validation_cannot_bypass_constructor() {
    let tenant = TenantId::new();
    let invalid = format!(
        r#"{{"tenant_id":"{}","application_id":"bad app","session_id":"s","namespace":"default","agent_id":null}}"#,
        tenant
    );
    assert!(serde_json::from_str::<ContextScope>(&invalid).is_err());
}

mod agent_privacy {
    use context_domain::{
        errors::DomainError,
        ids::{AgentId, TenantId},
        scope::{Actor, ContextScope, PrincipalKind},
    };
    fn actor(kind: PrincipalKind, id: &str, t: TenantId) -> Actor {
        Actor::from_trusted_boundary(id, kind, t).unwrap()
    }
    #[test]
    fn m1_agent_private_scope_denies_other_agents_but_not_owner_or_service() {
        let t = TenantId::new();
        let owner = AgentId::new();
        let private = ContextScope::try_new(t, "app", "s", "ns", Some(owner)).unwrap();
        let shared = ContextScope::try_new(t, "app", "s", "ns", None).unwrap();
        let o = actor(PrincipalKind::Agent, &owner.to_string(), t);
        let other = actor(PrincipalKind::Agent, &AgentId::new().to_string(), t);
        let svc = actor(PrincipalKind::Service, "svc", t);
        let user = actor(PrincipalKind::User, "u", t);
        assert!(o.require_scope(&private).is_ok());
        assert!(svc.require_scope(&private).is_ok());
        assert_eq!(
            other.require_scope(&private),
            Err(DomainError::AuthorizationDenied)
        );
        assert_eq!(
            user.require_scope(&private),
            Err(DomainError::AuthorizationDenied)
        );
        assert!(other.require_scope(&shared).is_ok());
    }
    #[test]
    fn m1_tenant_mismatch_wins_over_agent_rule() {
        let owner = AgentId::new();
        let s = ContextScope::try_new(TenantId::new(), "app", "s", "ns", Some(owner)).unwrap();
        let foreign = actor(PrincipalKind::Service, "svc", TenantId::new());
        assert_eq!(foreign.require_scope(&s), Err(DomainError::TenantMismatch));
    }
}
