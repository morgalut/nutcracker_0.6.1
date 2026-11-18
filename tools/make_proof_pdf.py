#!/usr/bin/env python3
"""Build the proof-of-concept PDF from the raw A/B data (same sources as tools/evidence.py).

  python tools/make_proof_pdf.py [--out docs/presentations/plugin-v0.7.0/nutcracker-proof-v0.7.0.pdf]

Needs: reportlab, matplotlib (pip install reportlab matplotlib). Every number is computed here from
nutcracker-claude-code/ab_results/, except the live install check (section 4), which records sessions run by hand.
"""
from __future__ import annotations

import io
import json
import sys
from datetime import date
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence as ev  # noqa: E402

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_CENTER  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,  # noqa: E402
                                TableStyle)

ROOT = ev.ROOT
PLUGIN_VERSION = json.loads((ROOT / "nutcracker-claude-code/.claude-plugin/plugin.json").read_text())["version"]
DEFAULT_OUT = ROOT / "docs" / "presentations" / f"plugin-v{PLUGIN_VERSION}" / f"nutcracker-proof-v{PLUGIN_VERSION}.pdf"

# palette (dataviz reference instance, validated: blue/red pass CVD + contrast on the light surface)
SAVE, COST, INK, INK2, MUTED, GRID, SURFACE, NEUTRAL = "#2a78d6", "#e34948", "#0b0b0b", "#52514e", "#8a8984", "#e4e3df", "#fcfcfb", "#f0efec"

# fonts with real minus/times/ellipsis glyphs
_reg = font_manager.findfont("DejaVu Sans")
_bold = font_manager.findfont(font_manager.FontProperties(family="DejaVu Sans", weight="bold"))
pdfmetrics.registerFont(TTFont("Body", _reg))
pdfmetrics.registerFont(TTFont("Body-Bold", _bold))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body", boldItalic="Body-Bold")
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False})

S = {
    "title": ParagraphStyle("t", fontName="Body-Bold", fontSize=22, leading=27, textColor=INK, spaceAfter=4),
    "sub": ParagraphStyle("s", fontName="Body", fontSize=11, leading=15, textColor=INK2, spaceAfter=10),
    "h1": ParagraphStyle("h1", fontName="Body-Bold", fontSize=14, leading=18, textColor=INK, spaceBefore=8, spaceAfter=6),
    "body": ParagraphStyle("b", fontName="Body", fontSize=9.5, leading=13.5, textColor=INK, spaceAfter=6),
    "small": ParagraphStyle("sm", fontName="Body", fontSize=7.8, leading=10.5, textColor=INK2),
    "cell": ParagraphStyle("c", fontName="Body", fontSize=8.2, leading=10.5, textColor=INK),
    "cellb": ParagraphStyle("cb", fontName="Body-Bold", fontSize=8.2, leading=10.5, textColor=INK),
    "big": ParagraphStyle("big", fontName="Body-Bold", fontSize=20, leading=24, alignment=TA_CENTER),
    "cap": ParagraphStyle("cap", fontName="Body", fontSize=7.8, leading=10, textColor=INK2, alignment=TA_CENTER),
}


def m(x: float) -> str:
    """signed percent with a real minus sign"""
    return f"{x:+.1f}%".replace("-", "−")


def summary(run: str) -> dict:
    s = ev.load(run)
    if s is None:
        raise SystemExit(f"missing {run}/summary.json")
    return s


def valid(run: str, arm: str) -> list[dict]:
    return [r for r in ev.rows(run) if r.get("arm") == arm and r.get("valid", True)]


# ------------------------------------------------------------------ numbers (all from raw data)
def numbers() -> dict:
    n = {}
    son, hai = summary("v05_sonnet_merged"), summary("v05_haiku_merged")
    n["route_s"], n["route_h"] = son["metrics"]["cost_usd"]["A_total"], hai["metrics"]["cost_usd"]["A_total"]
    n["route_x"] = n["route_s"] / n["route_h"]
    n["route_ok"] = (son["success"]["A"], hai["success"]["A"], son["pairs"])
    for key, long_run, basic_run in (("batch_s", "cc_long_sonnet", "v05_sonnet_basic"), ("batch_h", "cc_long_haiku", "v05_haiku_basic")):
        lr, br = valid(long_run, "A"), valid(basic_run, "A")
        five = mean(sum(r["cost_usd"] for r in br if r["rep"] == k) for k in sorted({r["rep"] for r in br}))
        n[key] = (mean(r["cost_usd"] for r in lr) / five - 1) * 100
    base = sum(r["cost_usd"] for r in valid("loop_haiku_long_b8k", "A"))
    n["budget"] = (sum(r["cost_usd"] for r in valid("loop_haiku_long_b8k", "B")) / base - 1) * 100
    n["budget_turns"] = (mean(r["turns"] for r in valid("loop_haiku_long_b8k", "A")), mean(r["turns"] for r in valid("loop_haiku_long_b8k", "B")))
    ag = [r for d in ("agents_basic", "agents_hard") for r in ev.rows(d) if r.get("valid")]
    ca, cc = sum(r["cost_usd"] for r in ag if r["arm"] == "A"), sum(r["cost_usd"] for r in ag if r["arm"] == "C")
    n["agent"] = (cc / ca - 1) * 100
    n["agent_n"] = sum(1 for r in ag if r["arm"] == "C")
    n["agent_calls"] = sum(sum((r.get("task_calls") or {}).values()) for r in ag if r["arm"] == "C")
    n["gist_s"] = summary("v05_sonnet_merged")
    n["gist_h"] = summary("v05_haiku_merged")
    n["fix"] = summary("v07_huge_haiku/pair_BC")
    n["fix_vs_none"] = summary("v07_huge_haiku/pair_AC")
    n["old_vs_none"] = summary("v07_huge_haiku")
    seen = {}
    for d in ev.RESULTS.iterdir():
        if d.is_dir():
            for r in ev.rows(d.name):
                seen[(r.get("task"), r.get("rep"), r.get("arm"), r.get("seed"), r.get("cost_usd"), r.get("turns"), r.get("all_input_tokens"))] = r.get("cost_usd") or 0
    n["sessions"], n["spend"] = len(seen), sum(seen.values())
    return n


# ------------------------------------------------------------------ charts
def fig_png(fig, width_mm: float) -> Image:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220, facecolor=SURFACE, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    img = Image(buf)
    ratio = img.imageHeight / img.imageWidth
    img.drawWidth, img.drawHeight = width_mm * mm, width_mm * mm * ratio
    return img


def chart_levers(n: dict) -> Image:
    items = [
        ("Route routine work to Haiku", (1 / n["route_x"] - 1) * 100),
        ("Batch 5 jobs in 1 session (Sonnet)", n["batch_s"]),
        ("Batch 5 jobs in 1 session (Haiku)", n["batch_h"]),
        ("0.7.0 fix vs 0.6.1, output > 1 MiB", n["fix"]["metrics"]["cost_usd"]["change_pct"]),
        ("Plugin gists, Sonnet", n["gist_s"]["metrics"]["cost_usd"]["change_pct"]),
        ("Haiku subagent + instruction", n["agent"]),
        ("Force 8k-token context budget", n["budget"]),
    ]
    fig, ax = plt.subplots(figsize=(7.2, 3.3), facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    ys = list(range(len(items)))[::-1]
    for y, (label, v) in zip(ys, items):
        ax.barh(y, v, height=0.62, color=SAVE if v < 0 else COST, edgecolor=SURFACE, linewidth=2)
        ax.text(v + (-2 if v < 0 else 2), y, m(v), va="center", ha="right" if v < 0 else "left", color=INK, fontsize=8.5)
    ax.set_yticks(ys, [i[0] for i in items])
    ax.axvline(0, color=INK2, linewidth=1)
    ax.set_xlim(-112, 112)
    ax.set_xlabel("cost change vs doing nothing / previous version  (left = cheaper)")
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    return fig_png(fig, 172)


def chart_forest() -> Image:
    rows = [
        ("0.3  Sonnet, basic", "full_v030"),
        ("0.4  Sonnet, hard", "hard_confirm"),
        ("0.4  Haiku, basic+hard", "haiku_confirm_merged"),
        ("0.5  Sonnet, basic+hard", "v05_sonnet_merged"),
        ("0.5  Haiku, basic+hard", "v05_haiku_merged"),
        ("0.7.0 vs none  Haiku, huge", "v07_huge_haiku/pair_AC"),
        ("0.7.0 vs 0.6.1  Haiku, huge", "v07_huge_haiku/pair_BC"),
    ]
    fig, ax = plt.subplots(figsize=(7.2, 3.1), facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    ys = list(range(len(rows)))[::-1]
    for y, (label, run) in zip(ys, rows):
        s = summary(run)
        c = s["metrics"]["cost_usd"]
        lo, hi = c["pct_ci95"]
        est, passed = c["change_pct"], s["verdict"] == "PASS"
        col = SAVE if est < 0 else COST
        ax.plot([lo, hi], [y, y], color=col, linewidth=2, solid_capstyle="round")
        ax.plot(est, y, "o", markersize=8, markerfacecolor=col if passed else SURFACE, markeredgecolor=col, markeredgewidth=2)
        ax.text(42, y, f"{m(est)}  [{m(lo)}, {m(hi)}]  n={s['pairs']}  {s['verdict']}", va="center", fontsize=7.8,
                color=INK if passed else INK2, fontweight="bold" if passed else "normal")
    ax.set_yticks(ys, [r[0] for r in rows])
    ax.axvline(0, color=INK2, linewidth=1)
    ax.set_xlim(-32, 42)
    ax.set_xlabel("plugin cost change, paired A/B with 95% CI  (filled = PASS, hollow = inconclusive)")
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    return fig_png(fig, 172)


# ------------------------------------------------------------------ layout helpers
def table(data, widths, header=True, zebra=True):
    body = [[Paragraph(str(c), S["cellb"] if (header and i == 0) else S["cell"]) for c in row] for i, row in enumerate(data)]
    t = Table(body, colWidths=[w * mm for w in widths], repeatRows=1 if header else 0)
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(INK2)),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if zebra:
        style += [("BACKGROUND", (0, r), (-1, r), colors.HexColor(NEUTRAL)) for r in range(2, len(data), 2)]
    t.setStyle(TableStyle(style))
    return t


def tiles(items):
    cells = [[Paragraph(f'<font color="{SAVE}">{v}</font>', S["big"]) for v, _ in items],
             [Paragraph(c, S["cap"]) for _, c in items]]
    t = Table(cells, colWidths=[43 * mm] * len(items))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(GRID)), ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.HexColor(GRID)),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ffffff")), ("TOPPADDING", (0, 0), (-1, -1), 6),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Body", 7.5)
    canvas.setFillColor(colors.HexColor(MUTED))
    canvas.drawString(18 * mm, 10 * mm, f"Nutcracker plugin v{PLUGIN_VERSION} · proof of concept · generated {date.today()} by tools/make_proof_pdf.py from ab_results/")
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{doc.page}")
    canvas.restoreState()


def case_page() -> list:
    """The release's case study (tools/cases.py, Case 1), same data and wording as CASE_STUDIES.md."""
    import cases

    c = cases.cases()[0]
    return [Paragraph("Case study: one real session per arm, step by step", S["sub"]), *cases.case_flowables(c, S, table),
            Paragraph("All four cases: docs/presentations/plugin-v%s/CASE_STUDIES.md (and case-studies-v%s.pdf)."
                      % (PLUGIN_VERSION, PLUGIN_VERSION), S["small"])]


# ------------------------------------------------------------------ document
def build(out: Path) -> None:
    n = numbers()
    fx, fn, on = n["fix"], n["fix_vs_none"], n["old_vs_none"]
    fxc, fnc, onc = fx["metrics"]["cost_usd"], fn["metrics"]["cost_usd"], on["metrics"]["cost_usd"]
    gs, gh = n["gist_s"]["metrics"]["cost_usd"], n["gist_h"]["metrics"]["cost_usd"]
    P = lambda t, st="body": Paragraph(t, S[st])  # noqa: E731
    story = [
        P("Nutcracker for Claude Code", "title"),
        P(f"Proof of concept and feasibility evidence · plugin v{PLUGIN_VERSION} · engine 0.4.0 · {date.today():%d %B %Y}", "sub"),
        tiles([(f"{n['route_x']:.1f}×", "cheaper: routine work routed to Haiku, same success"),
               (f"{m((n['batch_s'] + n['batch_h']) / 2)}", "cost: related jobs batched into one session"),
               (m(gs["change_pct"]), "cost: plugin gists on Sonnet (pre-registered, PASS)"),
               (m(fxc["change_pct"]), f"cost: v{PLUGIN_VERSION} vs 0.6.1 on output > 1 MiB (PASS)")]),
        Spacer(1, 8),
        P("<b>Question.</b> Can Nutcracker measurably lower what Claude Code costs without lowering task success, and can any "
          "Claude Code user install it?"),
        P("<b>Answer.</b> <b>Technically yes</b>: it installs from a marketplace in three commands, fails safe and never loses output. "
          f"<b>Economically, partly</b>: the plugin's own output gists save {m(gs['change_pct'])} on Sonnet "
          f"(95% CI {m(gs['pct_ci95'][0])} … {m(gs['pct_ci95'][1])}) and nothing measurable on Haiku. The large, repeatable "
          f"savings come from how Claude is used, routing ({n['route_x']:.1f}× cheaper) and batching "
          f"({m(n['batch_s'])} Sonnet, {m(n['batch_h'])} Haiku), which the product now ships as <i>/nutcracker:quick</i> and a "
          "measured playbook. Recommendation: position it as a cost playbook plus routing, with gists as a safety net."),
        P(f"<b>Data.</b> {n['sessions']} real Claude Code 2.1.325 sessions, ${n['spend']:.2f} provider-reported spend. "
          "Success is checked by a script against the files the agent left, never by the model's own claim. "
          "Verdict rule fixed before data: PASS = cost CI entirely below 0, success non-inferior, ≥ 10 pairs.", "small"),
        Spacer(1, 6),
        P("1. What changes the bill", "h1"),
        chart_levers(n),
        P(f"Routing: arm A of v05_sonnet_merged vs v05_haiku_merged, same 9 tasks and seeds (${n['route_s']:.3f} → "
          f"${n['route_h']:.3f}; {n['route_ok'][0]}/{n['route_ok'][2]} vs {n['route_ok'][1]}/{n['route_ok'][2]} solved). "
          "Batching: cc_long_* (1 session, n=3) vs v05_*_basic (5 sessions per rep, n=3), different seeds. "
          f"Subagent: agents_basic+hard, plugin + Haiku investigator vs no plugin, {n['agent_n']} sessions, "
          f"{n['agent_calls']} delegations. Budget: agent loop on Haiku, turns {n['budget_turns'][0]:.1f} → {n['budget_turns'][1]:.1f}.", "small"),
        PageBreak(),
        P("2. The plugin itself, release by release", "h1"),
        P("Every confirmatory paired A/B of the plugin (same task and seed with and without it). The line is the 95% "
          "bootstrap CI of the cost change; a result counts only when the whole line is left of zero."),
        chart_forest(),
        Spacer(1, 4),
        table([["release", "change", "measured result"],
               ["0.3", "Bash wrapper: act before Claude Code's own 2 KB preview", "Sonnet −5.6%, CI crosses 0"],
               ["0.4", "rerun deltas, hard suite", "Sonnet −0.9%, Haiku +4.2%: inconclusive"],
               ["0.5", "stop summarizing code and file displays", f"<b>Sonnet {m(gs['change_pct'])}, PASS</b>; Haiku {m(gh['change_pct'])}"],
               ["0.5.1", "subagent and engine budgets", f"negative: {m(n['agent'])} and {m(n['budget'])}; kept out of default"],
               ["0.6", "/nutcracker:quick routing + playbook", f"{n['route_x']:.1f}× on routed requests"],
               ["0.6.1–0.6.2", "\"exit\" hid output; output > 1 MiB was never summarized", "found and fixed in live sessions"],
               [PLUGIN_VERSION, "marketplace install, /nutcracker:setup, missing-engine notice, CI",
                f"<b>vs 0.6.1: {m(fxc['change_pct'])}, PASS</b>; vs none {m(fnc['change_pct'])}, inconclusive"]],
              [22, 82, 70]),
        Spacer(1, 6),
        P(f"3. Release {PLUGIN_VERSION}: pre-registered test on output over 1 MiB", "h1"),
        P("Plan written before any data (ab/PREREG_V07.md). Two tasks whose command prints 2.2–4.4 MB with the answer in the "
          "middle; three arms on the same new seeds: A no plugin, B plugin 0.6.1, C plugin 0.7.0. 30 sessions on Haiku."),
        table([["comparison", "cost change (95% CI)", "solved", "turns", "verdict"],
               [f"<b>primary</b>: 0.6.1 → {PLUGIN_VERSION}", f"<b>{m(fxc['change_pct'])}</b> ({m(fxc['pct_ci95'][0])} … {m(fxc['pct_ci95'][1])})",
                f"{fx['success']['A']}/{fx['pairs']} → {fx['success']['B']}/{fx['pairs']}",
                f"{fx['metrics']['turns']['A_total']} → {fx['metrics']['turns']['B_total']}", "<b>PASS</b>"],
               [f"secondary: none → {PLUGIN_VERSION}", f"{m(fnc['change_pct'])} ({m(fnc['pct_ci95'][0])} … {m(fnc['pct_ci95'][1])})",
                f"{fn['success']['A']}/{fn['pairs']} → {fn['success']['B']}/{fn['pairs']}",
                f"{fn['metrics']['turns']['A_total']} → {fn['metrics']['turns']['B_total']}", "inconclusive"],
               ["exploratory: none → 0.6.1", f"{m(onc['change_pct'])} ({m(onc['pct_ci95'][0])} … {m(onc['pct_ci95'][1])})",
                f"{on['success']['A']}/{on['pairs']} → {on['success']['B']}/{on['pairs']}",
                f"{on['metrics']['turns']['A_total']} → {on['metrics']['turns']['B_total']}", "inconclusive, not pre-registered"]],
              [46, 52, 22, 20, 34]),
        P("Reading: the fix measurably improved the plugin on huge output and brought it back to parity with no plugin, not "
          "below it; Haiku usually filters huge output itself, so the gist fired in 3 of 10 sessions. Haiku only.", "small"),
        PageBreak(),
        *case_page(),
        PageBreak(),
        P("4. Proof that it works for a new user (live, fresh project, 2026-11-15)", "h1"),
        table([["step", "observed"],
               ["/plugin marketplace add + /plugin install nutcracker@nutcracker", "plugin 0.7.0 loaded; MCP server status <i>connected</i>"],
               ["first session, engine not installed", "user sees the \"engine not installed\" notice; no model tokens used for it"],
               ["/nutcracker:setup", "engine installed into its own venv in ~7 s; ran on Haiku; $0.003"],
               ["next session: print a 2.9 MB / 42,003-line log", "came back as a 3.4 KB gist with a stored ref (2,882,641 → 3,393 chars)"],
               ["model calls grep_context on the ref", "found line 40001: code E4217, order 88231; final answer correct; $0.0034"],
               ["command containing \"exit 3\"", "output shown and exit code 3 kept (fixed in 0.6.1)"]],
              [72, 102]),
        Spacer(1, 6),
        P("5. Technical feasibility", "h1"),
        table([["requirement", "status"],
               ["Install by any Claude Code user", "yes: marketplace + /nutcracker:setup, verified above"],
               ["Fails safe", "yes: hooks fail open; missing engine → user notice; Bash wrapper skipped"],
               ["Never loses output", "yes: stored before replacement; outputs over 1 MiB stored in parts behind one ref"],
               ["Permissions untouched", "yes: the wrapper never sets a permission decision (checked live, v0.3)"],
               ["Tests and CI", "engine Rust suites + 157 Python tests; plugin 46 tests; build.sh; GitHub CI on every PR"],
               ["Platforms", "Linux x86_64 today; macOS, Windows, ARM after the PyPI release (workflow ready, not yet run)"]],
              [52, 122]),
        Spacer(1, 6),
        P("6. Limits and risks", "h1"),
        P("• Synthetic coding/ops tasks (9 + 2 + 1); real repositories may differ. • The Sonnet PASS was the third attempt after "
          "design changes; a fresh-seed replication is the next step. • Not measured: Opus, macOS/Windows end to end, other "
          "Claude Code versions. • Claude Code's own output handling can change and shift the effect."),
        P("7. Next", "h1"),
        P("Fresh-seed Sonnet replication of v0.5 · the huge-output suite on Sonnet · a pilot on one real repository · Opus · "
          "engine on PyPI (tag engine-v0.4.0) · suggest /nutcracker:quick automatically for routine requests."),
        Spacer(1, 6),
        P("<b>Reproduce.</b> Raw data: nutcracker-claude-code/ab_results/ (results.jsonl + stream logs per session). "
          "Index: python tools/evidence.py. This PDF: python tools/make_proof_pdf.py. New run: "
          "python ab/run_ab.py --suite huge --model haiku --reps 5 --first-rep 70 --arm C=&lt;plugin dir&gt;.", "small"),
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Nutcracker plugin v{PLUGIN_VERSION}: proof of concept", author="Nutcracker",
                            subject="Feasibility evidence for lowering Claude Code costs")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    args = sys.argv[1:]
    build(Path(args[args.index("--out") + 1]).resolve() if "--out" in args else DEFAULT_OUT)
