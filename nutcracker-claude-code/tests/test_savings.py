"""Savings estimates are reproducible from size-only logs, without an engine or network."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/nc_savings.py"


def write_log(home, session, suffix, rows):
    path = home / "claude-code" / f"{session}.{suffix}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    return path


def report(home, *args, **env):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), "--home", str(home), *args],
                          capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, NUTCRACKER_INPUT_USD_PER_MILLION="3", **env))


def test_exact_input_value_legacy_logs_and_client_filter(tmp_path):
    write_log(tmp_path, "claude-session", "stats", [{"orig_chars": 4_000_000, "gist_chars": 400_000}])
    write_log(tmp_path, "codex-session", "stats", [{"orig_chars": 8000, "gist_chars": 4000}])
    write_log(tmp_path, "claude-session", "mcp", [{"out_chars": 2000}])
    result = report(tmp_path, "--input-rate", "2.5", "--json")
    assert result.returncode == 0, result.stderr
    totals = json.loads(result.stdout)
    assert totals["sessions"] == totals["outputs_shortened"] == 2
    assert totals["removed_chars"] == 3_604_000
    assert totals["estimated_tokens_removed"] == 901_000
    assert totals["estimated_input_value_usd"] == "2.2525"
    assert totals["retrieval_chars"] == 2000
    assert totals["is_measured_bill_savings"] is False
    codex = json.loads(report(tmp_path, "--client", "codex", "--json").stdout)
    assert codex["sessions"] == 1 and codex["removed_chars"] == 4000
    assert codex["retrieval_chars"] == 0
    claude = json.loads(report(tmp_path, "--client", "claude", "--json").stdout)
    assert claude["removed_chars"] == 3_600_000
    assert claude["retrieval_chars"] == 2000


def test_no_data_is_zero_and_read_only(tmp_path):
    home = tmp_path / "not installed"
    result = report(home)
    assert result.returncode == 0, result.stderr
    assert "$0.000000 USD" in result.stdout
    assert "No output reductions recorded" in result.stdout
    assert "not measured bill savings" in result.stdout
    assert "not a lifetime total" in result.stdout
    assert not home.exists()


def test_invalid_and_partial_rows_do_not_destroy_valid_totals(tmp_path):
    path = write_log(tmp_path, "session", "stats", [
        {"orig_chars": 10000, "gist_chars": 1000},
        {"orig_chars": -5, "gist_chars": 1},
        {"orig_chars": "1000", "gist_chars": 100},
        {"orig_chars": True, "gist_chars": 0},
        {"orig_chars": 10, "gist_chars": 11},
        {"orig_chars": 10}, None,
    ])
    with path.open("a", encoding="utf-8") as stream:
        stream.write('{"orig_chars":')
    # Retrieval logs may outlive a corresponding stats file; do not hide their overhead.
    write_log(tmp_path, "other-session", "mcp", [{"out_chars": 200}, {"out_chars": -1}])
    result = json.loads(report(tmp_path, "--json").stdout)
    assert result["removed_chars"] == 9000
    assert result["retrieval_chars"] == 200
    assert result["ignored_rows"] == 8


@pytest.mark.parametrize("rate", ["-1", "NaN", "Infinity", "invalid"])
def test_invalid_rates_are_rejected(tmp_path, rate):
    result = report(tmp_path, f"--input-rate={rate}")
    assert result.returncode == 2
    assert "finite, non-negative" in result.stderr


def test_rate_environment_and_cli_override(tmp_path):
    write_log(tmp_path, "session", "stats", [{"orig_chars": 4_000_004, "gist_chars": 4}])
    custom_env = dict(os.environ, NUTCRACKER_INPUT_USD_PER_MILLION="0.3")
    command = [sys.executable, str(SCRIPT), "--home", str(tmp_path), "--json"]
    totals = json.loads(subprocess.check_output(command, env=custom_env, text=True))
    assert totals["estimated_input_value_usd"] == "0.3"
    totals = json.loads(subprocess.check_output(command + ["--input-rate", "0"], env=custom_env, text=True))
    assert totals["estimated_input_value_usd"] == "0"


def test_persistent_ledger_and_legacy_logs_are_combined_without_duplicates(tmp_path):
    # Historical branch ledgers shortened session ids and had no event ids.
    old = {"event": "shrink", "session": "abcdefgh", "ref": "nc:abcdefgh:1", "tool": "Bash",
           "orig_chars": 10000, "gist_chars": 1000, "ts": int(time.time())}
    new = {"event": "shrink", "session": "codex-new-session", "ref": "nc:codex-ne:2", "tool": "Bash",
           "orig_chars": 20000, "gist_chars": 2000, "ts": int(time.time()), "event_id": "new-event"}
    (tmp_path / "savings.jsonl").write_text(json.dumps(old) + "\n" + json.dumps(new) + "\n")
    write_log(tmp_path, "abcdefgh-full-session", "stats", [old])
    write_log(tmp_path, "codex-new-session", "stats", [new])
    # An older session never copied into the ledger must still be included.
    extra = write_log(tmp_path, "legacy-session", "stats", [{"orig_chars": 8000, "gist_chars": 800}])
    totals = json.loads(report(tmp_path, "--json").stdout)
    assert totals["outputs_shortened"] == 3
    assert totals["removed_chars"] == 34200
    # Deleting stored session logs does not remove persistent history.
    for path in (tmp_path / "claude-code").glob("*.jsonl"):
        if path != extra:
            path.unlink()
    after_cleanup = json.loads(report(tmp_path, "--json").stdout)
    assert after_cleanup["removed_chars"] == totals["removed_chars"]
    assert after_cleanup["outputs_shortened"] == totals["outputs_shortened"]


def test_repeated_retrievals_are_deduplicated_by_count_and_net_can_be_negative(tmp_path):
    shrink = {"event": "shrink", "session": "session", "ref": "nc:session:1", "orig_chars": 100, "gist_chars": 20}
    restore = {"event": "restore", "session": "session", "ref": "nc:session:1", "tool": "restore_context",
               "out_chars": 200, "error": False}
    (tmp_path / "savings.jsonl").write_text("\n".join(json.dumps(row) for row in [shrink, restore, restore]) + "\n")
    write_log(tmp_path, "session", "stats", [shrink])
    write_log(tmp_path, "session", "mcp", [restore, restore])
    totals = json.loads(report(tmp_path, "--json").stdout)
    assert totals["outputs_shortened"] == 1
    assert totals["restore_calls"] == 2
    assert totals["outputs_reopened"] == 1
    assert totals["estimated_net_tokens_removed"] == -80
    assert float(totals["estimated_net_input_value_usd"]) < 0


def test_days_filter_html_escaping_and_json_remains_parseable(tmp_path):
    now = int(time.time())
    old = {"event": "shrink", "session": "old", "tool": "Bash", "orig_chars": 5000, "gist_chars": 500,
           "ts": now - 10 * 86400}
    new = {"event": "shrink", "session": "new", "tool": '<script>alert("x")</script>',
           "orig_chars": 10000, "gist_chars": 1000, "ts": now}
    (tmp_path / "savings.jsonl").write_text(json.dumps(old) + "\n" + json.dumps(new) + "\n")
    out = tmp_path / "report.html"
    result = report(tmp_path, "--days", "7", "--out", str(out), "--json")
    assert result.returncode == 0, result.stderr
    totals = json.loads(result.stdout)
    assert totals["outputs_shortened"] == 1
    assert totals["html_report"] == str(out)
    content = out.read_text(encoding="utf-8")
    assert "&lt;script&gt;" in content and "<script>" not in content
    assert "not measured bill savings or a lower bound" in content
    assert report(tmp_path, "--days", "0").returncode == 2
