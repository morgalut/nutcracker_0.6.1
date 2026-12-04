use context_assembly::{plan, AssemblyError, AssemblyPolicy, Candidate, ExclusionReason};
use context_domain::ids::{ContextItemId, ContextVersionId};
fn policy(budget: u64) -> AssemblyPolicy {
    AssemblyPolicy {
        policy_version: "p1".into(),
        tokenizer_version: "estimate-v1".into(),
        max_input_tokens: budget,
        reserved_output_tokens: 10,
        framing_margin_tokens: 5,
    }
}
fn candidate(tokens: u64, required: bool, priority: i64) -> Candidate {
    Candidate {
        item_id: ContextItemId::new(),
        version_id: ContextVersionId::new(),
        token_estimate: tokens,
        required,
        priority,
        requires: vec![],
    }
}
#[test]
fn m4_001_deterministic_order_independent_of_input() {
    let a = candidate(10, false, 3);
    let b = candidate(10, true, 2);
    let c = candidate(10, false, 3);
    let p = policy(100);
    let x = plan(&[a.clone(), b.clone(), c.clone()], &p).unwrap();
    let y = plan(&[c, b, a], &p).unwrap();
    assert_eq!(x, y);
}
#[test]
fn m4_002_required_overflow_fails_closed() {
    let a = candidate(100, true, 1);
    assert_eq!(
        plan(&[a], &policy(30)),
        Err(AssemblyError::InsufficientContextBudget)
    );
}
#[test]
fn m4_003_duplicate_version_not_double_counted() {
    let a = candidate(10, true, 1);
    let result = plan(&[a.clone(), a], &policy(30)).unwrap();
    assert_eq!(result.estimated_input_tokens, 10);
    assert_eq!(result.excluded[0].reason, ExclusionReason::DuplicateVersion);
}
#[test]
fn m4_004_missing_dependency_fails() {
    let mut a = candidate(10, true, 1);
    a.requires.push(ContextVersionId::new());
    assert_eq!(
        plan(&[a], &policy(100)),
        Err(AssemblyError::MissingDependency)
    );
}
#[test]
fn m4_005_required_dependency_retained() {
    let mut a = candidate(10, true, 1);
    let b = candidate(10, false, -10);
    a.requires.push(b.version_id);
    let m = plan(&[a, b], &policy(35)).unwrap();
    assert_eq!(m.selected.len(), 2);
}
#[test]
fn m4_006_optional_dropped_before_required() {
    let a = candidate(10, true, 0);
    let b = candidate(20, false, 100);
    let m = plan(&[a, b], &policy(30)).unwrap();
    assert_eq!(m.selected.len(), 1);
    assert_eq!(m.estimated_input_tokens, 10);
}
#[test]
fn m4_007_two_versions_same_item_rejected() {
    let a = candidate(10, false, 1);
    let mut b = candidate(10, false, 2);
    b.item_id = a.item_id;
    assert_eq!(
        plan(&[a, b], &policy(100)),
        Err(AssemblyError::ConflictingVersions)
    );
}
#[test]
fn m4_008_budget_underflow_fails() {
    assert_eq!(
        plan(&[], &policy(12)),
        Err(AssemblyError::InsufficientContextBudget)
    );
}
#[test]
fn m4_009_dependency_cycle_rejected() {
    let mut a = candidate(10, true, 1);
    let mut b = candidate(10, false, 1);
    a.requires.push(b.version_id);
    b.requires.push(a.version_id);
    assert_eq!(
        plan(&[a, b], &policy(100)),
        Err(AssemblyError::CyclicDependency)
    );
}

// ---------------------------------------------------------------------------
// Revision tests (defects found in review of the original M4)
// ---------------------------------------------------------------------------
use context_assembly::{plan_authorized, AuthorizedCandidate, MAX_DEPENDENCIES_PER_CANDIDATE};

#[test]
fn m4_010_deep_dependency_chain_does_not_overflow_a_small_stack() {
    // The original used recursion; a chain this deep needs far more than 128 KiB of stack.
    let handle = std::thread::Builder::new()
        .stack_size(128 * 1024)
        .spawn(|| {
            let mut chain: Vec<Candidate> = (0..9_000).map(|_| candidate(1, false, 0)).collect();
            for i in 1..chain.len() {
                let prev = chain[i - 1].version_id;
                chain[i].requires.push(prev);
            }
            chain[8_999].required = true;
            let m = plan(&chain, &policy(100_000)).unwrap();
            assert_eq!(m.selected.len(), 9_000);
        })
        .unwrap();
    handle.join().expect("planner must not overflow the stack");
}

#[test]
fn m4_011_cycle_among_optional_candidates_is_rejected() {
    let mut a = candidate(1, false, 0);
    let mut b = candidate(1, false, 0);
    let mut c = candidate(1, false, 0);
    a.requires.push(b.version_id);
    b.requires.push(c.version_id);
    c.requires.push(a.version_id);
    assert_eq!(
        plan(&[a, b, c], &policy(100)),
        Err(AssemblyError::CyclicDependency)
    );
}

#[test]
fn m4_012_dependency_fanout_is_capped() {
    let mut a = candidate(1, false, 0);
    a.requires = (0..=MAX_DEPENDENCIES_PER_CANDIDATE)
        .map(|_| ContextVersionId::new())
        .collect();
    assert_eq!(plan(&[a], &policy(100)), Err(AssemblyError::InvalidInput));
}

#[test]
fn m4_013_optional_closure_is_all_or_nothing() {
    // Optional X needs Y; together they do not fit. Neither may be partially selected.
    let y = candidate(30, false, 0);
    let mut x = candidate(30, false, 99);
    x.requires.push(y.version_id);
    let small = candidate(5, false, 1);
    let m = plan(&[x.clone(), y.clone(), small.clone()], &policy(50)).unwrap(); // 35 available
    assert!(m.selected.contains(&small.version_id));
    assert!(!m.selected.contains(&x.version_id));
    // y alone fits (30 + 5 = 35) and is allowed on its own merit.
    assert!(m
        .excluded
        .iter()
        .any(|e| e.version_id == x.version_id && e.reason == ExclusionReason::Budget));
}

#[test]
fn m4_014_manifest_digest_is_order_independent_and_sensitive() {
    let a = Candidate {
        item_id: "11111111-1111-7111-8111-111111111111".parse().unwrap(),
        version_id: "22222222-2222-7222-8222-222222222222".parse().unwrap(),
        token_estimate: 10,
        required: true,
        priority: 2,
        requires: vec![],
    };
    let b = Candidate {
        item_id: "33333333-3333-7333-8333-333333333333".parse().unwrap(),
        version_id: "44444444-4444-7444-8444-444444444444".parse().unwrap(),
        token_estimate: 10,
        required: false,
        priority: 1,
        requires: vec![],
    };
    let p = policy(100);
    let m1 = plan(&[a.clone(), b.clone()], &p).unwrap();
    let m2 = plan(&[b.clone(), a.clone()], &p).unwrap();
    assert_eq!(m1.digest, m2.digest);
    assert_eq!(
        m1.digest.to_hex(),
        "80d5174b124bca7994be0a9ea3d53353845f8541ea938e7c704142c7817eb18e"
    );

    let mut other_policy = p.clone();
    other_policy.policy_version = "p2".into();
    assert_ne!(
        m1.digest,
        plan(&[a.clone(), b.clone()], &other_policy).unwrap().digest
    );

    let mut tighter = p.clone();
    tighter.max_input_tokens = 30; // 15 available: b dropped
    assert_ne!(m1.digest, plan(&[a, b], &tighter).unwrap().digest);
}

#[test]
fn m4_015_label_lengths_are_bounded() {
    let mut p = policy(100);
    p.policy_version = "x".repeat(257);
    assert_eq!(plan(&[], &p), Err(AssemblyError::InvalidInput));
}

#[test]
fn m4_016_ten_thousand_candidates_complete_and_respect_budget() {
    let cands: Vec<Candidate> = (0..10_000)
        .map(|i| candidate(1, false, i64::from(i % 7)))
        .collect();
    let m = plan(&cands, &policy(1_015)).unwrap(); // 1_000 available
    assert_eq!(m.selected.len(), 1_000);
    assert_eq!(m.estimated_input_tokens, 1_000);
    assert_eq!(m.excluded.len(), 9_000);
}

mod authorized_input {
    use super::*;
    use context_application::{clock::ManualClock, ports::UnitOfWork};
    use context_auth::{HandoffRegistry, InMemoryDenialLog};
    use context_domain::{
        events::ContextEvent,
        head::ContextHead,
        ids::{AgentId, ContextEventId, TenantId},
        item::ContextItem,
        scope::{Actor, ContextScope, PrincipalKind},
        version::ContextVersion,
    };
    use context_memory::MemoryRepository;
    use std::sync::Arc;

    #[test]
    fn m4_017_only_facade_authorized_versions_become_candidates() {
        let tenant = TenantId::new();
        let owner = AgentId::new();
        let scope = ContextScope::try_new(tenant, "app", "s", "ns", Some(owner)).unwrap();
        let owner_actor =
            Actor::from_trusted_boundary(&owner.to_string(), PrincipalKind::Agent, tenant).unwrap();
        let svc = Actor::from_trusted_boundary("svc", PrincipalKind::Service, tenant).unwrap();
        let repo = MemoryRepository::new();
        let (id, v) = (ContextItemId::new(), ContextVersionId::new());
        let mut tx = repo.begin(&owner_actor).unwrap();
        tx.insert_item(ContextItem::try_new(id, scope, "text").unwrap())
            .unwrap();
        tx.insert_version(ContextVersion::try_new(v, id, 1, None, b"hello".to_vec()).unwrap())
            .unwrap();
        tx.compare_and_swap_head(id, None, ContextHead::try_new(id, v, 1).unwrap())
            .unwrap();
        tx.append_audit_event(ContextEvent::new(ContextEventId::new(), id, "create"))
            .unwrap();
        tx.reserve_idempotency_key("k", "d").unwrap();
        tx.commit().unwrap();

        let reader = context_auth::AuthorizedReader::new(
            repo,
            HandoffRegistry::new(),
            svc,
            Arc::new(ManualClock::new(0)),
            Arc::new(InMemoryDenialLog::default()),
        )
        .unwrap();

        let stranger =
            Actor::from_trusted_boundary(&AgentId::new().to_string(), PrincipalKind::Agent, tenant)
                .unwrap();
        // A non-owner cannot obtain an AuthorizedVersion, hence cannot build a candidate.
        assert!(reader.read_current(&stranger, id).is_err());

        let authorized = reader.read_current(&owner_actor, id).unwrap();
        let cand = AuthorizedCandidate::new(&authorized, 5, true, 0, vec![]);
        let m = plan_authorized(&[cand], &policy(100)).unwrap();
        assert_eq!(m.selected, vec![v]);
    }
}
