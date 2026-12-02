"""Offline tests of the A/B harness, using ab/fake_claude.py in place of the real CLI."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ab import report, run_ab, streamparse  # noqa: E402
from ab.tasks import TASKS, suites  # noqa: E402

FAKE = str(ROOT / "ab" / "fake_claude.py")


def run(tmp_path, monkeypatch, reps=1, tasks="failing_test,config_needle", **env):
    for k in ("FAKE_MODE", "FAKE_MODE_A", "FAKE_MODE_B", "FAKE_CONTAMINATE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    out = tmp_path / "out"
    assert run_ab.main(["--claude", FAKE, "--reps", str(reps), "--tasks", tasks, "--out", str(out)]) == 0
    rows = report.load(out / "results.jsonl")
    return out, rows, json.loads((out / "summary.json").read_text(encoding="utf-8"))


ALL = [(s, n) for s, tasks in suites().items() for n in tasks]


@pytest.mark.parametrize("suite,name", ALL)
def test_checker_rejects_fixture_and_accepts_reference(tmp_path, suite, name):
    t = suites()[suite][name]
    secret = t.setup(tmp_path, 7)
    assert t.check(tmp_path, secret)[0] is False
    t.solve(tmp_path)
    ok, detail = t.check(tmp_path, secret)
    assert ok is True, detail
    assert not [p.name for p in tmp_path.iterdir() if p.name.startswith(".")], "no hidden answer files in the agent dir"


def test_happy_path_pairs_and_hook_stats(tmp_path, monkeypatch):
    out, rows, s = run(tmp_path, monkeypatch)
    assert len(rows) == 4 and all(r["valid"] for r in rows)
    b = [r for r in rows if r["arm"] == "B"]
    assert all(r["shrunk_results"] == 1 and r["nutcracker_tool_calls"] == 1 and r["hook_events"] == 1 and r["mcp_calls"] == 1 for r in b)
    assert all(r["hook_saved_chars"] > 0 for r in b)
    assert s["pairs"] == 2 and s["success"] == {"A": 2, "B": 2, "A_only": 0, "B_only": 0}
    assert s["verdict"] == "INCONCLUSIVE"  # 2 pairs < MIN_PAIRS: never PASS on thin data
    assert (out / "report.md").exists() and len(list((out / "streams").glob("*.jsonl"))) == 4


def test_plugin_breaking_tasks_gives_fail(tmp_path, monkeypatch):
    _, rows, s = run(tmp_path, monkeypatch, reps=2, tasks=",".join(TASKS), FAKE_MODE_B="fail")
    assert s["pairs"] == 10 and s["success"]["A_only"] == 10
    assert s["verdict"] == "FAIL"  # cheaper but wrong is not a pass


def test_crash_is_invalid_not_counted(tmp_path, monkeypatch):
    _, rows, s = run(tmp_path, monkeypatch, FAKE_MODE_B="crash")
    bad = [r for r in rows if not r["valid"]]
    assert len(bad) == 2 and all(r["arm"] == "B" and "no result" in r["invalid_reason"] for r in bad)
    assert s["pairs"] == 0


def test_contaminated_baseline_is_invalid(tmp_path, monkeypatch):
    _, rows, _ = run(tmp_path, monkeypatch, FAKE_CONTAMINATE="1")
    a = [r for r in rows if r["arm"] == "A"]
    assert all(not r["valid"] and "contaminated" in r["invalid_reason"] for r in a)


def test_resume_skips_done_runs(tmp_path, monkeypatch):
    out, rows, _ = run(tmp_path, monkeypatch, tasks="failing_test")
    n_before = len((out / "results.jsonl").read_text(encoding="utf-8").splitlines())
    assert run_ab.main(["--claude", FAKE, "--reps", "1", "--tasks", "failing_test", "--out", str(out), "--resume"]) == 0
    assert len((out / "results.jsonl").read_text(encoding="utf-8").splitlines()) == n_before


def test_streamparse_dedupes_streamed_message_usage():
    lines = [
        json.dumps({"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "a"}], "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 1}}}),
        json.dumps({"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "name": "mcp__plugin_nutcracker_nutcracker__grep_context"}], "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 5}}}),
        json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": [{"type": "text", "text": "[nutcracker] Bash output was ..."}]}]}}),
        "not json",
    ]
    m = streamparse.parse(lines)
    assert m["calls"] == 1 and m["peak_context"] == 100 and m["sum_output_calls"] == 5
    assert m["nutcracker_tool_calls"] == 1 and m["shrunk_results"] == 1 and m["parse_errors"] == 1
    assert streamparse.totals(m)["source"] == "assistant.usage (sum)"


def test_verdict_rules():
    def row(task, rep, arm, cost, ok):
        return {"task": task, "rep": rep, "arm": arm, "valid": True, "success": ok, "cost_usd": cost, "all_input_tokens": int(cost * 1e6),
                "cache_read_tokens": 0, "output_tokens": 0, "peak_context": 0, "turns": 1}
    cheaper = [row("t", i, "A", 1.0, True) for i in range(12)] + [row("t", i, "B", 0.7 + 0.01 * i, True) for i in range(12)]
    assert report.summarize(cheaper)["verdict"] == "PASS"
    one_loss = cheaper[:-1] + [row("t", 11, "B", 0.7, False)]
    assert report.summarize(one_loss)["verdict"] == "PASS"  # within the margin of 1
    two_loss = [r for r in one_loss if not (r["arm"] == "B" and r["rep"] == 10)] + [row("t", 10, "B", 0.7, False)]
    assert report.summarize(two_loss)["verdict"] == "FAIL"
    mixed = [row("t", i, "A", 1.0, True) for i in range(12)] + [row("t", i, "B", 0.8 if i % 2 else 1.2, True) for i in range(12)]
    assert report.summarize(mixed)["verdict"] == "INCONCLUSIVE"
    pricier = [row("t", i, "A", 1.0, True) for i in range(12)] + [row("t", i, "B", 1.3, True) for i in range(12)]
    assert report.summarize(pricier)["verdict"] == "FAIL"


def test_total_budget_stops_new_sessions(tmp_path, monkeypatch):
    for k in ("FAKE_MODE", "FAKE_MODE_A", "FAKE_MODE_B", "FAKE_CONTAMINATE"):
        monkeypatch.delenv(k, raising=False)
    out = tmp_path / "out"
    assert run_ab.main(["--claude", FAKE, "--reps", "2", "--tasks", "failing_test", "--out", str(out),
                        "--max-budget-usd", "1", "--total-budget-usd", "1.05"]) == 0
    rows = report.load(out / "results.jsonl")
    assert len(rows) == 1  # the second session could have pushed spend past the cap, so it never started


def test_streamparse_separates_subagent_messages():
    lines = [
        json.dumps({"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "name": "Task", "input": {"subagent_type": "nutcracker:investigator"}}],
                                                     "usage": {"input_tokens": 5, "cache_read_input_tokens": 1000, "output_tokens": 9}}}),
        json.dumps({"type": "assistant", "parent_tool_use_id": "toolu_t", "message": {"id": "s1", "content": [{"type": "tool_use", "name": "Bash"}],
                                                                                      "usage": {"input_tokens": 50000, "output_tokens": 30}}}),
        json.dumps({"type": "user", "parent_tool_use_id": "toolu_t", "message": {"content": [{"type": "tool_result", "content": "x" * 99999}]}}),
        json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "ANSWER: 42"}]}}),
    ]
    m = streamparse.parse(lines)
    assert m["calls"] == 1 and m["peak_context"] == 1005  # the subagent's 50k context is not the main context
    assert m["subagent_calls"] == 1 and m["subagent_tool_calls"] == {"Bash": 1}
    assert m["task_calls"] == {"nutcracker:investigator": 1} and m["tool_result_chars"] == len("ANSWER: 42")


def test_parallel_budget_waits_instead_of_skipping(tmp_path, monkeypatch):
    for k in ("FAKE_MODE", "FAKE_MODE_A", "FAKE_MODE_B", "FAKE_CONTAMINATE"):
        monkeypatch.delenv(k, raising=False)
    out = tmp_path / "out"
    # 3 jobs x $0.5 reserved would exceed $1.2, but real sessions cost cents: all 8 must run, none skipped.
    assert run_ab.main(["--claude", FAKE, "--reps", "2", "--tasks", "failing_test,config_needle", "--out", str(out),
                        "--max-budget-usd", "0.5", "--total-budget-usd", "1.2", "--jobs", "3"]) == 0
    assert len(report.load(out / "results.jsonl")) == 8


def test_total_budget_below_session_cap_is_rejected(tmp_path):
    with pytest.raises(SystemExit):
        run_ab.main(["--claude", FAKE, "--reps", "1", "--tasks", "failing_test", "--out", str(tmp_path / "o"),
                     "--max-budget-usd", "0.4", "--total-budget-usd", "0.3"])


def test_quick_command_routes_to_haiku():
    text = (ROOT / "commands" / "quick.md").read_text(encoding="utf-8")
    front = text.split("---")[1]
    assert "model: claude-haiku-5-5" in front and "$ARGUMENTS" in text
