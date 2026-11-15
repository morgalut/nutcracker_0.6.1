"""A deterministic stand-in for an embedding model, for tests and the synonym benchmark.

NOT a real embedding model. It maps each word to a concept (using the synonym table the benchmark generator uses:
nicknames, attribute paraphrases) plus a hashed bag of other words. It demonstrates that the plumbing (embedder hook,
chunking, storage, fusion) works and what fusion does to ranking when an embedder knows synonyms; it says nothing
about the quality of any real model.
"""
import hashlib, math, re
from evals.nutbench.tasks import NICK, SERVICES

CONCEPTS = {}
for i, s in enumerate(SERVICES):
    for w in (s, NICK[s]):
        for part in re.findall(r"[a-z]+", w):
            CONCEPTS[part] = f"svc:{s}"
for grp in (("deploy", "deployment", "ship", "release", "credential", "credentials", "token", "key", "secret"), ("port", "listen", "listens", "bound", "reach"),
            ("owner", "owns", "maintained", "maintainer", "contact", "page", "call"), ("region", "deployed", "geographically", "live", "lives", "runs")):
    for w in grp:
        CONCEPTS[w] = "attr:" + grp[0]
DIM = 256


def _slot(key):
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16) % DIM


def embed_one(text):
    v = [0.0] * DIM
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        key = CONCEPTS.get(w)
        v[_slot(key if key else "w:" + w)] += 3.0 if key else 0.3
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def embedder(texts):
    return [embed_one(t) for t in texts]
