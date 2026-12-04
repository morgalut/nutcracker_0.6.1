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
Every part of the project explained, with the reasons: [`docs/report/PROJECT_REPORT.md`](docs/report/PROJECT_REPORT.md).

## Install (Claude Code and Codex, Windows/macOS/Linux)

1. Install [Python](https://www.python.org/downloads/) 3.10+ and either
   [Claude Code](https://code.claude.com/docs/en/setup), [Codex CLI](https://developers.openai.com/codex/quickstart/),
   or both. Complete the client's sign-in. On Windows, Claude Code's Nutcracker hooks also need Git Bash
   (`sh` on PATH). Check `python --version` and `claude --version` and/or `codex --version` in a new terminal.
2. Once this repository is public **and a new `plugin-vX.Y.Z` release has finished successfully**, run:

```bash
python -c "import urllib.request; exec(urllib.request.urlopen('https://raw.githubusercontent.com/morgalut/nutcracker_0.6.1/main/install.py').read())"
```

Use `python3` instead of `python` on macOS/Linux if that is your Python command, or `py -3` on Windows.
The installer detects installed clients, downloads prebuilt packages, installs the engine, and configures them.
Nutcracker itself needs no Rust compiler, Git checkout, PyPI account, or separate API key.

3. Restart the clients. In Claude Code, check `/mcp` for Nutcracker. In a terminal, `codex mcp list` should
   list `nutcracker` if Codex was installed. Run a verbose build/test with Claude Code, or ask Codex to
   **use `$nutcracker` for a verbose build/test**, to start recording reductions.
   Claude Code also provides `/nutcracker:doctor`, a read-only check of the engine and interpreter.
4. Show the report in Claude Code:

```text
/nutcracker:savings
```

In Codex, ask **“Use Nutcracker to show my savings.”** In a terminal after installation:

```bash
# macOS / Linux
python3 "$HOME/.nutcracker/savings.py"
```

```powershell
# Windows PowerShell
py -3 "$env:USERPROFILE/.nutcracker/savings.py"
```

The report shows shortened outputs, estimated tokens removed, and their estimated input-token value in USD.
The Claude Code command also writes `~/.nutcracker/savings-report.html`; add `--html` to a terminal report
to generate the same file, or use `--out PATH` to choose its location. Use `--days 7` for the last week.
The default **$3 per million tokens is an illustrative reference rate, not a detected model price**. To use your
own rate, run `/nutcracker:savings --input-rate 2.5`, or add `--input-rate 2.5` to the terminal command.
This values raw output reductions for one input pass; it is **not measured bill savings**, and excludes caching,
repeated turns and output costs. The report shows retrieval output separately and a net reference value after
subtracting it. Subscription users do not receive cash refunds. A size-only `savings.jsonl` ledger preserves new
history after stored text expires; older usage is limited to surviving legacy logs.

Rerun the installation command to update. See the [full installation and troubleshooting steps](nutcracker-claude-code/README.md#install)
for client selection, local installs, custom data directories, and report options.

Claude Code uses automatic hooks. Codex uses an installed `nutcracker` skill and MCP retrieval tools: verbose
commands run through its wrapper; other Codex tool outputs are not intercepted. See the
[installation guide](nutcracker-claude-code/README.md#install) for local and client-specific commands.

### Claude Code marketplace alternative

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
