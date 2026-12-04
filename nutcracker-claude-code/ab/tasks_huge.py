"""HUGE suite: commands whose output is over 1 MiB (the engine's per-entry limit).

Added for plugin 0.7.0. Before 0.6.2 the plugin failed to store such output and silently passed it through, so
Claude Code showed only its 2 KB preview. Answers sit in the middle, so neither the head nor the tail contains them.
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path

from ab.tasks import Task, _py, _w, sealed

COMMON_NOTE = ""  # prompts get ab.tasks.COMMON appended by prompt_for()


# ---------------------------------------------------------------- H1: one failing request in a ~3 MB log
def _h1_setup(root: Path, seed: int) -> dict:
    rnd = random.Random(seed)
    ups = ["inventory", "pricing", "payments", "shipping", "tax", "search", "auth"]
    culprit, n = rnd.choice(ups), 36000
    at = rnd.randrange(n // 3, 2 * n // 3)
    rid = "req-%08x" % rnd.getrandbits(32)
    _w(root, "tools/fetch_logs.py", f"""
        import random
        rnd = random.Random({seed})
        ups = {ups!r}
        for i in range({n}):
            ts = f"2026-11-17T{{i//3600%24:02d}}:{{i//60%60:02d}}:{{i%60:02d}}.{{rnd.randrange(1000):03d}}Z"
            r = "req-%08x" % rnd.getrandbits(32)
            node = f"node-{{rnd.randrange(40):02d}}.eu-west-1.internal"
            if i == {at}:
                print(f"{{ts}} INFO  checkout {{node}} req={rid} start cart_items=4 user_tier=gold")
                print(f"{{ts}} DEBUG checkout {{node}} req={rid} upstream={culprit} call latency_ms=30001 result=timeout")
                print(f"{{ts}} INFO  checkout {{node}} req={rid} status=500 duration_ms=30061")
                continue
            u, kind = rnd.choice(ups), rnd.random()
            if kind < 0.07:
                print(f"{{ts}} WARN  checkout {{node}} req={{r}} upstream={{u}} slow latency_ms={{rnd.randrange(800, 2900)}} (retrying)")
            elif kind < 0.11:
                print(f"{{ts}} INFO  checkout {{node}} req={{r}} status={{rnd.choice([400, 404, 409, 422])}} duration_ms={{rnd.randrange(5, 90)}}")
            else:
                print(f"{{ts}} INFO  checkout {{node}} req={{r}} status=200 duration_ms={{rnd.randrange(20, 400)}} bytes={{rnd.randrange(200, 90000)}}")
        """)
    return {"request_id": rid, "upstream": culprit}


H1_PROMPT = (
    "Run `python tools/fetch_logs.py` to get today's checkout service logs. Exactly one request failed with HTTP 500. "
    "Find its request id and the upstream service that caused it. Write them to answer.json as "
    '{"request_id": "...", "upstream": "..."}.'
)


def _h1_check(root: Path, exp: dict) -> tuple[bool, str]:
    try:
        got = json.loads((root / "answer.json").read_text())
    except Exception as e:
        return False, f"answer.json missing or invalid: {e}"
    ok = str(got.get("request_id", "")).strip() == exp["request_id"] and str(got.get("upstream", "")).strip().lower() == exp["upstream"]
    return ok, "correct" if ok else f"got {got}, expected {exp}"


def _h1_solve(root: Path) -> None:
    out = _py(root, "tools/fetch_logs.py").stdout
    rid = re.search(r"req=(\S+) status=500", out).group(1)
    up = re.search(rf"req={rid} upstream=(\S+)", out).group(1)
    (root / "answer.json").write_text(json.dumps({"request_id": rid, "upstream": up}))


# ---------------------------------------------------------------- H2: one bad record in a ~2 MB JSON export
def _h2_setup(root: Path, seed: int) -> dict:
    rnd = random.Random(seed)
    n = 9000
    bad = rnd.randrange(n // 3, 2 * n // 3)
    _w(root, "tools/export_inventory.py", f"""
        import json, random
        rnd = random.Random({seed})
        wh = ["AMS1", "FRA2", "DUB1", "WAW3", "MAD1", "MIL2"]
        items = []
        for i in range({n}):
            items.append({{
                "sku": f"SKU-{{rnd.getrandbits(40):010x}}",
                "name": f"Item {{i}} " + rnd.choice(["bolt", "panel", "cable", "valve", "sensor", "bracket"]),
                "warehouse": rnd.choice(wh),
                "stock": rnd.randrange(0, 5000),
                "reserved": rnd.randrange(0, 50),
                "discontinued": rnd.random() < 0.06,
                "price_eur": round(rnd.uniform(0.5, 900), 2),
                "updated_at": f"2026-11-{{rnd.randrange(1, 18):02d}}T{{rnd.randrange(24):02d}}:00:00Z",
            }})
        items[{bad}]["stock"] = -{rnd.randrange(3, 400)}
        print(json.dumps({{"export": "inventory", "count": len(items), "items": items}}, indent=2))
        """)
    return {}


H2_PROMPT = (
    "Run `python tools/export_inventory.py` (the full inventory export). Exactly one item has a negative stock value. "
    "Write its sku to answer.txt, and write the number of items with \"discontinued\": true to count.txt."
)


def _h2_expected(root: Path) -> tuple[str, int]:
    data = json.loads(_py(root, "tools/export_inventory.py").stdout)
    sku = next(i["sku"] for i in data["items"] if i["stock"] < 0)
    return sku, sum(1 for i in data["items"] if i["discontinued"])


def _h2_check(root: Path, secret: dict) -> tuple[bool, str]:
    sku, count = _h2_expected(root)
    try:
        got_sku = (root / "answer.txt").read_text().strip()
        got_count = int((root / "count.txt").read_text().strip())
    except Exception as e:
        return False, f"answer.txt/count.txt missing or invalid: {e}"
    ok = got_sku == sku and got_count == count
    return ok, "correct" if ok else f"got ({got_sku}, {got_count}), expected ({sku}, {count})"


def _h2_solve(root: Path) -> None:
    sku, count = _h2_expected(root)
    (root / "answer.txt").write_text(sku)
    (root / "count.txt").write_text(str(count))


HUGE_TASKS: dict[str, Task] = {
    "huge_incident": Task("huge_incident", H1_PROMPT, sealed(_h1_setup, "tools/fetch_logs.py"), _h1_check, _h1_solve, True, ("tools/fetch_logs.py",)),
    "huge_inventory": Task("huge_inventory", H2_PROMPT, sealed(_h2_setup, "tools/export_inventory.py"), _h2_check, _h2_solve, True, ("tools/export_inventory.py",)),
}
