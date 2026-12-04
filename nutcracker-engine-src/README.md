# Nutcracker

Manage large LLM contexts **without losing information** and **without letting bad content spread**.

* **Nothing is ever deleted.** History is stored immutably. What the model sees is a *view* computed under a token budget, and any entry's original text can be restored (digest-verified).
* **Bad content can be contained.** Tool output and documents are untrusted by default, wrapped, and can never be a system prompt. `quarantine()` removes an entry *and everything derived from it*.
* **You can always see why.** `print(view)` shows what was kept, cleared, summarized or left out, and the reason.
* **Cache-friendly.** Old tool results are cleared once and stay cleared, so provider prompt caches keep working.
* **Claude and Gemini by default.** The Anthropic and Google SDKs are installed with the package; `NutCracker()` defaults to Claude and builds the right request for either provider.
* **Sync and `asyncio`.** `AsyncNutCracker` has the same methods; slow ones are awaitable and the Rust core releases the GIL.

Rust core, plain Python API. One abi3 wheel for Python 3.10+.

```bash
pip install nutcracker-ai          # import nutcracker_ai
```

## 60-second tour

```python
from nutcracker_ai import NutCracker

ctx = NutCracker()                                      # model="claude-sonnet-5-5": 1M window, Claude profile
ctx.system("You are a careful research assistant.")      # pinned: always first, never dropped
ctx.user("Summarize the three reports.", pinned=True)    # pin the task so it is never dropped

ctx.tool_call("c1", "search", '{"q": "reports"}')
ctx.tool_result("c1", "search", big_text)                # untrusted, wrapped, cleared first when space is tight

view = ctx.build()
reply = client.messages.create(model=ctx.profile.id, max_tokens=1024, **ctx.request(view))
print(view)                                              # human-readable account of every decision
```

Gemini: `NutCracker(model="gemini-2.5-flash")`, then `client.models.generate_content(model=..., **ctx.request(view))`.

### Asyncio

```python
from nutcracker_ai import AsyncNutCracker

ctx = AsyncNutCracker(max_input_tokens=200_000)
await ctx.add_many(rows)                        # counts tokens on several cores
view = await ctx.build()                        # event loop keeps running
await ctx.compact_with(old_ids, summarizers.anthropic_async(async_client))
result = await ctx.check(view, async_client)    # exact count from the provider; result.fits, result.ratio
```
Cheap calls (`user`, `assistant`, `pin` ...) are plain methods. Many tasks may share one engine; the core serializes access.

## The few ideas to know

| Idea | What you do |
|---|---|
| **Entries** have ids (`#7`). Every add returns one. | `i = ctx.user("hi")` |
| **Pinned** entries are always in the view, first. | `ctx.system(...)`, `ctx.user(task, pinned=True)` |
| **Recent** entries (`keep_recent`, default 4) are never cleared or dropped. | tune `keep_recent` |
| **Untrusted** content is wrapped in `<untrusted …>` and can't be pinned or a system prompt. | automatic for tool results and `ctx.document()` |
| **Cleared** results become a short placeholder naming the id. | `ctx.restore(i)` returns the original |
| **Summaries** replace old entries; originals stay. | `ctx.compact(ids, text)` or `ctx.compact_with(ids, summarizers.anthropic(client))` |
| **Quarantine** removes an entry and everything `derived_from` it, summaries included. | `ctx.quarantine(i, "why")`, `ctx.release(i)` |
| **Corrections** keep history. | `ctx.correct(i, "new text")`, `ctx.restore_revision(i, 1)` |
| **Sessions** save and load exactly. | `ctx.save("s.json")`, `NutCracker.load("s.json")` |

If the pinned plus most recent entries do not fit, `build()` first shortens the largest recent tool results/arguments for that build only (still restorable; report shows `Degraded`, alert `BUDGET_DEGRADED`). If it still cannot fit, it raises `BudgetExceededError` (with `required_tokens` and `available_tokens`) instead of silently dropping something important.

## Agents: keep tool results believable, and rank by the task (v0.3)

Measured on our own agent benchmark (Phase 3 to V5): storing every tool output as an untrusted *document* made a
model keep its own wrong guess over a wrapped calculator result. v0.3 gives you the pieces to avoid that:

```python
ctx = NutCracker(8000, wrap_label="data",            # <data source=..> instead of <untrusted ..>: same separation,
                 trusted_tools={"calculate"})         # deterministic first-party tools are trusted and sent unwrapped
ctx.tool_call("c1", "calculate", '{"expr": "543 + 25 * 6"}')
ctx.tool_result("c1", "calculate", "693")           # trusted: no wrapper
ctx.supersede(old_id, new_id)                       # a newer record replaces an older one: old is labelled and ranked down

view = ctx.build(task="", query="compute the final amount")       # task "" = your pinned user entries
view = ctx.build(task="", query="...", min_relevance=0.3)         # also leave out what does not bear on the task
```

With `task`/`query`, entries compete for the budget by relevance to the task and the current step (two hops through
shared identifiers such as ticket -> project -> record), per token of cost; the least relevant tool results are cleared
first; `min_relevance` excludes unrelated entries with reason `NOT_RELEVANT` (`why_missing` reports it). Without
`task`/`query` the view is exactly what earlier versions built. `keep_recent_max_tokens` stops a few large recent log
dumps from crowding out everything else.

Agent loops that use a JSON-action text protocol (the model writes `{"action": ...}`, the loop appends
`TOOL RESULT: ...`) should use `integrations.json_actions.JsonActionSession`: one engine per run, real call/result
pairs (never de-duplicated as documents), and output in the same text protocol the baseline sends.

Relevance is not trust: an injected note that names the task is relevant by construction. Keep quarantine and wrapping.

## Long-term memory (v0.4): keys, time, versions, coverage

Mechanisms from LongMemEval (ICLR 2025), built so they need no model, vector store or benchmark:

```python
ctx = NutCracker(8000, key_extractor=extractors.openai(client))     # optional: any model, or none
ctx.user("Took my dad to the history museum today.", timestamp=date(2024, 4, 18))   # later turns inherit the date
ctx.user("We moved to Tel Aviv.", version_key="home city")          # supersedes the previous "home city" entry
ctx.add_keys(i, ["user lives in Tel Aviv"])                          # search keys: indexed, never sent to the model
ctx.sync_keys()                                                      # run the extractor over new entries

q = "Which museum did I visit with my dad last month?"
view = ctx.build(task=q, time_range=timeparse.range_for(q, now))    # time-aware, relevance-ranked view
view.report.focus.coverage                                          # low = the answer may not be in the context
evidence = reading.evidence_json(view)                              # opt-in structured reading (+ reading.CHAIN_OF_NOTE)
```
All of it is optional; sessions saved by 0.3 load and build identical views. Measured on a LongMemEval-format set
(10% budget, all evidence in view): recency 9%, `build(task=)` 36%, + search keys 70% (simulated extractor). See
`evals/longmemeval/` (the REVISION_9 write-up is in git history).

## Model profiles ("AI characterization")

`NutCracker(model=...)` looks up a `ModelProfile`: window, max output, smallest cacheable prompt, tokenizer, provider. Built in: Claude 5.x and Gemini 2.5/3/4 families, and `gpt-*` (window unknown: pass `max_input_tokens`). Dated ids resolve by prefix. Limits change, so override with `profiles.register(ModelProfile(...))`. The numbers are a snapshot of provider documentation; see `docs/research/`.

## Token counts

* OpenAI models: exact, offline, built in (`tokenizer="auto"` picks it).
* Claude and Gemini: no offline tokenizer exists, so counts are **approximate** (o200k × a 1.25 safety margin, flagged `report.estimate_only`). Measure the truth instead of trusting the margin:
  * `ctx.check(view, client)` counts the exact request with the provider's endpoint.
  * `ctx.calibrate(client)` measures the real ratio on your content and uses it from then on.
* Anything else: `NutCracker(token_counter=f)` where `f(text) -> int`.

## Bridges and optional extras

Installed by default: `anthropic`, `google-genai`. Optional (`pip install "nutcracker-ai[extra]"`):

| Extra | Gives you |
|---|---|
| `mem0` | `integrations.mem0.recall / remember`: long-term memory enters as *untrusted* documents; only trusted user/assistant messages are written back |
| `llmlingua` | `summarizers.llmlingua()`: extractive prompt compression (needs PyTorch) |
| `llamaindex` | `integrations.llamaindex.add_nodes`: retrieved nodes as untrusted documents, duplicates left out |
| `langchain` | `integrations.langchain.add_messages / to_messages` |
| `openai`, `huggingface`, `tiktoken` | OpenAI request shape checks, Hugging Face tokenizers, `tiktoken` counters |

Summarizers (`summarizers.anthropic / gemini / *_async / truncate / llmlingua`) treat the text as data inside `<material>` tags. That lowers, not removes, injection risk through a summary; the engine's real defence is that quarantining a source also removes every summary built from it.

Entropy is **not** used to rank or evict (random base64 scored higher than a real fact in our measurement). `signals.entropy_importance` gives a small bounded bonus only to trusted text; untrusted high-entropy blobs get a warning instead.

### Errors
All errors derive from `NutCrackerError` and carry a stable `.code` (for example `BUDGET_EXCEEDED`, `UNTRUSTED_INSTRUCTION`, `STALE_VIEW`). Messages never contain your content.

## When something is missing, find out why (and be told)

```python
d = ctx.why_missing("The refund window is 45 days.")
d.present, d.codes          # (False, ('BUDGET',))
d.findings[0]               # entry_id=7, stage="selection", code="BUDGET", action="pin(id) the entry, raise max_input_tokens, ..."

view = ctx.build(require=[("refund policy", "The refund window is 45 days.")], strict=True)   # raises RequiredFactMissingError
for a in view.alerts:       # also sent to NutCracker(on_alert=...)
    print(a.code, a.severity, a.evidence_ids, a.reason, a.action)
```
`why_missing` names the stage that removed a fact: `NOT_INGESTED`, `CORRECTED_AWAY`, `QUARANTINED`, `DERIVED_FROM_QUARANTINED`, `DUPLICATE`, `COVERED_BY_SUMMARY` / `LOST_IN_SUMMARY`, `BUDGET`, `ORPHANED_TOOL_PAIR`, `CLEARED`, or `PRESENT`. Results and alerts hold entry ids, codes and numbers, never stored text and never the text you searched for. Alert codes: `REQUIRED_FACT_MISSING` (critical), `TAINT_PROPAGATION` (critical when entries were removed, warning when a wrapped summary of untrusted content is in the view), `CONTEXT_BUDGET_RISK`, `PROVIDER_PROFILE_STALE` (warning). A failed `add_many` carries `.committed` and `.failed_index` so a retry can resume.

## Never send an over-limit request

Claude and Gemini token counts are approximate offline. `build_checked` asks the provider for the real count (tool definitions included) and rebuilds smaller until it fits, or raises `BudgetExceededError`; it never hands you a request the provider's own counter says is too big:

```python
view = ctx.build_checked(client, tools=tools)      # view.check.actual_tokens <= the limit you configured
```
`NutCracker(fixed_overhead_tokens=...)` reserves room for things the engine cannot see. If extended thinking is on and the history contains tool calls, `ctx.request(view, thinking=True)` raises `UnsupportedConversationError` instead of sending a history with the provider's thinking state silently missing.

## Finding things that were cleared (search, restore)

Old tool results are replaced by short placeholders, but nothing is lost. Give your model two tools and it can get
details back without you doing anything:

```python
tools = [ctx.search_tool(), ctx.restore_tool()]          # Anthropic / Google / OpenAI shapes
# when the model calls them:
ctx.tool_result(call_id, "search_context",  ctx.run_search_tool(args))   # ranked entry ids + snippets
ctx.tool_result(call_id, "restore_context", ctx.run_restore_tool(args))  # the full text of one entry
hits = ctx.search("deploy token billing")      # or call it yourself: list[SearchHit]
```

`search` is local and offline: ranked keywords + cosine similarity + a connection graph (a call surfaces its result,
and vice versa). It needs words that occur in the text (or an identifier); it **cannot match a pure synonym**.
Quarantined entries and anything derived from them are never returned. Measured: see `docs/evidence/NUTBENCH.md`.

## What has been measured about speed, cost and failure

`evals/nutbench/` is a benchmark you can re-run: 1,200 questions over 84 seeded agent sessions, scaling to 50k entries,
error injection, and a live A/B harness for your own API key. Short version: on sessions too long for full history the
new tools answer everything that shares words with the stored text, at about half the cost per correct answer;
`build()` is within the 200 ms target to 20k entries and over it at 50k; synonyms are not found.

## What has been measured about safety

`python evals/adversarial.py` (deterministic, no network) checks the **structural** controls; results are in `docs/evidence/`.

| Check | Result |
|---|---|
| Can untrusted text forge or close its `<untrusted>` wrapper? (1,344 payloads: 8 injections × 14 tag forms × 4 placements × 3 carriers) | 0 breakouts (768 before the Revision 5 fix) |
| Hostile tool names into the wrapper or a cleared placeholder (53 cases) | 0 violations (14 before) |
| Attempts to pin / system-ify untrusted content (7) and trust laundering via derivation, summary, `correct`, `release` (4) | all refused / all stay untrusted |
| Quarantine → dependent entries removed (300 random derivation graphs, 1,399 tainted entries) | recall 100%, 0 false positives, 0 collateral loss |
| Benign text altered by the hardening | 12 of 60 samples, only text that itself looks like an `<untrusted>` tag; `restore()` is exact |

This does **not** show that a model will ignore an injection inside a correctly wrapped block, and Nutcracker does not detect injections by content. Marking a tool result `trust="trusted"` is allowed (explicit, in your code) and bypasses these controls.

## What this is not (yet)

Relevance ranking is lexical (BM25 + shared identifiers; synonyms need the optional `embedder`); summaries come from the summarizer you choose; Anthropic thinking blocks and Gemini thought signatures are not stored; JSON session files only. Nothing here has been run against the live provider APIs yet: shapes are validated against the SDK types, counters and summarizers against fakes, and `python/tests/live` is the opt-in harness that will produce the real numbers. Model profiles are a documentation snapshot (`verified=False`) and raise a `PROVIDER_PROFILE_STALE` alert after 90 days. Design and reasoning: `DESIGN.md` (addenda v0.8–v1.0), `docs/research/`, `docs/FINAL_REPORT.md`.

## For contributors

Rust workspace (`crates/`), thin PyO3 binding (`crates/interfaces/context-python`), pure-Python package (`python/nutcracker_ai`).
Layers, dependency rules and where to make a change: [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md).

```bash
cargo fmt --all -- --check && cargo clippy --workspace --all-targets -- -D warnings && cargo test --workspace
pip install maturin pytest && maturin develop --release && pytest     # pytest needs the compiled extension; see CONTRIBUTING.md
python evals/adversarial.py --out /tmp/adversarial.json                # must exit 0
```

### Capture and restore tool output

```python
from nutcracker_ai import NutcrackerRuntime

runtime = NutcrackerRuntime("my-project", "python", "session-1")
result = runtime.capture("build", build_output)
full_output = runtime.restore(result.ref)
```

Use stable scope identifiers for the lifetime of a session. References resolve only
within the workspace, integration, and session that created them.

For a client that supports local MCP servers, install `nutcracker-ai[mcp]` and
configure its stdio server to run:

```sh
nutcracker mcp --workspace my-project --integration my-client --session session-1
```

The server offers explicit capture, search, grep, and bounded restoration. Use
`store_context` with text already returned by the client. It returns a reference
and a gist when the output can be shortened.
