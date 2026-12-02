# Changes made by this run, step by step

These are Git-style unified diffs. Within each hunk, lines that start with `-` were removed,
lines that start with `+` were added, and lines that start with a space are unchanged context.
Paths are relative to the repository root (`a/` is before, `b/` is after). New files have
`new file mode 100644` and use `/dev/null` as the old path.

| Step | Patch | Files | Added | Removed |
| --- | --- | --- | --- | --- |
| 1. Baseline | [step-01-baseline.diff](step-01-baseline.diff) | 1 new document | 187 | 0 |
| 2. Token overflow | [step-02-token-overflow.diff](step-02-token-overflow.diff) | 5 changed, 1 new test file | 195 | 6 |
| 3. Vector normalization | [step-03-vector-normalization.diff](step-03-vector-normalization.diff) | 1 changed (`vectors.rs`, including its tests) | 84 | 10 |
| 4. Vector storage | [step-04-vector-storage.diff](step-04-vector-storage.diff) | 3 changed (including tests in `vectors.rs`) | 74 | 13 |
| 5. Audit design | [step-05-audit-design.diff](step-05-audit-design.diff) | 1 new document | 420 | 0 |
| 6. Audit collisions and idempotency scope | [step-06-audit-collisions-idempotency.diff](step-06-audit-collisions-idempotency.diff) | 6 changed, 1 new test file | 463 | 40 |
| 7. Uncertain audit commits | [step-07-audit-commit-uncertainty.diff](step-07-audit-commit-uncertainty.diff) | 19 changed, 2 new test files | 484 | 55 |
| 9. Concurrent build publication | [step-09-concurrent-build-publication.diff](step-09-concurrent-build-publication.diff) | 2 changed (`lib.rs`, `test_engine.py`) | 44 | 12 |
| 8b. Load option order (follow-up to step 8) | [step-08b-load-option-order.diff](step-08b-load-option-order.diff) | 2 changed (`engine.py`, `test_engine.py`) | 13 | 3 |
| 10. Review: dot product precision | [step-10-review-dot-precision.diff](step-10-review-dot-precision.diff) | 1 changed (`vectors.rs`, including its test) | 16 | 4 |
| 10. Review: saved policy on load | [step-10-review-load-policy.diff](step-10-review-load-policy.diff) | 3 changed (`engine.py`, `persistence.py`, `test_engine.py`) | 56 | 9 |
| 12. Isolated dense vector benchmark | [step-12-vector-benchmark.diff](step-12-vector-benchmark.diff) | 4 new files, 1 changed document | 382 | 0 |
| 13. Serial AVX in dense search | [step-13-dense-search-avx.diff](step-13-dense-search-avx.diff) | 3 changed (including regression and benchmark results) | 155 | 7 |
| 14. Planner optimality gap | [step-14-planner-optimality-gap.diff](step-14-planner-optimality-gap.diff) | 2 new files, 1 changed document | 206 | 0 |

The last patch comes after 8b. `NutCracker.load` passes the saved policy to the class constructor
again, so subclasses see it. It replays the session without an audit path first, then constructs the
engine, and only then does the audited load. An audited load therefore replays the session twice.
Step 19 ran its tests and checked the 8b and 10 patches; see [P0_REVIEW.md](../P0_REVIEW.md).
The step 19 patch is [step-19-p0-review.diff](step-19-p0-review.diff).

Step 20 added a report update and its patch: [step-20-outside-sandbox.diff](step-20-outside-sandbox.diff),
to be applied after the step 19 patch. The unmodified Python run was denied, so the P0 gate is still
unverified. The report lists the commands that would close it.

Step 8's patch is [step-08-audit-session-reload.diff](step-08-audit-session-reload.diff). It was
saved before the last edit to `NutCracker.load`: the final code validates the load options before it
opens the audit file. Step 10 recorded that edit and its test as 8b. The old side of 8b was rebuilt
from the new side shown in step 8's patch.

Step 10 sums the dense-search dot product in `f64`. With an `f32` sum, a constant 3,072-component
vector scored 0.999976 against itself (error 2.4e-5, above the 1e-5 target).

Step 7: `AUDIT_UNCERTAIN` (`AuditUncertainError` in Python) is a new error, and file-backed audit
now fails to open on Windows and other non-Unix targets. Only Linux was tested. The notes below
about old sides and patch checks do not cover step 7.

Step 6 was checked separately: its patch passes `git apply --reverse --check` against the working
tree. On Linux, the `context-audit` and `context-memory` tests passed (54 passed, 0 failed,
1 ignored), as did the `context-manager` tests (114 passed, 0 failed, 1 ignored). Windows and macOS
were not tested. The notes below about old sides and patch checks do not cover step 6.

**Breaking in step 6:** `AuditStore::open` now rejects a file symlink, and a name ending in `.lock`,
`.tmp`, `.ctxlock`, `.ctxtmp`, a dot or a space. `AuditError` also gains `InvalidPath`. See
section A of [AUDIT_DESIGN.md](../AUDIT_DESIGN.md) before upgrading.

## Behaviour change visible in step 2

An entry may now have at most `MAX_ENTRY_TOKENS` tokens, and a policy's per-message overhead may be
at most `MAX_MESSAGE_OVERHEAD_TOKENS`. A saved session whose journal exceeds the token limit is
rejected on load with `BadSession` (test: `oversized_tokens_in_saved_journal`).

## Why these are not `git diff HEAD`

The working tree already held a large uncommitted crate move before this run. `crates/application/`
is untracked, so Git has no version of these files from just before the run. A diff against `HEAD`
would mix that earlier work with this run's changes.

## Where the "old" side comes from (steps 2 and 3)

The old side is the unpacked source package in
`nutcracker-engine-src/target/step13/extracted/nutcracker_ai-0.4.0/`. It was left by an earlier
build. Its directory is dated 2026-11-27 22:28, about 21 hours before `BASELINE.md` was written.
It was not captured by this run, so it was checked as follows:

- A recursive comparison of its `crates/` with the current tree found six differing files. They are
  the same six source files whose modification times are later than `BASELINE.md`.
- The other differences are files or crates that exist only in the current tree: the new
  `token_limits.rs` and the `context-assembly`, `context-auth` and `context-ledger` directories,
  which the package does not contain. None of them, apart from `token_limits.rs`, has a file
  modified after the baseline.
- Every hunk in the six files was read. Each one belongs to step 2 or step 3.

This is strong evidence that the old side matches the pre-run source, but it is not a snapshot taken
at the baseline. `target/` is disposable (`cargo clean` removes it). The patches in this folder
remain after that.

For steps 1 and 5, the new side is each document as it stood when its patch was captured.

For step 4, the old side is a copy of the three search files taken immediately before editing,
after step 3. The new side includes the storage changes and their regression tests.

## Limits of the checks

- The hunks were generated by `diff -u` from the files themselves.
- All four patches passed `git apply --check` in a temporary tree seeded with the packaged crates.
  Applying them there reproduced all nine captured files byte for byte. All four also passed
  `git apply --reverse --check` against the working tree.
- Verification covered patch application and file contents. It did not rerun the Rust tests.
- The step 4 patch passed forward and reverse application checks. Its two regressions passed
  in the `context-manager` suite (114 passed, 0 failed, 1 ignored).
