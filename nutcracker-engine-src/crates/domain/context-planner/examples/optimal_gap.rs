//! Offline exact comparison for small, valid planner inputs.
use context_planner::{plan, AssemblyPolicy, Candidate};

const CANDIDATES: usize = 12;
const SAMPLES: usize = 128;
const SEED: u64 = 0x86c1_8103_39a5_2edf;

fn candidate(index: usize, cost: u64, priority: i64, required: bool) -> Candidate {
    Candidate {
        item_id: format!("00000000-0000-7000-8000-{index:012x}")
            .parse()
            .unwrap(),
        version_id: format!("00000000-0000-7000-8001-{index:012x}")
            .parse()
            .unwrap(),
        token_estimate: cost,
        priority,
        required,
        requires: Vec::new(),
    }
}

fn feasible_utility(candidates: &[Candidate], mask: usize, budget: u64) -> Option<(i128, u128)> {
    let mut utility = 0_i128;
    let mut cost = 0_u128;
    for (i, candidate) in candidates.iter().enumerate() {
        if mask & (1 << i) == 0 {
            if candidate.required {
                return None;
            }
            continue;
        }
        if candidate.requires.iter().any(|id| {
            let dependency = candidates.iter().position(|c| c.version_id == *id).unwrap();
            mask & (1 << dependency) == 0
        }) {
            return None;
        }
        utility += i128::from(candidate.priority);
        cost += u128::from(candidate.token_estimate);
        if cost > u128::from(budget) {
            return None;
        }
    }
    Some((utility, cost))
}

fn compare(candidates: &[Candidate], budget: u64) -> (i128, i128) {
    assert!(candidates.len() <= CANDIDATES);
    let policy = AssemblyPolicy {
        policy_version: "offline-gap-v1".into(),
        tokenizer_version: "synthetic-v1".into(),
        max_input_tokens: budget + 15,
        reserved_output_tokens: 10,
        framing_margin_tokens: 5,
    };
    let manifest = plan(candidates, &policy).unwrap();
    assert_eq!(manifest.available_input_tokens, budget);
    let mut selected = 0;
    for id in manifest.selected {
        let index = candidates.iter().position(|c| c.version_id == id).unwrap();
        let bit = 1 << index;
        assert_eq!(selected & bit, 0);
        selected |= bit;
    }
    let (actual, cost) = feasible_utility(candidates, selected, budget).unwrap();
    assert_eq!(cost, u128::from(manifest.estimated_input_tokens));
    assert_eq!(
        u128::from(budget) - cost,
        u128::from(manifest.remaining_input_tokens)
    );

    let optimal = (0..1 << candidates.len())
        .filter_map(|mask| feasible_utility(candidates, mask, budget))
        .map(|(utility, _)| utility)
        .max()
        .unwrap();
    assert!(actual <= optimal);
    (actual, optimal)
}

fn draw(state: &mut u64, range: u64) -> u64 {
    *state ^= *state << 13;
    *state ^= *state >> 7;
    *state ^= *state << 17;
    *state % range
}

fn sample(state: &mut u64, dependencies: bool) -> Vec<Candidate> {
    let mut candidates = Vec::<Candidate>::new();
    for i in 0..CANDIDATES {
        let cost = 5 + draw(state, 46);
        let priority = 1 + draw(state, 100) as i64;
        let mut entry = candidate(i, cost, priority, i == 2);
        if dependencies && i == 2 {
            entry.requires.push(candidates[0].version_id);
        }
        if dependencies && i > 2 {
            for predecessor in &candidates {
                if draw(state, 100) < 20 {
                    entry.requires.push(predecessor.version_id);
                }
            }
        }
        candidates.push(entry);
    }
    candidates
}

fn report(label: &str, pairs: &[(i128, i128)]) {
    let mut gaps: Vec<_> = pairs
        .iter()
        .map(|&(actual, optimal)| {
            assert!(optimal > 0);
            100.0 * (optimal - actual) as f64 / optimal as f64
        })
        .collect();
    gaps.sort_by(f64::total_cmp);
    let count = gaps.len();
    let exact = pairs
        .iter()
        .filter(|(actual, optimal)| actual == optimal)
        .count();
    let mean = gaps.iter().sum::<f64>() / count as f64;
    let p95 = gaps[(95 * count).div_ceil(100) - 1];
    let absolute_max = pairs
        .iter()
        .map(|(actual, optimal)| optimal - actual)
        .max()
        .unwrap();
    println!(
        "{label:19} exact {exact:3}/{count}  mean {mean:5.2}%  p95 {p95:5.2}%  max {:5.2}%  max units {absolute_max}",
        gaps[count - 1],
    );
}

fn main() {
    let packing = [
        candidate(0, 10, 10, false),
        candidate(1, 5, 9, false),
        candidate(2, 5, 9, false),
    ];
    assert_eq!(compare(&packing, 10), (10, 18));
    let mut required = packing.clone();
    required[2].required = true;
    required[2].requires.push(packing[1].version_id);
    assert_eq!(compare(&required, 10), (18, 18));
    let signed = [candidate(0, 1, 4, false), candidate(1, 1, -6, false)];
    assert_eq!(compare(&signed, 2), (-2, 4));
    println!("Controls (planner, optimal): packing (10, 18), required dependency (18, 18), signed (-2, 4)");

    for (topology, dependencies) in [("independent", false), ("DAG", true)] {
        let mut state = SEED;
        let mut tight = Vec::new();
        let mut loose = Vec::new();
        for _ in 0..SAMPLES {
            let candidates = sample(&mut state, dependencies);
            let required_cost = candidates[2].token_estimate
                + if dependencies {
                    candidates[0].token_estimate
                } else {
                    0
                };
            let total_cost: u64 = candidates.iter().map(|c| c.token_estimate).sum();
            let optional_cost = total_cost - required_cost;
            tight.push(compare(&candidates, required_cost + optional_cost / 4));
            loose.push(compare(&candidates, required_cost + 3 * optional_cost / 4));
        }
        report(&format!("{topology}, 25%"), &tight);
        report(&format!("{topology}, 75%"), &loose);
    }
}
