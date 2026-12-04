use context_manager::{
    ContextManager, Error, Focus, NewEntry, Policy, Role, MAX_ENTRY_TOKENS,
    MAX_MESSAGE_OVERHEAD_TOKENS,
};

fn session() -> (ContextManager, u64) {
    let mut manager = ContextManager::new(Policy::default()).unwrap();
    let id = manager
        .add(NewEntry::new(Role::User, "original content"))
        .unwrap();
    (manager, id)
}

fn oversized_entry() -> NewEntry {
    let mut entry = NewEntry::new(Role::User, "oversized content");
    entry.tokens = Some(u64::MAX);
    entry
}

fn check_builds(manager: &mut ContextManager) {
    manager.build().unwrap();
    manager
        .build_with(Some(&Focus {
            task: "original content".into(),
            ..Focus::default()
        }))
        .unwrap();
}

fn check_rejection(manager: &mut ContextManager, saved: &str, id: u64) {
    assert_eq!(manager.save().unwrap(), saved);
    assert_eq!(manager.len(), 1);
    assert_eq!(manager.versions(id).unwrap().len(), 1);
    assert_eq!(manager.restore(id).unwrap(), "original content");
    assert_eq!(manager.search("original", 10)[0].id, id);
    assert!(manager.search("oversized", 10).is_empty());
}

#[test]
fn oversized_add() {
    let (mut manager, id) = session();
    let saved = manager.save().unwrap();
    let result = manager.add(oversized_entry());
    check_builds(&mut manager);
    assert!(matches!(result, Err(Error::InvalidEntry(_))));
    check_rejection(&mut manager, &saved, id);
}

#[test]
fn oversized_correction() {
    let (mut manager, id) = session();
    let saved = manager.save().unwrap();
    let result = manager.correct(id, "oversized correction".into(), Some(u64::MAX));
    check_builds(&mut manager);
    assert!(matches!(result, Err(Error::InvalidEntry(_))));
    check_rejection(&mut manager, &saved, id);
}

#[test]
fn oversized_compaction() {
    let (mut manager, id) = session();
    let saved = manager.save().unwrap();
    let result = manager.compact(vec![id], "oversized summary".into(), Some(u64::MAX), 0);
    check_builds(&mut manager);
    assert!(matches!(result, Err(Error::InvalidEntry(_))));
    check_rejection(&mut manager, &saved, id);
}

fn oversized_policy() -> Policy {
    Policy {
        per_message_overhead_tokens: u64::MAX,
        ..Policy::default()
    }
}

#[test]
fn oversized_overhead_on_new() {
    let result = ContextManager::new(oversized_policy());
    if let Ok(mut manager) = result {
        manager
            .add(NewEntry::new(Role::User, "original content"))
            .unwrap();
        check_builds(&mut manager);
        panic!("new accepted an oversized message overhead");
    }
    assert!(matches!(result, Err(Error::InvalidPolicy(_))));
}

#[test]
fn oversized_overhead_on_set_policy() {
    let (mut manager, id) = session();
    let saved = manager.save().unwrap();
    let result = manager.set_policy(oversized_policy());
    check_builds(&mut manager);
    assert!(matches!(result, Err(Error::InvalidPolicy(_))));
    check_rejection(&mut manager, &saved, id);
}

#[cfg(feature = "openai-tokenizers")]
#[test]
fn oversized_scaled_batch_entry() {
    let (mut manager, id) = session();
    let saved = manager.save().unwrap();
    let mut tokenizer = context_manager::TokenizerSpec::exact("cl100k_base");
    tokenizer.scale = f64::MAX;
    let result = manager.add_many(
        vec![NewEntry::new(Role::User, "oversized batch entry")],
        Some(&tokenizer),
    );
    check_builds(&mut manager);
    let error = result.unwrap_err();
    assert_eq!(error.index, 0);
    assert!(error.added.is_empty());
    assert!(matches!(error.error, Error::InvalidEntry(_)));
    check_rejection(&mut manager, &saved, id);
}

#[test]
fn oversized_tokens_in_saved_journal() {
    let (manager, _) = session();
    let mut saved: serde_json::Value = serde_json::from_str(&manager.save().unwrap()).unwrap();
    // Legacy session files omit the checksum, so loading reaches journal replay.
    saved.as_object_mut().unwrap().remove("checksum");
    saved["ops"][0]["tokens"] = u64::MAX.into();
    let result = ContextManager::load(&saved.to_string());
    if let Ok(mut reloaded) = result {
        check_builds(&mut reloaded);
        panic!("load accepted oversized journal tokens");
    }
    assert!(matches!(result, Err(Error::BadSession(message)) if message.contains("INVALID_ENTRY")));
}

#[test]
fn maximum_token_cost_builds_after_reload() {
    let total = 2 * (MAX_ENTRY_TOKENS + MAX_MESSAGE_OVERHEAD_TOKENS);
    let mut manager = ContextManager::new(Policy {
        max_input_tokens: total,
        reserved_output_tokens: 0,
        per_message_overhead_tokens: MAX_MESSAGE_OVERHEAD_TOKENS,
        ..Policy::default()
    })
    .unwrap();
    for content in ["first entry", "second entry"] {
        let mut entry = NewEntry::new(Role::User, content);
        entry.tokens = Some(MAX_ENTRY_TOKENS);
        manager.add(entry).unwrap();
    }
    let mut manager = ContextManager::load(&manager.save().unwrap()).unwrap();
    assert_eq!(manager.build().unwrap().report.tokens_in_view, total);
    let focus = Focus {
        task: "first entry".into(),
        ..Focus::default()
    };
    assert_eq!(
        manager
            .build_with(Some(&focus))
            .unwrap()
            .report
            .tokens_in_view,
        total
    );
}

#[test]
fn rejects_entry_one_above_token_limit() {
    let (mut manager, id) = session();
    let saved = manager.save().unwrap();
    let mut entry = NewEntry::new(Role::User, "oversized content");
    entry.tokens = Some(MAX_ENTRY_TOKENS + 1);

    assert!(matches!(manager.add(entry), Err(Error::InvalidEntry(_))));
    check_rejection(&mut manager, &saved, id);
    check_builds(&mut manager);
}

#[test]
fn rejects_overhead_one_above_token_limit() {
    let (mut manager, id) = session();
    let saved = manager.save().unwrap();
    let policy = Policy {
        per_message_overhead_tokens: MAX_MESSAGE_OVERHEAD_TOKENS + 1,
        ..Policy::default()
    };

    assert!(matches!(
        manager.set_policy(policy),
        Err(Error::InvalidPolicy(_))
    ));
    check_rejection(&mut manager, &saved, id);
    check_builds(&mut manager);
}

#[test]
fn generated_budget_boundaries_match_wide_token_accounting() {
    let overheads = [0, 4, MAX_MESSAGE_OVERHEAD_TOKENS];
    let counts = [1, 17, MAX_ENTRY_TOKENS - 1, MAX_ENTRY_TOKENS];
    let focus = Focus {
        task: "older evidence".into(),
        ..Focus::default()
    };

    for overhead in overheads {
        for older in counts {
            for newest in counts {
                let required = u128::from(newest) + u128::from(overhead);
                let full = required + u128::from(older) + u128::from(overhead);
                for budget in [required - 1, required, full - 1, full, full + 1] {
                    if budget == 0 {
                        continue;
                    }
                    let available = u64::try_from(budget).unwrap();
                    // Exercise subtraction near the u64 limit while keeping exact-fit
                    // and one-token-short cases for the actual input allowance.
                    let mut manager = ContextManager::new(Policy {
                        max_input_tokens: u64::MAX,
                        reserved_output_tokens: u64::MAX - available,
                        per_message_overhead_tokens: overhead,
                        keep_recent: 1,
                        ..Policy::default()
                    })
                    .unwrap();
                    let mut add = |text, tokens| {
                        let mut entry = NewEntry::new(Role::User, text);
                        entry.tokens = Some(tokens);
                        manager.add(entry).unwrap()
                    };
                    let older_id = add("older evidence", older);
                    let newest_id = add("newest evidence", newest);

                    for focus in [None, Some(&focus)] {
                        let case = (overhead, older, newest, budget, focus.is_some());
                        let result = manager.build_with(focus);
                        if budget < required {
                            assert_eq!(
                                result.unwrap_err(),
                                Error::BudgetExceeded {
                                    required_tokens: u64::try_from(required).unwrap(),
                                    available_tokens: available,
                                },
                                "{case:?}"
                            );
                            continue;
                        }

                        let view = result.unwrap_or_else(|err| panic!("{case:?}: {err}"));
                        let (ids, expected) = if budget >= full {
                            (vec![older_id, newest_id], full)
                        } else {
                            (vec![newest_id], required)
                        };
                        assert_eq!(
                            view.items.iter().map(|item| item.id).collect::<Vec<_>>(),
                            ids,
                            "{case:?}"
                        );
                        let rendered: u128 =
                            view.items.iter().map(|item| u128::from(item.tokens)).sum();
                        assert_eq!(rendered, expected, "{case:?}");
                        assert_eq!(u128::from(view.report.tokens_in_view), expected, "{case:?}");
                        assert_eq!(u128::from(view.report.tokens_full), full, "{case:?}");
                        assert_eq!(view.report.available_input_tokens, available, "{case:?}");
                        assert_eq!(
                            u128::from(view.report.remaining_tokens),
                            budget - expected,
                            "{case:?}"
                        );
                    }
                }
            }
        }
    }
}
