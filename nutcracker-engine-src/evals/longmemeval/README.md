# LongMemEval retrieval evaluation for Nutcracker

Measures, without any model calls, whether the evidence turns of each question are in the view Nutcracker builds at a
token budget (turn-level memory recall), plus knowledge-update staleness and the abstention coverage signal.

## Official data
```bash
# download longmemeval_s_cleaned.json from https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned
python evals/longmemeval/run.py longmemeval_s_cleaned.json --budgets 0.02 0.05 0.1 --out lme_s.json
```
Arms without keys run as is. For the key arms, produce keys with a model once and pass the file:
```python
# keys.jsonl rows: {"question_id", "session": i, "turn": j, "keys": [...], "version_key": optional}
from nutcracker_ai import extractors; ex = extractors.openai(OpenAI())   # or extractors.anthropic(Anthropic())
```
```bash
python evals/longmemeval/run.py longmemeval_s_cleaned.json --keys keys.jsonl --out lme_s_keys.json
```
For end-to-end accuracy, give a reader model the view (optionally `reading.evidence_json(view)` + `reading.CHAIN_OF_NOTE`),
write `{"question_id", "hypothesis"}` lines and score them with the official `src/evaluation/evaluate_qa.py`.

## Offline synthetic set (same schema)
```bash
python evals/longmemeval/synth.py synth.json 0 40          # 200 questions, 5 types
python evals/longmemeval/run.py synth.json --keys simulated --recall 0.8 --noise 0.5
```
The synthetic set is ours, not LongMemEval: use it to test mechanisms and regressions, not to report benchmark scores.
