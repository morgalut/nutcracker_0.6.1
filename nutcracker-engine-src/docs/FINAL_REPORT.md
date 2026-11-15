# Nutcracker — Final Report (Revision 5, after the independent audit)
Date: 2026-10-27 · Package: `nutcracker-ai` 0.2.0 · Details: `docs/implementation/REVISION_5.md` · Evidence: `docs/evidence/`

## 0. Revision 5 in brief
The audit's release decision (**HOLD**) is right and stays. Of its eight proposed PRs, six are implemented and measured here (PR-001, 002 [pending license review], 003 [workflow written, never run on GitHub], 004, 007, 008), PR-006 is implemented for structural controls, and PR-005 (live providers) has an opt-in harness that has **not** been run.
Reproducing the audit's concerns found defects the audit did not list: the untrusted-wrapper could be forged with `</UNTRUSTED>` or `</ untrusted>` (**768 of 1,344** test payloads broke out; now **0**), cleared-result placeholders carried raw tool names, error messages echoed values, saved sessions were world-readable, `explain()` could describe another build under concurrency, and prefix matching resolved `claude-sonnet-50`. All fixed with regression tests.
New: `why_missing()`, `build(require=, strict=)`, structured alerts, `build_checked()` (fail-closed against the provider's own count), `thinking=True` refusal, `add_many` resumable errors, profile provenance, `LICENSE`, CI + release gates, `evals/adversarial.py`.
Verified here: Rust tests/fmt/clippy, Python tests on 3.10–3.13 from installed wheels, source-checkout workflow, sdist install, release gate. **Not verified:** any live provider call, any non-Linux build, whether models resist injections, GitHub workflow execution.

---
(Revision 4 report follows.)

# Nutcracker — Final Report (Revision 4)
Date: 2026-10-27 · Package: `nutcracker-ai` 0.1.0 (`import nutcracker_ai`) · Evidence: `docs/implementation/REVISION_4.md`

## 1. Bottom line
* Renamed to **Nutcracker**. PyPI `nutcracker` is taken, so install with `pip install nutcracker-ai`.
* **Anthropic and Google SDKs are now default dependencies and default providers.** `NutCracker()` uses Claude (window, cache minimum, request shape from a model profile); `model="gemini-..."` switches to Gemini.
* **Async:** `AsyncNutCracker`; the Rust core releases the GIL, so `build()` no longer blocks the event loop and sessions run on separate cores (4 sessions: 2.56 s vs 4.38 s sequential on 2 vCPUs).
* **Faster:** `build()` at 100,000 entries 1.98 s → 1.14 s (objects created only if read). `add_many` is *not* faster than a loop on this 2-core box; Rust micro-optimizations gave only ~7%.
* **Previously rejected libraries, now used (as optional extras):** mem0, LLMLingua, LlamaIndex bridges; entropy as a bounded bonus and a warning. They are extras because they pull PyTorch, vector-DB clients or ~30 packages. Untrusted-by-default is kept for everything they bring in.
* **Python 3.9 dropped** (the default SDKs need 3.10+).
* Verified: 154 Rust tests, fmt and clippy clean; Python 68–70 tests passing in clean installs on 3.10–3.13. **Not verified:** any live API call, non-Linux builds, real mem0/LLMLingua/LlamaIndex runs.

## 2. Your requests and what was done
| You asked | Result |
|---|---|
| Name "Nutcracker" | Done (`nutcracker-ai` / `nutcracker_ai`; `NutCracker`; `ContextEngine` alias kept) |
| Use things previously ruled out | mem0, LLMLingua, LlamaIndex as extras; entropy used safely (never ranks/evicts) |
| Run asynchronously | `AsyncNutCracker`, async summarizers and counters, GIL-free core |
| Optimize | Lazy view, capped explain, `add_many`, parallel counting, Fx hashing; measured honestly |
| Anthropic/Google as default | Default dependencies; `ModelProfile` picks provider; `request()`, `check()`, `calibrate()` |
| "Artificial Intelligence Characterization" | Read as per-model profiles (`profiles.py`). **Please confirm** that is what you meant |

## 3. Decisions worth knowing
* Claude/Gemini tokens are **approximate** offline; the old advice `scale=1.3` is replaced by `check()` (exact count via the provider) and `calibrate()` (measures your ratio). The default 1.25 is a safety margin, not a measurement.
* Entropy: random base64 scored 5.54 bits/char and an injected payload 5.49 versus 4.24 for a real fact, so it can never rank. It is a +0..2 bonus for trusted text and a warning on opaque untrusted blobs.
* Summaries via LLM can carry injected text; summarizers wrap input as data, and quarantining a source removes the summaries built from it.

## 4. Earlier stages: survey (Revision 3)

**Python libraries** (versions and dependency counts read from PyPI this session)

| Group | Libraries | Finding |
|---|---|---|
| Tokenizers | `tiktoken` 0.14, `tokenizers` 0.23 | `tiktoken` downloads vocabularies at first use (failed offline here). `tokenizers` needs a local `tokenizer.json` |
| Provider SDKs | `anthropic` 2.3, `openai` 3.39, `google-genai` 2.33 | Token counting, caching and usage reporting; each 6–10 dependencies |
| Frameworks | `langchain-core` 1.7, `llama-index-core` 0.14 (29 deps), `semantic-kernel` 1.45 (25 deps) | Message types are useful; frameworks are too heavy to depend on |
| Memory | `mem0ai` 2.2 (needs a vector DB client, SQLAlchemy, telemetry), `langmem` 0.0.30 (needs LangGraph), `letta` 0.34 | A different layer: stores that the agent writes to |
| Compression | `llmlingua` 0.2 (needs `torch`, `transformers`) | Learned compression; model-dependent |

**Rust crates:** `tiktoken-rs` 0.12.1 (embedded vocabularies, works offline; 10,001 tokens counted in 2.8 ms), `flate2` (DEFLATE), plus the existing `sha2`, `pyo3`, `maturin`.

**What each provider gives you** (full table with sources: `docs/research/libraries-and-provider-allowances.md`)

| | Anthropic (Claude) | Google (Gemini) | OpenAI |
|---|---|---|---|
| Window | 1M default on current models; 128k max output | 1,048,576; 65,536 max output | not researched |
| Count before sending | `count_tokens`: free, 5k–20k requests/min; estimate; newer Claude models give ~30% more tokens | `count_tokens`; usage shows cached/thinking/tool tokens; images 258 tokens, video ~263/s, audio ~32/s | `tiktoken` (offline in our Rust core) |
| Caching | Explicit `cache_control`, ≤4 breakpoints, 5 min or 1 h; min 512–4,096 tokens by model; write 1.25×/2×, read 0.1× or less | Implicit by default (2.5+), min 2,048–4,096; explicit only on Gemini 3/2.5 via `generateContent` | Automatic, 1,024+ tokens, `in_memory` or `24h` retention *(third-party page)* |
| Server-side context tools | Tool-result and thinking clearing, compaction (beta), memory tool | — | Compaction returning an opaque encrypted item |
| Watch out for | Thinking blocks must be returned unmodified with tool results | Whole previous request cached only if the new one adds ≥2,050 tokens (Gemini 4+) | Cache is best-effort |

## 5. Decisions (Revision 3)

| Principle | Consequence |
|---|---|
| Core installs with zero Python dependencies | Everything networked or heavy is an optional bridge/extra |
| Put in Rust what must be fast and deterministic | Journal, validation, taint, clearing, planning, token counting, repetition check |
| Put in Python what tracks other libraries' APIs | Provider request shapes, network counters, LangChain bridge: testable against the SDKs and fixable without recompiling |
| Never let a score silently drop information | No entropy ranking; everything excluded stays stored and restorable |

**Not adopted from the notes you attached** (details in the research file): ranking by character entropy (measured: random junk 5.54 and an injected payload 5.49 bits/char outrank a real fact at 4.24); letting `Critical` items exceed the budget silently; wall-clock time decay (breaks reproducible prompts and caches); counting words as tokens; regex redaction as a poisoning defense; the PyPI name `context-engine` (taken).

## 6. Built in Revision 3

| Area | Feature |
|---|---|
| Tokens | `NutCracker(tokenizer="o200k_base")` exact offline counts; `counters.builtin / tiktoken_package / huggingface / anthropic / gemini / scaled` |
| Providers | `providers.to_anthropic / to_openai / to_gemini`; `anthropic_count / gemini_count` for an exact pre-send check |
| Cache | `Report.reused_prefix_items`; Anthropic breakpoints on system prompt and stable prefix, only once a prefix is reused |
| Hygiene | Identical documents dropped (first wins, reason `DUPLICATE`); `repetitive` flag + warning at ≥8:1 compressibility |
| Integrations | `integrations.langchain.add_messages / to_messages`; optional extras `[anthropic] [openai] [gemini] [langchain] [huggingface] [tiktoken]` |

Measured: built-in counter 5.2 M tokens/s through Python; `build()` ≈ 0.2 s at 10,000 entries and ≈ 1.2 s at 100,000; wheel 4.9 MB (0.68 MB before, due to embedded vocabularies).

## 7. Verification (Revision 3)

| Check | Result |
|---|---|
| Rust fmt, clippy `-D warnings`, `cargo test --workspace` | pass; 150 tests (42 without the tokenizer feature) |
| Python tests | 45 passed on 3.12 and 3.13 with all SDKs; 40 passed + 5 SDK-dependent skips on 3.9, 3.10, 3.11 |
| Anthropic / OpenAI / Gemini request shapes | validated against each SDK's own types; each validator confirmed to reject wrong input |
| Defects found in my own work | Anthropic check initially had no power (lazy iterables) → fixed; Gemini system instruction was in the wrong place (belongs in `config`) → fixed and tested; unknown-tokenizer error leaked a raw exception → fixed |

## 8. Not verified or not done
1. No live calls to Anthropic, Google or OpenAI; counters, summarizers and bridges are tested with fakes (mem0 and LLMLingua fakes follow signatures read from their source).
2. OpenAI caching numbers come from a third-party page.
3. Only Linux x86_64 built; the CI workflow for macOS/Windows/aarch64 is unrun; no LICENSE file yet (MIT placeholder).
4. Anthropic thinking blocks and Gemini thought signatures are not stored.
5. Not built: relevance ranking, explicit Gemini cache creation, "why was this fact missing?" diagnosis.

## 9. Next steps
1. One real request per provider with your keys; compare `check(view, client)` with usage.
2. Run the release workflow; add a LICENSE.
3. Try `calibrate()` on your real content and note the ratio.

## Sources
[Anthropic token counting](https://platform.claude.com/docs/en/build-with-claude/token-counting) · [context windows](https://platform.claude.com/docs/en/build-with-claude/context-windows) · [prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) · [context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing) · [Gemini tokens](https://ai.google.dev/gemini-api/docs/tokens) · [Gemini caching](https://ai.google.dev/gemini-api/docs/caching) · [OpenAI caching (third-party description)](https://docs.digitalocean.com/products/inference/how-to/use-prompt-caching/) · [OpenAI compact](https://developers.openai.com/api/reference/cli/resources/responses/methods/compact/index.md) · [xAI compaction](https://docs.x.ai/developers/advanced-api-usage/context-compaction) · [LangGraph memory](https://docs.langchain.com/oss/python/langgraph/add-memory) · [Lost in the Middle](https://arxiv.org/pdf/2307.03172) · PyPI metadata for each package named above.
