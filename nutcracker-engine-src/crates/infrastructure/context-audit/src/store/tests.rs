use super::*;
use std::sync::atomic::{AtomicU64, Ordering};

fn store() -> (AuditStore, PathBuf) {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let path = std::env::temp_dir()
        .join(format!("audit-uncertain-{}", std::process::id()))
        .join(format!("{}.json", NEXT.fetch_add(1, Ordering::Relaxed)));
    (AuditStore::open(&path).unwrap(), path)
}

fn event(id: &str) -> AuditEvent {
    AuditEvent {
        event_id: id.into(),
        tenant_id: "tenant".into(),
        kind: "context.create".into(),
        correlation_id: "trace".into(),
        occurred_at_ms: 1,
        principal_id: "alice".into(),
        subject_id: "subject".into(),
    }
}

fn fail_next_sync(store: &AuditStore) {
    store
        .shared
        .fail_next_dir_sync
        .store(true, Ordering::Relaxed);
}

fn uncertain_append(store: &AuditStore) {
    fail_next_sync(store);
    assert_eq!(
        store.append(event("first"), "key", "digest"),
        Err(AuditError::Uncertain)
    );
}

#[test]
fn c01_dir_sync_failure_is_uncertain_and_poisons() {
    let (store, path) = store();
    assert!(!store.needs_reopen());
    uncertain_append(&store);
    assert!(store.needs_reopen());
    assert_eq!(store.audit_count(), 0);
    assert!(store.events_for_tenant("tenant").is_empty());
    assert_eq!(decode(&fs::read(path).unwrap()).unwrap().audit.len(), 1);
}

#[test]
fn c02_poisoned_store_never_overwrites_the_uncertain_record() {
    let (store, path) = store();
    uncertain_append(&store);
    let bytes = fs::read(&path).unwrap();
    assert_eq!(store.append(event(""), "", ""), Err(AuditError::Uncertain));
    assert_eq!(store.lease(0, 0, 0).unwrap_err(), AuditError::Uncertain);
    assert_eq!(store.ack("tenant", "first", 1), Err(AuditError::Uncertain));
    assert_eq!(store.fail("tenant", "first", 1), Err(AuditError::Uncertain));
    assert_eq!(
        store.requeue_dead_letter("tenant", "first"),
        Err(AuditError::Uncertain)
    );
    assert_eq!(fs::read(path).unwrap(), bytes);
}

#[test]
fn c03_poisoned_retry_never_replays_or_conflicts() {
    let (store, _) = store();
    uncertain_append(&store);
    for digest in ["digest", "different"] {
        assert_eq!(
            store.append(event("second"), "key", digest),
            Err(AuditError::Uncertain)
        );
    }
}

#[test]
fn c04_reopen_reconciles_from_disk() {
    let (store, path) = store();
    uncertain_append(&store);
    drop(store);
    let reopened = AuditStore::open(path).unwrap();
    assert!(!reopened.needs_reopen());
    assert_eq!(reopened.audit_count(), 1);
    assert_eq!(
        reopened
            .append(event("second"), "key", "digest")
            .unwrap()
            .event_id,
        "first"
    );
    assert_eq!(
        reopened.append(event("second"), "key", "different"),
        Err(AuditError::Conflict)
    );
}

#[test]
fn c05_clones_share_poison_and_keep_the_lock() {
    let (store, path) = store();
    let clone = store.clone();
    uncertain_append(&store);
    drop(store);
    assert!(clone.needs_reopen());
    assert!(matches!(AuditStore::open(&path), Err(AuditError::Locked)));
    drop(clone);
    assert!(AuditStore::open(path).is_ok());
}

#[test]
fn c06_uncertain_lease_is_redelivered_after_reopen() {
    let (store, path) = store();
    store.append(event("first"), "key", "digest").unwrap();
    fail_next_sync(&store);
    assert_eq!(store.lease(0, 10, 3).unwrap_err(), AuditError::Uncertain);
    assert_eq!(
        store.status("tenant", "first"),
        Some(DeliveryState::Pending)
    );
    drop(store);
    let reopened = AuditStore::open(path).unwrap();
    assert!(reopened.lease(9, 10, 3).unwrap().is_empty());
    let deliveries = reopened.lease(10, 10, 3).unwrap();
    assert_eq!(deliveries.len(), 1);
    assert_eq!(deliveries[0].event.event_id, "first");
    assert_eq!(deliveries[0].attempts, 2);
}
