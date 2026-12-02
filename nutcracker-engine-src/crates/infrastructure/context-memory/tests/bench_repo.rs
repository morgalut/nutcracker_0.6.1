use context_application::ports::{IdempotencyOutcome, UnitOfWork};
use context_domain::{
    events::ContextEvent, head::ContextHead, ids::*, item::ContextItem, scope::*,
    version::ContextVersion,
};
use context_memory::MemoryRepository;
#[test]
#[ignore]
fn bench_repo_create() {
    let repo = MemoryRepository::new();
    let t = TenantId::new();
    let a = Actor::from_trusted_boundary("engine", PrincipalKind::Service, t).unwrap();
    let scope = ContextScope::try_new(t, "local", "session", "default", None).unwrap();
    let n = 100_000;
    let s = std::time::Instant::now();
    for i in 0..n {
        let id = ContextItemId::new();
        let v = ContextVersionId::new();
        let mut tx = repo.begin(&a).unwrap();
        tx.insert_item(ContextItem::try_new(id, scope.clone(), "entry").unwrap())
            .unwrap();
        tx.insert_version(ContextVersion::try_new(v, id, 1, None, format!("message {i} xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx").into_bytes()).unwrap()).unwrap();
        tx.compare_and_swap_head(id, None, ContextHead::try_new(id, v, 1).unwrap())
            .unwrap();
        tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "create"))
            .unwrap();
        assert!(matches!(
            tx.reserve_idempotency_key(&format!("add-{i}"), "d")
                .unwrap(),
            IdempotencyOutcome::Reserved
        ));
        tx.commit().unwrap();
    }
    eprintln!("repo only: {:?} per create", s.elapsed() / n);
}
