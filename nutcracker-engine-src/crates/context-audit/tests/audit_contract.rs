use context_audit::{AuditError, AuditEvent, AuditStore, DeliveryState};
use std::path::PathBuf;
fn store() -> (AuditStore, PathBuf) {
    let path = std::env::temp_dir()
        .join(format!("context-audit-{}.json", std::process::id()))
        .join(format!("{}.json", unique()));
    (AuditStore::open(&path).unwrap(), path)
}
/// A store in a directory no other test touches (for tests that manipulate the directory).
fn isolated_store() -> (AuditStore, PathBuf) {
    let dir =
        std::env::temp_dir().join(format!("ctx-audit-iso-{}-{}", std::process::id(), unique()));
    let path = dir.join("audit.json");
    (AuditStore::open(&path).unwrap(), path)
}
fn unique() -> u64 {
    use std::sync::atomic::{AtomicU64, Ordering};
    static N: AtomicU64 = AtomicU64::new(0);
    N.fetch_add(1, Ordering::Relaxed)
}
fn event(id: &str) -> AuditEvent {
    AuditEvent {
        event_id: id.into(),
        tenant_id: "tenant-a".into(),
        kind: "context.committed".into(),
        correlation_id: "trace-1".into(),
        occurred_at_ms: 1,
        principal_id: "alice".into(),
        subject_id: "item-1".into(),
    }
}
#[test]
fn m5b2_001_commit_and_reopen() {
    let (s, p) = store();
    s.append(event("a"), "key", "digest").unwrap();
    drop(s);
    let r = AuditStore::open(p).unwrap();
    assert_eq!(r.audit_count(), 1);
    assert_eq!(r.pending_count(), 1);
}
#[test]
fn m5b2_002_idempotent_replay() {
    let (s, _) = store();
    let a = s.append(event("a"), "key", "digest").unwrap();
    assert_eq!(s.append(event("a"), "key", "digest").unwrap(), a);
    assert_eq!(s.audit_count(), 1);
}
#[test]
fn m5b2_003_conflicting_replay_denied() {
    let (s, _) = store();
    s.append(event("a"), "key", "digest").unwrap();
    assert!(matches!(
        s.append(event("b"), "key", "other"),
        Err(AuditError::Conflict)
    ));
}
#[test]
fn m5b2_004_lease_ack() {
    let (s, _) = store();
    s.append(event("a"), "key", "digest").unwrap();
    let batch = s.lease(10, 20, 5).unwrap();
    assert_eq!(batch.len(), 1);
    assert_eq!(batch[0].event.event_id, "a");
    s.ack("tenant-a", "a", batch[0].lease_token).unwrap();
    assert_eq!(s.pending_count(), 0);
    assert_eq!(s.audit_count(), 1);
}
#[test]
fn m5b2_005_replay_after_lease_timeout() {
    let (s, p) = store();
    s.append(event("a"), "key", "digest").unwrap();
    let first = s.lease(10, 20, 5).unwrap();
    drop(s);
    let s = AuditStore::open(p).unwrap();
    assert!(s.lease(12, 20, 5).unwrap().is_empty());
    let second = s.lease(30, 20, 5).unwrap();
    assert_eq!(second.len(), 1);
    assert_ne!(first[0].lease_token, second[0].lease_token);
    assert!(matches!(
        s.ack("tenant-a", "a", first[0].lease_token),
        Err(AuditError::Conflict)
    ));
}
#[test]
fn m5b2_006_failure_dead_letter() {
    let (s, _) = store();
    s.append(event("a"), "key", "digest").unwrap();
    let first = s.lease(1, 5, 2).unwrap();
    s.fail("tenant-a", "a", first[0].lease_token).unwrap();
    let second = s.lease(3, 5, 2).unwrap();
    s.fail("tenant-a", "a", second[0].lease_token).unwrap();
    assert!(s.lease(5, 5, 2).unwrap().is_empty());
    assert_eq!(s.status("tenant-a", "a"), Some(DeliveryState::DeadLetter));
    assert_eq!(s.audit_count(), 1);
}
#[test]
fn m5b2_007_invalid_record_rejected() {
    let (s, _) = store();
    let mut e = event("a");
    e.kind = " ".into();
    assert!(matches!(
        s.append(e, "key", "digest"),
        Err(AuditError::Invalid)
    ));
    assert_eq!(s.audit_count(), 0);
}
#[test]
fn m5b2_008_failed_open_is_error() {
    let p = std::env::temp_dir().join(format!("context-audit-invalid-{}", unique()));
    std::fs::write(&p, b"not json").unwrap();
    // (the lock file is created next to it; cleaned below)
    assert!(matches!(AuditStore::open(&p), Err(AuditError::Corrupt)));
    let _ = std::fs::remove_file(p);
}
#[test]
fn m5b2_009_tenant_scoped_key() {
    let (s, _) = store();
    s.append(event("a"), "same", "digest").unwrap();
    let mut e = event("b");
    e.tenant_id = "tenant-b".into();
    s.append(e, "same", "digest").unwrap();
    assert_eq!(s.audit_count(), 2);
}
#[test]
fn m5b2_010_no_ack_without_lease() {
    let (s, _) = store();
    s.append(event("a"), "key", "digest").unwrap();
    assert!(matches!(
        s.ack("tenant-a", "a", 42),
        Err(AuditError::Conflict)
    ));
}

// ---- Revision tests (defects found in review of the original M5 Batch 2) ----
use context_application::{
    clock::ManualClock,
    ports::{ContextReadRepository, RepoError, UnitOfWork},
};
use context_domain::{
    events::ContextEvent,
    head::ContextHead,
    ids::{ContextEventId, ContextItemId, ContextVersionId, TenantId},
    item::ContextItem,
    scope::{Actor, ContextScope, PrincipalKind},
    version::ContextVersion,
};
use context_memory::MemoryRepository;
use std::sync::Arc;

#[test]
fn m5b3_011_second_handle_on_the_same_file_is_refused() {
    // Previously two handles silently overwrote each other's snapshots.
    let (s, p) = store();
    assert!(matches!(AuditStore::open(&p), Err(AuditError::Locked)));
    let clone = s.clone();
    drop(s);
    assert!(
        matches!(AuditStore::open(&p), Err(AuditError::Locked)),
        "the lock lives as long as ANY clone of the store"
    );
    drop(clone);
    assert!(AuditStore::open(&p).is_ok(), "released on drop");
}

#[test]
fn m5b3_012_bit_flip_or_truncation_is_detected_as_corrupt() {
    let (s, p) = store();
    s.append(event("a"), "key", "digest").unwrap();
    drop(s);
    let good = std::fs::read(&p).unwrap();
    let mut flipped = good.clone();
    let last = flipped.len() - 3;
    flipped[last] ^= 0x01;
    std::fs::write(&p, &flipped).unwrap();
    assert!(matches!(AuditStore::open(&p), Err(AuditError::Corrupt)));
    std::fs::write(&p, &good[..good.len() - 10]).unwrap();
    assert!(matches!(AuditStore::open(&p), Err(AuditError::Corrupt)));
    std::fs::write(&p, &good).unwrap();
    assert_eq!(AuditStore::open(&p).unwrap().audit_count(), 1);
}

#[test]
fn m5b3_013_legacy_snapshot_is_migrated_and_rewritten_as_v2() {
    let (s, p) = store();
    drop(s);
    let legacy = r#"{"audit":{"a":{"event_id":"a","tenant_id":"tenant-a","kind":"k","correlation_id":"c","occurred_at_ms":1}},
      "outbox":{"a":{"event":{"event_id":"a","tenant_id":"tenant-a","kind":"k","correlation_id":"c","occurred_at_ms":1},
      "state":"Pending","attempts":0,"lease_token":0,"lease_until_ms":0}},
      "keys":{"tenant-a":{"key":["digest",{"event_id":"a"}]}},"next_token":0}"#;
    std::fs::write(&p, legacy).unwrap();
    let s = AuditStore::open(&p).unwrap();
    assert_eq!(s.audit_count(), 1);
    assert_eq!(s.status("tenant-a", "a"), Some(DeliveryState::Pending));
    s.append(event("b"), "k2", "d2").unwrap(); // triggers a v2 write
    drop(s);
    assert!(std::fs::read(&p).unwrap().starts_with(b"ctxaudit.v2 "));
    assert_eq!(AuditStore::open(&p).unwrap().audit_count(), 2);
}

#[test]
fn m5b3_014_event_ids_and_acks_are_tenant_scoped() {
    // Previously tenant B reusing tenant A's event id got a Conflict (an existence oracle).
    let (s, _) = store();
    s.append(event("same-id"), "k1", "d").unwrap();
    let mut other = event("same-id");
    other.tenant_id = "tenant-b".into();
    s.append(other, "k1", "d").unwrap();
    assert_eq!(s.audit_count(), 2);
    let batch = s.lease(10, 20, 5).unwrap();
    assert_eq!(batch.len(), 2);
    let a = batch
        .iter()
        .find(|d| d.event.tenant_id == "tenant-a")
        .unwrap();
    // Acking with the wrong tenant must not touch tenant A's delivery.
    assert!(matches!(
        s.ack("tenant-b", "same-id", a.lease_token),
        Err(AuditError::Conflict)
    ));
    s.ack("tenant-a", "same-id", a.lease_token).unwrap();
    assert_eq!(
        s.status("tenant-a", "same-id"),
        Some(DeliveryState::Delivered)
    );
    assert_eq!(s.status("tenant-b", "same-id"), Some(DeliveryState::Leased));
}

#[test]
fn m5b3_015_stale_temp_file_from_a_crash_does_not_wedge_the_store() {
    let (s, p) = store();
    drop(s);
    std::fs::write(p.with_extension("tmp"), b"half-written").unwrap();
    let s = AuditStore::open(&p).unwrap();
    s.append(event("a"), "key", "digest").unwrap();
    assert_eq!(s.audit_count(), 1);
}

#[test]
fn m5b3_016_dead_letter_can_be_requeued_by_an_operator() {
    let (s, _) = store();
    s.append(event("a"), "key", "digest").unwrap();
    let t1 = s.lease(1, 5, 1).unwrap()[0].lease_token;
    s.fail("tenant-a", "a", t1).unwrap();
    assert!(s.lease(2, 5, 1).unwrap().is_empty());
    assert_eq!(s.dead_letter_count(), 1);
    assert!(matches!(
        s.requeue_dead_letter("tenant-b", "a"),
        Err(AuditError::Conflict)
    ));
    s.requeue_dead_letter("tenant-a", "a").unwrap();
    assert_eq!(s.dead_letter_count(), 0);
    assert_eq!(s.lease(3, 5, 1).unwrap().len(), 1);
}

#[test]
fn m5b3_017_retry_with_a_fresh_event_id_resolves_to_the_original_record() {
    // After a crash the caller retries the same logical request with a new event id.
    let (s, _) = store();
    let first = s.append(event("first-id"), "key", "digest").unwrap();
    let retry = s.append(event("second-id"), "key", "digest").unwrap();
    assert_eq!(first, retry);
    assert_eq!(s.audit_count(), 1);
    assert!(matches!(
        s.append(event("third"), "key", "different-request"),
        Err(AuditError::Conflict)
    ));
}

#[test]
fn m5b3_018_control_characters_cannot_forge_composite_keys() {
    let (s, _) = store();
    let mut e = event("a");
    e.tenant_id = "tenant-a\0b".into();
    assert!(matches!(s.append(e, "k", "d"), Err(AuditError::Invalid)));
    let mut e = event("a\nb");
    e.tenant_id = "tenant-a".into();
    assert!(matches!(s.append(e, "k", "d"), Err(AuditError::Invalid)));
}

fn user(t: TenantId, name: &str) -> Actor {
    Actor::from_trusted_boundary(name, PrincipalKind::User, t).unwrap()
}
fn create_item(
    repo: &MemoryRepository,
    actor: &Actor,
    t: TenantId,
    key: &str,
) -> Result<ContextItemId, RepoError> {
    let scope = ContextScope::try_new(t, "app", "s", "ns", None).unwrap();
    let (id, v) = (ContextItemId::new(), ContextVersionId::new());
    let mut tx = repo.begin(actor)?;
    tx.insert_item(ContextItem::try_new(id, scope, "text").unwrap())?;
    tx.insert_version(ContextVersion::try_new(v, id, 1, None, b"hello".to_vec()).unwrap())?;
    tx.compare_and_swap_head(id, None, ContextHead::try_new(id, v, 1).unwrap())?;
    tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "create"))?;
    tx.reserve_idempotency_key(key, "digest")?;
    tx.commit()?;
    Ok(id)
}

#[test]
fn m5b3_019_context_commit_is_durably_audited_through_the_store() {
    let (store, path) = isolated_store();
    let tenant = TenantId::new();
    let alice = user(tenant, "alice");
    let repo = MemoryRepository::new()
        .with_audit_sink(Arc::new(store.clone()))
        .with_clock(Arc::new(ManualClock::new(42)));
    let id = create_item(&repo, &alice, tenant, "k").unwrap();
    // A same-key retry resolves to the original receipt: Ok, but nothing new is published
    // (the freshly staged item id never becomes visible) and no second audit record is written.
    let retried = create_item(&repo, &alice, tenant, "k").unwrap();
    assert_ne!(retried, id);
    assert!(repo.read_current(&alice, retried).unwrap().is_none());
    drop((repo, store));

    let reopened = AuditStore::open(&path).unwrap();
    let events = reopened.events_for_tenant(&tenant.to_string());
    assert_eq!(
        events.len(),
        1,
        "exactly one durable record survives restart"
    );
    assert_eq!(events[0].kind, "context.create");
    assert_eq!(events[0].principal_id, "alice");
    assert_eq!(events[0].subject_id, id.to_string());
    assert_eq!(events[0].occurred_at_ms, 42);
    assert_eq!(reopened.pending_count(), 1, "and it is queued for delivery");
}

#[test]
fn m5b3_020_audit_storage_failure_fails_the_context_commit_closed() {
    let (store, path) = isolated_store();
    let tenant = TenantId::new();
    let alice = user(tenant, "alice");
    let repo = MemoryRepository::new().with_audit_sink(Arc::new(store));
    // Break durability: the directory vanishes under the open store.
    let dir = path.parent().unwrap().to_path_buf();
    let backup = dir.with_extension("bak");
    std::fs::rename(&dir, &backup).unwrap();

    let err = create_item(&repo, &alice, tenant, "k").unwrap_err();
    assert_eq!(err, RepoError::AuditUnavailable);
    assert_eq!(
        repo.audit_count(),
        0,
        "nothing was published without durable audit"
    );

    // Storage returns; the very same request (same key) now succeeds: the key was not burned.
    std::fs::rename(&backup, &dir).unwrap();
    let id = create_item(&repo, &alice, tenant, "k").unwrap();
    assert!(repo.read_current(&alice, id).unwrap().is_some());
    assert_eq!(repo.audit_count(), 1);
}
