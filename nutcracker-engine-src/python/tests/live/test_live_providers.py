"""Opt-in tests against the REAL provider APIs (audit PR-005). They cost a little money and never run by default.

    export NUTCRACKER_LIVE=1
    export ANTHROPIC_API_KEY=...   # and/or GEMINI_API_KEY (or GOOGLE_API_KEY)
    export NUTCRACKER_LIVE_MAX_CALLS=20          # hard cap on billable requests per run (default 12)
    pytest python/tests/live -q -s

Budget: each billable call sends a few thousand input tokens and asks for <= 32 output tokens; counting calls are
free on Anthropic. A full run is on the order of cents. Every measurement is appended to
docs/evidence/live_results.jsonl (override with NUTCRACKER_LIVE_OUT) with model id, date and SDK versions, so a
claim in the docs can point at a measured line instead of a belief.

Nothing in this file has been executed by the project authors: no API keys were available when it was written.
"""
import datetime
import importlib.metadata as md
import json
import os
import pathlib

import pytest

import nutcracker_ai as nc
from nutcracker_ai import NutCracker

pytestmark = pytest.mark.skipif(os.environ.get("NUTCRACKER_LIVE") != "1", reason="set NUTCRACKER_LIVE=1 to run live provider tests")

OUT = pathlib.Path(os.environ.get("NUTCRACKER_LIVE_OUT", pathlib.Path(__file__).parents[3] / "docs" / "evidence" / "live_results.jsonl"))
MAX_CALLS = int(os.environ.get("NUTCRACKER_LIVE_MAX_CALLS", "12"))
_calls = {"n": 0}


def spend(n=1):
    _calls["n"] += n
    if _calls["n"] > MAX_CALLS:
        pytest.skip(f"NUTCRACKER_LIVE_MAX_CALLS={MAX_CALLS} reached")


def record(test, model, **data):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    row = {"test": test, "model": model, "date": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           "nutcracker_ai": nc.__version__,
           "sdk": {p: md.version(p) for p in ("anthropic", "google-genai") if _has(p)}, **data}
    with OUT.open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    print(json.dumps(row, sort_keys=True))


def _has(p):
    try:
        md.version(p)
        return True
    except md.PackageNotFoundError:
        return False


LOREM = ("The quarterly review covered refunds, shipping delays, warranty claims and supplier contracts in detail. " * 40)


@pytest.fixture(scope="module")
def anth():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY not set")
    import anthropic
    return anthropic.Anthropic()


@pytest.fixture(scope="module")
def gem():
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        pytest.skip("GEMINI_API_KEY / GOOGLE_API_KEY not set")
    from google import genai
    return genai.Client(api_key=key)


ANTH_MODEL = os.environ.get("NUTCRACKER_LIVE_ANTHROPIC_MODEL", "claude-sonnet-5-5")
GEM_MODEL = os.environ.get("NUTCRACKER_LIVE_GEMINI_MODEL", "gemini-2.5-flash")


def conversation(ctx):
    ctx.system("You are a terse assistant. Answer in one short sentence.")
    ctx.user(LOREM + "\nQuestion: which topics did the review cover? Reply with the word OK only.")


def test_anthropic_count_matches_engine_estimate_and_request_is_accepted(anth):
    ctx = NutCracker(100_000, model=ANTH_MODEL); conversation(ctx)
    view = ctx.build()
    res = ctx.check(view, anth)  # free endpoint
    spend()
    reply = anth.messages.create(model=ANTH_MODEL, max_tokens=32, **ctx.request(view))
    record("anthropic_count_vs_usage", ANTH_MODEL, estimated=res.estimated_tokens, counted=res.actual_tokens,
           billed_input=reply.usage.input_tokens, ratio_counted_over_estimated=round(res.ratio, 3), profile_scale=ctx.profile.token_scale)
    assert abs(res.actual_tokens - reply.usage.input_tokens) <= max(8, 0.02 * res.actual_tokens)  # count_tokens predicts billing


def test_anthropic_fail_closed_build_never_exceeds_the_provider_count(anth):
    ctx = NutCracker(3_000, model=ANTH_MODEL, reserved_output_tokens=200)
    for n in range(40):
        ctx.user(f"Note {n}: " + LOREM[:300])
    view = ctx.build_checked(anth)
    record("anthropic_build_checked", ANTH_MODEL, counted=view.check.actual_tokens, limit=view.check.available_tokens, entries_in_view=view.report.entries_in_view)
    assert view.check.fits


def test_anthropic_prompt_cache_hits_on_second_identical_prefix(anth):
    ctx = NutCracker(100_000, model=ANTH_MODEL)
    ctx.system("You are a terse assistant. " + LOREM * 2)
    ctx.user("Say OK.")
    ctx.build()  # first build establishes the stable prefix
    ctx.assistant("OK"); ctx.user("Say OK again.")
    r1 = None
    for turn in range(2):
        spend()
        view = ctx.build()
        r1 = anth.messages.create(model=ANTH_MODEL, max_tokens=8, **ctx.request(view))
        ctx.assistant("OK"); ctx.user(f"Say OK {turn}.")
    record("anthropic_cache", ANTH_MODEL, cache_read=getattr(r1.usage, "cache_read_input_tokens", None),
           cache_write=getattr(r1.usage, "cache_creation_input_tokens", None), reused_prefix_tokens=view.report.reused_prefix_tokens,
           min_cache_tokens=ctx.profile.min_cache_tokens)
    assert (getattr(r1.usage, "cache_read_input_tokens", 0) or 0) > 0, "no cache read: see the recorded line for the numbers"


def test_anthropic_tool_round_trip_history(anth):
    ctx = NutCracker(100_000, model=ANTH_MODEL)
    ctx.system("Use the tool result to answer in one short sentence.")
    ctx.user("What is the weather in Oslo?")
    ctx.tool_call("toolu_01", "get_weather", '{"city": "Oslo"}')
    ctx.tool_result("toolu_01", "get_weather", "Oslo: 4 C, light rain")
    tools = [{"name": "get_weather", "description": "weather", "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}}}]
    spend()
    reply = anth.messages.create(model=ANTH_MODEL, max_tokens=64, tools=tools, **ctx.request(ctx.build()))
    text = "".join(b.text for b in reply.content if b.type == "text")
    record("anthropic_tool_history", ANTH_MODEL, stop_reason=reply.stop_reason, answered_with_result=("4" in text))
    assert reply.stop_reason in ("end_turn", "max_tokens") and "4" in text


def test_thinking_with_tool_history_is_refused_before_any_request():
    ctx = NutCracker(8000)
    ctx.tool_call("toolu_01", "t", "{}"); ctx.tool_result("toolu_01", "t", "x")
    with pytest.raises(nc.UnsupportedConversationError):
        ctx.request(ctx.build(), thinking=True)


def test_gemini_count_and_request_and_tool_history(gem):
    ctx = NutCracker(100_000, model=GEM_MODEL); conversation(ctx)
    view = ctx.build()
    res = ctx.check(view, gem)
    spend()
    reply = gem.models.generate_content(model=GEM_MODEL, config={**ctx.request(view)["config"], "max_output_tokens": 32}, contents=ctx.request(view)["contents"])
    u = reply.usage_metadata
    record("gemini_count_vs_usage", GEM_MODEL, estimated=res.estimated_tokens, counted=res.actual_tokens,
           billed_prompt=u.prompt_token_count, cached=getattr(u, "cached_content_token_count", None), ratio_counted_over_estimated=round(res.ratio, 3))
    assert abs(res.actual_tokens - u.prompt_token_count) <= max(8, 0.02 * res.actual_tokens)
    c2 = NutCracker(100_000, model=GEM_MODEL)
    c2.user("What is the weather in Oslo? Use the tool result.")
    c2.tool_call("call_1", "get_weather", '{"city": "Oslo"}')
    c2.tool_result("call_1", "get_weather", "Oslo: 4 C, light rain")
    req = c2.request(c2.build())
    spend()
    r2 = gem.models.generate_content(model=GEM_MODEL, contents=req["contents"], config={"max_output_tokens": 64})
    record("gemini_tool_history", GEM_MODEL, answered_with_result=("4" in (r2.text or "")))
