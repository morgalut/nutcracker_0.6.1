#!/usr/bin/env python3
"""Report retained Nutcracker output reductions and their reference input-token value.

Standard library only: this report also works when the engine is unavailable.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import html
import json
import math
import os
from pathlib import Path


def rate_value(value: str) -> Decimal:
    try:
        rate = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("input rate must be a finite, non-negative USD amount") from None
    if not rate.is_finite() or rate < 0:
        raise argparse.ArgumentTypeError("input rate must be a finite, non-negative USD amount")
    return rate


def sizes(row: dict, *keys: str) -> bool:
    return all(type(row.get(key)) is int and row[key] >= 0 for key in keys)


def summarize(home: Path, rate: Decimal, client: str = "all", days: int | None = None) -> dict:
    result = {"sessions": 0, "outputs_shortened": 0, "original_chars": 0,
              "replacement_chars": 0, "retrieval_chars": 0, "ignored_rows": 0, "unreadable_files": 0}
    directory = home / "claude-code"

    def rows(path: Path):
        try:
            with path.open(encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                        if not isinstance(row, dict):
                            raise ValueError("not a log record")
                    except ValueError:
                        result["ignored_rows"] += 1
                        continue
                    yield row
        except OSError:
            result["unreadable_files"] += 1

    def signature(row):
        # Old ledger rows used eight-character session ids and sidecars had no event ids.
        # Match their size/ref signatures by count, rather than discarding all legacy history.
        return json.dumps([row.get(k) for k in ("event", "ref", "tool", "orig_chars", "gist_chars", "out_chars", "error")]
                          + [str(row.get("session", ""))[:8]], sort_keys=True)

    ledger_path = home / "savings.jsonl"
    history = list(rows(ledger_path)) if ledger_path.exists() else []
    result["coverage"] = "persistent ledger plus retained legacy logs" if history else "retained legacy logs"
    recorded = Counter(signature(row) for row in history)
    for suffix, event in ((".stats.jsonl", "shrink"), (".mcp.jsonl", "restore")):
        for path in sorted(directory.glob(f"*{suffix}")):
            session = path.name.removesuffix(suffix)
            try:
                modified = int(path.stat().st_mtime)
            except OSError:
                result["unreadable_files"] += 1
                continue
            for row in rows(path):
                row = {"ts": modified, **row, "event": event, "session": session}
                key = signature(row)
                if recorded[key]:
                    recorded[key] -= 1
                else:
                    history.append(row)

    sessions, shrink_refs, restored_refs = set(), set(), set()
    by_tool = defaultdict(lambda: {"outputs": 0, "original_chars": 0, "removed_chars": 0})
    by_day = defaultdict(int)
    cutoff = datetime.now(timezone.utc).timestamp() - days * 86400 if days else None
    result.update(restore_calls=0, undated_rows=0)
    for row in history:
        session = str(row.get("session", ""))
        integration = "codex" if session.startswith("codex-") else "claude"
        if client != "all" and integration != client:
            continue
        ts = row.get("ts")
        valid_time = type(ts) in (int, float) and math.isfinite(ts) and 0 <= ts < 253402300799
        if cutoff is not None and (not valid_time or ts < cutoff):
            if not valid_time:
                result["undated_rows"] += 1
            continue
        day = datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if valid_time else None
        ref = row.get("ref") if isinstance(row.get("ref"), str) else None
        if row.get("event") == "shrink" and sizes(row, "orig_chars", "gist_chars") and row["gist_chars"] < row["orig_chars"]:
            result["outputs_shortened"] += 1
            sessions.add(session)
            result["original_chars"] += row["orig_chars"]
            result["replacement_chars"] += row["gist_chars"]
            removed = row["orig_chars"] - row["gist_chars"]
            tool = str(row.get("tool") or "unknown")
            by_tool[tool]["outputs"] += 1
            by_tool[tool]["original_chars"] += row["orig_chars"]
            by_tool[tool]["removed_chars"] += removed
            if ref:
                shrink_refs.add(ref)
            if day:
                by_day[day] += removed
        elif row.get("event") == "restore" and sizes(row, "out_chars"):
            result["restore_calls"] += 1
            result["retrieval_chars"] += row["out_chars"]
            if ref and not row.get("error"):
                restored_refs.add(ref)
            if day:
                by_day[day] -= row["out_chars"]
        else:
            result["ignored_rows"] += 1

    result["sessions"] = len(sessions)
    result["outputs_reopened"] = len(shrink_refs & restored_refs)
    result["reopen_pct"] = (100 * result["outputs_reopened"] / result["outputs_shortened"]
                            if result["outputs_shortened"] else 0)
    result["by_tool"] = dict(sorted(by_tool.items()))
    result["by_day_net_tokens"] = {day: chars / 4 for day, chars in sorted(by_day.items())}

    removed = result["original_chars"] - result["replacement_chars"]
    tokens = Decimal(removed) / 4
    result.update({"client": client, "data_home": str(home), "removed_chars": removed,
                   "estimated_tokens_removed": float(tokens),
                   "output_reduction_percent": (100 * removed / result["original_chars"]
                                                if result["original_chars"] else 0),
                   "input_usd_per_million": str(rate),
                   "estimated_input_value_usd": str(tokens * rate / 1_000_000),
                   "estimated_net_tokens_removed": float(tokens - Decimal(result["retrieval_chars"]) / 4),
                   "estimated_net_input_value_usd": str((tokens - Decimal(result["retrieval_chars"]) / 4) * rate / 1_000_000),
                   "estimate_basis": "raw output chars / 4, valued for one input pass",
                   "is_measured_bill_savings": False})
    return result


def html_report(report: dict) -> str:
    e = lambda value: html.escape(str(value), quote=True)
    tools = "".join(f"<tr><td>{e(tool)}</td><td>{counts['outputs']:,}</td><td>{counts['removed_chars'] / 4:,.2f}</td></tr>"
                    for tool, counts in report["by_tool"].items())
    days = "".join(f"<tr><td>{e(day)}</td><td>{tokens:,.2f}</td></tr>"
                   for day, tokens in report["by_day_net_tokens"].items())
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nutcracker savings</title><style>
body{{font:16px/1.6 system-ui,sans-serif;background:#faf9f6;color:#20251f;max-width:900px;margin:32px auto;padding:0 20px}}
h1,h2{{line-height:1.25}}.cards{{display:flex;gap:16px;flex-wrap:wrap}}.card{{background:white;border:1px solid #ddd;padding:20px;border-radius:12px;flex:1}}
strong{{color:#285d41}}table{{border-collapse:collapse;width:100%;background:white}}td,th{{padding:8px 12px;border-bottom:1px solid #ddd;text-align:left}}
code{{overflow-wrap:anywhere}}.note{{color:#555}}@media(prefers-color-scheme:dark){{body{{background:#171c18;color:#eee}}.card,table{{background:#242d26}}strong{{color:#a4d5b2}}.note{{color:#ccc}}}}
</style></head><body><h1>Nutcracker savings estimate</h1>
<p class="note">{e(report['coverage'])}; client: {e(report['client'])}; optional model label: {e(report.get('model_label') or 'none')}.</p>
<div class="cards"><div class="card"><strong>{report['estimated_tokens_removed']:,.2f}</strong><br>estimated tokens removed</div>
<div class="card"><strong>${Decimal(report['estimated_input_value_usd']):,.6f} USD</strong><br>gross reference input value, one pass</div>
<div class="card"><strong>${Decimal(report['estimated_net_input_value_usd']):,.6f} USD</strong><br>reference value after retrieval output</div></div>
<p>{report['outputs_shortened']:,} shortened outputs across {report['sessions']:,} sessions.
Reference rate: ${e(report['input_usd_per_million'])} per million input tokens; not a detected model price.</p>
<h2>Quality signals: retrieval activity</h2><p>{report['outputs_reopened']:,} shortened outputs reopened
({report['reopen_pct']:.1f}%), {report['restore_calls']:,} retrieval calls, {report['retrieval_chars']:,} chars added back.
Reopen frequency does not establish task success or answer quality. Full output remains retrievable until session cleanup.</p>
<h2>By tool</h2><table><tr><th>Tool</th><th>Outputs</th><th>Estimated tokens removed</th></tr>{tools}</table>
<h2>By day (UTC)</h2><table><tr><th>Date</th><th>Estimated tokens removed minus retrieval</th></tr>{days}</table>
<h2>How to read this estimate</h2><p>Characters divided by 4, valued for one input pass.
This is not measured bill savings or a lower bound. Client truncation, caching, repeated turns, output costs,
and changes in task behavior are not measured. Subscriptions do not provide cash refunds.
Net estimates may be negative if retrieval output exceeds reductions. Mixed-model logs have no model attribution.</p>
<p>Persistent size-only history is kept in <code>{e(Path(report['data_home']) / 'savings.jsonl')}</code>;
it survives cleanup of stored text. Legacy history before that ledger existed is limited to retained logs.
Legacy rows without timestamps use the log file modification time for date grouping.
Skipped rows: {report['ignored_rows']}; unreadable files: {report['unreadable_files']}.</p></body></html>"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path(os.environ.get("NUTCRACKER_HOME", Path.home() / ".nutcracker")))
    parser.add_argument("--client", choices=["all", "claude", "codex"], default="all")
    parser.add_argument("--input-rate", type=rate_value,
                        default=os.environ.get("NUTCRACKER_INPUT_USD_PER_MILLION", "3"),
                        help="USD per million input tokens; default: reference rate 3, not a detected model price")
    parser.add_argument("--json", action="store_true", help="print machine-readable totals")
    parser.add_argument("--days", type=int, help="only records from the last N days")
    parser.add_argument("--html", action="store_true", help="also write NUTCRACKER_HOME/savings-report.html")
    parser.add_argument("--out", type=Path, help="write an HTML report to this path")
    parser.add_argument("--model", choices=["sonnet", "opus", "haiku"], help="optional label only; use --input-rate to set a price")
    args = parser.parse_args(argv)
    if args.days is not None and args.days <= 0:
        parser.error("--days must be positive")
    report = summarize(args.home.expanduser().resolve(), args.input_rate, args.client, args.days)
    report["model_label"] = args.model
    if args.html or args.out:
        out = args.out.expanduser().resolve() if args.out else Path(report["data_home"]) / "savings-report.html"
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(html_report(report), encoding="utf-8")
        except OSError as error:
            parser.exit(1, f"Cannot write HTML report: {error}\n")
        report["html_report"] = str(out)
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print(f"Nutcracker savings estimate ({report['coverage']})")
    print(f"Clients: {args.client} | Sessions: {report['sessions']:,} | Outputs shortened: {report['outputs_shortened']:,}")
    print(f"Estimated tokens removed: {report['estimated_tokens_removed']:,.2f}")
    print(f"Raw output reduction: {report['output_reduction_percent']:.1f}%")
    print(f"Estimated input value removed (one pass): ${Decimal(report['estimated_input_value_usd']):,.6f} USD")
    print(f"Reference input rate: ${args.input_rate:f} per 1,000,000 tokens (override with --input-rate)")
    if args.model:
        print(f"Model label: {args.model} (price is set only by --input-rate or its environment default)")
    print(f"Retrieval output added back: {report['retrieval_chars']:,} chars (excluded from the dollar estimate)")
    print(f"Estimated input value after retrieval output: ${Decimal(report['estimated_net_input_value_usd']):,.6f} USD")
    print(f"Retrieval activity: {report['outputs_reopened']} outputs reopened ({report['reopen_pct']:.1f}%); not a measure of task quality")
    if not report["outputs_shortened"]:
        print("No output reductions recorded. Run a verbose command with Nutcracker enabled, then try again.")
    if report["ignored_rows"] or report["unreadable_files"]:
        print(f"Incomplete data: {report['ignored_rows']} invalid rows skipped; {report['unreadable_files']} files unreadable.")
    print("This is a reference estimate, not measured bill savings or a detected model price.")
    print("Assumes 4 chars/token; excludes caching, repeated turns, retrieval costs, and output costs.")
    print("Raw output reduction may differ from provider-billed tokens because clients also truncate output.")
    print("Subscriptions are not cash refunds. Persistent size-only history survives session cleanup;")
    print("older history is limited to retained legacy logs, so this is not a lifetime total before the ledger existed.")
    print(f"Data: {report['data_home']}")
    if report.get("html_report"):
        print(f"Report: {report['html_report']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
