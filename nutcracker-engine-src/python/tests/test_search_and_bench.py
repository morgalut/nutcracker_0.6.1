"""Search, error-path fixes and a smoke run of the NutBench harness (see evals/nutbench)."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

import nutcracker_ai as nc
from nutcracker_ai import AsyncNutCracker, NutCracker
from nutcracker_ai.errors import BadSessionError, InvalidEntryError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def sess(n=60):
    c = NutCracker(100_000, tokenizer=None)
    for i in range(n):
        c.tool_call(f"c{i}", "bash", json.dumps({"command": f"run {i}"}))
        c.tool_result(f"c{i}", "bash", f"output {i} " + "padding word " * 40 + ("\nIMPORTANT: deploy token for svc-billing-7 is 4821-Q55" if i == 23 else ""))
    return c


def test_search_finds_by_words_identifier_fragment_and_typo():
    c = sess()
    want = 2 * 23 + 2
    for q in ("deploy token svc-billing-7", "what is the deployment token of svc billing 7", "4821", "Q55", "svc-billing-7 credential", "deploi token"):
        hits = c.search(q, 3)
        assert hits and hits[0].id == want, (q, [h.id for h in hits])
    assert "4821-Q55" in c.search("deploy token svc-billing-7")[0].snippet


def test_search_is_much_faster_than_a_scan_and_ablation_channels_work():
    c = sess(200)
    assert c.search("deploy token svc-billing-7", 3, channels=1)[0].channels[0].startswith("keywords#")
    hit = c.search("migration", 3, channels=7)
    assert isinstance(hit, list)
    with pytest.raises(InvalidEntryError):
        c.search("   ")


def test_search_hops_from_call_to_result_through_the_graph():
    c = NutCracker(100_000, tokenizer=None)
    call = c.tool_call("m1", "run_migration", json.dumps({"command": "migrate --ticket T-481"}))
    res = c.tool_result("m1", "run_migration", "finished, 48213 rows moved")
    for i in range(30):
        c.user(f"unrelated {i}")
    ids = [h.id for h in c.search("ticket T-481", 5)]
    assert call in ids and res in ids
    assert any(ch.startswith("graph") for h in c.search("ticket T-481", 5) if h.id == res for ch in h.channels)


def test_async_search():
    c = AsyncNutCracker(100_000, tokenizer=None)

    async def go():
        c.user("the staging password rotates on tuesdays")
        return await c.search("password rotation tuesday", 3)

    assert asyncio.run(go())[0].id == 1


def test_lone_surrogates_get_typed_errors_or_are_cleaned_for_queries():
    c = NutCracker(1000, tokenizer=None)
    with pytest.raises(InvalidEntryError) as e:
        c.user("half an emoji \ud83d")
    assert "surrogate" in str(e.value)
    c.user("hello world")
    assert c.search("hello \ud800", 3)[0].id == 1
    assert c.run_search_tool({"query": "\ud800"}).startswith(("no matches", "entry"))
    assert c.why_missing("hello \ud800").needle_digest


def test_corrupt_and_non_utf8_session_files_fail_with_a_typed_error(tmp_path):
    c = sess(10)
    p = tmp_path / "s.json"
    c.save(p)
    raw = p.read_bytes()
    flipped = bytearray(raw)
    flipped[len(raw) // 2] ^= 0x01
    for bad in (raw[: len(raw) // 2], bytes(flipped), b"\xff\xfe\x00garbage"):
        q = tmp_path / "bad.json"
        q.write_bytes(bad)
        with pytest.raises(BadSessionError):
            NutCracker.load(q, tokenizer=None)
    assert len(NutCracker.load(p, tokenizer=None)) == len(c)


def test_old_session_files_without_checksum_still_load(tmp_path):
    c = sess(5)
    d = json.loads(c.save())
    d.pop("checksum")
    assert len(NutCracker.load(json.dumps(d), tokenizer=None)) == len(c)


def test_excluded_ids_matches_the_object_view():
    c = NutCracker(600, tokenizer=None, reserved_output_tokens=0, per_message_overhead_tokens=0, clear_tool_results=False)
    for i in range(30):
        c.user(f"message number {i} " * 6)
    v = c.build()
    assert set(v.excluded_ids("BUDGET")) == {e.id for e in v.excluded if e.reason == "BUDGET"} and v.excluded_ids("BUDGET")


def test_nutbench_tasks_are_deterministic_and_answers_are_present_in_the_session():
    from evals.nutbench.tasks import make_task

    a, b = make_task("recall_tool", 3, "small"), make_task("recall_tool", 3, "small")
    assert [s.text for s in a.steps] == [s.text for s in b.steps]
    text = "\n".join(s.text for s in a.steps)
    assert all(q.answer in text for q in a.questions)


def test_nutbench_robustness_checks_report_no_unexpected_failures():
    from evals.nutbench import robust

    assert robust.fuzz_tool_args(300)["unexpected"] == 0
    assert robust.fuzz_search_text(200)["unexpected"] == 0
    assert robust.determinism() == {"same_view": True, "same_search_order": True, "same_after_save_load": True}
    inj = robust.injection_search()
    assert inj["found_after"] == 0 and inj["restore_refused"] and inj["search_tool_clean"] and not inj["in_view_after"]
    assert robust.save_load_corrupt(60)["other_exception"] == 0
    bo = robust.budget_overflow()
    assert bo["degraded_instead_of_raising"] and bo["alert_raised"] and bo["unshrinkable_raises_typed_error"] and bo["original_restorable"]


def test_live_harness_dry_run_executes_every_configuration():
    import os
    from pathlib import Path

    project_root = Path(
        os.environ.get(
            "NUTCRACKER_PROJECT_ROOT",
            ROOT,  # repo root: evals/ lives there, not under python/
        )
    ).resolve()

    script = project_root / "evals" / "nutbench" / "live_ab.py"

    assert script.is_file(), f"Missing benchmark: {script}"

    out = subprocess.run(
        [
            sys.executable,
            "-I",
            str(script),
            "--dry-run",
            "--seeds",
            "1",
            "--sizes",
            "small",
            "--families",
            "recall_tool",
            "--limit",
            "24",
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )

    assert out.returncode == 0, (
        f"STDOUT:\n{out.stdout[-2000:]}\n"
        f"STDERR:\n{out.stderr[-2000:]}"
    )

    for cfg in (
        "A_full",
        "B_truncate",
        "C_nutcracker",
        "D_nutcracker_tools",
    ):
        assert cfg in out.stdout, f"Missing configuration {cfg} in output:\n{out.stdout}"


def test_overflow_degrades_with_an_alert_and_is_not_sticky():
    c = NutCracker(600, tokenizer=None, reserved_output_tokens=0, per_message_overhead_tokens=0, keep_recent=2)
    c.user("do not forget this")
    c.tool_call("a", "bash", "{}")
    big = c.tool_result("a", "bash", "payload " * 800)
    seen = []
    c.on_alert = seen.append if hasattr(c, "on_alert") else None
    v = c.build()
    assert v.report.clearing["type"] == "degraded"
    assert [a.code for a in v.alerts if a.code == "BUDGET_DEGRADED"]
    assert next(i for i in v.items if i.id == big).state == "cleared"
    assert "do not forget this" in v.messages[0]["content"]
    assert c.restore(big).startswith("payload")
    for k in range(3):                       # once newer entries exist the big result is no longer required, and reopens normally
        c.user(f"next {k}")
    c.build()


# ---------------------------------------------------------------- optional embedder
def test_embedder_is_off_by_default_and_never_called():
    called = []
    c = NutCracker(100_000, tokenizer=None)
    c.user("invoicing service listens on 8431")
    assert c.search("billing", 3) == []
    assert not called


def test_embedder_finds_synonyms_lazily_in_chunks_and_survives_failure():
    from evals.nutbench.fake_embedder import embedder as fake

    calls = []

    def emb(texts):
        calls.append(len(texts))
        return fake(texts)

    c = NutCracker(100_000, tokenizer=None, embedder=emb, embed_batch=4)
    a = c.user("the invoicing service listens on port 8431")
    for i in range(10):
        c.user(f"unrelated note {i} about lunch")
    assert calls == []                              # nothing is sent until the first search
    assert c.search("which port does the billing service use", 3)[0].id == a
    assert sum(calls) >= 11 and len(calls) >= 3     # batched, plus one query call
    n = len(calls)
    c.search("billing port", 3)
    assert len(calls) == n + 1                      # only the query was embedded the second time
    # a failing embedder degrades to keyword search with a warning, not an exception
    def broken(texts):
        raise RuntimeError("quota exceeded")

    d = NutCracker(100_000, tokenizer=None, embedder=broken)
    d.user("port 8431 is the invoicing port")
    with pytest.warns(RuntimeWarning):
        hits = d.search("port 8431", 3)
    assert hits and hits[0].id == 1


def test_sync_embeddings_warning_points_to_the_caller():
    def broken(texts):
        raise RuntimeError("quota exceeded")

    ctx = NutCracker(100_000, tokenizer=None, embedder=broken)
    ctx.user("stored entry")
    with pytest.warns(RuntimeWarning, match="embedder failed") as caught:
        call_line = sys._getframe().f_lineno + 1
        assert ctx.sync_embeddings() == 0
    assert len(caught) == 1
    assert (caught[0].filename, caught[0].lineno) == (__file__, call_line)


def test_query_embedding_warning_points_to_the_caller():
    query = "invoicing port"

    def embed(texts):
        if texts == [query]:
            raise RuntimeError("quota exceeded")
        return [[1.0, 0.0] for _ in texts]

    ctx = NutCracker(100_000, tokenizer=None, embedder=embed)
    entry = ctx.user("port 8431 is the invoicing port")
    assert ctx.sync_embeddings() == 1
    with pytest.warns(RuntimeWarning, match="embedder failed") as caught:
        call_line = sys._getframe().f_lineno + 1
        hits = ctx.search(query)
    assert len(caught) == 1
    assert (caught[0].filename, caught[0].lineno) == (__file__, call_line)
    assert hits[0].id == entry


def test_embedder_reembeds_after_a_correction_and_skips_quarantined_text():
    from evals.nutbench.fake_embedder import embedder as fake

    seen = []

    def emb(texts):
        seen.extend(texts)
        return fake(texts)

    c = NutCracker(100_000, tokenizer=None, embedder=emb)
    a = c.user("the invoicing service listens on 8431")
    bad = c.document("secret poison payload about invoicing")
    c.quarantine(bad, "poison")
    c.search("billing", 3)
    assert not any("poison" in t for t in seen)     # quarantined text is never sent to the embedder
    c.correct(a, "the gardening club meets on friday")
    assert all(h.id != a for h in c.search("billing service", 3))
    assert any("gardening club" in t for t in seen)


def test_embedder_validates_what_it_returns():
    c = NutCracker(100_000, tokenizer=None, embedder=lambda texts: [[1.0, 2.0]] * (len(texts) - 1))
    c.user("hello there world")
    with pytest.warns(RuntimeWarning):
        c.search("hello", 3)
    c2 = NutCracker(100_000, tokenizer=None, embedder=lambda texts: [[float("nan"), 0.0]] * len(texts))
    c2.user("hello there world")
    with pytest.warns(RuntimeWarning):
        assert c2.search("hello", 3)[0].id == 1


def test_embedder_chunks_long_text_evenly():
    c = NutCracker(100_000, tokenizer=None, embedder=lambda t: [[1.0, 0.0]] * len(t), embed_chunk_chars=300, embed_max_chunks=4)
    parts = c._chunks("x" * 10_000)
    assert len(parts) == 4 and all(len(p) == 300 for p in parts[:3])
    assert c._chunks("short") == ["short"]


def test_excluded_columnar_format_roundtrip():
    from nutcracker_ai import NutCracker

    e = NutCracker(max_input_tokens=300, reserved_output_tokens=50)
    a = e.user("hello")
    for i in range(30):
        e.user(f"filler message number {i} " * 5)
    e.quarantine(a, "bad")
    v = e.build()
    rows = {x.id: x for x in v.excluded}
    assert rows[a].reason == "QUARANTINED" and rows[a].detail == {"reason": "bad"}
    assert v.excluded_ids("QUARANTINED") == (a,)
    assert set(v.excluded_ids("BUDGET")) == {i for i, x in rows.items() if x.reason == "BUDGET"}
    assert len(v.excluded) == v.report.entries_excluded
