#!/usr/bin/env python3
"""Savings report: how much context (and money) Nutcracker saved on this machine, and whether quality held.

Reads the savings ledger (sizes only, see nc_ledger.py), prints a summary and writes a self-contained HTML report
(default ${NUTCRACKER_HOME:-~/.nutcracker}/savings-report.html). Standard library only; does not need the engine.

    python3 nc_savings.py [--model sonnet|opus|haiku] [--days N] [--out FILE] [--json]
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nc_ledger as ledger  # noqa: E402

CHARS_PER_TOKEN = 4  # the usual rule of thumb for English text and code
# Claude API list prices, USD per million input tokens (Anthropic first-party, 2026-11).
PRICES = {
    "opus": ("Claude Opus 5.5", 4.00),
    "sonnet": ("Claude Sonnet 5.5", 2.00),
    "haiku": ("Claude Haiku 5.5", 0.10),
}
# From docs/evidence/EVIDENCE.md: real Claude Code sessions, success checked by script, with vs without the plugin.
EVIDENCE = {"runs": 21, "runs_same_success": 21, "cost_range": "-13.5% to +17%"}


def data_home() -> Path:
    return Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker"))


def legacy_rows() -> list[dict]:
    """Per-session stats written before the ledger existed (pruned after NUTCRACKER_RETENTION_DAYS)."""
    out = []
    for suffix, event in ((".stats.jsonl", "shrink"), (".mcp.jsonl", "restore")):
        for p in (data_home() / "claude-code").glob(f"*{suffix}"):
            mtime = int(p.stat().st_mtime)
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                out.append({"ts": mtime, **row, "event": event, "session": p.name[:8]})
    return out


def summarize(rows: list[dict], days: int | None = None) -> dict:
    if days:
        cutoff = dt.datetime.now().timestamp() - days * 86400
        rows = [r for r in rows if r.get("ts", 0) >= cutoff]
    shrinks = [r for r in rows if r.get("event") == "shrink"]
    restores = [r for r in rows if r.get("event") == "restore" and not r.get("error")]
    orig = sum(int(r.get("orig_chars", 0)) for r in shrinks)
    gist = sum(int(r.get("gist_chars", 0)) for r in shrinks)
    restored = sum(int(r.get("out_chars", 0)) for r in restores)
    net_chars = max(0, orig - gist - restored)
    by_tool: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    by_day: dict[str, int] = defaultdict(int)
    for r in shrinks:
        saved = int(r.get("orig_chars", 0)) - int(r.get("gist_chars", 0))
        t = by_tool[r.get("tool") or "?"]
        t[0] += 1
        t[1] += int(r.get("orig_chars", 0))
        t[2] += saved
        by_day[dt.date.fromtimestamp(r.get("ts", 0)).isoformat()] += saved
    for r in restores:
        by_day[dt.date.fromtimestamp(r.get("ts", 0)).isoformat()] -= int(r.get("out_chars", 0))
    refs_restored = {r.get("ref") for r in restores if r.get("ref")}
    tokens = net_chars // CHARS_PER_TOKEN
    return {
        "outputs_shortened": len(shrinks),
        "sessions": len({r.get("session") for r in shrinks}),
        "tokens_before": orig // CHARS_PER_TOKEN,
        "tokens_shown": gist // CHARS_PER_TOKEN,
        "tokens_restored": restored // CHARS_PER_TOKEN,
        "tokens_saved": tokens,
        "reduction_pct": round(100 * net_chars / orig, 1) if orig else 0.0,
        "restore_calls": len(restores),
        "outputs_reopened": len(refs_restored),
        "reopen_pct": round(100 * len(refs_restored) / len(shrinks), 1) if shrinks else 0.0,
        "usd_saved": {k: round(tokens / 1e6 * price, 4) for k, (_, price) in PRICES.items()},
        "by_tool": {k: {"outputs": v[0], "tokens_before": v[1] // CHARS_PER_TOKEN, "tokens_saved": v[2] // CHARS_PER_TOKEN}
                    for k, v in sorted(by_tool.items(), key=lambda kv: -kv[1][2])},
        "by_day": {k: max(0, v) // CHARS_PER_TOKEN for k, v in sorted(by_day.items())},
        "first": min((r.get("ts", 0) for r in shrinks), default=None),
        "last": max((r.get("ts", 0) for r in shrinks), default=None),
    }


def money(x: float) -> str:
    return f"${x:,.2f}" if x >= 0.995 else f"${x:,.3f}" if x >= 0.0095 else f"${x:,.4f}"


def text_report(s: dict, model: str) -> str:
    name, _ = PRICES[model]
    if not s["outputs_shortened"]:
        return ("Nutcracker savings: nothing shortened yet. Outputs above ~4,000 tokens (long logs, test runs, big "
                "greps) get summarized; run /nutcracker:doctor if you expected some.")
    return (
        f"Nutcracker savings: ~{s['tokens_saved']:,} tokens kept out of Claude's context "
        f"({s['reduction_pct']}% of {s['tokens_before']:,}) across {s['outputs_shortened']:,} large outputs in "
        f"{s['sessions']} sessions; at least {money(s['usd_saved'][model])} at {name} input prices. "
        f"Quality check: Claude reopened {s['reopen_pct']}% of shortened outputs for more detail; full text is kept."
    )


def html_report(s: dict, model: str, generated: str) -> str:
    e = html.escape
    name, price = PRICES[model]
    days = list(s["by_day"].items())[-30:]
    peak = max((v for _, v in days), default=0) or 1
    bars = "".join(
        f'<div class="bar" title="{e(d)}: ~{v:,} tokens"><span style="height:{max(2, round(100 * v / peak))}%"></span>'
        f"<i>{e(d[5:])}</i></div>" for d, v in days
    ) or '<p class="muted">No days yet.</p>'
    tools = "".join(
        f"<tr><td>{e(t)}</td><td>{v['outputs']:,}</td><td>{v['tokens_before']:,}</td><td>{v['tokens_saved']:,}</td></tr>"
        for t, v in s["by_tool"].items()
    ) or '<tr><td colspan="4" class="muted">Nothing shortened yet.</td></tr>'
    models = "".join(
        f"<tr{' class=sel' if k == model else ''}><td>{e(n)}</td><td>${p:.2f}</td><td>{money(s['usd_saved'][k])}</td></tr>"
        for k, (n, p) in PRICES.items()
    )
    span = ""
    if s["first"]:
        span = (f"{dt.date.fromtimestamp(s['first']).isoformat()} to {dt.date.fromtimestamp(s['last']).isoformat()}")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nutcracker savings</title>
<style>
:root{{--bg:#fbfaf7;--card:#fff;--ink:#1d1d1b;--muted:#6b6a65;--line:#e6e3dc;--accent:#2f6f4f;--accent2:#d9ebe1}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151614;--card:#1f201d;--ink:#ecebe6;--muted:#a19f97;--line:#34352f;--accent:#7cc59d;--accent2:#24382c}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:960px;margin:0 auto;padding:28px 16px 48px}}h1{{font-size:26px;margin:0 0 4px}}h2{{font-size:17px;margin:32px 0 10px}}
.muted{{color:var(--muted)}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-top:20px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}}
.card b{{display:block;font-size:28px;font-variant-numeric:tabular-nums;color:var(--accent)}}.card span{{color:var(--muted);font-size:13px}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}}
td,th{{padding:8px 12px;border-bottom:1px solid var(--line);text-align:right;font-variant-numeric:tabular-nums}}
td:first-child,th:first-child{{text-align:left}}th{{font-size:12px;color:var(--muted);font-weight:600}}tr.sel td{{background:var(--accent2);font-weight:600}}
.chart{{display:flex;align-items:flex-end;gap:4px;height:160px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 12px 28px;overflow-x:auto}}
.bar{{flex:1 0 14px;height:100%;display:flex;flex-direction:column;justify-content:flex-end;position:relative}}
.bar span{{display:block;background:var(--accent);border-radius:3px 3px 0 0}}.bar i{{position:absolute;bottom:-20px;left:0;font-size:10px;font-style:normal;color:var(--muted);white-space:nowrap}}
ul{{padding-left:20px}}li{{margin:4px 0}}
</style></head><body><main>
<h1>Nutcracker savings</h1>
<p class="muted">Generated {e(generated)}{(' · data ' + e(span)) if span else ''} · prices: {e(name)}, ${price:.2f} per million input tokens</p>
<div class="cards">
<div class="card"><b>~{s['tokens_saved']:,}</b><span>tokens kept out of Claude's context</span></div>
<div class="card"><b>{money(s['usd_saved'][model])}</b><span>saved at least, at {e(name)} prices</span></div>
<div class="card"><b>{s['reduction_pct']}%</b><span>smaller: {s['tokens_before']:,} tokens of output shown as {s['tokens_shown']:,}</span></div>
<div class="card"><b>{s['reopen_pct']}%</b><span>of {s['outputs_shortened']:,} shortened outputs Claude reopened for detail</span></div>
</div>

<h2>Money saved, by model</h2>
<table><tr><th>Model</th><th>Input $ / M tokens</th><th>Saved (at least)</th></tr>{models}</table>
<p class="muted">Each saved token is counted once, at the input price. The real saving is usually larger: without
Nutcracker the full output stays in the conversation and is re-read on every later turn. If you use a Claude
subscription rather than the API, the same tokens count against your usage limits instead.</p>

<h2>Quality: is Claude still getting what it needs?</h2>
<ul>
<li><b>Nothing is thrown away.</b> The full output is stored on this machine. Claude sees a summary that keeps the
first lines, error lines and last lines. It can fetch any other line with <code>grep_context</code> or <code>restore_context</code>.</li>
<li><b>Claude reopened {s['outputs_reopened']:,} of {s['outputs_shortened']:,} shortened outputs</b>
({s['restore_calls']:,} lookups, ~{s['tokens_restored']:,} tokens brought back, already subtracted above). A low
number means the summaries were enough. A high number means they weren't, so raise <code>NUTCRACKER_MIN_TOKENS</code>.</li>
<li><b>Measured:</b> in {EVIDENCE['runs']} A/B runs of real Claude Code sessions, with each task's success checked by a
script, the plugin got the same success rate as no plugin in {EVIDENCE['runs_same_success']} of {EVIDENCE['runs']}
runs. The effect on total cost depended on the workload ({EVIDENCE['cost_range']}), so treat the dollar figure
above as an estimate, not a bill.</li>
<li><b>Bigger lever:</b> <code>/nutcracker:quick</code> runs routine requests on Haiku. That measured 8.9× cheaper
than Sonnet, with 27/27 tasks still succeeding.</li>
</ul>

<h2>Tokens saved per day</h2>
<div class="chart">{bars}</div>

<h2>By tool</h2>
<table><tr><th>Tool</th><th>Outputs shortened</th><th>Tokens before</th><th>Tokens saved</th></tr>{tools}</table>

<h2>How this is computed</h2>
<p class="muted">From <code>{e(str(ledger.path()))}</code>, which records sizes only and never content. Tokens are
estimated as characters ÷ {CHARS_PER_TOKEN}. Saved = original output − the summary Claude saw − text Claude
restored. The figures cover this machine only.</p>
</main></body></html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", choices=sorted(PRICES), default="sonnet", help="price the savings at this model")
    ap.add_argument("--days", type=int, default=None, help="only the last N days")
    ap.add_argument("--out", default=None, help="HTML file to write (default: NUTCRACKER_HOME/savings-report.html)")
    ap.add_argument("--json", action="store_true", help="print the numbers as JSON instead of a sentence")
    a = ap.parse_args(argv)
    rows = ledger.rows() or legacy_rows()
    s = summarize(rows, a.days)
    out = Path(a.out) if a.out else data_home() / "savings-report.html"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html_report(s, a.model, dt.datetime.now().strftime("%Y-%m-%d %H:%M")), encoding="utf-8")
        where = f"Report: {out}"
    except OSError as exc:
        where = f"(could not write the HTML report: {exc})"
    for stream in (sys.stdout,):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    print(json.dumps(s, indent=1) if a.json else text_report(s, a.model))
    print(where)
    return 0


if __name__ == "__main__":
    sys.exit(main())
