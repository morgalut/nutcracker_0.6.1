//! v0.4 long-term-memory mechanisms (after LongMemEval, ICLR 2025, but not tied to it):
//! search keys (key expansion), timestamps + time-aware focus, version keys (knowledge updates),
//! effective supersession, evidence coverage. Plus: 0.3 session compatibility and randomized invariants.
use context_manager::*;
use std::path::PathBuf;

fn pol(max: u64) -> Policy {
    Policy {
        max_input_tokens: max,
        reserved_output_tokens: 0,
        per_message_overhead_tokens: 0,
        keep_recent: 1,
        clear_tool_results: None,
        ..Default::default()
    }
}
fn eng(max: u64) -> ContextManager {
    ContextManager::new(pol(max)).unwrap()
}
fn user(text: &str) -> NewEntry {
    NewEntry::new(Role::User, text)
}
fn pinned(text: &str) -> NewEntry {
    let mut e = user(text);
    e.pinned = true;
    e
}
fn at(mut e: NewEntry, ts: i64) -> NewEntry {
    e.timestamp = Some(ts);
    e
}
fn versioned(mut e: NewEntry, key: &str) -> NewEntry {
    e.version_key = Some(key.into());
    e
}
fn text(v: &View) -> String {
    v.items
        .iter()
        .map(|i| i.content.as_str())
        .collect::<Vec<_>>()
        .join("\n")
}
fn focus(task: &str) -> Focus {
    Focus {
        task: task.into(),
        ..Default::default()
    }
}
fn filler(m: &mut ContextManager, n: usize, tag: &str) {
    for i in 0..n {
        m.add(NewEntry::new(
            Role::Assistant,
            format!("{tag} chatter {i}: the weather was fine and the meeting moved to room {i}"),
        ))
        .unwrap();
    }
}

// ------------------------------------------------------------------ key expansion

#[test]
fn keys_are_searchable_but_never_sent_to_the_model() {
    let mut m = eng(100_000);
    let mut e = user("I finally picked up the B1 from the shop downtown yesterday.");
    e.keys = vec![
        "user owns a digital piano (Korg B1)".into(),
        "KEYMARK-7".into(),
    ];
    let id = m.add(e).unwrap();
    filler(&mut m, 20, "x");
    // the question uses words that only the key contains
    let hits = m.search("which piano does the user own", 3);
    assert_eq!(hits.first().map(|h| h.id), Some(id));
    let v = m.build().unwrap();
    assert!(
        !text(&v).contains("KEYMARK"),
        "keys must never reach the model"
    );
    assert_eq!(
        m.restore(id).unwrap(),
        "I finally picked up the B1 from the shop downtown yesterday."
    );
    assert_eq!(m.get(id).unwrap().keys, 2);
}

#[test]
fn keys_lift_a_paraphrased_entry_into_a_tight_focused_view() {
    let mut a = eng(400);
    let mut b = eng(400);
    for m in [&mut a, &mut b] {
        m.add(pinned("Which musical instrument did I buy?"))
            .unwrap();
    }
    let plain = a
        .add(user(
            "Got the B1 delivered, it sounds amazing in the living room.",
        ))
        .unwrap();
    let mut e = user("Got the B1 delivered, it sounds amazing in the living room.");
    e.keys = vec!["user bought a musical instrument: Korg B1 digital piano".into()];
    let keyed = b.add(e).unwrap();
    for m in [&mut a, &mut b] {
        filler(m, 40, "y");
    }
    let f = focus("Which musical instrument did I buy?");
    let va = a.build_with(Some(&f)).unwrap();
    let vb = b.build_with(Some(&f)).unwrap();
    assert!(
        !va.items.iter().any(|i| i.id == plain),
        "without keys the paraphrase is not found"
    );
    assert!(vb.items.iter().any(|i| i.id == keyed), "with keys it is");
}

#[test]
fn add_keys_is_journaled_validated_and_survives_correct_and_reload() {
    let mut m = eng(100_000);
    let id = m.add(user("moved to the new flat last month")).unwrap();
    m.add_keys(id, vec!["user address changed: new flat".into()])
        .unwrap();
    assert!(m.add_keys(id, vec![]).is_err());
    assert!(m.add_keys(id, vec!["  ".into()]).is_err());
    assert!(m.add_keys(id, vec!["x".repeat(2001)]).is_err());
    assert!(
        m.add_keys(id, (0..64).map(|i| format!("k{i}")).collect())
            .is_err(),
        "limit is 64 in total"
    );
    m.correct(id, "moved to the new flat in March".into(), None)
        .unwrap();
    assert_eq!(
        m.search("address changed", 1).first().map(|h| h.id),
        Some(id),
        "keys survive correct()"
    );
    let loaded = ContextManager::load(&m.save().unwrap()).unwrap();
    assert_eq!(loaded.get(id).unwrap().keys, 1);
    assert_eq!(
        loaded.search("address changed", 1).first().map(|h| h.id),
        Some(id)
    );
    let sum = m.compact(vec![id], "summary".into(), None, 0).unwrap();
    assert!(m.add_keys(sum, vec!["k".into()]).is_err());
}

// ------------------------------------------------------------------ timestamps

const DAY: i64 = 86_400;

#[test]
fn timestamps_are_inherited_within_a_session_and_exposed() {
    let mut m = eng(100_000);
    let a = m.add(at(user("session one opens"), 10 * DAY)).unwrap();
    let b = m
        .add(NewEntry::new(Role::Assistant, "reply in session one"))
        .unwrap();
    let c = m.add(at(user("session two opens"), 20 * DAY)).unwrap();
    let d = m.add(user("still session two")).unwrap();
    assert_eq!(m.get(a).unwrap().timestamp, Some(10 * DAY));
    assert_eq!(m.get(b).unwrap().timestamp, Some(10 * DAY));
    assert_eq!(m.get(d).unwrap().timestamp, Some(20 * DAY));
    let v = m.build().unwrap();
    assert_eq!(
        v.items.iter().find(|i| i.id == c).unwrap().timestamp,
        Some(20 * DAY)
    );
}

fn museum_history(m: &mut ContextManager) -> (u64, u64) {
    m.add(pinned("Which museum did I visit with my dad?"))
        .unwrap();
    let early = m
        .add(at(
            user("I visited the science museum with my dad, great exhibits."),
            5 * DAY,
        ))
        .unwrap();
    filler(m, 10, "early");
    let late = m
        .add(at(
            user("Took my dad to the history museum today, loved the exhibits."),
            60 * DAY,
        ))
        .unwrap();
    filler(m, 10, "late");
    (early, late)
}

#[test]
fn time_range_ranks_in_range_entries_first_and_strict_mode_excludes() {
    // room for the pinned task, the newest entry and ONE of the two museum visits
    let mut m = eng(52);
    let (early, late) = museum_history(&mut m);
    let mut f = focus("Which museum did I visit with my dad?");
    f.time_range = Some([50 * DAY, 70 * DAY]);
    let v = m.build_with(Some(&f)).unwrap();
    assert!(v.items.iter().any(|i| i.id == late));
    assert!(
        !v.items.iter().any(|i| i.id == early),
        "out-of-range entry should lose under pressure"
    );
    // and the opposite range picks the other visit
    f.time_range = Some([0, 10 * DAY]);
    let v = m.build_with(Some(&f)).unwrap();
    assert!(v.items.iter().any(|i| i.id == early) && !v.items.iter().any(|i| i.id == late));

    let mut big = eng(100_000);
    let (early, late) = museum_history(&mut big);
    f.time_range = Some([50 * DAY, 70 * DAY]);
    f.time_strict = true;
    let v = big.build_with(Some(&f)).unwrap();
    assert!(v.items.iter().any(|i| i.id == late));
    let ex = v.excluded.iter().find(|e| e.id == early).expect("excluded");
    assert_eq!(ex.reason, ExclusionReason::NotRelevant);
    // soft mode with plenty of budget keeps both
    f.time_strict = false;
    let v = big.build_with(Some(&f)).unwrap();
    assert!(v.items.iter().any(|i| i.id == early));
}

#[test]
fn strict_time_never_drops_pinned_or_required_entries() {
    let mut m = eng(100_000);
    m.add(at(pinned("old pinned task"), DAY)).unwrap();
    filler(&mut m, 3, "z");
    let newest = m.add(at(user("newest message"), 2 * DAY)).unwrap();
    let mut f = focus("anything");
    f.time_range = Some([100 * DAY, 200 * DAY]);
    f.time_strict = true;
    let v = m.build_with(Some(&f)).unwrap();
    assert!(v.items.iter().any(|i| i.pinned));
    assert!(
        v.items.iter().any(|i| i.id == newest),
        "keep_recent still applies"
    );
}

// ------------------------------------------------------------------ knowledge updates

#[test]
fn version_keys_supersede_the_previous_value_automatically() {
    let mut m = eng(100_000);
    let v1 = m
        .add(versioned(user("I live in Haifa."), "home city"))
        .unwrap();
    filler(&mut m, 3, "a");
    let v2 = m
        .add(versioned(user("We moved to Tel Aviv."), "home city"))
        .unwrap();
    let v3 = m
        .add(versioned(user("Now based in Jerusalem."), "home city"))
        .unwrap();
    let other = m
        .add(versioned(user("I work at a bank."), "employer"))
        .unwrap();
    assert_eq!(m.get(v1).unwrap().superseded_by, Some(v2));
    assert_eq!(m.get(v2).unwrap().superseded_by, Some(v3));
    assert_eq!(m.get(v3).unwrap().superseded_by, None);
    assert_eq!(m.get(other).unwrap().superseded_by, None);
    let v = m.build().unwrap();
    let c = |id: u64| v.items.iter().find(|i| i.id == id).unwrap().content.clone();
    assert!(c(v1).starts_with(&format!("[SUPERSEDED by entry #{v2}")));
    assert!(c(v2).starts_with(&format!("[SUPERSEDED by entry #{v3}")));
    assert_eq!(c(v3), "Now based in Jerusalem.");
    assert!(m.add(versioned(user("x"), "")).is_err());
}

#[test]
fn a_hidden_newer_version_does_not_demote_the_older_one() {
    let mut m = eng(100_000);
    let old = m.add(user("approved rate: 25")).unwrap();
    let new = m.add(user("approved rate: 28")).unwrap();
    m.supersede(old, new).unwrap();
    m.quarantine(new, "bad source").unwrap();
    let v = m.build().unwrap();
    let o = v.items.iter().find(|i| i.id == old).unwrap();
    assert_eq!(
        o.content, "approved rate: 25",
        "the newer record is quarantined: the old one is not stale"
    );
    m.release(new).unwrap();
    let v = m.build().unwrap();
    assert!(v
        .items
        .iter()
        .find(|i| i.id == old)
        .unwrap()
        .content
        .contains("SUPERSEDED"));
}

// ------------------------------------------------------------------ evidence coverage (abstention)

#[test]
fn coverage_is_low_when_the_history_never_mentions_the_subject() {
    let mut m = eng(100_000);
    m.add(pinned("How many fish are in my 30-gallon tank?"))
        .unwrap();
    m.add(user("I upgraded my 10-gallon tank and added decorations."))
        .unwrap();
    filler(&mut m, 10, "q");
    let v = m.build_with(Some(&focus(""))).unwrap();
    let f = v.report.focus.as_ref().unwrap();
    assert!(f.coverage < 0.5, "30-gallon was never mentioned: {f:?}");
    assert!(v
        .report
        .warnings
        .iter()
        .any(|w| w.contains("may not be in the context")));

    let mut m = eng(100_000);
    m.add(pinned("How many fish are in my 10-gallon tank?"))
        .unwrap();
    m.add(user("My 10-gallon tank has three neon fish now."))
        .unwrap();
    filler(&mut m, 10, "q");
    let v = m.build_with(Some(&focus(""))).unwrap();
    let f = v.report.focus.as_ref().unwrap();
    assert!(f.coverage > 0.8, "{f:?}");
    assert!(
        m.build().unwrap().report.focus.is_none(),
        "plain build reports no focus"
    );
}

// ------------------------------------------------------------------ compatibility with sessions saved by 0.3.0

#[derive(serde::Deserialize)]
struct Fixture {
    file: String,
    plain_digest: String,
    focus_digest: String,
    focus_args: FocusArgs,
}
#[derive(serde::Deserialize)]
struct FocusArgs {
    task: String,
    query: String,
    min_relevance: f64,
}

#[test]
fn sessions_saved_by_0_3_load_and_build_identically() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../tests/fixtures/compat_v03");
    let cases: Vec<Fixture> =
        serde_json::from_str(&std::fs::read_to_string(dir.join("expected.json")).unwrap()).unwrap();
    assert_eq!(cases.len(), 12);
    for c in cases {
        let json = std::fs::read_to_string(dir.join(&c.file)).unwrap();
        let mut m = ContextManager::load(&json).unwrap_or_else(|e| panic!("{}: {e}", c.file));
        assert_eq!(
            m.build().unwrap().report.view_digest,
            c.plain_digest,
            "{} plain",
            c.file
        );
        let f = Focus {
            task: c.focus_args.task.clone(),
            query: c.focus_args.query.clone(),
            min_relevance: c.focus_args.min_relevance,
            ..Default::default()
        };
        assert_eq!(
            m.build_with(Some(&f)).unwrap().report.view_digest,
            c.focus_digest,
            "{} focus",
            c.file
        );
        // and a 0.4 save of an unchanged 0.3 session is byte-identical in its journal
        let again = m.save().unwrap();
        let ops = |s: &str| serde_json::from_str::<serde_json::Value>(s).unwrap()["ops"].clone();
        assert_eq!(ops(&again), ops(&json), "{} journal", c.file);
    }
}

// ------------------------------------------------------------------ randomized invariants

struct Rng(u64);
impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }
    fn below(&mut self, n: u64) -> u64 {
        self.next() % n
    }
    fn chance(&mut self, pct: u64) -> bool {
        self.below(100) < pct
    }
}

const WORDS: &[&str] = &[
    "piano", "museum", "rate", "PRJ-412", "TKT-7", "dad", "flat", "tank", "fish", "bank",
    "approved", "base=543", "-50", "1,200", "Haifa", "weather", "meeting", "invoice", "deploy",
    "token",
];

fn sentence(r: &mut Rng) -> String {
    (0..3 + r.below(12))
        .map(|_| WORDS[r.below(WORDS.len() as u64) as usize])
        .collect::<Vec<_>>()
        .join(" ")
}

#[test]
fn randomized_sessions_keep_every_invariant() {
    let mut r = Rng(0x9E37_79B9_7F4A_7C15);
    let mut builds = 0;
    for case in 0..250 {
        let mut p = pol(150 + r.below(1500));
        p.keep_recent = 1 + r.below(4) as usize;
        if r.chance(30) {
            p.clear_tool_results = Some(ClearToolResults::default());
        }
        if r.chance(30) {
            p.wrap_label = "data".into();
        }
        let mut m = ContextManager::new(p.clone()).unwrap();
        let mut ids: Vec<u64> = Vec::new();
        let mut calls = 0;
        let mut ts = 0_i64;
        m.add(pinned(&format!("task {case}: {}", sentence(&mut r))))
            .unwrap();
        for _ in 0..(5 + r.below(60)) {
            let roll = r.below(100);
            let mut e = if roll < 35 {
                user(&sentence(&mut r))
            } else if roll < 55 {
                NewEntry::new(Role::Assistant, sentence(&mut r))
            } else if roll < 70 {
                let mut d = user(&sentence(&mut r));
                d.kind = Kind::Document;
                d
            } else {
                calls += 1;
                let mut c = NewEntry::new(Role::Assistant, "{}");
                c.kind = Kind::ToolCall;
                c.tool_name = Some("t".into());
                c.tool_call_id = Some(format!("c{calls}"));
                ids.push(m.add(c).unwrap());
                let mut res = NewEntry::new(Role::Tool, sentence(&mut r));
                res.tool_name = Some("t".into());
                res.tool_call_id = Some(format!("c{calls}"));
                res
            };
            if r.chance(30) {
                ts += r.below(10 * DAY as u64) as i64;
                e.timestamp = Some(ts);
            }
            if r.chance(15) {
                e.version_key = Some(format!("vk{}", r.below(3)));
            }
            if r.chance(20) {
                e.keys = vec![format!("KEYMARK {}", sentence(&mut r))];
            }
            ids.push(m.add(e).unwrap());
            if ids.len() > 2 && r.chance(8) {
                let a = ids[r.below(ids.len() as u64) as usize];
                let b = ids[r.below(ids.len() as u64) as usize];
                let _ = m.supersede(a, b); // may legitimately fail (self, cycle, summary)
            }
            if ids.len() > 2 && r.chance(4) {
                let _ = m.quarantine(ids[r.below(ids.len() as u64) as usize], "random");
            }
            if ids.len() > 2 && r.chance(4) {
                let _ = m.add_keys(
                    ids[r.below(ids.len() as u64) as usize],
                    vec![format!("KEYMARK {}", sentence(&mut r))],
                );
            }
        }
        let f = Focus {
            task: if r.chance(50) {
                String::new()
            } else {
                sentence(&mut r)
            },
            query: sentence(&mut r),
            min_relevance: [0.0, 0.2, 0.5][r.below(3) as usize],
            time_range: if r.chance(40) {
                Some([ts / 3, ts])
            } else {
                None
            },
            time_strict: r.chance(30),
            ..Default::default()
        };
        let saved = m.save().unwrap();
        for focused in [false, true] {
            let v = if focused {
                m.build_with(Some(&f))
            } else {
                m.build()
            };
            let v = match v {
                Ok(v) => v,
                Err(Error::BudgetExceeded { .. }) => continue, // the only allowed failure
                Err(e) => panic!("case {case}: unexpected error {e}"),
            };
            builds += 1;
            let available = p.max_input_tokens - p.reserved_output_tokens;
            assert!(
                v.report.tokens_in_view <= available,
                "case {case}: over budget"
            );
            let t = text(&v);
            assert!(
                !t.contains("KEYMARK"),
                "case {case}: a search key leaked into the view"
            );
            for it in &v.items {
                if let Some(cid) = &it.tool_call_id {
                    assert_eq!(
                        v.items
                            .iter()
                            .filter(|j| j.tool_call_id.as_ref() == Some(cid))
                            .count(),
                        2,
                        "case {case}: split pair"
                    );
                }
                if it.content.starts_with("[SUPERSEDED by entry #")
                    || it.content.contains("\n[SUPERSEDED by entry #")
                {
                    let by = m
                        .get(it.id)
                        .unwrap()
                        .superseded_by
                        .expect("label without supersession");
                    assert!(
                        !v.excluded.iter().any(|e| e.id == by
                            && !matches!(
                                e.reason,
                                ExclusionReason::Budget | ExclusionReason::NotRelevant
                            )),
                        "case {case}: labelled stale although its replacement is hidden"
                    );
                }
            }
            for e in &v.excluded {
                if e.reason == ExclusionReason::NotRelevant {
                    assert!(
                        !m.get(e.id).unwrap().pinned,
                        "case {case}: pinned entry dropped as not relevant"
                    );
                }
            }
            if focused {
                let fr = v.report.focus.as_ref().unwrap();
                assert!(
                    (0.0..=1.0).contains(&fr.coverage) && fr.terms_in_view <= fr.terms_in_history
                );
            }
            // replay determinism: a reloaded session builds the identical view
            let mut re = ContextManager::load(&saved).unwrap();
            let v2 = if focused {
                re.build_with(Some(&f)).unwrap()
            } else {
                re.build().unwrap()
            };
            assert_eq!(
                v.report.view_digest, v2.report.view_digest,
                "case {case}: replay differs"
            );
        }
    }
    assert!(
        builds > 300,
        "too few successful builds to mean anything: {builds}"
    );
}
