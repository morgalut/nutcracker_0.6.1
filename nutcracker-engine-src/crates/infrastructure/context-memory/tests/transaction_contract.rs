use context_application::{
    clock::ManualClock,
    ports::{
        AuditSink, AuditSinkError, ContextReadRepository, DurableAuditRecord, IdempotencyOutcome,
        RepoError, UnitOfWork,
    },
};
use context_domain::{
    events::ContextEvent,
    head::ContextHead,
    ids::{AgentId, ContextEventId, ContextItemId, ContextVersionId, TenantId},
    item::ContextItem,
    scope::{Actor, ContextScope, PrincipalKind},
    version::ContextVersion,
};
use context_memory::MemoryRepository;
use std::{
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Barrier, Mutex,
    },
    thread,
};

fn user(tenant: TenantId, name: &str) -> Actor {
    Actor::from_trusted_boundary(name, PrincipalKind::User, tenant).unwrap()
}

fn create(
    repo: &MemoryRepository,
    actor: &Actor,
    scope: ContextScope,
    key: &str,
) -> Result<(ContextItemId, ContextVersionId), RepoError> {
    let id = ContextItemId::new();
    let v = ContextVersionId::new();
    let mut tx = repo.begin(actor)?;
    tx.insert_item(ContextItem::try_new(id, scope, "text").unwrap())?;
    tx.insert_version(ContextVersion::try_new(v, id, 1, None, b"first".to_vec()).unwrap())?;
    tx.compare_and_swap_head(id, None, ContextHead::try_new(id, v, 1).unwrap())?;
    tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "create"))?;
    tx.reserve_idempotency_key(key, &format!("digest-{key}"))?;
    tx.commit()?;
    Ok((id, v))
}

fn fixture() -> (MemoryRepository, Actor, ContextItemId, ContextVersionId) {
    let repo = MemoryRepository::new();
    let tenant = TenantId::new();
    let actor = user(tenant, "owner");
    let scope = ContextScope::try_new(tenant, "app", "session", "default", None).unwrap();
    let (id, v) = create(&repo, &actor, scope, "create").unwrap();
    (repo, actor, id, v)
}

fn correct(
    repo: &MemoryRepository,
    actor: &Actor,
    id: ContextItemId,
    prior: ContextVersionId,
    key: &str,
) -> Result<(), RepoError> {
    let v = ContextVersionId::new();
    let mut tx = repo.begin(actor)?;
    tx.insert_version(ContextVersion::try_new(v, id, 2, Some(prior), b"second".to_vec()).unwrap())?;
    tx.compare_and_swap_head(id, Some(1), ContextHead::try_new(id, v, 2).unwrap())?;
    tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "correct"))?;
    tx.reserve_idempotency_key(key, key)?;
    tx.commit()?;
    Ok(())
}

#[test]
fn m2_001_atomic_create_and_read() {
    let (r, a, id, _) = fixture();
    let (h, v) = r.read_current(&a, id).unwrap().unwrap();
    assert_eq!(h.revision(), 1);
    assert_eq!(v.payload(), b"first");
    assert_eq!(r.audit_count(), 1);
}

#[test]
fn m2_002_failed_cas_rolls_back() {
    let (r, a, id, prior) = fixture();
    let bad = ContextVersionId::new();
    let mut tx = r.begin(&a).unwrap();
    tx.insert_version(ContextVersion::try_new(bad, id, 2, Some(prior), b"bad".to_vec()).unwrap())
        .unwrap();
    tx.compare_and_swap_head(id, Some(99), ContextHead::try_new(id, bad, 2).unwrap())
        .unwrap();
    tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "correct"))
        .unwrap();
    tx.reserve_idempotency_key("bad", "digest").unwrap();
    assert_eq!(tx.commit().unwrap_err(), RepoError::Conflict);
    assert_eq!(r.list_versions(&a, id).unwrap().len(), 1);
    assert_eq!(r.audit_count(), 1);
    // The failed attempt must not have consumed its idempotency key.
    let mut tx = r.begin(&a).unwrap();
    assert_eq!(
        tx.reserve_idempotency_key("bad", "other-digest").unwrap(),
        IdempotencyOutcome::Reserved
    );
}

#[test]
fn m2_003_idempotency_replay_and_conflict() {
    let (r, a, _, _) = fixture();
    let mut tx = r.begin(&a).unwrap();
    assert!(matches!(
        tx.reserve_idempotency_key("create", "digest-create")
            .unwrap(),
        IdempotencyOutcome::Replay(_)
    ));
    tx.rollback();
    let mut tx = r.begin(&a).unwrap();
    assert_eq!(
        tx.reserve_idempotency_key("create", "different"),
        Err(RepoError::Conflict)
    );
}

#[test]
fn m2_004_cross_tenant_read_is_indistinguishable_from_absent() {
    let (r, _, id, _) = fixture();
    let other = user(TenantId::new(), "other");
    assert_eq!(r.read_current(&other, id), Ok(None));
    assert_eq!(r.get_item(&other, id), Ok(None));
    assert_eq!(r.list_versions(&other, id), Ok(vec![]));
    // Same answer as for an id that never existed.
    assert_eq!(r.read_current(&other, ContextItemId::new()), Ok(None));
    assert_eq!(r.audit_events(&other, id), Ok(vec![]));
}

#[test]
fn m2_005_100_concurrent_corrections_one_winner() {
    let (r, a, id, prior) = fixture();
    let barrier = Arc::new(Barrier::new(100));
    let mut handles = vec![];
    for n in 0..100 {
        let repo = r.clone();
        let actor = a.clone();
        let b = barrier.clone();
        handles.push(thread::spawn(move || {
            b.wait();
            correct(&repo, &actor, id, prior, &format!("correction-{n}"))
        }));
    }
    let successes = handles
        .into_iter()
        .map(|h| h.join().expect("worker thread panicked"))
        .filter(Result::is_ok)
        .count();
    assert_eq!(successes, 1);
    assert_eq!(r.list_versions(&a, id).unwrap().len(), 2);
    assert_eq!(r.audit_count(), 2);
}

#[test]
fn m2_006_audit_rejection_prevents_commit() {
    let (r, a, id, prior) = fixture();
    let mut tx = r.begin(&a).unwrap();
    let v = ContextVersionId::new();
    tx.insert_version(ContextVersion::try_new(v, id, 2, Some(prior), b"new".to_vec()).unwrap())
        .unwrap();
    tx.compare_and_swap_head(id, Some(1), ContextHead::try_new(id, v, 2).unwrap())
        .unwrap();
    assert_eq!(
        tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "")),
        Err(RepoError::AuditRejected)
    );
    assert_eq!(tx.commit().unwrap_err(), RepoError::Integrity);
    assert_eq!(r.list_versions(&a, id).unwrap().len(), 1);
}

// ---- Revision tests: defects found in review of the original M2 ----

#[test]
fn m2_007_idempotency_keys_are_tenant_scoped() {
    // Previously keys were global: tenant B reusing "create" got tenant A's receipt (or a
    // Conflict that proved A's key existed).
    let (r, _a, _, _) = fixture();
    let tb = TenantId::new();
    let b = user(tb, "owner");
    let mut tx = r.begin(&b).unwrap();
    assert_eq!(
        tx.reserve_idempotency_key("create", "digest-create")
            .unwrap(),
        IdempotencyOutcome::Reserved,
        "same key + same digest in another tenant must NOT replay tenant A's receipt"
    );
    tx.rollback();
    let mut tx = r.begin(&b).unwrap();
    assert_eq!(
        tx.reserve_idempotency_key("create", "unrelated").unwrap(),
        IdempotencyOutcome::Reserved,
        "a different digest in another tenant must NOT conflict"
    );
}

#[test]
fn m2_008_idempotency_keys_are_principal_scoped_within_a_tenant() {
    let (r, a, _, _) = fixture();
    let colleague = user(a.authenticated_tenant(), "colleague");
    let mut tx = r.begin(&colleague).unwrap();
    assert_eq!(
        tx.reserve_idempotency_key("create", "digest-create")
            .unwrap(),
        IdempotencyOutcome::Reserved
    );
}

#[test]
fn m2_009_cross_tenant_write_denied_with_no_side_effects() {
    // Previously the write path had no actor at all.
    let (r, a, id, prior) = fixture();
    let attacker = user(TenantId::new(), "attacker");
    let v = ContextVersionId::new();
    let mut tx = r.begin(&attacker).unwrap();
    tx.insert_version(ContextVersion::try_new(v, id, 2, Some(prior), b"evil".to_vec()).unwrap())
        .unwrap();
    tx.compare_and_swap_head(id, Some(1), ContextHead::try_new(id, v, 2).unwrap())
        .unwrap();
    tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "correct"))
        .unwrap();
    tx.reserve_idempotency_key("k", "d").unwrap();
    assert_eq!(tx.commit().unwrap_err(), RepoError::NotFound);
    assert_eq!(r.list_versions(&a, id).unwrap().len(), 1);
    assert_eq!(r.audit_count(), 1);
}

#[test]
fn m2_010_authorization_precedes_conflict_so_foreign_actors_learn_nothing() {
    let (r, _, id, prior) = fixture();
    let attacker = user(TenantId::new(), "attacker");
    let v = ContextVersionId::new();
    let mut tx = r.begin(&attacker).unwrap();
    tx.insert_version(ContextVersion::try_new(v, id, 2, Some(prior), b"x".to_vec()).unwrap())
        .unwrap();
    // Wrong expected revision: an unauthorized caller must get NotFound, not Conflict.
    tx.compare_and_swap_head(id, Some(42), ContextHead::try_new(id, v, 43).unwrap())
        .unwrap();
    tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "correct"))
        .unwrap();
    tx.reserve_idempotency_key("k", "d").unwrap();
    assert_eq!(tx.commit().unwrap_err(), RepoError::NotFound);
}

#[test]
fn m2_011_agent_private_items_are_not_readable_by_other_agents() {
    let repo = MemoryRepository::new();
    let tenant = TenantId::new();
    let owner = AgentId::new();
    let scope = ContextScope::try_new(tenant, "app", "s", "ns", Some(owner)).unwrap();
    let owner_actor =
        Actor::from_trusted_boundary(&owner.to_string(), PrincipalKind::Agent, tenant).unwrap();
    let (id, _) = create(&repo, &owner_actor, scope.clone(), "k").unwrap();
    let other =
        Actor::from_trusted_boundary(&AgentId::new().to_string(), PrincipalKind::Agent, tenant)
            .unwrap();
    assert_eq!(repo.read_current(&other, id), Ok(None));
    assert!(repo.read_current(&owner_actor, id).unwrap().is_some());
    // And another agent cannot write into the owner's private scope.
    let r = create(&repo, &other, scope, "k2");
    assert_eq!(r.unwrap_err(), RepoError::AccessDenied);
}

#[test]
fn m2_012_replay_after_staging_commits_to_original_receipt() {
    let (r, a, id, prior) = fixture();
    correct(&r, &a, id, prior, "same").unwrap();
    // Identical retry: stages writes, discovers the replay, and commit returns Ok
    // without publishing a second version or event.
    correct(&r, &a, id, prior, "same").unwrap();
    assert_eq!(r.list_versions(&a, id).unwrap().len(), 2);
    assert_eq!(r.audit_count(), 2);
}

#[test]
fn m2_013_concurrent_identical_retries_publish_exactly_once() {
    let (r, a, id, prior) = fixture();
    let barrier = Arc::new(Barrier::new(50));
    let hs: Vec<_> = (0..50)
        .map(|_| {
            let (repo, actor, b) = (r.clone(), a.clone(), barrier.clone());
            thread::spawn(move || {
                b.wait();
                correct(&repo, &actor, id, prior, "one-key")
            })
        })
        .collect();
    let oks = hs
        .into_iter()
        .map(|h| h.join().unwrap())
        .filter(Result::is_ok)
        .count();
    assert_eq!(
        oks, 50,
        "every identical retry resolves to the original receipt"
    );
    assert_eq!(r.list_versions(&a, id).unwrap().len(), 2);
    assert_eq!(r.audit_count(), 2);
}

#[test]
fn m2_014_key_and_action_validation() {
    let (r, a, _, _) = fixture();
    let mut tx = r.begin(&a).unwrap();
    assert!(tx.reserve_idempotency_key(&"k".repeat(129), "d").is_err());
    assert!(tx.reserve_idempotency_key("bad\nkey", "d").is_err());
    assert!(tx.reserve_idempotency_key("k", &"d".repeat(257)).is_err());
    let id = ContextItemId::new();
    for bad in ["has space", "semi;colon", &"a".repeat(129)] {
        assert_eq!(
            tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, bad)),
            Err(RepoError::AuditRejected)
        );
    }
}

#[test]
fn m2_015_audit_is_stamped_with_actor_and_trusted_clock() {
    let clock = Arc::new(ManualClock::new(1_000));
    let repo = MemoryRepository::new().with_clock(clock.clone());
    let tenant = TenantId::new();
    let actor = user(tenant, "alice");
    let scope = ContextScope::try_new(tenant, "app", "s", "ns", None).unwrap();
    let (id, _) = create(&repo, &actor, scope, "k").unwrap();
    let events = repo.audit_events(&actor, id).unwrap();
    assert_eq!(events.len(), 1);
    assert_eq!(events[0].principal_id, "alice");
    assert_eq!(events[0].occurred_at_ms, 1_000);
    assert_eq!(events[0].action, "create");
}

#[derive(Default)]
struct RecordingSink {
    fail: AtomicBool,
    records: Mutex<Vec<DurableAuditRecord>>,
}
impl AuditSink for RecordingSink {
    fn append(&self, record: &DurableAuditRecord) -> Result<(), AuditSinkError> {
        if self.fail.load(Ordering::SeqCst) {
            return Err(AuditSinkError::Unavailable);
        }
        self.records.lock().unwrap().push(record.clone());
        Ok(())
    }
}

#[test]
fn m2_016_durable_audit_failure_fails_closed_and_leaves_no_trace() {
    let sink = Arc::new(RecordingSink::default());
    let repo = MemoryRepository::new().with_audit_sink(sink.clone());
    assert!(repo.has_durable_audit());
    let tenant = TenantId::new();
    let actor = user(tenant, "alice");
    let scope = ContextScope::try_new(tenant, "app", "s", "ns", None).unwrap();

    sink.fail.store(true, Ordering::SeqCst);
    let err = create(&repo, &actor, scope.clone(), "k").unwrap_err();
    assert_eq!(err, RepoError::AuditUnavailable);
    assert_eq!(repo.audit_count(), 0, "nothing published when audit fails");

    // The failed attempt did not burn the idempotency key: retry succeeds after recovery.
    sink.fail.store(false, Ordering::SeqCst);
    let (id, _) = create(&repo, &actor, scope, "k").unwrap();
    assert!(repo.read_current(&actor, id).unwrap().is_some());
    assert_eq!(sink.records.lock().unwrap().len(), 1);
}

#[test]
fn m5b4_022_uncertain_sink_publishes_nothing() {
    #[derive(Default)]
    struct UncertainSink(Mutex<Option<DurableAuditRecord>>);
    impl AuditSink for UncertainSink {
        fn append(&self, record: &DurableAuditRecord) -> Result<(), AuditSinkError> {
            *self.0.lock().unwrap() = Some(record.clone());
            Err(AuditSinkError::Uncertain)
        }
    }

    let sink = Arc::new(UncertainSink::default());
    let repo = MemoryRepository::new().with_audit_sink(sink.clone());
    let tenant = TenantId::new();
    let actor = user(tenant, "alice");
    let scope = ContextScope::try_new(tenant, "app", "s", "ns", None).unwrap();
    assert_eq!(
        create(&repo, &actor, scope, "key"),
        Err(RepoError::AuditUncertain)
    );
    assert_eq!(repo.audit_count(), 0);
    let subject = sink.0.lock().unwrap().as_ref().unwrap().subject_id.clone();
    let id = subject.parse::<ContextItemId>().unwrap();
    assert!(repo.read_current(&actor, id).unwrap().is_none());
}

#[test]
fn m2_017_durable_audit_record_contents_and_replay_does_not_reaudit() {
    let sink = Arc::new(RecordingSink::default());
    let clock = Arc::new(ManualClock::new(7));
    let repo = MemoryRepository::new()
        .with_audit_sink(sink.clone())
        .with_clock(clock);
    let tenant = TenantId::new();
    let actor = user(tenant, "alice");
    let scope = ContextScope::try_new(tenant, "app", "s", "ns", None).unwrap();
    let (id, v) = create(&repo, &actor, scope, "k").unwrap();
    {
        let recs = sink.records.lock().unwrap();
        assert_eq!(recs.len(), 1);
        assert_eq!(recs[0].tenant_id, tenant.to_string());
        assert_eq!(recs[0].principal_id, "alice");
        assert_eq!(recs[0].kind, "context.create");
        assert_eq!(recs[0].subject_id, id.to_string());
        assert_eq!(recs[0].occurred_at_ms, 7);
        assert_eq!(recs[0].idempotency_key, "k");
    }
    correct(&repo, &actor, id, v, "c1").unwrap();
    correct(&repo, &actor, id, v, "c1").unwrap(); // replay
    assert_eq!(sink.records.lock().unwrap().len(), 2);
}
