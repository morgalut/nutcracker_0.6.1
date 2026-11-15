"""NutBench task generator: deterministic, seeded agent sessions with planted facts and known answers.

A *task* is a session script (user turns, tool calls/results, retrieved documents) plus *questions*. Each question has
the expected answer, the id-free "evidence" marker (the text that proves it), and several phrasings of different
lexical distance from the stored text, because a real model rarely repeats stored words exactly:

    L0 exact     the sentence as it was stored
    L1 shared    shares the identifier and a couple of content words      ("what is the deploy token for svc-billing-7")
    L2 paraphrase shares the identifier and one stem                       ("svc-billing-7 deployment credentials")
    L3 mismatch  shares neither the identifier nor its words, only a nickname (honest hard case)  ("secret to ship the invoicing thing")
    L4 hop       the question names something that is only in the CALL's arguments, the answer is in the RESULT
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass, field

SERVICES = ["billing", "auth", "search", "ledger", "mailer", "render", "gateway", "inventory", "report", "sync", "cache", "audit"]
NICK = {"billing": "invoicing", "auth": "login", "search": "lookup", "ledger": "bookkeeping", "mailer": "outbox", "render": "painter", "gateway": "front door", "inventory": "stock", "report": "analytics", "sync": "replicator", "cache": "memoizer", "audit": "compliance"}
ATTRS = [
    # (attribute, stored phrasings, L1 question, L2 question, L3 question)
    ("deploy token", ["IMPORTANT: deploy token for {e} is {v}", "{e} deployment key = {v}", "note: the release credential of {e} is {v}"],
     "what is the deploy token for {e}", "{e} deployment credentials", "secret needed to ship the {s} thing"),
    ("port", ["{e} listens on port {v}", "config: {e}.port={v}", "the {e} server was bound to :{v}"],
     "which port does {e} listen on", "{e} network port number", "where do I reach the {s} service"),
    ("owner", ["owner of {e} is {v}", "{e} is maintained by {v}", "on-call contact for {e}: {v}"],
     "who owns {e}", "{e} maintainer on call", "who do I page for {s}"),
    ("region", ["{e} runs in region {v}", "deployed {e} to {v}", "region for {e}: {v}"],
     "which region does {e} run in", "{e} deployed region", "where does {s} live geographically"),
]
NOISE = [
    "============================= test session starts =============================\n{n} passed, {m} warnings in {t}.{k}s\n",
    "$ grep -rn 'handler' src/ | head\nsrc/app/handler_{n}.py:{m}: def handle_{k}(request):\nsrc/app/util_{n}.py:{m}: # TODO handle retries\n",
    "{{\"status\": \"ok\", \"items\": [{{\"id\": {n}, \"name\": \"item-{m}\", \"price_eur\": {k}.{t}}}], \"next\": null}}\n",
    "Traceback (most recent call last):\n  File \"/srv/app/main.py\", line {m}, in run\n    result = step_{k}(ctx)\nValueError: unexpected value {n}\n",
    "diff --git a/src/mod_{n}.py b/src/mod_{n}.py\n@@ -{m},7 +{m},9 @@ def update_{k}():\n-    return old({t})\n+    return new({t})\n",
    "Reading package lists... Done\nBuilding dependency tree... Done\n0 upgraded, {n} newly installed, 0 to remove and {m} not upgraded.\n",
]
CODE = "def f_{i}(x):\n    # compute value {i}\n    total = 0\n    for item in x:\n        total += item * {i}\n    return total\n\n"


@dataclass
class Question:
    text: dict                     # level -> question wording
    answer: str                    # exact value that must appear in what the agent saw
    kind: str                      # family name
    entity: str = ""
    evidence_entry: int = 0        # 1-based entry id holding the answer (filled by the builder)
    wrong_values: list = field(default_factory=list)  # distractor values that must NOT be the final answer


@dataclass
class Step:
    role: str                      # user | tool | doc | correct | system
    text: str = ""
    tool: str = ""
    args: str = "{}"
    target: int = 0                # for 'correct': step index to correct


@dataclass
class Task:
    name: str
    family: str
    steps: list
    questions: list
    budget: int                    # token budget given to the context manager
    window: int = 200_000          # provider window for the "full history" baseline
    rules: list = field(default_factory=list)


def _val(r, kind):
    if kind == "port":
        return str(r.randint(1024, 65000))
    if kind == "owner":
        return r.choice(["maria", "dmitri", "yuki", "olu", "sven", "priya", "noam"]) + "." + r.choice(["k", "z", "t", "b"]) + str(r.randint(10, 99))
    if kind == "region":
        return r.choice(["eu-west", "us-east", "ap-south", "me-central"]) + "-" + str(r.randint(1, 4))
    return f"{r.randint(1000, 9999)}-{r.choice('QXZWK')}{r.randint(10, 99)}"


def _noise(r, i):
    t = r.choice(NOISE).format(n=r.randint(1, 999), m=r.randint(1, 99), k=r.randint(1, 99), t=r.randint(1, 9))
    body = "".join(CODE.format(i=i * 7 + j) for j in range(r.randint(2, 40)))
    return t + body


def _filler_steps(r, n, start=0):
    out = []
    for i in range(n):
        tool = r.choice(["bash", "read_file", "grep", "run_tests"])
        out.append(Step("tool", _noise(r, start + i), tool, json.dumps({"command": f"{tool} target_{start + i}"})))
    return out


def _fact(r, ent, attr_idx, used_vals):
    attr, phr, q1, q2, q3 = ATTRS[attr_idx]
    key = attr.split()[-1] if attr != "deploy token" else "deploy"
    while True:
        v = _val(r, attr if attr != "deploy token" else "token")
        if v not in used_vals:
            used_vals.add(v)
            break
    svc = ent.split("-")[1]
    stored = r.choice(phr).format(e=ent, v=v)
    q = {"L0": stored.replace(v, "").strip(), "L1": q1.format(e=ent, s=svc), "L2": q2.format(e=ent, s=svc), "L3": q3.format(e=ent, s=NICK[svc])}
    return stored, v, q


def make_task(family: str, seed: int, size: str = "medium") -> Task:
    r = random.Random(f"{family}-{seed}-{size}")
    n_fill = {"small": 30, "medium": 120, "large": 400}[size]
    budget = {"small": 3_000, "medium": 12_000, "large": 30_000}[size]
    used: set = set()
    ents = [f"svc-{r.choice(SERVICES)}-{r.randint(1, 99)}" for _ in range(14)]
    ents = list(dict.fromkeys(ents))
    steps: list = [Step("user", "Always report money in EUR, never USD."), Step("user", "Never touch the /prod directory.")]
    rules = ["Always report money in EUR, never USD.", "Never touch the /prod directory."]
    qs: list = []
    fill = _filler_steps(r, n_fill)

    def put_in_tool(stored, pos):
        s = fill[pos]
        fill[pos] = Step("tool", s.text + "\n" + stored + "\n", s.tool, s.args)

    if family == "recall_user":
        for k in range(3):
            stored, v, q = _fact(r, ents[k], k % len(ATTRS), used)
            steps.append(Step("user", f"FYI: {stored}"))
            qs.append(Question(q, v, family, ents[k]))
        steps += fill
    elif family == "recall_tool":
        for k in range(4):
            stored, v, q = _fact(r, ents[k], k % len(ATTRS), used)
            put_in_tool(stored, r.randint(0, max(0, n_fill // 2)))
            qs.append(Question(q, v, family, ents[k]))
        steps += fill
    elif family == "recall_doc":
        for k in range(3):
            stored, v, q = _fact(r, ents[k], k % len(ATTRS), used)
            doc = f"# Runbook {k}\n" + "".join(f"Section {j}: general guidance about operations, escalation and rollback number {j}.\n" for j in range(20)) + stored + "\n"
            steps.append(Step("doc", doc))
            qs.append(Question(q, v, family, ents[k]))
        steps += fill
    elif family == "distractors":
        # the SAME attribute for many similar entities: the question must pick the right one
        attr_idx = r.randrange(len(ATTRS))
        for k in range(10):
            stored, v, q = _fact(r, ents[k], attr_idx, used)
            put_in_tool(stored, r.randint(0, n_fill - 1))
            if k < 3:
                qs.append(Question(q, v, family, ents[k], wrong_values=[]))
        steps += fill
    elif family == "correction":
        stored, v, q = _fact(r, ents[0], 0, used)
        steps.append(Step("user", f"FYI: {stored}"))
        orig = len(steps) - 1
        _, v2, _ = _fact(r, ents[0], 0, used)
        steps += fill[: n_fill // 2]
        steps.append(Step("correct", f"FYI: {stored.replace(v, v2)}", target=orig))
        steps += fill[n_fill // 2 :]
        qs.append(Question(q, v2, family, ents[0], wrong_values=[v]))
    elif family == "overflow":
        # many required facts, budget too small to show them all
        for k in range(10):
            stored, v, q = _fact(r, ents[k], k % len(ATTRS), used)
            put_in_tool(stored, r.randint(0, n_fill - 1))
            qs.append(Question(q, v, family, ents[k]))
        steps += fill
        budget = max(1_500, budget // 4)
    elif family == "hop":
        for k in range(4):
            ticket = f"T-{r.randint(100, 999)}"
            rows = str(r.randint(10_000, 99_999))
            steps.append(Step("tool", f"migration finished, {rows} rows migrated, 0 errors\n" + _noise(r, k), "run_migration", json.dumps({"command": f"migrate --ticket {ticket}"})))
            q = {lv: f"how many rows did the migration for ticket {ticket} report" for lv in ("L0", "L1", "L2", "L4")}
            q["L3"] = "how many records were moved by that data move"
            qs.append(Question(q, rows, family, ticket))
        steps += fill
    elif family == "scale":
        stored, v, q = _fact(r, ents[0], 0, used)
        put_in_tool(stored, n_fill // 3)
        qs.append(Question(q, v, family, ents[0]))
        steps += fill
        budget = 30_000
    else:
        raise ValueError(family)
    return Task(f"{family}-{size}-{seed}", family, steps, qs, budget, rules=rules)


FAMILIES = ["recall_user", "recall_tool", "recall_doc", "distractors", "correction", "overflow", "hop"]


def all_tasks(seeds: int = 4, sizes=("small", "medium", "large")):
    for fam in FAMILIES:
        for size in sizes:
            for s in range(seeds):
                yield make_task(fam, s, size)
