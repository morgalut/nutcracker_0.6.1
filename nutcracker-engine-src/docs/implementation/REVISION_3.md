# Revision 3 — libraries, provider adapters, Rust/Python split (2026-10-27)

## Verification (Linux x86_64; cargo 1.97; maturin 1.15)

| Check | Result |
|---|---|
| `cargo fmt --all -- --check` | pass |
| `cargo clippy --workspace --all-targets -- -D warnings` | pass |
| `cargo test --workspace` | **150 passed** (144 + 6 new), 0 failed |
| `cargo test -p context-manager --no-default-features` | 42 passed (tokenizer test is feature-gated) |
| Wheel `contextkeep-0.1.0-cp39-abi3-manylinux_2_34_x86_64.whl` | 4.9 MB (was 0.68 MB; the cost of embedding OpenAI vocabularies) |
| `pytest python/tests` in clean venvs | Py 3.12 and 3.13 with all SDKs installed: **45 passed, 0 skipped**. Py 3.9, 3.10, 3.11 without SDKs: 40 passed, 5 skipped each (SDK-dependent tests skip by design) |
| Provider shapes validated against SDK types | Anthropic (`ContentBlockParam`, `TextBlockParam`), OpenAI (`ChatCompletionMessageParam`), Google (`types.Content/Part`). Each validator was shown to **reject** wrong shapes |
| LangChain bridge round trip | passes with `langchain-core` 1.7.0 |
| Throughput | Built-in counter 5.2 M tokens/s; add ≈20 µs/entry; `build()` over 10k entries ≈0.2 s, over 100k ≈1.2 s |

## Defects found in my own work this revision
| Found by | Issue | Fix |
|---|---|---|
| Review of the test | The first Anthropic SDK check accepted obviously invalid input (the SDK's content fields are lazy iterables, so pydantic never looked inside) — it had no power | Validate each block with `ContentBlockParam`; test asserts wrong shapes are rejected |
| Test | `counters.builtin` leaked a raw `CoreError` for an unknown encoding | Translated to `InvalidPolicyError` |
| Clippy/deprecation | `get_bpe_from_model` deprecated | `bpe_for_model` |

## Not verified / limits
1. No call was made to the live Anthropic, OpenAI or Google APIs (no keys, restricted network). Request shapes are checked against SDK types, not accepted-by-server.
2. `counters.anthropic`/`gemini` and `providers.*_count` are tested with fakes only.
3. Counts for non-OpenAI models from `tokenizer=` are approximations; Anthropic states newer Claude tokenizers give ~30% more tokens.
4. OpenAI prompt-caching numbers come from a third-party page; OpenAI's page was not reachable.
5. mem0, Letta, LangMem, LLMLingua, LlamaIndex were assessed from PyPI metadata only, not executed.
6. Thinking blocks / thought signatures are not stored (see providers docs).
7. Wheel size grew about 7×; build the feature off (`--no-default-features`) for a small wheel.
8. Only Linux x86_64 built; CI for other platforms still unrun. License file still missing (placeholder MIT in metadata).
