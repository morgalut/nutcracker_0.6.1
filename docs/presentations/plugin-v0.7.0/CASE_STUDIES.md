# Nutcracker for Claude Code — case studies and evidence (plugin v0.7.0)

*Generated 2026-11-18 by `python tools/cases.py` from the raw session logs in `nutcracker-claude-code/ab_results/`. Do not edit by hand.*

This file stands on its own: what the product is, what was measured, and four real sessions step by step.

## What Nutcracker is

A Claude Code plugin that stores large command output in full and shows Claude a short gist instead (Claude can grep or restore the full text on demand), a `/nutcracker:quick` command that runs routine requests on Haiku, a context engine (Rust + Python) underneath, and an A/B harness that measures all of it in real Claude Code sessions.

## What was measured

| lever | measured effect | how it was computed |
|---|---|---|
| Route routine work to Haiku | **8.9× cheaper** ($1.003 → $0.113); success 27/27 vs 27/27 | arm A (no plugin) of `v05_sonnet_merged` vs `v05_haiku_merged`: same 9 tasks, same seeds |
| Batch 5 related jobs in one session (Sonnet) | **−49.2%** ($0.1443 → $0.0733 per 5 jobs) | arm A: `cc_long_sonnet` (1 session, n=3) vs `v05_sonnet_basic` (5 sessions per rep, n=3); different seeds |
| Batch 5 related jobs in one session (Haiku) | **−46.8%** ($0.0134 → $0.0071 per 5 jobs) | arm A: `cc_long_haiku` (1 session, n=3) vs `v05_haiku_basic` (5 sessions per rep, n=3); different seeds |
| Force an 8k-token context budget (engine 0.4.0) | **+89.5%** cost, turns 8.3 → 20.3, success 6/6 | agent loop, Haiku, `loop_haiku_long_b8k` arm B vs `loop_haiku_long_b8k` arm A (no clearing), totals over 6 sessions |
| Force an 8k-token context budget (engine + outcome placeholders) | **+82.6%** cost, turns 8.3 → 19.3, success 5/6 | agent loop, Haiku, `loop_haiku_long_b8k_v05` arm B vs `loop_haiku_long_b8k` arm A (no clearing), totals over 6 sessions |
| Plugin output gists (Sonnet, v0.5) | **−6.0%** (CI −10.7% … −1.7%) | pre-registered paired A/B `v05_sonnet_merged`, 27 pairs |
| Fix for output > 1 MiB: plugin 0.6.1 → 0.7.0 (Haiku) | **−13.5%** (CI −28.6% … −1.1%); success 10/10 → 10/10; verdict PASS | pre-registered primary (`ab/PREREG_V07.md`), `v07_huge_haiku/pair_BC` |
| Plugin 0.7.0 vs no plugin, output > 1 MiB (Haiku) | **+1.6%** (CI −15.5% … +17.4%); success 10/10 → 10/10; verdict INCONCLUSIVE | pre-registered secondary (`ab/PREREG_V07.md`), `v07_huge_haiku/pair_AC` |
| Plugin 0.6.1 vs no plugin, output > 1 MiB (Haiku) | **+17.4%** (CI −5.7% … +39.9%); success 10/10 → 10/10; verdict INCONCLUSIVE | exploratory, not pre-registered (`ab/PREREG_V07.md`), `v07_huge_haiku` |

Verdict rule fixed before data (`ab/report.py`): PASS = cost-change 95% CI entirely below 0, success non-inferior, ≥ 10 pairs. Success is checked by a script against the files the agent left.

## Feasibility in one paragraph

Technically feasible: installs from a marketplace in three commands, fails safe, never loses output. Economically, partly through the plugin's own mechanism (gists: -6.0% on Sonnet, none shown on Haiku; 0.7.0 vs 0.6.1 on huge output -13.5%), and mostly through how Claude is used: routing routine work to Haiku and batching related jobs into one session. Full report: `docs/feasibility/FEASIBILITY_REPORT.md`; every run: `docs/evidence/EVIDENCE.md`.

## Install

```
/plugin marketplace add morgalut/nutcracker_0.6.1
/plugin install nutcracker@nutcracker
/nutcracker:setup
```

## Case 1 — A 4.2 MB log, three ways (release 0.7.0)

**Question.** What does the model do with an output over 1 MiB, with no plugin, the old plugin, and 0.7.0?

**Setup.** Task huge_incident, first seed of the pre-registered run v07_huge_haiku (rep 70), Haiku, Claude Code 2.1.325. The command prints 36,000 log lines; one request failed with HTTP 500 and the answer is in the middle.

|  | cost | turns | result |
|---|---|---|---|
| No plugin | $0.0052 | 7 | solved |
| Plugin 0.6.1 | $0.0067 | 5 | solved |
| Plugin 0.7.0 | $0.0041 | 4 | solved |

**No plugin** — `nutcracker-claude-code/ab_results/v07_huge_haiku/streams/huge_incident__r70__A.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | Bash | `ls -la && python tools/fetch_logs.py` | Claude Code's 2 KB preview of a 4.2MB output (full text saved to a file) (2,234 chars) |
| 2 | Grep | `pattern "status=5[0-9][0-9]" in the saved output file` | 15330:2026-11-17T04:15:23.793Z INFO checkout node-36.eu-west-1.internal req=req-d711bffa status=500 duration_ms=30061 (118 chars) |
| 3 | Grep | `pattern "ERROR\|500" in the saved output file` | 83:2026-11-17T00:01:18.500Z WARN checkout node-31.eu-west-1.internal req=req-c59d84c6 upstream=inventory slow latency_m… (6,418 chars) |
| 4 | Grep | `pattern "req-d711bffa" in the saved output file` | 15328:2026-11-17T04:15:23.793Z INFO checkout node-36.eu-west-1.internal req=req-d711bffa start cart_items=4 user_tier=g… (387 chars) |
| 5 | Grep | `pattern "upstream=" in the saved output file` | Claude Code's 2 KB preview of a 346.1KB output (full text saved to a file) (2,165 chars) |
| 6 | Write | `write answer.json` | File created successfully at: /tmp/ab_huge_incident__r70__A_i90p3jqb/answer.json (file state is current in your context… (146 chars) |

**Plugin 0.6.1** — `nutcracker-claude-code/ab_results/v07_huge_haiku/streams/huge_incident__r70__B.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | Bash | `python3 tools/fetch_logs.py 2>&1 \| head -c 20000` | 2026-11-17T00:00:00.364Z INFO checkout node-17.eu-west-1.internal req=req-33ece135 status=200 duration_ms=126 bytes=215… (20,000 chars) |
| 2 | Bash | `python3 tools/fetch_logs.py > /tmp/ab_logs_out.txt 2>&1; echo "exit=$?"; wc -l /tmp/ab_logs_out.txt; grep -n …` | exit=0 (2,694 chars) |
| 3 | Bash | `cd /tmp && grep -n "req-d711bffa" /tmp/ab_logs_out.txt; sed -n '15315,15335p' /tmp/ab_logs_out.txt` | 15324:2026-11-17T04:15:23.793Z INFO checkout node-36.eu-west-1.internal req=req-d711bffa start cart_items=4 user_tier=g… (3,028 chars) |
| 4 | Bash | `printf '{"request_id": "req-d711bffa", "upstream": "payments"}\n' > answer.json && cat answer.json` | {"request_id": "req-d711bffa", "upstream": "payments"} (54 chars) |

**Plugin 0.7.0** — `nutcracker-claude-code/ab_results/v07_huge_haiku/streams/huge_incident__r70__C.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | Bash | `python tools/fetch_logs.py; echo "EXIT $?"; ls -la` | Nutcracker gist — Bash output was ~1,105,843 tokens (36,008 lines). This is a GIST, not the full output; lines in the middle are NOT show… (7,666 chars) |
| 2 | Bash | `python tools/fetch_logs.py > /tmp/ab_logs_out.txt 2>&1; grep -c 'status=500' /tmp/ab_logs_out.txt; grep 'stat…` | 1 (484 chars) |
| 3 | Write | `write answer.json` | File created successfully at: /tmp/ab_huge_incident__r70__C_7b7byl1u/answer.json (file state is current in your context… (146 chars) |

All seeds of this task in the same run:

| seed (rep) | none: cost · turns | 0.6.1: cost · turns | 0.7.0: cost · turns |
|---|---|---|---|
| 70 | $0.0052 · 7 | $0.0067 · 5 | $0.0041 · 4 |
| 71 | $0.0066 · 5 | $0.0041 · 6 | $0.0043 · 4 |
| 72 | $0.0041 · 5 | $0.0070 · 5 | $0.0041 · 4 |
| 73 | $0.0057 · 6 | $0.0077 · 5 | $0.0071 · 5 |
| 74 | $0.0042 · 6 | $0.0074 · 5 | $0.0064 · 5 |

**What it shows.** With 0.7.0 the first result was a gist that already contained the failing request, its upstream and the 500 line; the model confirmed with one targeted grep and finished in the fewest turns. Without the plugin it searched Claude Code's saved file in four Grep calls; with 0.6.1 it truncated the output itself and re-ran the command.

**Read with care.** Rep 70 is the first seed of the run, not chosen for its result. Over all 5 seeds of this task the gist fired in 3 of 5 sessions (reps 70–72). In reps 73–74 no gist fired (the model filtered the output itself) and the 0.7.0 arm cost more than no plugin — run-to-run variation that the pre-registered comparison averages over. The model re-ran the command instead of using grep_context, although the answer was already in the gist.

## Case 2 — one warning hidden in a 160 KB build log (release 0.5, Sonnet)

**Question.** Does the gist help a stronger model fix a build faster?

**Setup.** Task build_warning from the pre-registered run v05_sonnet_basic, rep 51, Sonnet, Claude Code 2.1.325. The build prints 2,800 lines; one DeprecationWarning must be fixed in the application code.

|  | cost | turns | result |
|---|---|---|---|
| No plugin | $0.0435 | 6 | solved |
| Plugin 0.5 | $0.0285 | 4 | solved |

**No plugin** — `nutcracker-claude-code/ab_results/v05_sonnet_basic/streams/build_warning__r51__A.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | Bash | `python build.py; ls -R . \| head -50` | Claude Code's 2 KB preview of a 159.5KB output (full text saved to a file) (2,216 chars) |
| 2 | Bash | `python build.py \| grep -vi "\.\.\. ok$" \| head -30; ls -R app` | [build] page_00: compiled template block 00 (0 bytes) ok (5,443 chars) |
| 3 | Bash | `python build.py > /tmp/out.txt 2>&1; grep -ni "warn" /tmp/out.txt \| head; tail -3 /tmp/out.txt` | 1841:[build] page_59: DeprecationWarning: render_legacy is deprecated; use render (/tmp/ab_build_warning__r51__A_0eq0f9… (296 chars) |
| 4 | Bash | `cat app/pages/page_59.py; grep -n "render" app/fmt.py` | import app.fmt as fmt (229 chars) |
| 5 | Bash | `sed -i 's/render_legacy/render/' app/pages/page_59.py && python build.py 2>&1 \| tail -1` | [build] done with 0 warning(s) (30 chars) |

**Plugin 0.5** — `nutcracker-claude-code/ab_results/v05_sonnet_basic/streams/build_warning__r51__B.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | Bash | `python build.py; ls -R . \| head -30` | Nutcracker gist — Bash output was ~40,777 tokens (2,813 lines). This is a GIST, not the full output; lines in the middle are NOT shown. F… (2,195 chars) |
| 2 | Bash | `cat app/pages/page_59.py; grep -n "def render" app/fmt.py; grep -c render_legacy app/pages/*.py \| grep -v ":0"` | import app.fmt as fmt (132 chars) |
| 3 | Bash | `sed -i 's/render_legacy/render/' app/pages/page_59.py && python build.py \| grep -iE "warn\|done"` | [build] done with 0 warning(s) (30 chars) |

All seeds of this task in the same run:

| seed (rep) | none: cost · turns | 0.5: cost · turns |
|---|---|---|
| 50 | $0.0385 · 6 | $0.0277 · 4 |
| 51 | $0.0435 · 6 | $0.0285 · 4 |
| 52 | $0.0272 · 4 | $0.0275 · 4 |

**What it shows.** The gist ranked the single warning line (page_59) above 2,800 'ok' lines, so the model opened the right file straight away: 2 fewer turns and about a third less cost. Without it the model got Claude Code's 2 KB preview (no warning in it) and ran the build twice more with grep/tail to find it.

**Read with care.** Rep 51 is the one seed of three where the gist fired for this task. In rep 50 the plugin arm was also cheaper without a gist (model behaviour varies), and in rep 52 both arms were the same. The pre-registered result for all 9 Sonnet tasks together is −6.0% (CI −10.7 … −1.7%).

## Case 3 — the bug this release fixed, seen live (0.6.1 → 0.6.2)

**Question.** What happened to outputs over 1 MiB before the fix, and after?

**Setup.** Hand-run sessions on 2026-11-15, Haiku, same prompt and same 2.9 MB (2.7 MiB) log (42,003 lines, one ERROR line in the middle); the model was asked to print the whole log and then use grep_context on the stored ref.

|  | cost | turns | result |
|---|---|---|---|
| Before the fix (0.6.1) | $0.0043 | 5 | Step 3 failed: `grep_context` rejected my ref `bpheiggsc` because it expects the form `nc… |
| After the fix (0.6.2) | $0.0046 | 5 | Error code E4217 on order 88231 (line 40001: "payment failed"), and step 2 printed `exit-… |

**Before the fix (0.6.1)** — `nutcracker-claude-code/ab_results/live_2026-11-15/large_output_v0.6.1_before_fix.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | Bash | `python3 -c "print(open(\"app.log\").read())"` | Claude Code's 2 KB preview of a 2.7MB output (full text saved to a file) (2,266 chars) |
| 2 | Bash | `echo exit-check-ok; exit 3` | Exit code 3 (25 chars) |
| 3 | mcp__plugin_nutcracker_nutcracker__grep_context | `grep_context ref=bpheiggsc pattern "ERROR"` | error: expected a ref like "nc:3f9a2c1b:42" (43 chars) |

**After the fix (0.6.2)** — `nutcracker-claude-code/ab_results/live_2026-11-15/large_output_v0.6.2_after_fix.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | Bash | `python3 -c "print(open(\"app.log\").read())"` | Nutcracker gist — Bash output was ~720,660 tokens (42,003 lines). This is a GIST, not the full output; lines in the middle are NOT shown.… (3,392 chars) |
| 2 | Bash | `echo exit-check-ok; exit 3` | Exit code 3 (25 chars) |
| 3 | mcp__plugin_nutcracker_nutcracker__grep_context | `grep_context ref=nc:3e9b281d:2 pattern "ERROR"` | [1 matches] (390 chars) |

**What it shows.** Before the fix the engine refused the 2.9 MB entry, the hook failed open, Claude Code showed its 2 KB preview, and the model had no ref to search: it could not report the error. After the fix the output came back as a 3.4 KB gist with a ref, grep_context found line 40001, and the answer was correct.

**Read with care.** A single hand-run pair with a prompt that asks for the restore tool, so it shows the mechanism, not a cost effect; the cost effect of the fix is measured in Case 1's run (−13.5%, pre-registered).

## Case 4 — a new user installs it (release 0.7.0)

**Question.** Can someone who has never seen the project install it and get the benefit?

**Setup.** Hand-run sessions on 2026-11-15 in an empty project: plugin installed from the marketplace, no engine, no environment variables.

|  | cost | turns | result |
|---|---|---|---|
| Session 1: no engine yet | $0.0026 | 1 | ok |
| Session 2: /nutcracker:setup | $0.0030 | 2 | Setup finished. The last line of output was: Nutcracker setup OK: engine installed in /tm… |
| Session 3: after setup | $0.0034 | 4 | Error code E4217, order 88231 (payment failed, line 40001 of app.log). |

**Session 1: no engine yet** — `nutcracker-claude-code/ab_results/live_2026-11-15/new_user_1_no_engine.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | startup hook | `plugin starts (SessionStart:startup)` | notice shown to the user: Nutcracker plugin: the engine (nutcracker_ai) is not installed for /usr/bin/python3, so large outputs are NOT… (261 chars) |

**Session 2: /nutcracker:setup** — `nutcracker-claude-code/ab_results/live_2026-11-15/new_user_2_setup.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | startup hook | `plugin starts (SessionStart:startup)` | notice shown to the user: Nutcracker plugin: the engine (nutcracker_ai) is not installed for /usr/bin/python3, so large outputs are NOT… (261 chars) |
| 2 | Bash | `python3 "/home/mor/Desktop/Nutcracker/nutcracker-claude-code/scripts/setup.py" \|\| python "/home/mor/Desktop/N…` | Nutcracker setup OK: engine installed in /tmp/claude-1000/-home-mor-Desktop-Nutcracker/58602e12-cfac-443a-9940-92076ab9… (397 chars) |

**Session 3: after setup** — `nutcracker-claude-code/ab_results/live_2026-11-15/new_user_3_after_setup.jsonl`

| # | tool | what the model did | what it saw |
|---|---|---|---|
| 1 | Bash | `python3 -c "print(open(\"app.log\").read())"` | Nutcracker gist — Bash output was ~720,660 tokens (42,003 lines). This is a GIST, not the full output; lines in the middle are NOT shown.… (3,392 chars) |
| 2 | mcp__plugin_nutcracker_nutcracker__grep_context | `grep_context ref=nc:6ca640dc:2 pattern "ERROR"` | [1 matches] (390 chars) |

**What it shows.** The first session showed the user a notice (no model tokens), setup ran on Haiku, and the next session summarized a 2.9 MB output with nothing configured by hand.

**Read with care.** One machine (Linux x86_64). Other platforms need the engine on PyPI first.

## Limits

Synthetic coding/ops tasks; Linux; Claude Code 2.1.325; Sonnet and Haiku only. Cases illustrate mechanisms — the percentages in *What was measured* are the evidence. Run the harness on your own work before relying on them.
