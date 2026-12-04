# Planner gap from optimal selection

The existing Rust planner had a mean utility gap of **0.54% to 8.55%** across four synthetic cohorts. The largest individual relative gap was **41.49%**. The experiment used the sum of selected priorities as utility.

| Candidates | Optional budget | Exact utility matches | Mean gap | P95 gap | Max gap | Max absolute gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Independent | 25% | 54 / 128 | 8.55% | 31.58% | 41.49% | 139 |
| Independent | 75% | 100 / 128 | 0.54% | 3.16% | 8.32% | 42 |
| Dependency DAG | 25% | 92 / 128 | 3.28% | 17.63% | 41.21% | 211 |
| Dependency DAG | 75% | 107 / 128 | 1.02% | 7.32% | 15.55% | 107 |

The gap is `(optimal - planner) / optimal`, expressed as a percentage of total utility, including mandatory items. P95 uses nearest rank. Absolute gaps use synthetic priority units. The maximum absolute and relative gaps may come from different cases. Exact matches compare utility, so a different selection with the same utility counts as exact.

## Method

- Call the checked-in `context_planner::plan` and compare against all 4,096 subsets of each 12-candidate input. The oracle enforces the token budget, required items, and dependency closure. Each fixture supplies one version per logical item, matching the planner's input contract. The planner rejects competing versions before selection.
- Use a fixed seed, stable UUIDs, uniform integer costs from 5 to 50 and priorities from 1 to 100. Both topologies have one required root. In the DAG cohort that root has one mandatory dependency. Later candidates independently have a 20% chance to depend on each earlier candidate.
- Evaluate each generated instance twice. Available input is the mandatory closure's cost plus 25% or 75% of the total remaining candidate cost, rounded down. Add 10 reserved output tokens and 5 framing tokens back into the policy limit.
- Independently check the planner's selected IDs for uniqueness and feasibility, and reconcile the manifest's cost, available budget, and remaining tokens. The oracle sums costs in `u128` and utilities in `i128`.

Three hand-checked controls returned planner/optimal utilities of 10/18 for a packing trap, 18/18 with a required dependency, and −2/4 for signed priorities. In the signed example, the planner takes both optional items because both fit, while maximizing the sum favors omitting the item with negative priority.

## Scope and reproduction

Run from `nutcracker-engine-src`:

```sh
cargo run --release --offline --locked -p context-planner --example optimal_gap
```

The standalone example uses exhaustive enumeration and existing dependencies. It leaves the production selection path unchanged. The 512 measurements come from 256 generated instances with two budgets each. They characterize packing under this fixture distribution. The relative gap also depends on the mandatory share of total utility, which differs between topologies.

The engine's common build path uses `select_independent`, with an existing differential test against `plan`. The independent cohort measures the corresponding selection rule through `plan`. The DAG cohort measures the full planner's dependency handling. Actual engine priority encodes importance, summaries, order, and in focused builds a cost-adjusted relevance signal. Summing those encoded priorities has no established interpretation as downstream task utility. This experiment leaves runtime, workload representativeness, and task success unmeasured.
