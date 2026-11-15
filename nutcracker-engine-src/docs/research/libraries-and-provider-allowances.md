# Libraries and provider allowances (researched 2026-10-27)

Everything marked **[verified]** was read from a primary source or measured in this session.
**[secondary]** means a third-party page describing the vendor. **[not run]** means I did not execute it.

## 1. Python libraries for context work

Package facts come from PyPI metadata downloaded in this session (version, license, declared dependencies).

| Library (version) | What it is for | Weight [verified] | Decision |
|---|---|---|---|
| `tiktoken` 0.14.0 (MIT) | Exact OpenAI token counts | 2 deps; **downloads its vocabulary at first use** (failed offline here) | Optional (`counters.tiktoken_package`). The built-in Rust counter gives the same OpenAI counts offline, so it is the default |
| `tokenizers` 0.23.3 (Apache-2.0) | Hugging Face tokenizers (Llama, Mistral, etc.), from a local `tokenizer.json` | 1 dep | Optional adapter `counters.huggingface`; tested with a locally built tokenizer |
| `anthropic` 2.3.0 (Apache-2.0) | Claude API: `messages.count_tokens`, caching, context editing | 8 deps | Optional: `counters.anthropic`, `providers.anthropic_count`; request shape validated against its types. Live calls **[not run]** |
| `openai` 3.39.0 (Apache-2.0) | OpenAI API | 6 deps | Optional: request shape validated against `ChatCompletionMessageParam` |
| `google-genai` 2.33.0 (Apache-2.0) | Gemini API: `count_tokens`, caching, usage | 10 deps | Optional: `counters.gemini`, `providers.gemini_count`; shape validated against `types.Content`. Live calls **[not run]** |
| `langchain-core` 1.7.0 (MIT) | Message classes used across LangChain/LangGraph | 10 deps | Optional bridge `integrations.langchain` (add/convert messages); tested |
| `langmem` 0.0.30 (MIT) | Long-term memory utilities on LangGraph | needs `langgraph`, `langchain*` | **Not integrated.** Different layer (a memory store the agent writes to). Compatible by design: store its output as entries |
| `mem0ai` 2.2.1 (Apache-2.0) | Long-term agent memory | needs `qdrant-client`, `sqlalchemy`, `openai`, `posthog` | **Not integrated.** Same reason; also brings a vector DB and telemetry client |
| `letta` 0.34.12 (Apache-2.0) | Stateful agents with tiered memory | PyPI summary: "Letta Code: stateful agents in your terminal" | **Not integrated.** An agent runtime, not a library to embed |
| `llmlingua` 0.2.2 (MIT) | Learned prompt compression | needs `torch`, `transformers`, `accelerate`, `nltk` | **Not integrated** (pulls in `torch` and model downloads). Usable *with* us: feed its compressed text to `compact(ids, text)`. **[not run]** |
| `llama-index-core` 0.14.25 (MIT) | RAG and memory framework | 29 deps | **Not integrated.** Framework-sized. Its retrieved chunks can be added with `document()` |
| `semantic-kernel` 1.45.0 (MIT) | Microsoft agent SDK | 25 deps incl. Azure SDKs | **Not integrated** |
| `mistral-common` 1.12.0 (Apache-2.0) | Mistral tokenizers/request validation | 11 deps | Not integrated; its tokenizers could be wrapped as a counter callable |

For the memory/compression projects I read only the PyPI summary and dependency list, not their code. The
decisions are based on weight and layer, not on a test of their quality.

**Rule applied:** the core must install with zero Python dependencies. Anything that needs a network, a model
download, a vector database or a framework is an optional bridge, never a requirement.

## 2. Rust crates

| Crate | Used for | Evidence |
|---|---|---|
| `tiktoken-rs` 0.12.1 | Exact OpenAI token counts, offline (vocabularies embedded) | Loaded in ~190 ms once; 10,001 tokens counted in 2.8 ms in a scratch benchmark; 5.2 M tokens/s through Python in the wheel. Adds ~4 MB to the wheel (680 KB → 4.9 MB). Optional cargo feature `openai-tokenizers`, on by default |
| `flate2` 1.x (`rust_backend`) | DEFLATE ratio to flag repetitive text | Pure Rust backend; used for a warning only |
| `sha2` (already) | Frozen digest profile for content and views | M1 |
| `pyo3` 0.30 / `maturin` | Python binding | Rev 2 |
| considered, not added: `blake3`, `simhash`/`minhash` crates, `rayon`, `regex` | Faster/fuzzy hashing, parallelism, pattern redaction | Not needed at measured scale (100k entries build in ~1.1 s); fuzzy dedupe and regex "scrubbers" give false assurance (see §4) |

## 3. What each provider gives you for context management

### Anthropic (Claude)
| Capability | Details | Status |
|---|---|---|
| Window | 1M tokens default on current models (Opus 5.5, Sonnet 5.5, Haiku 5.5, Fable/Mythos 5.x); 200k on older; max output 128k [verified: [context windows](https://platform.claude.com/docs/en/build-with-claude/context-windows)] | `max_input_tokens` is yours to set |
| Token counting | `messages.count_tokens`: free, separate rate limits (5,000 / 10,000 / 20,000 RPM by tier); supports system, messages, client tools, images, PDFs; **not** server tools or MCP; results are estimates; models from Claude 4.7 on use a tokenizer that yields ~30% more tokens [verified: [token counting](https://platform.claude.com/docs/en/build-with-claude/token-counting)] | `providers.anthropic_count`; `counters.anthropic`; `scale=` for approximations |
| Prompt caching | `cache_control: {"type":"ephemeral"}`; ≤4 explicit breakpoints; 5 min default TTL, 1 h option; minimum 512 tokens (5.x models) up to 4,096 (Opus 4.5/4.6, Haiku 4.5); write 1.25× (5 min) / 2× (1 h), read 0.1× (0.05× Opus/Sonnet 5.5, 0.025× Fable/Mythos 5.1); order tools → system → messages; look-back 20 blocks; per-request timestamps before a breakpoint defeat the cache [verified: [prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)] | `to_anthropic(cache=True)` places breakpoints only when a stable prefix exists; sticky clearing keeps it stable |
| Context editing | Server-side tool-result clearing and thinking-block clearing | We implement the same knobs client-side, losslessly |
| Compaction | Server-side summary, beta, Claude 4.6+ | `compact()` (you supply the text); originals kept |
| Memory tool | Files outside the window | Not built; `exclude_tools` protects its results |
| Thinking | Thinking blocks must be returned **unmodified** with tool results | **Not stored by us.** Splice them in yourself |
| Overflow | 400 "prompt too long" if input alone exceeds the window | `BudgetExceededError` before you send |

### Google (Gemini)
| Capability | Details | Status |
|---|---|---|
| Window | 1,048,576 tokens (Gemini 4, 3, 2.5); output cap 65,536 [verified: [tokens](https://ai.google.dev/gemini-api/docs/tokens)] | set `max_input_tokens` |
| Token counting | `client.models.count_tokens`; `usage` reports input/output/thinking/cached/tool-use; images 258 tokens up to 384 px then 768-px tiles; video ≈263 tokens/s; audio ≈32 tokens/s | `counters.gemini`, `providers.gemini_count`. Media is not modeled by the engine: pass `tokens=` for media parts |
| Caching | Implicit by default for 2.5+; minimum 2,048 (2.5) / 4,096 (3.x, 4) tokens; cached count in `usage.total_cached_tokens`; explicit caches only on Gemini 3/2.5 via `generateContent`, not in the Interactions API or Gemini 4 Argon+; on Gemini 4+, the whole previous request is cached only if the new request adds ≥2,050 tokens [verified: [caching](https://ai.google.dev/gemini-api/docs/caching)] | Stable-prefix discipline; `reused_prefix_*` in the report. No explicit-cache creation yet |
| Strength to use | Largest media support and a 1M window | Use the window, still budget: recall degrades with length ([context rot](https://platform.claude.com/docs/en/build-with-claude/context-windows), [Lost in the Middle](https://arxiv.org/pdf/2307.03172)) |

### OpenAI
| Capability | Details | Status |
|---|---|---|
| Caching | Automatic for prompts of 1,024+ tokens; best-effort exact-prefix match; `prompt_cache_retention` `in_memory` or `24h` **[secondary: [DigitalOcean docs](https://docs.digitalocean.com/products/inference/how-to/use-prompt-caching/)]**. OpenAI's own page could not be fetched in this session | `to_openai` keeps the prefix stable |
| Compaction | Server-side; returns an opaque, encrypted item replacing earlier turns [verified earlier: [compact endpoint](https://developers.openai.com/api/reference/cli/resources/responses/methods/compact/index.md)] | Ours is readable and reversible. An opaque item can be stored as an entry |
| Tokenizer | `tiktoken` encodings `o200k_base`, `cl100k_base` | `counters.builtin` (exact, offline) |

### Others
xAI also offers opaque server-side compaction ([docs](https://docs.x.ai/developers/advanced-api-usage/context-compaction)). LangGraph provides trim/summarize/checkpoint patterns ([docs](https://docs.langchain.com/oss/python/langgraph/add-memory)).

## 4. Ideas in the supplied notes that were not adopted, and why

The first attached note proposes salience `S = H(X)·e^(−λt)·priority` with character-level Shannon entropy.
Measured here (bits per character): random base64 blob **5.54**, an injected payload **5.49**, a real key fact
**4.24**, a system prompt **4.18**, a repetitive log **3.59**. Ranking by entropy would put junk and an attack
above the facts the application needs. Entropy is kept out of ranking; compressibility is used only as a
warning (`repetitive`). Other points:

| Proposal | Problem | What we do instead |
|---|---|---|
| `fit_to_budget` adds `Critical` items even when over budget | Silently exceeds the window | Required overflow raises `BudgetExceededError` |
| Items not selected are simply gone | Information loss | Every excluded entry is stored, listed with a reason, and restorable |
| Time decay uses wall-clock time | Same input gives a different prompt later; breaks cache prefixes | Ordering depends only on importance and position; builds are deterministic (tested) |
| Tokens = whitespace-separated words | Inaccurate, especially for code and non-English text | Exact tokenizer or flagged estimate |
| Regex redaction of `ground_truth =` as injection defense | Easily bypassed; false assurance | Trust levels, wrapping, quarantine and taint propagation |
| Crate/wheel name `context-engine`, `pyo3 0.21` | Name is taken on PyPI; old API | `nutcracker-ai`, pyo3 0.30 |

The second note (roadmap zip) contributes goals this project already follows (immutable history, no silent
loss, privacy-safe traces) and a diagnosis idea ("why was this fact missing?") that is **not built**; the
per-entry exclusion reasons in `view.excluded` are its first step. It also says it could not verify "Entropy";
this work treated that word as Anthropic (per your earlier instruction) and used Anthropic's published documentation.
