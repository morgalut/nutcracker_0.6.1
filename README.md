# Nutcracker

Lower Claude Code costs, measured rather than claimed: a Claude Code plugin that keeps large command output out of
Claude's context, plus the context engine it is built on, plus the A/B harness and every raw result behind the
numbers.

| What saves money | Measured effect | Evidence |
|---|---|---|
| Send routine work to Haiku (`/nutcracker:quick …`) | **8.9× cheaper**, 27/27 tasks solved either way | `v05_sonnet_merged` vs `v05_haiku_merged` |
| Batch related jobs into one session | **−49% Sonnet, −47% Haiku** | `cc_long_*` vs `v05_*_basic` |
| Plugin output gists on Sonnet (pre-registered A/B) | **−6.0%** (95% CI −10.7% … −1.7%), 27/27 vs 27/27 | `v05_sonnet_merged` |
| 0.7.0 fix for output over 1 MiB (vs 0.6.1, Haiku, pre-registered) | **−13.5%** (CI −28.6% … −1.1%), 10/10 vs 10/10 | `v07_huge_haiku/pair_BC` |
| Forcing a small context budget | **+83 to +90%** cost: do not do this | `loop_haiku_long_b8k*` |

All numbers: [`docs/evidence/EVIDENCE.md`](docs/evidence/EVIDENCE.md) (generated from raw data; CI fails if stale).
What it means for the product: [`docs/feasibility/FEASIBILITY_REPORT.md`](docs/feasibility/FEASIBILITY_REPORT.md).
Every part of the project explained, with the reasons: [`docs/report/PROJECT_REPORT.md`](docs/report/PROJECT_REPORT.md).

## Install (any Claude Code user)

```
/plugin marketplace add morgalut/nutcracker_0.6.1
/plugin install nutcracker@nutcracker
/nutcracker:setup
```
Details, settings and how it works: [`nutcracker-claude-code/README.md`](nutcracker-claude-code/README.md).

## Repository layout

```
.claude-plugin/marketplace.json   Claude Code marketplace (points at nutcracker-claude-code/)
nutcracker-claude-code/           the plugin: hooks, MCP server, /nutcracker:quick, /nutcracker:setup
  ab/                             A/B harness, task suites, pre-registrations (PREREG_*.md)
  ab_results/                     raw data of every run (results.jsonl, streams, reports)
nutcracker-engine-src/            the context engine: Rust core + Python API (PyPI: nutcracker-ai)
docs/
  evidence/EVIDENCE.md            generated evidence index (tools/evidence.py)
  feasibility/                    feasibility report
  presentations/                  one deck per release tag (Marp Markdown)
  report/                         full project report (every part, and why) + generated code index
tools/                            check_release.py · bump_version.py · evidence.py · cases.py · make_proof_pdf.py · project_index.py
build.sh                          full local build: tests, checks, zip
VERSIONING.md                     versions, tags, release checklist
.github/workflows/                ci · plugin-release · engine-release
```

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
