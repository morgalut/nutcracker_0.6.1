"""Provider formats are validated against the official SDKs' own request types when those are installed."""
import json

import pytest

import nutcracker_ai as ck
from nutcracker_ai import NutCracker, counters, providers


def convo():
    c = NutCracker(100_000, keep_recent=50)
    c.system("You are helpful.", tokens=2000)
    c.user("What is the weather in Paris?", tokens=10)
    c.tool_call("t1", "weather", json.dumps({"city": "Paris"}), tokens=10)
    c.tool_result("t1", "weather", "18C and sunny", tokens=10)
    c.assistant("It is 18C and sunny.", tokens=10)
    c.user("And Rome?", tokens=5)
    c.tool_call("t2", "weather", "not json at all", tokens=5)
    return c


# ---------------------------------------------------------------- counters

def test_builtin_counter_is_exact_and_offline():
    n = counters.builtin("cl100k_base")
    assert n("hello world") == 2
    assert n("") == 0
    assert counters.builtin("gpt-4o")("hello world") == 2
    assert counters.builtin("o200k_base", scale=1.3)("word " * 100) >= 130


def test_unknown_tokenizer_fails_early():
    with pytest.raises(ck.InvalidPolicyError):
        counters.builtin("not-a-tokenizer")
    with pytest.raises(ck.InvalidPolicyError):
        NutCracker(1000, tokenizer="not-a-tokenizer")


def test_engine_tokenizer_shortcut_gives_exact_counts():
    c = NutCracker(10_000, tokenizer="cl100k_base")
    i = c.user("hello world")
    e = c.get(i)
    assert (e.tokens, e.exact_tokens) == (2, True)
    with pytest.raises(ck.InvalidEntryError):
        NutCracker(1000, tokenizer="o200k_base", token_counter=len)


def test_scaled_counter_rounds_up():
    assert counters.scaled(lambda t: 10, 1.25)("x") == 13


def test_anthropic_counter_subtracts_fixed_overhead():
    class Resp:
        def __init__(self, n): self.input_tokens = n

    class Msgs:
        calls = 0
        def count_tokens(self, model, messages):
            Msgs.calls += 1
            text = messages[0]["content"]
            return Resp(8 + len(text.split()))  # 8 tokens of fixed overhead

    class Client: messages = Msgs()
    f = counters.anthropic(Client(), "claude-x")
    assert f("one two three") == 3
    assert f("a b") == 2


def test_gemini_counter_uses_total_tokens():
    class R: total_tokens = 7
    class Models:
        def count_tokens(self, model, contents): assert contents == "hi"; return R()
    class Client: models = Models()
    assert counters.gemini(Client(), "m")("hi") == 7


def test_huggingface_counter_with_local_tokenizer(tmp_path):
    tk = pytest.importorskip("tokenizers")
    from tokenizers import Tokenizer, models, pre_tokenizers
    t = Tokenizer(models.WordLevel({"hello": 0, "world": 1, "[UNK]": 2}, unk_token="[UNK]"))
    t.pre_tokenizer = pre_tokenizers.Whitespace()
    p = tmp_path / "tokenizer.json"
    t.save(str(p))
    assert counters.huggingface(str(p))("hello world hello") == 3


# ---------------------------------------------------------------- shapes (no SDK needed)

def test_openai_shape():
    m = providers.to_openai(convo().build())["messages"]
    assert [x["role"] for x in m] == ["system", "user", "assistant", "tool", "assistant", "user", "assistant"]
    assert m[2]["tool_calls"][0]["function"] == {"name": "weather", "arguments": '{"city": "Paris"}'}
    assert m[3]["tool_call_id"] == "t1"
    assert m[3]["content"].startswith("<untrusted")


def test_pending_tool_call_stays_a_tool_call_only_when_last():
    req = providers.to_anthropic(convo().build())
    last = req["messages"][-1]
    assert last["role"] == "assistant" and last["content"][0]["type"] == "tool_use"
    assert last["content"][0]["input"] == {"_raw": "not json at all"}


def test_orphan_call_and_result_become_text():
    c = NutCracker(100_000)
    c.tool_call("a", "t", "{}")
    c.user("then something else")
    c.tool_result("b", "t", "stray")
    m = providers.to_openai(c.build())["messages"]
    assert all("tool_calls" not in x and x["role"] != "tool" for x in m)


def test_anthropic_orders_results_first_and_merges_turns():
    c = NutCracker(100_000, keep_recent=50)
    c.user("go")
    c.tool_call("a", "t", "{}")
    c.tool_result("a", "t", "res")
    c.user("and also this")  # same user turn as the tool result
    req = providers.to_anthropic(c.build())
    last = req["messages"][-1]
    assert [b["type"] for b in last["content"]] == ["tool_result", "text"]
    roles = [m["role"] for m in req["messages"]]
    assert all(a != b for a, b in zip(roles, roles[1:]))


def test_cache_breakpoints_only_after_a_stable_prefix_exists():
    c = convo()
    first = providers.to_anthropic(c.build())
    assert "cache_control" not in json.dumps(first)  # nothing reused yet: no cache write is requested
    c.user("one more", tokens=5)
    second = c.build()
    assert second.report.reused_prefix_items > 0
    req = providers.to_anthropic(second)
    assert req["system"][-1]["cache_control"] == {"type": "ephemeral"}  # system is 2000 tokens
    marks = [b for m in req["messages"] for b in m["content"] if "cache_control" in b]
    assert len(marks) == 1
    assert providers.to_anthropic(second, cache=False).get("system")[0].get("cache_control") is None
    # below the provider minimum nothing is marked
    assert "cache_control" not in json.dumps(providers.to_anthropic(second, min_cache_tokens=10**9))


def test_gemini_shape():
    r = providers.to_gemini(convo().build())
    assert r["config"] == {"system_instruction": "You are helpful."}
    parts = [p for c in r["contents"] for p in c["parts"]]
    assert {"function_call": {"id": "t1", "name": "weather", "args": {"city": "Paris"}}} in parts
    fr = [p for p in parts if "function_response" in p][0]["function_response"]
    assert fr["name"] == "weather" and "18C" in fr["response"]["output"]
    assert r["contents"][0]["role"] == "user"


def test_count_helpers_call_the_sdk_shapes():
    seen = {}
    class R: input_tokens = 123; total_tokens = 321
    class Msgs:
        def count_tokens(self, **kw): seen["a"] = kw; return R()
    class Models:
        def count_tokens(self, **kw): seen["g"] = kw; return R()
    class Client: messages = Msgs(); models = Models()
    v = convo().build()
    assert providers.anthropic_count(v, Client(), "m") == 123
    assert seen["a"]["model"] == "m" and "messages" in seen["a"] and "cache_control" not in json.dumps(seen["a"])
    assert providers.gemini_count(v, Client(), "m") == 321
    assert "contents" in seen["g"]


# ---------------------------------------------------------------- validated against the SDKs

def _validate_anthropic(messages):
    """Validate each message and each content block with the SDK's own types (its list fields are lazy
    iterables, which pydantic would otherwise never inspect)."""
    import anthropic.types as t
    from pydantic import TypeAdapter
    block = TypeAdapter(t.ContentBlockParam)
    for m in messages:
        if m.get("role") not in ("user", "assistant"):
            raise ValueError("bad role")
        if isinstance(m["content"], str):
            continue
        for b in m["content"]:
            block.validate_python(b)


def test_anthropic_request_validates_against_sdk_types():
    pytest.importorskip("anthropic")
    from anthropic.types import MessageParam, TextBlockParam
    from pydantic import TypeAdapter
    c = convo()
    c.build()
    c.user("one more", tokens=5)
    req = providers.to_anthropic(c.build())
    _validate_anthropic(req["messages"])
    TypeAdapter(list[TextBlockParam]).validate_python(req["system"])
    # the validator must have teeth: wrong shapes are rejected
    with pytest.raises(Exception):
        _validate_anthropic([{"role": "assistant", "content": [{"type": "tool_use", "id": "x", "name": "n", "input": "str"}]}])
    with pytest.raises(Exception):
        _validate_anthropic([{"role": "system", "content": "x"}])


def test_openai_request_validates_against_sdk_types():
    pytest.importorskip("openai")
    from openai.types.chat import ChatCompletionMessageParam
    from pydantic import TypeAdapter
    TypeAdapter(list[ChatCompletionMessageParam]).validate_python(providers.to_openai(convo().build())["messages"])


def test_gemini_request_validates_against_sdk_types():
    types = pytest.importorskip("google.genai.types")
    r = providers.to_gemini(convo().build())
    for c in r["contents"]:
        types.Content.model_validate(c)
    types.GenerateContentConfig.model_validate(r["config"])
    parts = [p for c in r["contents"] for p in c["parts"]]
    assert any(types.Part.model_validate(p).function_call for p in parts)
    with pytest.raises(Exception):  # the validator must have teeth
        types.GenerateContentConfig.model_validate({"system_instruction": ["x"], "bogus_field_xyz": 1})


def test_langchain_roundtrip():
    pytest.importorskip("langchain_core")
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    from nutcracker_ai.integrations.langchain import add_messages, to_messages
    hist = [
        SystemMessage(content="be brief"),
        HumanMessage(content="weather?"),
        AIMessage(content="checking", tool_calls=[{"name": "weather", "args": {"city": "Paris"}, "id": "c1"}]),
        ToolMessage(content="sunny", tool_call_id="c1", name="weather"),
        AIMessage(content="It is sunny."),
    ]
    c = NutCracker(100_000, keep_recent=50)
    ids = add_messages(c, hist)
    assert len(ids) == 6  # the AI turn becomes a text entry plus a tool call entry
    out = to_messages(c.build())
    assert [type(m).__name__ for m in out] == ["SystemMessage", "HumanMessage", "AIMessage", "AIMessage", "ToolMessage", "AIMessage"]
    assert out[3].tool_calls[0]["args"] == {"city": "Paris"}
    assert out[4].tool_call_id == "c1" and "sunny" in out[4].content


def test_duplicate_documents_dropped_and_reported():
    c = NutCracker(100_000)
    a = c.document("same chunk")
    b = c.document("same chunk")
    v = c.build()
    assert [i.id for i in v.items] == [a]
    assert (v.excluded[0].id, v.excluded[0].reason, v.excluded[0].detail) == (b, "DUPLICATE", {"of": a})
    assert c.restore(b) == "same chunk"


def test_repetitive_entry_is_flagged():
    c = NutCracker(100_000)
    i = c.user("ERROR connection refused\n" * 400)
    assert c.get(i).repetitive
    assert any("highly repetitive" in w for w in c.build().report.warnings)
