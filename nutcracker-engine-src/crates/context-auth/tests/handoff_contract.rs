use context_application::{
    clock::ManualClock,
    ports::{ContextReadRepository, RepoError, UnitOfWork},
};
use context_auth::{
    AccessError, AuthorizedReader, HandoffRegistry, HandoffRequest, InMemoryDenialLog, ReadBasis,
    VersionPin, MAX_GRANT_TTL_MS,
};
use context_domain::{
    events::ContextEvent,
    head::ContextHead,
    ids::{AgentId, ContextItemId, ContextVersionId, TenantId},
    item::ContextItem,
    scope::{Actor, ContextScope, PrincipalKind},
    version::ContextVersion,
};
use context_memory::repository::MemoryRepository;
use std::{sync::Arc, thread};
fn actor(kind: PrincipalKind, id: String, tenant: TenantId) -> Actor {
    Actor::from_trusted_boundary(&id, kind, tenant).unwrap()
}
fn scope(tenant: TenantId, agent: AgentId) -> ContextScope {
    ContextScope::try_new(tenant, "app", "session", "default", Some(agent)).unwrap()
}
fn setup() -> (
    MemoryRepository,
    HandoffRegistry,
    Actor,
    Actor,
    Actor,
    ContextScope,
    ContextScope,
    VersionPin,
) {
    let tenant = TenantId::new();
    let a = AgentId::new();
    let b = AgentId::new();
    let src = scope(tenant, a);
    let dst = scope(tenant, b);
    let source = actor(PrincipalKind::Agent, a.to_string(), tenant);
    let target = actor(PrincipalKind::Agent, b.to_string(), tenant);
    let admin = actor(PrincipalKind::Service, "auth-service".into(), tenant);
    let item = ContextItem::try_new(ContextItemId::new(), src.clone(), "message").unwrap();
    let version = ContextVersion::try_new(
        ContextVersionId::new(),
        item.id(),
        1,
        None,
        b"test".to_vec(),
    )
    .unwrap();
    let repo = MemoryRepository::new();
    let mut tx = repo.begin(&source).unwrap();
    tx.insert_item(item.clone()).unwrap();
    tx.insert_version(version.clone()).unwrap();
    tx.compare_and_swap_head(
        item.id(),
        None,
        ContextHead::try_new(item.id(), version.id(), 1).unwrap(),
    )
    .unwrap();
    tx.append_audit_event(ContextEvent::new(
        context_domain::ids::ContextEventId::new(),
        item.id(),
        "created",
    ))
    .unwrap();
    tx.reserve_idempotency_key("seed", "seed-digest").unwrap();
    tx.commit().unwrap();
    (
        repo,
        HandoffRegistry::new(),
        admin,
        source,
        target,
        src,
        dst,
        VersionPin {
            item_id: item.id(),
            version_id: version.id(),
        },
    )
}
fn request(src: ContextScope, dst: ContextScope, pin: VersionPin) -> HandoffRequest {
    HandoffRequest {
        source: src,
        destination: dst,
        versions: vec![pin],
        purpose: "answer-question".into(),
        expires_at_ms: 200,
        max_consumptions: 1,
    }
}
#[test]
fn m3_001_deny_without_grant() {
    let (_, registry, _, _, target, _, dst, _) = setup();
    assert_eq!(
        registry.consume(&target, &dst, context_domain::ids::HandoffId::new(), 100),
        Err(AccessError::Unavailable)
    );
}
#[test]
fn m3_002_explicit_pinned_transfer() {
    let (repo, registry, admin, source, target, src, dst, pin) = setup();
    let id = registry
        .authorize(
            &admin,
            &source,
            request(src, dst.clone(), pin.clone()),
            100,
            &repo,
        )
        .unwrap();
    let receipt = registry.consume(&target, &dst, id, 100).unwrap();
    assert_eq!(receipt.versions(), &[pin]);
    assert_eq!(receipt.remaining(), 0);
    assert_eq!(
        registry.consume(&target, &dst, id, 100),
        Err(AccessError::Consumed)
    );
}
#[test]
fn m3_003_cross_tenant_denied() {
    let (repo, registry, admin, source, _, src, dst, pin) = setup();
    let other = scope(TenantId::new(), AgentId::new());
    assert!(registry
        .authorize(&admin, &source, request(src, other, pin), 100, &repo)
        .is_err());
    let _ = dst;
}
#[test]
fn m3_004_destination_binding() {
    let (repo, registry, admin, source, _, src, dst, pin) = setup();
    let id = registry
        .authorize(&admin, &source, request(src, dst.clone(), pin), 100, &repo)
        .unwrap();
    let attacker = actor(
        PrincipalKind::Agent,
        AgentId::new().to_string(),
        dst.tenant_id(),
    );
    assert_eq!(
        registry.consume(&attacker, &dst, id, 100),
        Err(AccessError::Denied)
    );
}
#[test]
fn m3_005_expiry() {
    let (repo, registry, admin, source, target, src, dst, pin) = setup();
    let id = registry
        .authorize(&admin, &source, request(src, dst.clone(), pin), 100, &repo)
        .unwrap();
    assert_eq!(
        registry.consume(&target, &dst, id, 200),
        Err(AccessError::Expired)
    );
}
#[test]
fn m3_006_revocation() {
    let (repo, registry, admin, source, target, src, dst, pin) = setup();
    let id = registry
        .authorize(&admin, &source, request(src, dst.clone(), pin), 100, &repo)
        .unwrap();
    registry.revoke(&admin, id).unwrap();
    assert_eq!(
        registry.consume(&target, &dst, id, 100),
        Err(AccessError::Revoked)
    );
}
#[test]
fn m3_007_policy_revision_invalidates() {
    let (repo, registry, admin, source, target, src, dst, pin) = setup();
    let id = registry
        .authorize(&admin, &source, request(src, dst.clone(), pin), 100, &repo)
        .unwrap();
    registry.invalidate_policy(&admin).unwrap();
    assert_eq!(
        registry.consume(&target, &dst, id, 100),
        Err(AccessError::Conflict)
    );
}
#[test]
fn m3_008_one_winner_under_contention() {
    let (repo, registry, admin, source, target, src, dst, pin) = setup();
    let id = registry
        .authorize(&admin, &source, request(src, dst.clone(), pin), 100, &repo)
        .unwrap();
    let registry = Arc::new(registry);
    let threads: Vec<_> = (0..100)
        .map(|_| {
            let r = registry.clone();
            let d = dst.clone();
            let a = target.clone();
            thread::spawn(move || r.consume(&a, &d, id, 100).is_ok())
        })
        .collect();
    assert_eq!(
        threads
            .into_iter()
            .map(|h| h.join().unwrap())
            .filter(|won| *won)
            .count(),
        1
    );
}
#[test]
fn m3_009_nonexistent_pin_rejected() {
    let (repo, registry, admin, source, _, src, dst, mut pin) = setup();
    pin.version_id = ContextVersionId::new();
    assert!(registry
        .authorize(&admin, &source, request(src, dst, pin), 100, &repo)
        .is_err());
}
#[test]
fn m3_010_authorizer_must_be_service() {
    let (repo, registry, _, source, _, src, dst, pin) = setup();
    assert!(registry
        .authorize(&source, &source, request(src, dst, pin), 100, &repo)
        .is_err());
}

// ---------------------------------------------------------------------------
// Revision tests (defects found in review of the original M3)
// ---------------------------------------------------------------------------

/// Repository decorator that invalidates the tenant policy in the middle of pin verification,
/// deterministically reproducing the original authorize() race.
struct InvalidatingRepo {
    inner: MemoryRepository,
    registry: HandoffRegistry,
    admin: Actor,
}
impl ContextReadRepository for InvalidatingRepo {
    fn read_current(
        &self,
        a: &Actor,
        id: ContextItemId,
    ) -> Result<Option<(context_domain::head::ContextHead, ContextVersion)>, RepoError> {
        self.inner.read_current(a, id)
    }
    fn list_versions(
        &self,
        a: &Actor,
        id: ContextItemId,
    ) -> Result<Vec<ContextVersion>, RepoError> {
        self.registry.invalidate_policy(&self.admin).unwrap();
        self.inner.list_versions(a, id)
    }
    fn get_item(&self, a: &Actor, id: ContextItemId) -> Result<Option<ContextItem>, RepoError> {
        self.inner.get_item(a, id)
    }
}

#[test]
fn m3_011_policy_invalidated_during_authorize_still_invalidates_the_grant() {
    let (repo, registry, admin, source, target, src, dst, pin) = setup();
    let racing = InvalidatingRepo {
        inner: repo,
        registry: registry.clone(),
        admin: admin.clone(),
    };
    let id = registry
        .authorize(
            &admin,
            &source,
            request(src, dst.clone(), pin),
            100,
            &racing,
        )
        .unwrap();
    assert_eq!(
        registry.consume(&target, &dst, id, 100),
        Err(AccessError::Conflict),
        "a grant issued across a policy change must not survive it"
    );
}

#[test]
fn m3_012_ttl_horizon_is_bounded() {
    let (repo, registry, admin, source, _, src, dst, pin) = setup();
    let mut req = request(src, dst, pin);
    req.expires_at_ms = 100 + MAX_GRANT_TTL_MS + 1;
    assert_eq!(
        registry.authorize(&admin, &source, req, 100, &repo),
        Err(AccessError::Denied)
    );
}

#[test]
fn m3_013_purge_removes_expired_and_revoked_grants() {
    let (repo, registry, admin, source, _, src, dst, pin) = setup();
    let a = registry
        .authorize(
            &admin,
            &source,
            request(src.clone(), dst.clone(), pin.clone()),
            100,
            &repo,
        )
        .unwrap();
    let _b = registry
        .authorize(&admin, &source, request(src, dst, pin), 100, &repo)
        .unwrap();
    registry.revoke(&admin, a).unwrap();
    assert_eq!(registry.live_grants(), 2);
    assert_eq!(registry.purge_expired(150), 1, "revoked grant purged");
    assert_eq!(registry.purge_expired(200), 1, "expired grant purged");
    assert_eq!(registry.live_grants(), 0);
}

struct Harness {
    repo: MemoryRepository,
    reader: AuthorizedReader<MemoryRepository>,
    registry: HandoffRegistry,
    clock: Arc<ManualClock>,
    denials: Arc<InMemoryDenialLog>,
    admin: Actor,
    source: Actor,
    target: Actor,
    src: ContextScope,
    dst: ContextScope,
    pin: VersionPin,
}
fn harness() -> Harness {
    let (repo, registry, admin, source, target, src, dst, pin) = setup();
    let clock = Arc::new(ManualClock::new(100));
    let denials = Arc::new(InMemoryDenialLog::default());
    let reader = AuthorizedReader::new(
        repo.clone(), // MemoryRepository clones share state
        registry.clone(),
        admin.clone(),
        clock.clone(),
        denials.clone(),
    )
    .unwrap();
    Harness {
        repo,
        reader,
        registry,
        clock,
        denials,
        admin,
        source,
        target,
        src,
        dst,
        pin,
    }
}
/// Issues and consumes a grant for the harness pin; returns the receipt.
fn grant(h: &Harness) -> context_auth::HandoffReceipt {
    let id = h
        .registry
        .authorize(
            &h.admin,
            &h.source,
            request(h.src.clone(), h.dst.clone(), h.pin.clone()),
            100,
            &h.repo,
        )
        .unwrap();
    h.registry.consume(&h.target, &h.dst, id, 100).unwrap()
}

#[test]
fn m3_014_facade_requires_service_principal() {
    let (repo, registry, _, source, _, _, _, _) = setup();
    let r = AuthorizedReader::new(
        repo,
        registry,
        source,
        Arc::new(ManualClock::new(0)),
        Arc::new(InMemoryDenialLog::default()),
    );
    assert!(matches!(r, Err(AccessError::Denied)));
}

#[test]
fn m3_015_destination_reads_pinned_payload_through_the_facade() {
    let h = harness();
    let receipt = grant(&h);
    let got = h
        .reader
        .read_via_handoff(&h.target, &h.dst, &receipt, &h.pin)
        .unwrap();
    assert_eq!(got.version().payload(), b"test");
    assert_eq!(got.version_id(), h.pin.version_id);
    assert_eq!(got.scope(), &h.src);
    assert!(matches!(got.basis(), ReadBasis::Handoff(_)));
}

#[test]
fn m3_016_destination_cannot_read_source_without_a_grant() {
    // Previously nothing but tenant equality guarded reads of an agent-private item.
    let h = harness();
    assert_eq!(
        h.reader.read_pinned(&h.target, &h.pin).unwrap_err(),
        AccessError::Denied
    );
    assert_eq!(
        h.reader.read_current(&h.target, h.pin.item_id).unwrap_err(),
        AccessError::Denied
    );
    assert!(h
        .repo
        .read_current(&h.target, h.pin.item_id)
        .unwrap()
        .is_none());
    let log = h.denials.snapshot();
    assert_eq!(log.len(), 2);
    assert_eq!(log[0].operation, "read_pinned");
    assert_eq!(log[0].code, "ACCESS_DENIED");
    assert_eq!(log[0].principal, h.target.principal_id());
}

#[test]
fn m3_017_owner_reads_directly_and_unknown_items_look_identical_to_forbidden() {
    let h = harness();
    assert!(h.reader.read_current(&h.source, h.pin.item_id).is_ok());
    assert!(h.reader.read_pinned(&h.source, &h.pin).is_ok());
    let forbidden = h.reader.read_current(&h.target, h.pin.item_id).unwrap_err();
    let absent = h
        .reader
        .read_current(&h.target, ContextItemId::new())
        .unwrap_err();
    assert_eq!(forbidden, absent, "no existence oracle");
}

#[test]
fn m3_018_revocation_after_consume_stops_payload_access() {
    let h = harness();
    let receipt = grant(&h);
    assert!(h
        .reader
        .read_via_handoff(&h.target, &h.dst, &receipt, &h.pin)
        .is_ok());
    h.registry.revoke(&h.admin, receipt.handoff_id()).unwrap();
    assert_eq!(
        h.reader
            .read_via_handoff(&h.target, &h.dst, &receipt, &h.pin)
            .unwrap_err(),
        AccessError::Revoked
    );
}

#[test]
fn m3_019_expiry_and_policy_change_are_rechecked_at_read_time() {
    let h = harness();
    let receipt = grant(&h);
    h.clock.set(200); // grant expired at 200
    assert_eq!(
        h.reader
            .read_via_handoff(&h.target, &h.dst, &receipt, &h.pin)
            .unwrap_err(),
        AccessError::Expired
    );
    let h = harness();
    let receipt = grant(&h);
    h.registry.invalidate_policy(&h.admin).unwrap();
    assert_eq!(
        h.reader
            .read_via_handoff(&h.target, &h.dst, &receipt, &h.pin)
            .unwrap_err(),
        AccessError::Conflict
    );
}

#[test]
fn m3_020_receipt_is_bound_to_destination_agent() {
    let h = harness();
    let receipt = grant(&h);
    let attacker = actor(
        PrincipalKind::Agent,
        AgentId::new().to_string(),
        h.dst.tenant_id(),
    );
    assert_eq!(
        h.reader
            .read_via_handoff(&attacker, &h.dst, &receipt, &h.pin)
            .unwrap_err(),
        AccessError::Denied
    );
}

#[test]
fn m3_021_grant_covers_only_the_pinned_version_not_later_corrections() {
    let h = harness();
    let receipt = grant(&h);
    // Source corrects the item to revision 2 after the grant was issued.
    let v2 = ContextVersionId::new();
    let mut tx = h.repo.begin(&h.source).unwrap();
    tx.insert_version(
        ContextVersion::try_new(
            v2,
            h.pin.item_id,
            2,
            Some(h.pin.version_id),
            b"later".to_vec(),
        )
        .unwrap(),
    )
    .unwrap();
    tx.compare_and_swap_head(
        h.pin.item_id,
        Some(1),
        ContextHead::try_new(h.pin.item_id, v2, 2).unwrap(),
    )
    .unwrap();
    tx.append_audit_event(ContextEvent::new(
        context_domain::ids::ContextEventId::new(),
        h.pin.item_id,
        "correct",
    ))
    .unwrap();
    tx.reserve_idempotency_key("c", "c").unwrap();
    tx.commit().unwrap();
    // Pinned v1 is still readable; v2 is outside the grant.
    let ok = h
        .reader
        .read_via_handoff(&h.target, &h.dst, &receipt, &h.pin)
        .unwrap();
    assert_eq!(ok.version().payload(), b"test");
    let widened = VersionPin {
        item_id: h.pin.item_id,
        version_id: v2,
    };
    assert_eq!(
        h.reader
            .read_via_handoff(&h.target, &h.dst, &receipt, &widened)
            .unwrap_err(),
        AccessError::Denied
    );
}
