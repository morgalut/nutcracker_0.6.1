#!/usr/bin/env python3
"""Case studies: real sessions, step by step, read from the raw stream logs.

  python tools/cases.py          writes docs/presentations/plugin-v<version>/CASE_STUDIES.md
                                 and case-studies-v<version>.pdf (needs reportlab + matplotlib)
  python tools/cases.py --md     Markdown only (standard library)

Each case names its stream files; every number (cost, turns, characters the model saw) is read from them.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence as ev  # noqa: E402

ROOT = ev.ROOT
RESULTS = ev.RESULTS
PLUGIN_VERSION = json.loads((ROOT / "nutcracker-claude-code/.claude-plugin/plugin.json").read_text())["version"]
OUT_DIR = ROOT / "docs" / "presentations" / f"plugin-v{PLUGIN_VERSION}"


# ------------------------------------------------------------------ reading a session
@dataclass
class Step:
    tool: str
    what: str
    chars: int
    saw: str


@dataclass
class Session:
    label: str
    stream: str
    steps: list[Step] = field(default_factory=list)
    cost: float | None = None
    turns: int | None = None
    success: bool | None = None
    final: str = ""


def _short(s: str, n: int = 110) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _what(name: str, inp: dict) -> str:
    if name == "Bash":
        return inp.get("command", "")
    if name == "Grep":
        return f'pattern "{inp.get("pattern", "")}"' + (" in the saved output file" if "tool-results" in str(inp.get("path", "")) else "")
    if name == "Write":
        return f"write {Path(str(inp.get('file_path', ''))).name}"
    if "grep_context" in name:
        return f'grep_context ref={inp.get("ref")} pattern "{inp.get("pattern")}"'
    if name == "ToolSearch":
        return "load tool schema"
    return _short(json.dumps(inp), 80)


def _saw(text: str) -> str:
    t = text.strip()
    if t.startswith("<persisted-output>"):
        size = t.split("Output too large (", 1)[1].split(")", 1)[0] if "Output too large (" in t else "?"
        return f"Claude Code's 2 KB preview of a {size} output (full text saved to a file)"
    if t.startswith("[nutcracker]"):
        head = t.split("\n", 1)[0]
        kind = "change report" if "compared with the previous run" in head else "gist"
        return f"Nutcracker {kind} — " + _short(head.replace("[nutcracker] ", ""), 120)
    for marker in ("Nutcracker setup OK", "Nutcracker setup FAILED"):
        if marker in t:
            return _short(t[t.index(marker):], 120)
    return _short(t.split("\n", 1)[0], 120) if t else "(empty)"


def read_session(label: str, stream: Path, row: dict | None = None) -> Session:
    s = Session(label=label, stream=str(stream.relative_to(ROOT)))
    pending: dict[str, tuple[str, str]] = {}
    for line in stream.read_text().splitlines():
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        if m.get("parent_tool_use_id"):
            continue  # subagent traffic
        if m.get("type") == "system" and m.get("subtype") == "hook_response" and "systemMessage" in str(m.get("output", "")):
            try:
                note = json.loads(m["output"])["systemMessage"]
            except (ValueError, KeyError, TypeError):
                note = str(m.get("output"))
            s.steps.append(Step("startup hook", f"plugin starts ({m.get('hook_name', 'SessionStart')})", len(note),
                                "notice shown to the user: " + _short(note, 110)))
        if m.get("type") == "result":
            s.cost, s.turns, s.final = m.get("total_cost_usd"), m.get("num_turns"), _short(m.get("result", ""), 200)
        for b in (m.get("message") or {}).get("content") or []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                pending[b["id"]] = (b["name"], _what(b["name"], b.get("input") or {}))
            elif b.get("type") == "tool_result":
                c = b.get("content")
                text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in (c or []) if isinstance(x, dict))
                name, what = pending.pop(b.get("tool_use_id"), ("?", ""))
                if name != "ToolSearch":
                    s.steps.append(Step(name, _short(what), len(text), _saw(text)))
    if row:  # harness rows are the authority for cost/turns/success
        s.cost, s.turns, s.success = row["cost_usd"], row["turns"], bool(row["success"])
    return s


def ab_session(run: str, task: str, rep: int, arm: str, label: str) -> Session:
    row = next(r for r in ev.rows(run) if r["task"] == task and r["rep"] == rep and r["arm"] == arm)
    return read_session(label, RESULTS / run / "streams" / f"{task}__r{rep}__{arm}.jsonl", row)


# ------------------------------------------------------------------ the cases
@dataclass
class Case:
    key: str
    title: str
    question: str
    setup: str
    sessions: list[Session]
    takeaway: str
    honesty: str
    context_rows: list[list[str]] = field(default_factory=list)


def _reps_table(run: str, task: str, arms: dict[str, str]) -> list[list[str]]:
    rows = [r for r in ev.rows(run) if r["task"] == task and r.get("valid", True)]
    out = [["seed (rep)"] + [f"{lab}: cost · turns" for lab in arms.values()]]
    for rep in sorted({r["rep"] for r in rows}):
        line = [str(rep)]
        for arm in arms:
            r = next(x for x in rows if x["rep"] == rep and x["arm"] == arm)
            line.append(f"${r['cost_usd']:.4f} · {r['turns']}" + ("" if r["success"] else " (failed)"))
        out.append(line)
    return out


def cases() -> list[Case]:
    live = RESULTS / "live_2026-11-15"
    c1 = Case(
        "huge-incident", "Case 1 — A 4.2 MB log, three ways (release 0.7.0)",
        "What does the model do with an output over 1 MiB, with no plugin, the old plugin, and 0.7.0?",
        "Task huge_incident, first seed of the pre-registered run v07_huge_haiku (rep 70), Haiku, Claude Code 2.1.325. "
        "The command prints 36,000 log lines; one request failed with HTTP 500 and the answer is in the middle.",
        [ab_session("v07_huge_haiku", "huge_incident", 70, "A", "No plugin"),
         ab_session("v07_huge_haiku", "huge_incident", 70, "B", "Plugin 0.6.1"),
         ab_session("v07_huge_haiku", "huge_incident", 70, "C", f"Plugin {PLUGIN_VERSION}")],
        "With 0.7.0 the first result was a gist that already contained the failing request, its upstream and the 500 line; "
        "the model confirmed with one targeted grep and finished in the fewest turns. Without the plugin it searched Claude "
        "Code's saved file in four Grep calls; with 0.6.1 it truncated the output itself and re-ran the command.",
        "Rep 70 is the first seed of the run, not chosen for its result. Over all 5 seeds of this task the gist fired in 3 "
        "of 5 sessions (reps 70–72). In reps 73–74 no gist fired (the model filtered the output itself) and the 0.7.0 arm cost "
        "more than no plugin — run-to-run variation that the pre-registered comparison averages over. The model re-ran the "
        "command instead of using grep_context, although the answer was already in the gist.",
        _reps_table("v07_huge_haiku", "huge_incident", {"A": "none", "B": "0.6.1", "C": PLUGIN_VERSION}))
    c2 = Case(
        "build-warning", "Case 2 — one warning hidden in a 160 KB build log (release 0.5, Sonnet)",
        "Does the gist help a stronger model fix a build faster?",
        "Task build_warning from the pre-registered run v05_sonnet_basic, rep 51, Sonnet, Claude Code 2.1.325. "
        "The build prints 2,800 lines; one DeprecationWarning must be fixed in the application code.",
        [ab_session("v05_sonnet_basic", "build_warning", 51, "A", "No plugin"),
         ab_session("v05_sonnet_basic", "build_warning", 51, "B", "Plugin 0.5")],
        "The gist ranked the single warning line (page_59) above 2,800 'ok' lines, so the model opened the right file "
        "straight away: 2 fewer turns and about a third less cost. Without it the model got Claude Code's 2 KB preview "
        "(no warning in it) and ran the build twice more with grep/tail to find it.",
        "Rep 51 is the one seed of three where the gist fired for this task. In rep 50 the plugin arm was also cheaper "
        "without a gist (model behaviour varies), and in rep 52 both arms were the same. The pre-registered result for all "
        "9 Sonnet tasks together is −6.0% (CI −10.7 … −1.7%).",
        _reps_table("v05_sonnet_basic", "build_warning", {"A": "none", "B": "0.5"}))
    c3 = Case(
        "over-1mib-live", "Case 3 — the bug this release fixed, seen live (0.6.1 → 0.6.2)",
        "What happened to outputs over 1 MiB before the fix, and after?",
        "Hand-run sessions on 2026-11-15, Haiku, same prompt and same 2.9 MB (2.7 MiB) log (42,003 lines, one ERROR line in the "
        "middle); the model was asked to print the whole log and then use grep_context on the stored ref.",
        [read_session("Before the fix (0.6.1)", live / "large_output_v0.6.1_before_fix.jsonl"),
         read_session("After the fix (0.6.2)", live / "large_output_v0.6.2_after_fix.jsonl")],
        "Before the fix the engine refused the 2.9 MB entry, the hook failed open, Claude Code showed its 2 KB preview, and "
        "the model had no ref to search: it could not report the error. After the fix the output came back as a 3.4 KB "
        "gist with a ref, grep_context found line 40001, and the answer was correct.",
        "A single hand-run pair with a prompt that asks for the restore tool, so it shows the mechanism, not a cost "
        "effect; the cost effect of the fix is measured in Case 1's run (−13.5%, pre-registered).")
    c4 = Case(
        "new-user", "Case 4 — a new user installs it (release 0.7.0)",
        "Can someone who has never seen the project install it and get the benefit?",
        "Hand-run sessions on 2026-11-15 in an empty project: plugin installed from the marketplace, no engine, no "
        "environment variables.",
        [read_session("Session 1: no engine yet", live / "new_user_1_no_engine.jsonl"),
         read_session("Session 2: /nutcracker:setup", live / "new_user_2_setup.jsonl"),
         read_session("Session 3: after setup", live / "new_user_3_after_setup.jsonl")],
        "The first session showed the user a notice (no model tokens), setup ran on Haiku, and the next session "
        "summarized a 2.9 MB output with nothing configured by hand.",
        "One machine (Linux x86_64). Other platforms need the engine on PyPI first.")
    return [c1, c2, c3, c4]


# ------------------------------------------------------------------ Markdown
def _md_table(rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * len(rows[0])]
    out += ["| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in rows[1:]]
    return out


def case_md(c: Case) -> list[str]:
    out = [f"## {c.title}", "", f"**Question.** {c.question}", "", f"**Setup.** {c.setup}", ""]
    out += _md_table([["", "cost", "turns", "result"]] + [
        [s.label, f"${s.cost:.4f}" if s.cost is not None else "–", str(s.turns or "–"),
         {True: "solved", False: "failed", None: _short(s.final, 90)}[s.success]] for s in c.sessions])
    out.append("")
    for s in c.sessions:
        out += [f"**{s.label}** — `{s.stream}`", ""]
        out += _md_table([["#", "tool", "what the model did", "what it saw"]] +
                         [[str(i), st.tool, f"`{st.what}`", f"{st.saw} ({st.chars:,} chars)"] for i, st in enumerate(s.steps, 1)])
        out.append("")
    if c.context_rows:
        out += ["All seeds of this task in the same run:", ""] + _md_table(c.context_rows) + [""]
    out += [f"**What it shows.** {c.takeaway}", "", f"**Read with care.** {c.honesty}", ""]
    return out


def render_md(all_cases: list[Case]) -> str:
    gs = ev.load("v05_sonnet_merged")["metrics"]["cost_usd"]
    fx = ev.load("v07_huge_haiku/pair_BC")["metrics"]["cost_usd"]
    lines = [
        f"# Nutcracker for Claude Code — case studies and evidence (plugin v{PLUGIN_VERSION})",
        "",
        f"*Generated {date.today()} by `python tools/cases.py` from the raw session logs in "
        "`nutcracker-claude-code/ab_results/`. Do not edit by hand.*",
        "",
        "This file stands on its own: what the product is, what was measured, and four real sessions step by step.",
        "",
        "## What Nutcracker is",
        "",
        "A Claude Code plugin that stores large command output in full and shows Claude a short gist instead (Claude can "
        "grep or restore the full text on demand), a `/nutcracker:quick` command that runs routine requests on Haiku, a "
        "context engine (Rust + Python) underneath, and an A/B harness that measures all of it in real Claude Code sessions.",
        "",
        "## What was measured",
        "",
        *ev.levers(),
        "",
        "Verdict rule fixed before data (`ab/report.py`): PASS = cost-change 95% CI entirely below 0, success non-inferior, "
        "≥ 10 pairs. Success is checked by a script against the files the agent left.",
        "",
        "## Feasibility in one paragraph",
        "",
        "Technically feasible: installs from a marketplace in three commands, fails safe, never loses output. Economically, "
        f"partly through the plugin's own mechanism (gists: {gs['change_pct']:+.1f}% on Sonnet, none shown on Haiku; "
        f"0.7.0 vs 0.6.1 on huge output {fx['change_pct']:+.1f}%), and mostly through how Claude is used: routing routine work "
        "to Haiku and batching related jobs into one session. Full report: `docs/feasibility/FEASIBILITY_REPORT.md`; "
        "every run: `docs/evidence/EVIDENCE.md`.",
        "",
        "## Install",
        "",
        "```",
        "/plugin marketplace add morgalut/nutcracker_0.6.1",
        "/plugin install nutcracker@nutcracker",
        "/nutcracker:setup",
        "```",
        "",
    ]
    for c in all_cases:
        lines += case_md(c)
    lines += ["## Limits", "",
              "Synthetic coding/ops tasks; Linux; Claude Code 2.1.325; Sonnet and Haiku only. Cases illustrate mechanisms — "
              "the percentages in *What was measured* are the evidence. Run the harness on your own work before relying on them.", ""]
    return "\n".join(lines).replace("-%", "−%").replace("**-", "**−").replace("(CI -", "(CI −").replace("… -", "… −")


# ------------------------------------------------------------------ PDF pieces (shared with make_proof_pdf.py)
def case_flowables(c: Case, styles: dict, table_fn) -> list:
    from reportlab.platypus import Paragraph, Spacer

    def esc(t: str) -> str:
        return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    out = [Paragraph(esc(c.title), styles["h1"]),
           Paragraph(f"<b>Question.</b> {esc(c.question)}", styles["body"]),
           Paragraph(f"<b>Setup.</b> {esc(c.setup)}", styles["small"]), Spacer(1, 4),
           table_fn([["", "cost", "turns", "result"]] + [
               [f"<b>{esc(s.label)}</b>", f"${s.cost:.4f}" if s.cost is not None else "–", str(s.turns or "–"),
                {True: "solved", False: "failed", None: esc(_short(s.final, 80))}[s.success]] for s in c.sessions],
               [52, 22, 16, 84]), Spacer(1, 4)]
    for s in c.sessions:
        out.append(Paragraph(f"<b>{esc(s.label)}</b> — what the model did and what it saw", styles["small"]))
        out.append(table_fn([["#", "tool", "action", "what it saw"]] +
                            [[str(i), st.tool.replace("mcp__plugin_nutcracker_nutcracker__", ""), esc(_short(st.what, 70)),
                              esc(f"{_short(st.saw, 95)} ({st.chars:,} chars)")] for i, st in enumerate(s.steps, 1)],
                            [7, 25, 58, 84], zebra=False))
        out.append(Spacer(1, 3))
    if c.context_rows:
        from reportlab.platypus import KeepTogether

        out += [KeepTogether([Paragraph("All seeds of this task in the same run:", styles["small"]),
                              table_fn(c.context_rows, [34] + [140 // (len(c.context_rows[0]) - 1)] * (len(c.context_rows[0]) - 1))]),
                Spacer(1, 3)]
    out += [Paragraph(f"<b>What it shows.</b> {esc(c.takeaway)}", styles["body"]),
            Paragraph(f"<b>Read with care.</b> {esc(c.honesty)}", styles["small"])]
    return out


def build_pdf(all_cases: list[Case], out: Path) -> None:
    import make_proof_pdf as mp
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    n = mp.numbers()
    P = lambda t, st="body": Paragraph(t, mp.S[st])  # noqa: E731
    story = [P("Nutcracker for Claude Code — case studies", "title"),
             P(f"Four real sessions, step by step, with the evidence behind them · plugin v{PLUGIN_VERSION} · {date.today():%d %B %Y}", "sub"),
             mp.tiles([(f"{n['route_x']:.1f}×", "cheaper: routine work routed to Haiku"),
                       (mp.m((n['batch_s'] + n['batch_h']) / 2), "cost: related jobs batched in one session"),
                       (mp.m(n['gist_s']['metrics']['cost_usd']['change_pct']), "cost: plugin gists on Sonnet (PASS)"),
                       (mp.m(n['fix']['metrics']['cost_usd']['change_pct']), f"cost: v{PLUGIN_VERSION} vs 0.6.1, output > 1 MiB (PASS)")]),
             Spacer(1, 8),
             P("<b>What Nutcracker is.</b> A Claude Code plugin that stores large command output in full and shows Claude a short "
               "gist (full text searchable on demand), a /nutcracker:quick command for routing routine work to Haiku, the context "
               "engine underneath, and an A/B harness that measures it in real Claude Code sessions."),
             P("<b>How to read the cases.</b> Each case is one real session per arm, read from its raw stream log: the tool calls "
               "the model made and what came back. Cases show <i>how</i> the plugin changes behaviour; the measured effect sizes "
               "are the pre-registered results on page 1 and in docs/evidence/EVIDENCE.md.", "body"),
             P("1. What changes the bill", "h1"), mp.chart_levers(n), PageBreak()]
    for i, c in enumerate(all_cases):
        story += case_flowables(c, mp.S, mp.table)
        if i < len(all_cases) - 1:
            story.append(PageBreak())
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Nutcracker plugin v{PLUGIN_VERSION}: case studies", author="Nutcracker")
    doc.build(story, onFirstPage=mp.footer, onLaterPages=mp.footer)


def main(argv: list[str]) -> int:
    all_cases = cases()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    md = OUT_DIR / "CASE_STUDIES.md"
    md.write_text(render_md(all_cases))
    print(f"wrote {md.relative_to(ROOT)}")
    if "--md" not in argv:
        pdf = OUT_DIR / f"case-studies-v{PLUGIN_VERSION}.pdf"
        build_pdf(all_cases, pdf)
        print(f"wrote {pdf.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
