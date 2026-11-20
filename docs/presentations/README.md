# Presentations

One deck per release, kept next to the code so every slide can be traced to data.

```
docs/presentations/
  TEMPLATE.md              start here: copy into a release folder
  plugin-v0.7.0/deck.md    proof of concept + feasibility (this release)
  plugin-v0.7.0/nutcracker-proof-v0.7.0.pdf   evidence PDF with charts + the release's case, generated from raw data
  plugin-v0.7.0/CASE_STUDIES.md               standalone file: product, evidence, 4 real sessions step by step
  plugin-v0.7.0/case-studies-v0.7.0.pdf       the same as a PDF
  <tag>/deck.md            one folder per release tag (tools/bump_version.py creates it)
```

## Rules

1. **Numbers come from `docs/evidence/EVIDENCE.md` only**, never typed from memory. Each number slide names its run
   directory (for example `v05_sonnet_merged`) so a reader can open the raw `results.jsonl`.
2. **Say what failed.** Every deck has a "what did not work" slide; inconclusive and negative results stay in.
3. **Name the sample.** n, model, and Claude Code version on every result slide; synthetic tasks are called synthetic.
4. One idea per slide, at most ~6 lines.
5. **Every presentation has a case**: one real session per arm, step by step, from the stream logs
   (`tools/cases.py`), with a "read with care" note saying how it was chosen and how typical it is.

## Format and export

Decks are [Marp](https://marp.app) Markdown: readable on GitHub as plain Markdown, and exportable without editing:

```bash
npx @marp-team/marp-cli@4.1.2 docs/presentations/plugin-v0.7.0/deck.md -o deck.html   # or .pdf / .pptx
```

## Evidence PDF

```bash
pip install reportlab matplotlib
python tools/make_proof_pdf.py      # -> docs/presentations/plugin-v<version>/nutcracker-proof-v<version>.pdf
```
Every number and chart in it is computed from `nutcracker-claude-code/ab_results/` (same sources as `EVIDENCE.md`),
except the live install check, which records hand-run sessions. Regenerate it after any new run.

## Case studies

```bash
python tools/cases.py         # -> CASE_STUDIES.md + case-studies-v<version>.pdf  (--md: Markdown only)
```
Cases are defined in `tools/cases.py` (run, task, seed, arms) and read every number from the session's stream log.
Pick cases by a rule stated in the case (for example "first seed of the run"), never by the best result.
