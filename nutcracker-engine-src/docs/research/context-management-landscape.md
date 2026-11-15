# How others manage context, and what we took from it (researched 2026-10-27)

Primary sources were fetched during this work; each claim below names its source. Vendor APIs change,
so re-check before relying on any parameter name. "Used here" says where the idea lives in `nutcracker_ai`.

## Anthropic

| Technique | What it does | Source | Used here |
|---|---|---|---|
| Tool-result clearing | Server-side: when the prompt passes a trigger, the oldest tool results are replaced by a placeholder. Knobs: `trigger`, `keep` (newest N kept), `clear_at_least` (skip if the saving is too small, because clearing invalidates the cached prefix), `exclude_tools`, optional clearing of tool inputs | [Context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing) | `ClearToolResults` has the same four knobs with the same meaning. **Difference:** the original is never lost, the placeholder names the id, and `restore(id)` returns the text |
| Thinking-block clearing | Old reasoning blocks dropped | same | Not applicable: we do not see provider-private reasoning |
| Compaction | Conversation summarized into one block that replaces the history | Context editing / compaction docs | `compact()`. **Difference:** the summary is a *derived, lower-trust* entry linked to its sources, and the sources stay |
| Memory tool | Model reads and writes files outside the window; survives clearing | [Memory tool](https://platform.claude.com/en/docs/agents-and-tools/tool-use/memory-tool) | Not built. `exclude_tools=["memory"]` protects such results from clearing. Planned (external notes store) |
| Prompt caching | Provider caches the prompt *prefix*; a change early in the prompt invalidates everything after it. Cache reads are far cheaper than fresh input | [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) | **Sticky clearing**: once a result is cleared it stays cleared, so the prefix does not change on every turn. `Report.reused_prefix_tokens` shows the stable prefix. `clear_at_least_tokens` avoids cache-busting for small gains |
| Context engineering | Treat context as a finite *attention budget*; keep the smallest set of high-signal tokens; retrieve just in time; take notes outside the window; split work across sub-agents | [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) | Budgeted view; importance and recency priority; everything restorable on demand |

## Google Gemini

| Technique | What it does | Source | Used here |
|---|---|---|---|
| Implicit caching | Automatic: requests that share a prefix get a discount; the response reports cached tokens. Keep stable content at the start, variable content at the end | [Context caching](https://ai.google.dev/gemini-api/docs/caching) | Same prefix-stability goal as above; pinned entries are always first, history is append-ordered, clearing is monotone |
| Explicit caching | Create a named cache for large static content with a TTL; reuse by reference | same | Not built. A `CacheHint` (which leading entries are stable) is a possible future output |
| Long window as strategy | Very large windows let you include more, but cost and latency grow and recall degrades in the middle | same + [Lost in the Middle](https://arxiv.org/pdf/2307.03172) | We still budget. Pinned instructions go first and the newest entries last, the two places models attend to best |

## OpenAI and xAI

| Technique | Source | Takeaway |
|---|---|---|
| Server-side **compaction** returns an *opaque, encrypted* item that replaces earlier turns | [OpenAI compact endpoint](https://developers.openai.com/api/reference/cli/resources/responses/methods/compact/index.md), [xAI context compaction](https://docs.x.ai/developers/advanced-api-usage/context-compaction) | You cannot inspect or audit what was kept. We keep summaries readable, sourced and reversible. An opaque item can still be stored as an entry if a developer wants it |

## LangChain / LangGraph

| Technique | Source | Used here |
|---|---|---|
| Trim by token count, delete messages, summarize and replace, checkpointers for short-term memory, stores for long-term memory | [LangGraph memory](https://docs.langchain.com/oss/python/langgraph/add-memory) | Budget trimming and `compact()`. Their trim and delete are destructive; ours never are. `save()`/`load()` play the checkpointer role |

## Failure modes and the mitigation we chose

Taxonomy from [How to fix your context](https://www.dbreunig.com/2025/06/26/how-to-fix-your-context.html) (Breunig, 2025).

| Failure | Meaning | Mitigation here |
|---|---|---|
| **Poisoning** | A hallucination or injected instruction enters the context and is treated as fact | `quarantine()` removes the entry from every future view. **Taint propagation**: anything `derived_from` it, including summaries, is removed too, and surviving originals come back. Untrusted content is wrapped, cannot close its own wrapper, and can never be pinned or a system prompt |
| **Distraction** | Too much history makes the model repeat the past instead of acting | Budgeted view; old bulky tool output cleared first |
| **Confusion** | Superfluous content steers the answer | Same, plus `importance` to keep key entries longer |
| **Clash** | New information contradicts older entries | `correct()` makes a new revision (old one retrievable); `quarantine()` the stale one |

Mitigation list in the same source: RAG, tool loadout, quarantine, pruning, summarization, offloading. Mapped to `document()` / `restore()`, `quarantine()`, budget trimming and clearing, `compact()`, and "stored but not shown".

## Design conclusions

1. **Lossless by reference.** Every provider technique above either deletes or hides history irreversibly (clearing, compaction, trim). We keep an immutable record and compute a *view*, so no choice is ever final. This is the property that answers "without losing information".
2. **Safety is structural, not advisory.** Trust is a stored attribute with enforced rules, and taint follows derivation. This answers "without context poisoning".
3. **Cache-aware by default.** Monotone clearing, stable ordering and a reported reusable prefix make cost predictable.
4. **Explainable.** `print(view)` lists every entry that was kept, cleared, summarized or left out, and why. Errors have stable codes and never contain content.
5. **Honest about counting.** Token counts are estimates unless the caller supplies a counter; reports say so (`estimate_only`).

## What this does not do

No semantic relevance ranking (importance and recency only), no automatic summarization (you supply the summary, from any model), no provider tokenizer, no external memory store, no multi-process sharing. These are stated limits, not hidden ones.
