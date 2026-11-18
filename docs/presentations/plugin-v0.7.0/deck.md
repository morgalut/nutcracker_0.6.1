---
marp: true
paginate: true
title: Nutcracker plugin v0.7.0
---

# Nutcracker for Claude Code — v0.7.0
### Proof of concept: what lowers Claude Code costs, measured in real sessions

2026-11-18 · 472 sessions · $8.01 total spend · numbers from `docs/evidence/EVIDENCE.md`

---

## The problem

- Every Claude Code API call re-sends the session; on Sonnet one call costs about **$0.008**
- **The number of turns is the multiplier**, not the size of one output
- Teams ask "how do we spend fewer tokens without worse answers?" and get advice nobody measured

---

## What we built

- **Plugin**: large command output → stored in full + replaced by a gist; Claude can grep/restore it on demand
- **`/nutcracker:quick`**: run a routine request on Haiku from inside any session
- **Engine** (Rust + Python): stores everything, restorable, digest-verified
- **A/B harness**: real `claude -p` sessions, same task + seed per pair, success checked by script

---

## Evidence: the levers

| lever | result | n | run |
|---|---|---|---|
| Route routine work to Haiku | **8.9× cheaper**, 27/27 vs 27/27 | 27 + 27 | `v05_*_merged` |
| Batch 5 jobs in one session | **−49.2% Sonnet, −46.8% Haiku** | 3 + 3 | `cc_long_*` |
| Plugin gists, Sonnet | **−6.0%** (CI −10.7 … −1.7), PASS | 27 pairs | `v05_sonnet_merged` |
| 0.7.0 vs 0.6.1, output > 1 MiB | **−13.5%** (CI −28.6 … −1.1), PASS | 10 pairs | `v07_huge_haiku/pair_BC` |

Claude Code 2.1.325, synthetic coding/ops tasks, Linux

---

## What 0.7.0 changed

- **Outputs over 1 MiB were never summarized** (engine entry limit) → stored in parts, one ref
- **`exit` inside a command hid all output** → fixed
- **Plugin did nothing when the engine was missing, silently** → user notice + `/nutcracker:setup`
- **Installable by anyone**: marketplace, setup in ~7 s, CI and release workflows

---

## Proof the install works (live, fresh project)

| step | result |
|---|---|
| `/plugin install nutcracker@nutcracker` | loaded, MCP server connected |
| first session, no engine | user sees "engine not installed" notice |
| `/nutcracker:setup` | engine installed, ran on Haiku, $0.003 |
| 2.9 MB log | 3.4 KB gist; `grep_context` found the error line; answer correct |

---

## Case: a 4.2 MB log, three ways

Same task, same seed (first seed of the pre-registered run), Haiku · `v07_huge_haiku`, rep 70

| | cost | turns | what the model saw first |
|---|---|---|---|
| No plugin | $0.0052 | 7 | Claude Code's 2 KB preview → 4 Grep calls on the saved file |
| Plugin 0.6.1 | $0.0067 | 5 | it cut the output to 20,000 chars itself, then re-ran the command |
| **Plugin 0.7.0** | **$0.0041** | **4** | **a gist that already held the failing request, its upstream and the 500 line** |

All three solved it. Step-by-step traces: `CASE_STUDIES.md`

---

## Case: what it shows, and what it doesn't

- The gist put the answer in front of the model on the **first** result → fewest turns
- The model still **re-ran the command** to confirm, instead of trusting the gist or using `grep_context`
  → the next saving is getting models to use what the gist already shows
- The gist fired in **3 of 5** seeds; in the other two 0.7.0 cost *more* than no plugin
- That is why the claim is the pre-registered average (**−13.5% vs 0.6.1, PASS**), not this one session

---

## What did not work

- **Plugin gists on Haiku**: +2.8% (CI −5.9 … +11.5), no saving shown
- **0.7.0 vs no plugin on huge output**: +1.6% (CI −15.5 … +17.4): parity, not a saving
- **Small context budget**: +82.6% to +89.5% cost, 2.3× turns
- **Haiku investigator subagent**: +10.9% cost, 0 delegations in 9 sessions
- Models almost never call restore/grep; they re-run commands

---

## Feasibility verdict

- **Technically feasible**: installs in 3 commands, fails safe, never loses output, 46 + 157 tests, CI
- **Economically**: the big wins are **routing (8.9×)** and **batching (~−48%)**; gists are a −6% Sonnet
  saving and a safety net for huge output
- **Position**: a measured cost playbook + routing, with the plugin as the delivery vehicle

Full report: `docs/feasibility/FEASIBILITY_REPORT.md`

---

## Next

- Fresh-seed **Sonnet replication** of the v0.5 PASS (~$1–2)
- **`huge` suite on Sonnet**, where gists already helped
- **One real repository** pilot; **Opus**
- **Engine on PyPI** (tag `engine-v0.4.0`) so setup works on macOS, Windows, ARM
- Auto-suggest `/nutcracker:quick` for routine requests
