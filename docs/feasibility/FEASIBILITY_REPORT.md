# Feasibility report: Nutcracker for Claude Code

*Plugin 0.7.0 · engine 0.4.0 · 2026-11-18. Every number below comes from
[`docs/evidence/EVIDENCE.md`](../evidence/EVIDENCE.md), which is generated from the raw run data.*

## The question

Can Nutcracker measurably lower what Claude Code costs, without lowering task success, and can any Claude Code
user install and run it?

## Answer in one paragraph

**Technically: yes. Economically: only partly through the mechanism it was built around.** The plugin installs from a
marketplace in three commands, runs on Linux today, and keeps working when something fails (output is never lost).
Its core mechanism, replacing large tool output with a gist, gave a **small but real saving on Sonnet (−6.0%,
95% CI −10.7% … −1.7%, pre-registered, 27 pairs, no task lost)** and **no measurable saving on Haiku**. The large,
repeatable savings come from **how Claude is used**: routing routine work to Haiku (**8.9× cheaper**, same success)
and batching related jobs into one session (**−47% to −49%**). The product is feasible if it is positioned around
those levers, which it now ships as `/nutcracker:quick` and a measured playbook, with output gists as a safety net.

## 1. Evidence summary

| Lever | Effect | Strength of evidence |
|---|---|---|
| Route routine work to Haiku | 8.9× cheaper, 27/27 vs 27/27 solved | strong: same 9 tasks and seeds, 27 sessions per model |
| Batch 5 related jobs into one session | −49.2% Sonnet, −46.8% Haiku | moderate: n = 3 per side, different seeds |
| Plugin gists, Sonnet (v0.5) | −6.0% (CI −10.7 … −1.7) | strong: pre-registered, paired, 27 pairs; third attempt, replication pending |
| Plugin gists, Haiku (v0.5) | +2.8% (CI −5.9 … +11.5) | no effect shown |
| Small context budget in the engine | +82.6% to +89.5% cost, 2.3× turns | consistent negative result: do not ship as a cost feature |
| Haiku investigator subagent | +10.9% cost, 0 delegations | negative result: removed from default |
| Fix for output over 1 MiB (0.6.1 → 0.7.0, Haiku) | −13.5% (CI −28.6 … −1.1), 10/10 vs 10/10 | strong for its scope: pre-registered, PASS, 10 pairs |
| 0.7.0 vs no plugin on output over 1 MiB (Haiku) | +1.6% (CI −15.5 … +17.4) | no effect shown (pre-registered secondary) |

655 sessions, $8.92 provider-reported spend in total (de-duplicated across merged runs).

## 2. Why the plugin's own saving is small

1. **Turns are the cost multiplier.** About $0.008 per Sonnet API call; cache writes are 59% of a short session's
   cost. Anything that adds a turn costs more than the tokens it saves.
2. **Claude Code already protects its context.** Models pipe through `grep`/`tail` and write scripts; output over
   ~30 KB is replaced by a 2 KB preview. In the 0.7.0 run most sessions never produced a gist (`shrunk = 0`).
3. **Prompt caching makes old tokens cheap.** Keeping a token costs 0.1× input per turn, so trimming history saves
   little, and forcing it (small budgets) backfires.

## 3. Technical feasibility

| Requirement | Status | Evidence |
|---|---|---|
| Install by any Claude Code user | ✅ marketplace + `/nutcracker:setup`, verified in a fresh project | live sessions 2026-11-15 (notice → setup → gist) |
| Fails safe | ✅ hooks fail open; missing engine → user notice, no model tokens | `test_session_start_tells_user_when_engine_missing` |
| Never loses output | ✅ stored before replacement; outputs > 1 MiB stored in parts | `test_output_over_engine_entry_limit_is_stored_in_parts` |
| Permissions untouched | ✅ wrapper never sets a permission decision | checked in a real session (v0.3) |
| Tests | ✅ engine: Rust suites + 157 Python; plugin: 46 | `./build.sh`, `.github/workflows/ci.yml` |
| Cross-platform engine | ⚠️ Linux x86_64 wheel only until the PyPI release runs | `engine-release.yml` builds 5 platforms, not yet executed |

## 4. Release 0.7.0: output over 1 MiB

Pre-registered in `ab/PREREG_V07.md` before any data; run `v07_huge_haiku` (30 real Claude Code 2.1.325
sessions on Haiku, new seeds, $0.14). Two tasks whose command prints 2.2–4.4 MB with the answer in the middle.

| Comparison | Cost change (95% CI) | Success | Verdict |
|---|---|---|---|
| **Primary:** plugin 0.6.1 → 0.7.0 | **−13.5%** (−28.6% … −1.1%) | 10/10 → 10/10 | **PASS** |
| Secondary: no plugin → 0.7.0 | +1.6% (−15.5% … +17.4%) | 10/10 → 10/10 | inconclusive |
| Exploratory: no plugin → 0.6.1 | +17.4% (−5.7% … +39.9%) | 10/10 → 10/10 | inconclusive, not pre-registered |

**Reading it:** the fix measurably improved the plugin on huge output (fewer turns, 48 → 43). It brought the plugin
back to *parity* with no plugin, not below it: Haiku usually filters huge output itself (the gist fired in 3 of 10
arm-C sessions, all on the log task), so there is little left to save. The exploratory row hints that 0.6.1 was
worse than no plugin here, but its CI crosses zero. Haiku only; Sonnet was not run in this round.

## 4b. Does it make Claude more correct, not only cheaper?

Pre-registered in `ab/PREREG_QUALITY.md` (commit `38f66c7`, before any plugin-arm data). New suite `quality`: the
right answer sits in one quiet line among loud decoys (a root cause behind repeated downstream errors, a broken module
behind a failure cascade) plus a control task with no error words. Haiku, 60 pairs, $0.6.

| Steps allowed | Success without → with plugin | Verdict (exact McNemar) |
|---|---|---|
| unlimited (40) | 12/12 → 12/12 | no difference: both already correct |
| 5 turns | 15/24 → 18/24 | no difference shown (p = 0.38) |
| **4 turns (primary)** | **5/24 → 11/24** (7 pairs only the plugin solved, 1 only without) | **no difference shown (p = 0.07)** |
| 4 turns, root-cause task only | 2/8 → 8/8 | p = 0.03, per-task row, not corrected for 3 tasks |

**Reading it:** with enough steps Claude finds the right answer on its own, so the plugin cannot make it more
correct. When steps are scarce the plugin leaned towards more correct answers (11 vs 5), but the pre-registered
test missed significance, so this is **not** a demonstrated improvement. The effect comes from the gist's
"rarest errors first" section, which showed the root-cause line on the first result (`quality_haiku_t4`, rep 120);
it did not help the cascade task or the control. "Right answer within fewer steps" is the honest wording, not
"smarter". A larger run (about 60 pairs at 4 turns, ~$0.6) would settle the primary.

## 5. Risks

* **Synthetic tasks.** 9 + 2 + 1 + 3 generated coding/ops tasks; real repositories may differ.
* **Readable fixtures.** Some task generators contain the answer in their source. A check of the stream logs found
  no session read a script that revealed an answer in the runs above (`huge_incident`: 0/15; reads elsewhere were
  in both arms and did not expose the answer); the `quality` suite ships its data as a gzip blob for this reason.
* **Single successful confirmation.** The Sonnet PASS was the third attempt after design changes; a fresh-seed
  replication (about $1–2) is the next step.
* **Untested:** Opus, macOS/Windows end to end, long real sessions, other Claude Code versions than 2.1.325.
* **Platform drift.** Claude Code's own output handling (2 KB preview, 30 KB limit) can change and shift the effect.

## 6. Recommendation

1. **Ship 0.7.0** as the installable baseline; position it as a *cost playbook + routing* product, with gists as a
   safety net for huge output rather than the headline.
2. **Next measurements**, each pre-registered: fresh-seed Sonnet replication of v0.5; a pilot on one real repository; the `huge` suite on Sonnet;
   Opus; automatic routing (suggest `/nutcracker:quick` when a request looks routine).
3. **Publish the engine to PyPI** (`engine-v0.4.0` tag after trusted-publishing setup) so setup works beyond Linux x86_64.

## 7. How the product improved, release by release

| Release | Change | Measured result |
|---|---|---|
| 0.2 | real A/B harness | baseline method; v1 gist missed a 500 behind 960 warnings |
| 0.3 | Bash wrapper (PostToolUse was overridden by Claude Code's preview) | Sonnet −5.6% (CI −14.2 … +0.8), inconclusive |
| 0.4 | rerun deltas, hard suite | Sonnet −0.9%, Haiku +4.2%: inconclusive |
| 0.5 | stop summarizing code/file displays | **Sonnet −6.0%, PASS** (pre-registered) |
| 0.5.1 | agents and engine budgets measured | negative: +10.9% and +83–90%; kept out of default |
| 0.6 | `/nutcracker:quick` routing, playbook | 8.9× on routed requests |
| 0.6.1–0.6.2 | `exit` lost output; > 1 MiB output never summarized | both found and verified in live sessions |
| 0.7.0 | marketplace, setup, missing-engine notice, CI | **vs 0.6.1 on output > 1 MiB: −13.5%, PASS**; vs no plugin: +1.6%, inconclusive |
