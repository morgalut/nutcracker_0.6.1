use context_manager::{ContextManager, NewEntry, Policy, Role};

#[test]
fn dense_candidate_survives_a_full_keyword_candidate_list() {
    let mut manager = ContextManager::new(Policy::default()).unwrap();
    for _ in 0..400 {
        manager.add(NewEntry::new(Role::User, "billing")).unwrap();
    }
    let dense = manager.add(NewEntry::new(Role::User, "invoices")).unwrap();
    manager.set_vectors(dense, &[vec![1.0, 0.0]]).unwrap();

    for channels in [8, 9] {
        let hits = manager.search_with("billing", 1, channels, Some(&[1.0, 0.0]));
        assert_eq!(hits[0].id, dense);
        assert!(hits[0].channels.iter().any(|channel| channel == "dense#1"));
    }
}

#[test]
fn hidden_rare_match_cannot_suppress_common_term_fallback() {
    let mut manager = ContextManager::new(Policy::default()).unwrap();
    for _ in 0..51 {
        manager.add(NewEntry::new(Role::User, "billing")).unwrap();
    }
    let hidden = manager
        .add(NewEntry::new(Role::User, "pomegranate"))
        .unwrap();
    manager.quarantine(hidden, "excluded").unwrap();

    let hits = manager.search_with("billing pomegranate", 5, 1, None);
    assert_eq!(hits.len(), 5);
    assert!(hits.iter().all(|hit| hit.id != hidden && hit.score > 0.0));
}

#[test]
#[ignore = "manual end-to-end retrieval benchmark"]
fn bench_dense_retrieval_top_k() {
    use std::{hint::black_box, time::Instant};

    for (entries, dimensions) in [(4096, 32), (32768, 32), (4096, 384)] {
        let mut manager = ContextManager::new(Policy::default()).unwrap();
        for i in 0..entries {
            let id = manager.add(NewEntry::new(Role::User, "billing")).unwrap();
            let row = (0..dimensions)
                .map(|j| (((i + 1) * (j + 3) + (i ^ j)) % 101) as f32 + 1.0)
                .collect();
            manager.set_vectors(id, &[row]).unwrap();
        }
        let query = vec![1.0; dimensions];
        let mut samples = Vec::new();
        for run in 0..320 {
            let start = Instant::now();
            let results = manager.search_with("billing", 20, 8, Some(&query));
            assert_eq!(black_box(results).len(), 20);
            if run >= 20 {
                samples.push(start.elapsed());
            }
        }
        samples.sort_unstable();
        eprintln!(
            "{entries}×{dimensions}: median {:?}, p95 {:?}",
            samples[150], samples[284]
        );
    }
}
