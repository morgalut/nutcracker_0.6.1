# Nutcracker

Lower Claude Code costs, measured rather than claimed: a Claude Code plugin that keeps large command output out of
Claude's context, plus the context engine it is built on, plus the A/B harness and every raw result behind the
numbers.

## Start here

| If you want to | Open |
|---|---|
| Install or configure the Claude Code plugin | [Plugin guide](nutcracker-claude-code/README.md) |
| Work on plugin hooks, commands, or the MCP server | [Plugin source](nutcracker-claude-code/) and [tests](nutcracker-claude-code/tests/) |
| Work on the Rust context engine or Python API | [Engine guide](nutcracker-engine-src/README.md), [Rust crate layers](nutcracker-engine-src/crates/), and [Python package](nutcracker-engine-src/python/nutcracker_ai/) |
| Understand the system design, known defects and open decisions | [Architecture](docs/ARCHITECTURE.md) and [system review](docs/review/SYSTEM_REVIEW.md) |
| Browse experiments and results | [Evidence index](docs/evidence/EVIDENCE.md), [A/B harness](nutcracker-claude-code/ab/), and [raw results](nutcracker-claude-code/ab_results/) |
| Build or release | [Build script](build.sh), [release guide](VERSIONING.md), and [release tools](tools/) |

## Measured results

| What saves money | Measured effect | Evidence |
|---|---|---|
| Send routine work to Haiku (`/nutcracker:quick …`) | **8.9× cheaper**, 27/27 tasks solved either way | `v05_sonnet_merged` vs `v05_haiku_merged` |
| Batch related jobs into one session | **−49% Sonnet, −47% Haiku** | `cc_long_*` vs `v05_*_basic` |
| Plugin output gists on Sonnet (pre-registered A/B) | **−6.0%** (95% CI −10.7% … −1.7%), 27/27 vs 27/27 | `v05_sonnet_merged` |
| 0.7.0 fix for output over 1 MiB (vs 0.6.1, Haiku, pre-registered) | **−13.5%** (CI −28.6% … −1.1%), 10/10 vs 10/10 | `v07_huge_haiku/pair_BC` |
| Forcing a small context budget | **+83 to +90%** cost: do not do this | `loop_haiku_long_b8k*` |

All numbers: [`docs/evidence/EVIDENCE.md`](docs/evidence/EVIDENCE.md) (generated from raw data; CI fails if stale).
What it means for the product: [`docs/feasibility/FEASIBILITY_REPORT.md`](docs/feasibility/FEASIBILITY_REPORT.md).

## Install (any Claude Code user)

```
/plugin marketplace add morgalut/nutcracker_0.6.1
/plugin install nutcracker@nutcracker
/nutcracker:setup
```
Details, settings and how it works: [`nutcracker-claude-code/README.md`](nutcracker-claude-code/README.md).

## Build, test, release

```bash
./build.sh                    # engine Rust + Python tests, plugin tests, release + evidence checks, zip
./build.sh --skip-engine      # plugin only
```
Releases follow [`VERSIONING.md`](VERSIONING.md): `tools/bump_version.py`, PR, then a `plugin-vX.Y.Z` or
`engine-vX.Y.Z` tag.

## Limits

Synthetic coding/ops tasks, Linux, Claude Code 2.1.325, Sonnet and Haiku; Opus, other systems and real codebases are
not yet measured. Run the harness on your own work before relying on the percentages.
