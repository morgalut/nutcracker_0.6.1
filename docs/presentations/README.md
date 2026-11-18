# Presentations

One deck per release, kept next to the code so every slide can be traced to data.

```
docs/presentations/
  TEMPLATE.md              start here: copy into a release folder
  plugin-v0.7.0/deck.md    proof of concept + feasibility (this release)
  <tag>/deck.md            one folder per release tag (tools/bump_version.py creates it)
```

## Rules

1. **Numbers come from `docs/evidence/EVIDENCE.md` only**, never typed from memory. Each number slide names its run
   directory (for example `v05_sonnet_merged`) so a reader can open the raw `results.jsonl`.
2. **Say what failed.** Every deck has a "what did not work" slide; inconclusive and negative results stay in.
3. **Name the sample.** n, model, and Claude Code version on every result slide; synthetic tasks are called synthetic.
4. One idea per slide, at most ~6 lines.

## Format and export

Decks are [Marp](https://marp.app) Markdown: readable on GitHub as plain Markdown, and exportable without editing:

```bash
npx @marp-team/marp-cli@4.1.2 docs/presentations/plugin-v0.7.0/deck.md -o deck.html   # or .pdf / .pptx
```
