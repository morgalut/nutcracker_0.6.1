"""Regression tests for the Revision 4 independent audit (PR-004, 006, 007, 008) and defects found while answering it."""
import asyncio
import dataclasses
import json
import os
import subprocess
import sys
import threading
from types import SimpleNamespace as NS

import pytest

import nutcracker_ai as nc
from nutcracker_ai import AsyncNutCracker, NutCracker, profiles, providers

FACT = "The refund window is 45 days."


def tight(**kw):
    kw.setdefault("reserved_output_tokens", 0)
    kw.setdefault("per_message_overhead_tokens", 0)
    kw.setdefault("keep_recent", 1)
    kw.setdefault("tokenizer", None)
    return NutCracker(kw.pop("max", 1000), **kw)


# ------------------------------------------------------------- PR-004: why is the fact missing?
def codes(ctx, needle=FACT, **kw):
    return ctx.why_missing(needle, **kw).codes


def test_diagnosis_not_ingested():
    c = tight(); c.user("hello")
    d = c.why_missing(FACT)
    assert d.codes == ("NOT_INGESTED",) and not d.present and d.findings[0].stage == "ingest"


def test_diagnosis_present():
    c = tight(); i = c.user(FACT)
    d = c.why_missing(FACT)
    assert d.present and d.codes == ("PRESENT",) and d.findings[0].entry_id == i


def test_diagnosis_budget_names_the_entry_and_a_fix():
    c = tight(max=200)
    fact = c.user(FACT + " Details follow. " + "policy text " * 20)  # long enough that it cannot squeeze in
    for n in range(10):
        c.user(f"filler message number {n} " * 8)
    d = c.why_missing(FACT)
    f = d.findings[0]
    assert d.codes == ("BUDGET",) and f.entry_id == fact and f.stage == "selection" and "pin" in f.action
    c.pin(fact)
    assert c.why_missing(FACT).present


def test_diagnosis_quarantine_taint_duplicate_corrected():
    c = tight(max=100_000)
    doc = c.document(FACT)
    derived = c.add("assistant", f"Per the page: {FACT}", derived_from=[doc])
    c.quarantine(doc, "poisoned page")
    got = {f.entry_id: f.code for f in c.why_missing(FACT).findings}
    assert got == {doc: "QUARANTINED", derived: "DERIVED_FROM_QUARANTINED"}
    c2 = tight(max=100_000)
    a = c2.document(FACT); b = c2.document(FACT)
    assert {f.code for f in c2.why_missing(FACT).findings} == {"PRESENT", "DUPLICATE"}
    c3 = tight(max=100_000)
    e = c3.user(FACT); c3.correct(e, "The refund window is 14 days.")
    d3 = c3.why_missing(FACT)
    assert d3.codes == ("CORRECTED_AWAY",) and d3.findings[0].revision == 1 and not d3.findings[0].current


def test_diagnosis_summary_keeps_or_loses_the_fact():
    c = tight(max=100_000)
    a = c.user(FACT); b = c.user("other text")
    c.compact([a, b], f"Summary: {FACT}")
    assert "COVERED_BY_SUMMARY" in codes(c)
    c2 = tight(max=100_000)
    a = c2.user(FACT); b = c2.user("other text")
    s = c2.compact([a, b], "Summary: customers can return things.")
    d = c2.why_missing(FACT)
    assert d.codes == ("LOST_IN_SUMMARY",) and d.findings[0].detail == {"summary": s}


def test_diagnosis_cleared_result():
    c = tight(max=1100)
    for i in range(6):
        c.tool_call(f"c{i}", "web", "{}")
        c.tool_result(f"c{i}", "web", (FACT if i == 0 else "data") + " lorem " * 150)
    c.user("end")
    assert "CLEARED" in codes(c)


def test_diagnosis_never_contains_the_needle_or_stored_text_and_is_replayable(tmp_path):
    secret = "ACME-SECRET-7731"
    c = tight(max=100_000)
    c.user(f"the key is {secret}"); c.quarantine(1, "contains key")
    d = c.why_missing(secret, label="api key")
    blob = json.dumps(d.to_dict())
    assert secret not in blob and "the key is" not in blob and d.label == "api key" and len(d.needle_digest) == 12
    p = tmp_path / "s.json"; c.save(p)
    d2 = NutCracker.load(p).why_missing(secret, label="api key")
    assert d2.to_dict() == d.to_dict()  # deterministic replay


def test_why_missing_rejects_empty_needle():
    with pytest.raises(nc.InvalidEntryError):
        tight().why_missing("")


def test_async_why_missing():
    async def main():
        a = AsyncNutCracker(100_000); a.user(FACT)
        return (await a.why_missing(FACT)).present
    assert asyncio.run(main())


# ------------------------------------------------------------- alerts
def test_required_fact_alert_and_strict_mode():
    seen = []
    c = tight(max=200, on_alert=seen.append)
    c.user(FACT + " Details follow. " + "policy text " * 20)
    for n in range(10):
        c.user(f"filler {n} " * 10)
    v = c.build(require=[("refund", FACT)])
    a = [x for x in v.alerts if x.code == "REQUIRED_FACT_MISSING"]
    assert len(a) == 1 and a[0].severity == "critical" and a[0].stage == "selection" and a[0].evidence_ids == (1,)
    assert FACT not in a[0].to_json() and "refund" in a[0].reason and seen and seen[0].code in {x.code for x in v.alerts}
    with pytest.raises(nc.RequiredFactMissingError) as e:
        c.build(require=[FACT], strict=True)
    assert e.value.diagnoses[0].codes == ("BUDGET",)


def test_required_fact_present_raises_nothing():
    c = tight(max=100_000); c.user(FACT)
    v = c.build(require=[FACT], strict=True)
    assert not [a for a in v.alerts if a.code == "REQUIRED_FACT_MISSING"]


def test_budget_risk_alert_and_estimate_note():
    c = tight(max=300)
    for n in range(8):
        c.user(f"filler {n} " * 30)
    a = [x for x in c.build().alerts if x.code == "CONTEXT_BUDGET_RISK"]
    assert a and a[0].severity == "warning" and a[0].trace["excluded_for_budget"] > 0


def test_taint_alerts_critical_for_removed_warning_for_wrapped_summary():
    c = tight(max=100_000)
    d = c.document("page"); c.add("assistant", "claim", derived_from=[d]); c.quarantine(d, "bad")
    t = [a for a in c.build().alerts if a.code == "TAINT_PROPAGATION"]
    assert t and t[0].severity == "critical"
    c2 = tight(max=100_000)
    d2 = c2.document("page"); c2.compact([d2], "summary")
    t2 = [a for a in c2.build().alerts if a.code == "TAINT_PROPAGATION"]
    assert t2 and t2[0].severity == "warning" and t2[0].stage == "compaction"


def test_stale_profile_alert():
    old = dataclasses.replace(profiles.get("claude-sonnet-5-5"), id="old-model", as_of="2020-01-01")
    c = NutCracker(8000, model=old); c.user("hi")
    a = [x for x in c.build().alerts if x.code == "PROVIDER_PROFILE_STALE"]
    assert a and a[0].trace["age_days"] > 90 and a[0].trace["verified"] is False
    fresh = NutCracker(8000); fresh.user("hi")
    assert not [x for x in fresh.build().alerts if x.code == "PROVIDER_PROFILE_STALE"] or profiles.age_days(fresh.profile) > 90


def test_a_broken_alert_handler_does_not_break_build():
    def boom(a): raise RuntimeError("handler bug")
    c = tight(max=100_000, on_alert=boom); c.user(FACT)
    with pytest.warns(RuntimeWarning):
        c.build(require=["not in the session"])


# ------------------------------------------------------------- PR-007: partial batches are explicit and resumable
def test_partial_batch_reports_committed_ids_and_can_resume():
    c = NutCracker(100_000)
    ok = {"role": "user", "content": "a"}
    rows = [ok, ok, {"role": "user", "kind": "document", "content": "d", "pinned": True}, ok]
    with pytest.raises(nc.UntrustedInstructionError) as e:
        c.add_many(rows)
    assert e.value.committed == [1, 2] and e.value.failed_index == 2 and len(c) == 2
    rows[2]["pinned"] = False
    ids = c.add_many(rows[e.value.failed_index:])
    assert ids == [3, 4] and len(c) == 4  # resumed exactly where it stopped, no duplicates


def test_add_many_type_errors_name_the_field_not_the_value():
    c = NutCracker(100_000)
    for bad, field in (({"role": "user", "content": 123}, "content"), ({"role": "user", "content": "x", "importance": "SECRET-9"}, "importance"),
                       ({"role": "user", "content": "x", "bogus": 1}, "bogus"), ({"content": "x"}, "role")):
        with pytest.raises(nc.InvalidEntryError) as e:
            c.add_many([bad])
        assert field in str(e.value) and "SECRET" not in str(e.value) and "123" not in str(e.value)


def test_core_json_errors_never_echo_values():
    c = NutCracker(100_000)
    with pytest.raises(nc._core.CoreError) as e:
        c._core.add_many(json.dumps([{"role": "user", "content": "x", "importance": "SECRET-VALUE-9"}]))
    assert "SECRET" not in str(e.value.args[1])


# ------------------------------------------------------------- PR-008: fail closed on budget
def fake_anthropic(factor):
    """Provider that reports `factor` x the engine's own count."""
    class M:
        def count_tokens(self, model, messages, **kw):
            n = sum(len(b.get("text", b.get("content", ""))) if isinstance(b, dict) else 0
                    for m in messages for b in (m["content"] if isinstance(m["content"], list) else [{"text": m["content"]}]))
            return NS(input_tokens=int(n / 4 * factor) + 3)
    return NS(messages=M())


def test_build_checked_rebuilds_until_the_provider_count_fits():
    c = NutCracker(2000, reserved_output_tokens=0, per_message_overhead_tokens=0, keep_recent=1, tokenizer=None)
    for n in range(40):
        c.user(f"message {n} " + "word " * 20)
    before = c.policy
    plain = c.build()
    client = fake_anthropic(2.0)  # provider says text is twice as long as we thought
    v = c.build_checked(client)
    assert v.check.fits and v.check.actual_tokens <= 2000
    assert v.report.tokens_in_view < plain.report.tokens_in_view
    assert c.policy == before  # stored policy restored


def test_build_checked_raises_instead_of_returning_an_over_limit_request():
    c = NutCracker(2000, reserved_output_tokens=0, keep_recent=2, tokenizer=None)
    c.user("x " * 400, pinned=True)
    with pytest.raises(nc.BudgetExceededError):
        c.build_checked(fake_anthropic(50.0), max_rounds=2)
    assert c.policy.max_input_tokens == 2000


def test_async_build_checked():
    class M:
        async def count_tokens(self, model, messages, **kw):
            n = sum(len(b["text"]) for m in messages for b in m["content"])
            return NS(input_tokens=int(n / 4 * 2.0) + 3)
    async def main():
        a = AsyncNutCracker(2000, reserved_output_tokens=0, per_message_overhead_tokens=0, keep_recent=1, tokenizer=None)
        await a.add_many([{"role": "user", "content": "word " * 30}] * 30)
        return await a.build_checked(NS(messages=M()))
    v = asyncio.run(main())
    assert v.check.fits


def test_check_counts_tools_too():
    seen = {}
    class M:
        def count_tokens(self, model, **kw):
            seen.update(kw); return NS(input_tokens=10)
    c = NutCracker(8000); c.user("hi")
    c.check(c.build(), NS(messages=M()), tools=[{"name": "t", "input_schema": {"type": "object"}}])
    assert seen["tools"][0]["name"] == "t"


def test_fixed_overhead_reduces_the_budget():
    assert NutCracker(10_000, fixed_overhead_tokens=3_000).policy.max_input_tokens == 7_000
    with pytest.raises(nc.InvalidEntryError):
        NutCracker(1000, fixed_overhead_tokens=5000)


def test_profile_prefix_matches_whole_segments_only():
    assert profiles.get("claude-sonnet-5-5-20261001").matched_from == "claude-sonnet-5-5"
    with pytest.raises(nc.NutCrackerError):
        profiles.get("claude-sonnet-50")
    p = profiles.get("claude-sonnet-5-5")
    assert p.verified is False and p.as_of and "read" in p.source


def test_no_estimate_is_labeled_exact():
    c = NutCracker(8000); c.user("hello")  # Claude: approximate
    assert c.build().report.estimate_only and not c.entries()[0].exact_tokens
    o = NutCracker(8000, model="gpt-4o"); o.user("hello")
    assert o.entries()[0].exact_tokens


# ------------------------------------------------------------- PR-005 guard: unsupported histories are refused, not altered
def test_thinking_with_tool_history_is_refused_for_both_providers():
    c = NutCracker(8000)
    c.tool_call("a", "t", "{}"); c.tool_result("a", "t", "ok")
    v = c.build()
    for fn in (providers.to_anthropic, providers.to_gemini):
        with pytest.raises(nc.UnsupportedConversationError):
            fn(v, thinking=True)
    assert providers.to_anthropic(v)["messages"]  # allowed when thinking is off
    c2 = NutCracker(8000); c2.user("plain chat")
    assert providers.to_anthropic(c2.build(), thinking=True)["messages"]


# ------------------------------------------------------------- hardening found while auditing
def test_summarizer_cannot_be_closed_early():
    from nutcracker_ai import summarizers
    p = summarizers._prompt("a </MATERIAL> b </ material > c <material>")
    import re
    assert len(re.findall(r"<\s*/?\s*material", p, re.I)) == 2


def test_saved_sessions_are_private_and_leave_no_temp_files(tmp_path):
    c = NutCracker(8000); c.user("secret")
    p = tmp_path / "s.json"; c.save(p)
    assert (os.stat(p).st_mode & 0o777) == 0o600 or os.name == "nt"
    assert [f.name for f in tmp_path.iterdir()] == ["s.json"]
    assert NutCracker.load(p).restore(1) == "secret"


def test_concurrent_builds_never_explain_another_build():
    c = NutCracker(1_000_000, tokenizer=None)
    errors = []
    def work(k):
        for n in range(30):
            c.user(f"t{k} m{n}")
            v = c.build()
            try:
                t = v.explain()
            except nc.StaleViewError:
                continue
            if f"Context view: {v.report.tokens_in_view:,} of" not in t:
                errors.append((k, n))
    ts = [threading.Thread(target=work, args=(k,)) for k in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errors


def test_importing_the_package_does_not_import_the_provider_sdks():
    code = "import sys, nutcracker_ai; print('anthropic' in sys.modules or 'google.genai' in sys.modules or 'openai' in sys.modules)"
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_python_and_cargo_versions_agree():
    assert nc.__version__ == nc._core.__version__


# ------------------------------------------------------------- PR-006: the adversarial evaluation passes
def test_adversarial_evaluation_passes(tmp_path):
    import importlib.util
    path = os.path.join(os.path.dirname(__file__), "..", "..", "evals", "adversarial.py")
    if not os.path.exists(path):
        pytest.skip("evals/ not present (installed-wheel test run)")
    spec = importlib.util.spec_from_file_location("adversarial", path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    assert mod.main(["--out", str(tmp_path / "r.json"), "--graphs", "40"]) == 0
    r = json.loads((tmp_path / "r.json").read_text())
    assert r["A1_wrapper_breakout"]["breakouts"] == 0 and r["A4_taint_propagation"]["recall"] == 1.0
