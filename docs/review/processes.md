# Build, CI, release and evaluation processes: review

Reviewed the working tree, including uncommitted changes, on 2026-11-27. Only this report was edited during the process review and verification.

## How to read this

- **[read]** means found by reading only; the behaviour was not executed. Every finding is **[read]** unless marked **[run]**.
- **[run]** on 2026-11-27, with `python3 -B`:
  - `tools/check_release.py`: `plugin 0.8.0 · engine 0.4.0 · OK`
  - `tools/evidence.py --check`: `evidence up to date`
  - `nutcracker-engine-src/tools/release_gate.py source`: `PASS`
  - `cmp` / `diff -rq` between the plugin and `extras/variant_with_agent`: `setup.py`, `run.sh`, `CHANGELOG.md`, `hooks/` and `commands/` showed no differences
  - `unzip`-style listing of the bundled wheel (`python3 -m zipfile -l`), and `du -sh` of the plugin's large folders
- **[run]** Verification reran the three repository checks and confirmed that both copies of `setup.py` match. A temporary engine patch bump changed the Python version to 0.4.1 and the source gate failed with Cargo still at 0.4.0. The test used temporary copies and does not select the next engine version.
- **[run]** A temporary packaging fixture confirmed that all three cache-directory exclusions work and that a dummy `.env` and `ab_runs/` marker are archived.
- **[run]** With the existing Linux CPython 3.11 test environment, five targeted installed-wheel tests passed using only the workflow's three copied trees. They exercised the 0.3 session fixtures, NutBench inputs and robustness checks, the live harness dry run, and the adversarial evaluation. An initial copy included local bytecode caches and failed a warning-filename assertion before timing out. The successful targeted run excluded local caches to match a clean checkout.
- Full local build, GitHub workflows, PDF generation, live A/B and a complete verification test run were not executed. See `docs/refactoring/BASELINE.md` for the earlier full-suite results.
- **[run]** Local Git has no tags and its `origin` matches the README install slug. Remote tag and repository state remain unverified. The workflow diff against HEAD shows uncommitted changes to engine wheel installation and test staging (`engine-release.yml:100-111`) and adoption of the packaging helper (`plugin-release.yml:33`). The helper is currently untracked and must be included in the release commit.
- Also not checked: PyPI, GitHub settings, and how Claude Code installs and updates plugins.
- Paths are relative to the repository root. Severity: **High** can break or mislead a release or a user, or is a security exposure. **Medium** is a gap that lets errors through. **Low** is hygiene.

## The six "verify" items

| # | Question | Answer |
|---|---|---|
| V1 | Does `bump_version.py` update the `context-python` Cargo version that `release_gate.py` requires? | **No.** For the engine it edits only `pyproject.toml` (`tools/bump_version.py:71-73`). `nutcracker-engine-src/crates/context-python/Cargo.toml:3` stays at the old version, as does `Cargo.lock:175`. The gate compares the two (`nutcracker-engine-src/tools/release_gate.py:35-37`). A temporary patch bump failed the gate **[run]**. |
| V2 | Can `package_plugin.sh` ship `.venv`, `ab_runs` or other junk? | **`.venv`: excluded. `ab_runs` and other junk: yes, they ship.** It zips the filesystem and excludes only `.venv`, `__pycache__` and `.pytest_cache` (`tools/package_plugin.sh:15-16`). A temporary fixture confirmed the exclusions and the inclusion of `ab_runs/` and `.env` **[run]**. See R1. |
| V3 | Does `engine-release.yml` copy every file the wheel tests need? | **Yes for the current offline suite, based on source inspection and targeted Linux checks.** It copies `python/tests`, `tests/fixtures` and `evals` (`.github/workflows/engine-release.yml:106-111`). That covers `python/tests/test_memory.py:150`, `test_search_and_bench.py:14-15,107,139` and `test_audit_fixes.py:339`. No other outside-file dependency turned up in a search of the tests and the evals they import. `docs/refactoring/DDD_OOP_PLAN.md:138` still reports this as broken. Five targeted checks passed from the copied layout **[run]**. Live provider tests skip by default (`python/tests/live/test_live_providers.py:26`). The GitHub matrix was not run. |
| V4 | How do `build.sh` and CI differ, including Python and OS coverage? | They differ in both directions. See the table under "CI". |
| V5 | Does `check_release.py` compare `setup.py` between the plugin and extras copies? | **No.** It compares only `nc_hook.py`, `nc_store.py` and `nc_mcp.py` (`tools/check_release.py:32-34`). `setup.py`, `run.sh`, `hooks/` and `commands/` are unguarded, although they match today **[run]**. |
| V6a | Unversioned engine against the bundled Linux-only wheel? | The engine version is still 0.4.0 (`nutcracker-engine-src/pyproject.toml:8`) although plugin 0.8.0 needs the newer `outputs` runtime (`nutcracker-claude-code/CHANGELOG.md:5-6`, `scripts/setup.py:20`). The only bundled wheel is `engine_patch/nutcracker_ai-0.4.0-cp310-abi3-manylinux_2_34_x86_64.whl` (Linux x86_64, glibc 2.34 or later). The working-tree wheel contains the `outputs` runtime **[run]**. See I1 and I2. |
| V6b | Stale docs and repository URLs? | Yes. The slug at `README.md:33` matches local `origin` **[run]**. The engine's local install guide uses a different clone URL (`nutcracker-engine-src/how_install_local.md:6`). See "Stale documentation". |
| V6c | Docs that describe removed files? | Yes, for `engine.rs` and `search.rs`. See "Docs that describe removed files". |

---

## 1. Local build

### Actual flow (`build.sh`)

1. Creates `~/.nutcracker-venv` (or `NUTCRACKER_VENV`) with whatever `python3` is found, then runs `pip install --upgrade pytest maturin` (lines 15, 33-34). This also happens with `--skip-engine`.
2. Unless `--skip-engine`: Rust tests without `context-python` (38), delete matching wheels in `dist/` (41), `maturin build --release` (42), install the wheel (46-47), engine Python tests (50).
3. Replaces the bundled wheel in `engine_patch/` if its contents differ, ignoring SBOM and RECORD (52-66).
4. `check_release.py` and `evidence.py --check` (70-71), then plugin tests (74).
5. `claude plugin validate` if `claude` is installed (76-82).
6. Packages `nutcracker-claude-code-<version>.zip` unless `--no-zip` (84-91).

`pyproject.toml` builds through `crates/context-python/Cargo.toml` into `nutcracker_ai._core` (`pyproject.toml:117-121`). `rust-toolchain.toml:2` selects floating `stable`.

### Gaps

| ID | Severity | Gap | Fix |
|---|---|---|---|
| B1 | Medium | The wheel glob requires `manylinux_*_x86_64` (`build.sh:17,43`). On macOS, Windows or ARM the build succeeds, then the script stops at line 43. The header says "end to end" and names no platform limit (2-7). | Select the wheel from a fresh output folder. Update `engine_patch/` only on Linux x86_64. Or state the limit. |
| B2 | Medium | A normal build can modify a tracked binary (52-66). The wheel is built on the host, not in a manylinux container, so its tag and compatibility depend on the developer's machine. `git status` already shows the bundled wheel as modified. | Make the update an explicit flag. Build release wheels in the manylinux container. |
| B3 | Medium | Line 64 copies without removing old wheels. A new version or glibc tag leaves two wheels. `tests/test_plugin.py:325` then picks one with `next(glob(...))`, and both ship. | Remove other `nutcracker_ai-*.whl` files when copying, and fail `check_release.py` unless there is exactly one. |
| B4 | Medium | No `cargo fmt`, `cargo clippy`, `release_gate.py source` or `evals/adversarial.py`, all of which CI runs (`ci.yml:33-34,51,55`). A version mismatch (V1) passes `build.sh`. `VERSIONING.md:32` treats it as the pre-PR check. | Add the four steps. Run the gate before `dist/` is filled, since it rejects a non-empty `dist/` (`release_gate.py:38`). After a `build.sh` run, `dist/` stays non-empty, so clean it first. |
| B5 | Low | No Python 3.10+ check (33). Tools are installed unpinned and need the network on every run (34). Cargo is run without `--locked` (38, 42). `BASELINE.md` records that pip could not resolve the index, so that baseline did not use `build.sh`. | Check the version, skip pip when tools are present, add `--locked`. |
| B6 | Low | With `--skip-engine`, plugin tests use whatever engine is already in the venv (36, 74). | Print the installed engine's version and location, and check that it has the required runtime. |

### R1: packaging (`tools/package_plugin.sh:15-16`)

**High.** The archive takes every file under `nutcracker-claude-code/` except the three excluded folder names. It does not consult git.

- `ab_runs/` ships if present. It is git-ignored (`.gitignore:6`), so `git status` will not reveal it. `ab/run_ab.py:202` writes to `ab_runs/` relative to the current directory, and the README commands run from the plugin folder (`nutcracker-claude-code/README.md:124-128`). A local release zip can therefore include unpublished session streams.
- `.env` files, editor and OS files, `.ruff_cache`, `.mypy_cache`, nested zips and `*.pyc` outside `__pycache__` would also ship.
- `ab_results/` (20 MB **[run]**) ships with raw streams. Some `meta.json` and `summary.json` files contain an absolute local home path, for example `ab_results/hard_sonnet_v08/meta.json:15`. The path is written by `ab/run_ab.py:222`.
- `extras/`, `tests/`, `ab/` and `engine_patch/outcome-placeholders.patch` ship as well.
- The plugin folder has no `LICENSE` file, although `.claude-plugin/marketplace.json:13` declares MIT. No root `LICENSE` showed in the listing either.
- A release built in CI from a clean checkout has no untracked files, but it has all the tracked content above.

**Fix:** package from an explicit allowlist (or `git ls-files` plus the wheel), fail on anything unexpected, include a licence, and store relative arm paths in result metadata.

**Low.** The staging folder `.nutcracker-package.*` (`tools/package_plugin.sh:12-13`) can remain after an abrupt termination. Add it to `.gitignore`.

---

## 2. CI (`.github/workflows/ci.yml`)

### Actual flow

Runs on pull requests and pushes to `main`. Four jobs run independently:

- `repo-checks` (Ubuntu, Python 3.12): release check and evidence freshness (13-22).
- `engine-rust` (Ubuntu): fmt, clippy with `-D warnings`, tests without `context-python` (24-35).
- `engine-python` (Ubuntu; Python 3.10, 3.13, 3.14): source gate, wheel build, install, `pytest python/tests`, adversarial evaluation (37-55).
- `plugin` (Ubuntu and macos-14; Python 3.12): build and install the engine, then plugin tests (57-77).

### Drift between `build.sh` and CI (V4)

| Check | `build.sh` | CI |
|---|---|---|
| fmt, clippy | no | `ci.yml:33-34` |
| Rust tests | `build.sh:38`, without `--no-fail-fast` | `ci.yml:35` |
| Source release gate | no | `ci.yml:51` |
| Adversarial evaluation | no standalone run (one test runs it with 40 graphs, `test_audit_fixes.py:337-344`) | `ci.yml:55` (default 300 graphs) |
| `check_release.py`, evidence check | `build.sh:70-71` | `ci.yml:20,22` |
| `claude plugin validate` | `build.sh:76-82`, if installed | **no** |
| Packaging | `build.sh:84-91` | **no** (first runs in CI at release time) |
| Python | the one local `python3` | engine 3.10, 3.13, 3.14; plugin 3.12 |
| OS | effectively Linux x86_64 (B1) | Rust and engine Python: Ubuntu only; plugin: Ubuntu and macOS |

### Gaps

| ID | Severity | Gap | Fix |
|---|---|---|---|
| C1 | Medium | No Windows job, and no macOS job for the Rust tests or engine Python tests (`ci.yml:25,38,60`). The release builds for Windows, macOS and ARM. Portability failures in Rust tests would never show, because the release also runs Rust tests only on Ubuntu (`engine-release.yml:21,32`). | Add macOS and Windows to `engine-rust`, and at least one of each to `engine-python`. |
| C2 | Medium | Python 3.11 and 3.12 do not run the engine tests (`ci.yml:41`), although both are declared (`pyproject.toml:32-33`). The baseline used 3.11. | Add them, or state that only the listed versions are tested. |
| C3 | Medium | Plugin tests run against a wheel freshly built from source (`ci.yml:73-74`). Only the setup test installs the committed wheel (`tests/test_plugin.py:318-336`). It is skipped on macOS (322-323), can skip with a network-related message (333-334), and checks only that two modules import. Nothing checks that the committed wheel matches the engine source. | Compare wheel contents with a controlled build, or run the plugin tests against the bundled wheel too. |
| C4 | Medium | No manifest validation and no packaging step. | Add a packaging job that checks the zip's file list. Add validation if the CLI can be installed on the runner. |
| C5 | Low | `rust-version = "1.89"` (`context-python/Cargo.toml:5`, also manager and audit) is never tested. Toolchain, actions and pip tools float, and Cargo runs without `--locked`. | Add an MSRV job or drop the claim. Use `--locked`. |

---

## 3. Plugin release

### Actual flow (`.github/workflows/plugin-release.yml`)

A `plugin-v*` tag push (5-7), then `check_release.py --tag` (19-20), engine build and install from the tagged source (21-26), plugin tests (27-29), zip and extraction of the changelog section with `awk` (30-36), and `gh release create` (37-39).

For a plugin tag, the check requires the tag to match `plugin.json` and the changelog section to contain no `TODO` (`check_release.py:37-49`).

### Gaps

| ID | Severity | Gap | Fix |
|---|---|---|---|
| P1 | High | The release does not require CI success or that the tagged commit is on `main`. It skips Rust tests, engine Python tests, the evidence check and manifest validation. `VERSIONING.md:34-35` puts the "on `main`" rule on the person only. | Verify ancestry from `origin/main`, and require or reuse the CI jobs. |
| P2 | High | The tests use the freshly built engine, while the zip ships the committed wheel (see C3). A stale wheel can be released with passing tests. | Add the C3 check before packaging. |
| P3 | High | Packaging problems in R1. | See R1. |
| P4 | Low | Changelog checks use prefix or substring matches: `check_release.py:30,47` and `plugin-release.yml:35`. `## 0.8.1` also matches `## 0.8.10`. An empty section passes. | Match the whole version token and require a non-empty body. |
| P5 | Low | No check for the deck or pre-registration that `VERSIONING.md:29-31` requires. `docs/presentations/` has no `plugin-v0.8.0/`. | Decide whether these are mandatory (D8), then enforce or reword. |

---

## 4. Engine release

### Actual flow (`.github/workflows/engine-release.yml`)

1. `check`: tag against `pyproject.toml` (on tag refs), fmt, clippy, Rust tests (20-32).
2. `wheels`: Linux x86_64 and aarch64, macOS aarch64 and x86_64, Windows x64 (34-59). `sdist` (61-69).
3. `release-gate`: source gate, download artifacts, artifact gate, `twine check` (71-82).
4. `test-wheels`: five OSes times Python 3.10, 3.12, 3.14; install the wheel and test outside the source tree (85-111).
5. The wheel tests also install optional integrations via the package index and smoke-test `nutcracker mcp --help` (`engine-release.yml:100-102`).
6. `publish`: only on `engine-v*` refs, through PyPI trusted publishing in the `pypi` environment (113-124).

The comments describe setup not yet done (4-8). `docs/feasibility/FEASIBILITY_REPORT.md:54` says the workflow has not been executed. Its current state on GitHub was not checked.

### Gaps

| ID | Severity | Gap | Fix |
|---|---|---|---|
| E1 | High | Version bump is incomplete (V1). The tag check compares only `pyproject.toml` (`check_release.py:23,42`), so `check` passes and the mismatch fails later in `release-gate`, which runs alongside `test-wheels`, after all wheels are built. `publish` stays blocked. | Update both manifests and the lock file in `bump_version.py`, and compare them in `check_release.py`. |
| E2 | High | The gate's "default SDK dependencies" checks are ineffective. `pyproject.toml:13` is `dependencies = []`; Anthropic and Google are extras only (45-47). The source gate searches for the names anywhere in the file (`release_gate.py:43`). The artifact gate searches for `Requires-Dist: anthropic` (61), which an extra's metadata line also contains. The source gate passed **[run]**. The READMEs say both SDKs install by default (`nutcracker-engine-src/README.md:9,128`). | Decide the intent (D6). Then parse the metadata, and either require unconditional dependencies or remove the check and fix the docs. |
| E3 | Medium | `test_python_and_cargo_versions_agree` compares `nc.__version__` with `nc._core.__version__` (`test_audit_fixes.py:332-333`), but the first is assigned from the second (`python/nutcracker_ai/__init__.py:48`). It cannot fail. | Compare with the installed distribution's metadata version. |
| E4 | Medium | The evidence check only requires that `adversarial_results.json` exists (`release_gate.py:44`). The committed file records engine `0.2.0` in its `meta`. The release workflow does not run the evaluation directly. The wheel tests run it with 40 graphs. | Run it in the release workflow, or require matching version and passing values. |
| E5 | Medium | `pyproject.toml:36` lists only Linux as an operating system, while macOS and Windows wheels are built. Python 3.11 and 3.13 wheels are not tested (`engine-release.yml:91`). | Align classifiers and matrix with the supported set (D5). |
| E6 | Medium | `pypa/gh-action-pypi-publish@release/v1` is a moving ref in the job with `id-token: write` (117-123). Other actions are pinned only to major tags or a channel. | Pin to commit SHAs, at least in the publish job. Require an environment reviewer. |
| E7 | Low | "Run workflow (builds and tests only)" (8) is not guaranteed: `publish` tests only the ref (114), so a manual run selected on an `engine-v*` tag would publish. | Also require `github.event_name == 'push'`. |
| E8 | Low | The sdist required-file list names three crate paths and not every workspace member (`release_gate.py:67-69`), and the workflow never builds from the sdist. The planned crate move changes these paths (`TARGET_STRUCTURE.md:214`). | Add an install-from-sdist job and update the paths with the move. |
| E9 | Medium | The second pip invocation resolves the engine by package name and without a local artifact constraint (`engine-release.yml:100-101`). The installed candidate ordinarily satisfies the request. Resolver backtracking can consider index versions if its extras cannot resolve. | Request the exact downloaded wheel with its extras and assert the tested distribution version before running pytest. |

---

## 5. Versioning

### Actual flow

- Plugin and engine have separate SemVer versions and tags (`VERSIONING.md:3-8`).
- `bump_version.py plugin` edits both `plugin.json` files, the marketplace entry, both README headers and manifest lines, and adds a TODO changelog section to both copies (`bump_version.py:58-70`). It creates an empty deck folder (75-76).
- `bump_version.py engine` edits `pyproject.toml` and creates the deck folder (71-76).
- The runtime version comes from the `context-python` Cargo version (`context-python/src/lib.rs:494`, `__init__.py:48`).
- All other crates are 0.1.0. `context-python` is 0.4.0.
- `check_release.py` checks plugin versions, the changelog heading, three scripts and two JSON files (19-36).

### Gaps

| ID | Severity | Gap | Fix |
|---|---|---|---|
| S1 | High | V1. `VERSIONING.md:8` names only `pyproject.toml` for the engine, and `VERSIONING.md:10` says the tool "changes every location at once". The docstring says crates "stay independent (internal)" (`bump_version.py:9`), which is wrong for `context-python`. | See E1, and correct both documents. |
| S2 | High | The engine changed (output runtime, CLI entry point `pyproject.toml:40-41`, split modules) and is still 0.4.0. Different builds share one version. See I1 for the effect on users. | Bump before any distribution. The number is a user decision (D1). |
| S3 | Medium | V5: `setup.py`, `run.sh`, hooks and commands can drift between the copies unnoticed. Extras changelog and README versions are not checked either. | Compare every file meant to be identical, with an explicit list of intended differences. |
| S4 | Low | The bump is not atomic. It writes files one by one and can exit partway (`bump_version.py:42-43`). The changelog insert silently does nothing if the heading text differs (69); `check_release.py` catches only the main copy. Invalid input such as a bad bump keyword ends in a traceback (35-36). | Validate all patterns first, then write. |
| S5 | Low | `bump_version.py engine` records no changelog. The engine has no changelog file in the listing; `CHANGES-outcome-placeholders.md` is a one-off note. | Add an engine changelog. |

---

## 6. Marketplace install and upgrade

### Actual flow

1. `/plugin marketplace add <slug>`, then `/plugin install nutcracker@nutcracker`, then `/nutcracker:setup` (`README.md:32-35`).
2. The marketplace entry's source is the folder `./nutcracker-claude-code` (`.claude-plugin/marketplace.json:10`). It does not reference the GitHub Release zip.
3. `setup.py` creates `~/.nutcracker/venv`, then runs `pip install --upgrade --prefer-binary --find-links engine_patch nutcracker-ai` (30-40). The package index stays enabled.
4. It imports `outputs.processing` and `outputs.store` (18-23). Only if that fails does it force a reinstall (45-50).
5. `run.sh` picks `NUTCRACKER_PYTHON`, then the setup venv, then system Python (10-19).
6. If the packaged import fails, `nc_store.load()` looks up the parent folders for engine source and imports its `outputs` (`scripts/nc_store.py:14-26`).
7. Documented upgrade: `claude plugin marketplace update nutcracker` (`nutcracker-claude-code/README.md:69`).

### Gaps

| ID | Severity | Gap | Fix |
|---|---|---|---|
| I1 | High | `pip --upgrade` does not replace an installed 0.4.0 with another 0.4.0. The forced reinstall happens only if the two imports fail (`setup.py:45-50`). A user whose build has those modules but older code keeps it, so same-version engine fixes never arrive. | Give each engine change a new version, require a minimum version in setup, and check it. |
| I2 | High | Off Linux x86_64, or with glibc older than 2.34, the bundled wheel does not fit. Setup then depends on PyPI. The README implies the engine is not there yet (`README.md:72`), so users must build from source. | Publish tested wheels, or state the supported platform in the install section. |
| I3 | High if the name is not owned (**unverified**) | Setup asks the public index for `nutcracker-ai` by name, with no version or hash restriction (`setup.py:37-40`). The docs suggest the project had not published it (`CHANGELOG.md:17`). If someone else registered or registers the name, a higher version, or any wheel on a platform the bundle does not cover, would be installed and run by the hooks. | Check ownership now. Install the bundled wheel by path, or pin version and hash. Reserve the name or complete trusted-publisher setup. A pending publisher is not by itself known here to reserve the name. |
| I4 | High (**unverified** behaviour) | Because the source is a repository folder, the release workflow and tags probably do not control what marketplace users receive; the repository's default branch would. Merged but unreleased changes could reach users. Such an install also would not get the R1 zip filtering. | Confirm Claude Code's behaviour. Then pin the marketplace source to a release ref, or treat `main` as the release. |
| I5 | Medium | The upgrade instructions mention only the marketplace refresh. They do not say whether the installed plugin also needs updating (**unverified**), or that setup must be re-run after an engine change. Plugin 0.8.0 skips capture with an older engine (`CHANGELOG.md:6`). | Document and test an upgrade from 0.7.0. |
| I6 | Medium | The install slug embeds an old version, `morgalut/nutcracker_0.6.1` (`README.md:33`), while `nutcracker-engine-src/how_install_local.md:6` uses `morgalut/nutcracker.git`. The README slug matches local `origin` **[run]**. Remote state remains unverified. | Confirm the canonical repository (D4) and update the inconsistent guide. |
| I7 | Low | The setup test checks only import success, on Linux x86_64 (`tests/test_plugin.py:318-336`). No upgrade test. | Add a same-version replacement and an upgrade case. |

---

## 7. A/B evidence pipeline

### Actual flow

1. A plan is written in `ab/PREREG*.md`.
2. `ab/run_ab.py` runs matched `claude -p` sessions across the baseline and one or more plugin arms in fresh temporary folders, with seed `1000*rep+17` and rotated arm order (88-91, 194-200). It marks runs invalid for missing results, errors, a contaminated baseline or an undetected plugin (121-129), and appends to `results.jsonl`.
3. `ab/report.py` keeps the latest row per task, rep and arm (35-38), pairs valid A and B rows, bootstraps a 95% interval (45-50), applies the verdict rule (100-113) and writes `summary.json` and `report.md`. It can merge folders or extract an arm pair (178-208).
4. Results are copied from `ab_runs/` to `ab_results/` by hand; no tool does it.
5. `tools/evidence.py` writes `docs/evidence/EVIDENCE.md`; CI and `build.sh` check that it is current.
6. `tools/make_proof_pdf.py` builds the PDF. Decks and READMEs are written by hand.
7. `ab/agentloop.py` is a separate benchmark of the engine in its own loop, priced from a hard-coded table (40-43).

**Engine evaluations** are separate.

- `evals/adversarial.py:267-274` returns non-zero on structural safety failures. CI runs it directly, and the wheel suite calls it with 40 graphs.
- NutBench runs seeded retrieval tasks (`evals/nutbench/run.py:167`), robustness cases (`robust.py:170`), scale measurements (`scale.py:78`), and a provider-backed comparison (`live_ab.py:191-196`). Tests exercise the task generator, robustness cases and provider harness dry run (`test_search_and_bench.py:106-174`).
- `evals/agent_bench.py:126-134` replays a seeded synthetic coding session across four policies and reports cost and retention metrics without model calls.
- `evals/longmemeval/run.py:95-142,176-196` measures evidence retrieval under different budgets and arms on the official dataset or the synthetic offline equivalent described in `evals/longmemeval/README.md:6-26`. The summary reports errors separately from successful-row recall (`run.py:146-155`).

The original hard-suite plan excludes its pilot and starts confirmation with rep 1 (`ab/PREREG.md:14-23`, 20 recorded pairs). Haiku pools both suites (54 pairs, `ab/PREREG_HAIKU.md:14-18`). The v0.5 plan pools both suites per model (27 pairs per model, `ab/PREREG_V05.md:11-16`). The v0.7 plan uses three arms with ten matched observations per contrast, with B versus C primary and A versus C secondary (`ab/PREREG_V07.md:12-25`). The order of plan and data commits was not verified.

### Gaps

| ID | Severity | Gap | Fix |
|---|---|---|---|
| A1 | High | `make_proof_pdf.py` puts the current plugin version on historical 0.7.0 results. With 0.8.0 it would label the "0.7.0 fix vs 0.6.1" data and the live install check as 0.8.0 (`make_proof_pdf.py:231,265,269,270,273,276`; run selection at 102; live data at 286-293). Line 131 hard-codes "0.7.0" while others use the current version. The default output is a `plugin-v0.8.0` file (38). | Fix the versions to those recorded in each run's metadata, or require them to match. Do not generate a 0.8.0 PDF until then. |
| A2 | Medium | The PDF also hand-types facts although its header says numbers come from raw data (4-8): engine 0.4.0 (227, 312), Claude Code 2.1.325 (241), test counts 157 and 46 (302, against 163 collected engine tests and 60 plugin tests in the baseline), platform status (304). | Derive them or label them as manual and dated. |
| A3 | High | The 0.8.0 run `hard_sonnet_v08` has 40 runs, 34 invalid from a usage limit, and 3 valid pairs (`ab_results/hard_sonnet_v08/report.md:7,32-67`). It is INCONCLUSIVE. No 0.8.0 pre-registration exists. It starts at `first_rep: 0` (`meta.json:5`), so check overlap with earlier hard-suite seeds. It must not be quoted as a −17.8% saving. Both the report and its copy in `docs/benchmarks/v0.8.0/` head the file "5 reps × 4 tasks". | State that it is incomplete and exploratory. Pre-register and rerun with unused seeds if a 0.8.0 claim is wanted (D8). |
| A4 | Medium | `evidence.py --check` does not recompute statistics. The A/B table and some headline levers trust `summary.json` (42-49, 98-107), so a stale or edited summary passes. This contradicts "generated from the raw A/B data" (4, 124). Nested pair summaries are checked only where used as levers. | Recompute each summary from `results.jsonl` and fail on differences. |
| A5 | Medium | The "recorded sessions" total includes invalid runs: lines 114-120 do not filter on `valid`. | Report valid and invalid counts separately. |
| A6 | Medium | Provenance is incomplete. `meta.json` records the plugin version but no commit, dirty state, plugin content hash, engine version or engine hash (`run_ab.py:220-224`). Builds can share a version (S2). Arms other than the default have only a local path. | Record these for every arm. |
| A7 | Medium | The preflight only imports `nutcracker_ai` (210), not the output runtime. With an old engine the plugin skips capture, while arm B can still count as valid because the plugin is merely listed (128). That can yield a misleading null result. The source fallback (`nc_store.py:18-26`) also makes it unclear which code ran. | Use the check from `setup.py`, record the loaded module path, and report whether capture was active. |
| A8 | Medium | `--resume` does not check that model, suite, plugin or arms match; it rewrites `meta.json` (216-228). Reusing `--out` without `--resume` appends, and the latest row wins. Merging keeps only the first run's metadata and silently replaces duplicate keys (`report.py:35-38,186-193`). | Refuse mismatched or non-empty targets, and reject duplicate keys across merged folders. |
| A9 | Medium | The evidence index says the verdict rule was fixed before data (`evidence.py:137`) for a table of "every A/B run" that includes pilots and exploratory runs. A fixed rule does not make a run pre-registered. `v05_sonnet_hard` shows PASS although the plan defines the verdict per model over merged suites (`PREREG_V05.md:15-16`). | Add a column marking confirmatory, descriptive or exploratory. |
| A10 | Low | Headline numbers in `README.md:21-25` and the plugin README (6, 10-17, 139-145) are hand-typed and unchecked. The plugin README says about 400 sessions and $7.97; the index says 512 and $8.48 (`EVIDENCE.md:6`). | Generate or check these, or date them as snapshots. |
| A11 | Medium | CI and release workflows have no regression threshold for agent-session cost or LongMemEval retrieval. Both CLIs output metrics without asserting targets (`evals/agent_bench.py:126-137`, `evals/longmemeval/run.py:176-200`). | Define which metrics are release criteria, then add deterministic offline checks with pinned seeds and data. |

---

## Stale documentation (V6b)

| Severity | Location | Problem |
|---|---|---|
| Medium | `README.md:33`; `nutcracker-claude-code/README.md:62`; `extras/variant_with_agent/README.md:62`; `docs/GITHUB_PULL_REQUEST_GUIDE.md:36` | The versioned slug matches local `origin` **[run]**. It differs from the engine's local install guide (I6). Both plugin changelogs also use it at line 9 as a historical entry. |
| Medium | `nutcracker-engine-src/how_install_local.md:6-10,29,57` | Different URL, placeholder folder `YOUR_REPOSITORY/context-engine`, expected version 0.2.0. |
| Medium | `nutcracker-engine-src/CONTRIBUTING.md:21` | Says to tag `vX.Y.Z` (the workflow needs `engine-vX.Y.Z`) and to test Python 3.10-3.13 (the matrix is 3.10, 3.12, 3.14). |
| Medium | `nutcracker-engine-src/README.md:9,15,128` | `pip install nutcracker-ai` assumes publication (unverified). Default SDK claim contradicts `pyproject.toml:13` (E2). |
| Low | `nutcracker-claude-code/README.md:54,129` (and extras) | "45 tests" and "44 passed, 1 skipped"; the baseline had 60 passes. |
| Low | `nutcracker-claude-code/README.md:84` (and extras) | The release row omits README headers and `bump_version.py`. |
| Low | `nutcracker-claude-code/README.md:113-119` (and extras) | The "Engine change" section describes a 0.4.0 patch and two failing tests, and says "adapt it for v5". The baseline Rust suite had no failures. |
| Low | `docs/refactoring/DDD_OOP_PLAN.md:138` | Says the engine release copies only the tests (see V3). Lines 137 and 139 need qualifying too: 137 is still true; 139 does not match the current `.venv` exclusion. |
| Low | `nutcracker-engine-src/DESIGN.md:106,777,2275` | Old project names `context-engine/` and `contextkeep`. These may be intentional history; label them as such. |

## Docs that describe removed files (V6c)

`context-manager/src/engine.rs` and `search.rs` are deleted in the working tree and replaced by `engine/` and `search/`.

| Severity | Location | Note |
|---|---|---|
| Low | `nutcracker-engine-src/docs/implementation/FILE_LEDGER.md:127` | Lists `search.rs`. Line 107's `python/nutcracker_ai/engine.py` still exists. |
| Low | `nutcracker-engine-src/crates/context-manager/src/engine/mod.rs:44` | Source comment says "See `search.rs`". |
| Low | `nutcracker-engine-src/CHANGES-outcome-placeholders.md:6` | Names `engine.rs`. |
| Medium | `nutcracker-claude-code/engine_patch/outcome-placeholders.patch:122-123` | The shipped patch modifies `engine.rs`, so it cannot apply as written to the current layout. The plugin README presents it (`README.md:52,113`). Remove it or label it as historical 0.4.0 material (D9). |
| Low | `docs/refactoring/DDD_OOP_PLAN.md:68,81,117,119` | 68 and 81 describe the split. 117 and 119 give old line references for open bugs; update them so the bugs stay traceable. |
| None | `docs/refactoring/PHASE1_HANDOFF.md:86,101`; `docs/review/engine-rust.md:34-35` | Historical handoff and intentional comparison with HEAD. |

The search covered Markdown, Python, Rust, TOML, JSON, YAML and shell files. It excluded `target/`, `.venv/`, `ab_results/` and hidden tool folders.

---

## Open decisions for the user

None of these are decided here.

| # | Decision | Why it is needed |
|---|---|---|
| D1 | What is the next engine version, and must it be released before or with the plugin? | S2, I1. |
| D2 | Keep or remove `context-auth` and `context-ledger`? | The target structure reports that neither is in the wheel and no outside crate uses `context-ledger`. `context-auth` is used by `context-assembly` (`crates/context-assembly/Cargo.toml:9`), so removing it also needs a decision about `context-assembly`, which itself has no outside user (`TARGET_STRUCTURE.md:41-43`). |
| D3 | Publish `nutcracker-ai` to PyPI, and who owns the name? Until then, may setup query the public index? | I2, I3. |
| D4 | What is the canonical repository name and URL? Rename the versioned slug or keep it? | I6. Renaming affects existing marketplace users. |
| D5 | Which operating systems, architectures, Python versions and minimum Rust version are supported? | B1, C1, C2, C5, E5. |
| D6 | Should the Anthropic and Google SDKs be required dependencies or stay optional? | E2. This changes either the package or the docs and gate. |
| D7 | Keep a binary wheel in git and let `build.sh` update it, or produce it only in a release job? How should marketplace users be pinned to releases? | B2, B3, C3, P2, I4. |
| D8 | What evidence does a plugin release require, and what is the status of the 0.8.0 benchmark and the missing 0.8.0 deck? Run a new pre-registered A/B, which costs money? | A3, P5. |
| D9 | What should the plugin archive contain (`ab_results`, `extras`, tests, harness, the old patch)? Keep the extras variant at all? Under which licence file? | R1, S3. |
| D10 | May local paths already in committed results be redacted, given that they are raw evidence? | R1. If these files are already pushed, redaction does not remove them from history. |

## Suggested order

1. Check ownership of the PyPI name (I3).
2. Fix version bumping and the ineffective gates (V1, E2, E3), then decide D1.
3. Restrict the plugin archive (R1) and tie releases to the tested wheel and commit (P1, P2).
4. Fix the PDF version labels before generating another PDF (A1).
5. Close CI platform gaps before the first engine release (C1).
6. Update docs after D4, D5 and D6.

For the later crate move: `release_gate.py:36,67-68` hard-codes crate paths, and `pyproject.toml:118` names the binding manifest. `build.sh` and the workflows name no individual crate folder.
