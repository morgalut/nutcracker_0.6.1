"""Generate a LongMemEval-format set offline (same JSON schema as longmemeval_s_cleaned.json), with the paper's
question types: single-session-user, knowledge-update, temporal-reasoning, multi-session, and *_abs abstention.

It is NOT LongMemEval: templates are ours, sessions are short synthetic chats. It exists so the harness and the
library can be measured without network access. Each evidence turn carries `has_answer: true` (as in the real data)
and, for the simulated-extractor arm only, `_facts` (what a fact extractor would write) and `_version` (the attribute).
"""
from __future__ import annotations
import datetime as dt
import json
import random
import sys

FILLER_TOPICS = [
    ("cooking", ["How long should I roast vegetables at 220C?", "Roast them 25-35 minutes, turning once.",
                 "Any tips for a crispier finish?", "Dry them well and do not crowd the tray."]),
    ("travel", ["What should I pack for a weekend in the mountains?", "Layers, a rain jacket and good shoes.",
                "Is it worth visiting the museum there?", "Yes, the local museum has a great collection."]),
    ("coding", ["Why does my Python loop run slowly?", "Avoid repeated list concatenation; use a list and join.",
                "Should I use a dictionary for lookups?", "Yes, dictionary lookups are constant time on average."]),
    ("fitness", ["How many times a week should I run?", "Three to four runs with rest days is a good start.",
                 "My dad wants to start too, any advice?", "Start with walking intervals and build up slowly."]),
    ("music", ["What are good songs to learn on guitar?", "Start with songs that use open chords.",
               "Do you think a piano is easier?", "It depends; piano makes theory easier to see."]),
    ("work", ["How do I write a clear status update?", "Lead with the result, then risks and next steps.",
              "My team meets every Monday, how long should it be?", "Keep it to fifteen minutes with a fixed agenda."]),
    ("home", ["How often should I water a fern?", "Keep the soil lightly moist; check every few days.",
              "The fish tank glass gets cloudy, why?", "Overfeeding or too much light; clean the filter."]),
]

# (attribute, evidence turn template (implicit), question, answer, extractor facts)
IE = [
    ("instrument", "I need a stand that fits my new {v}, the keys are 88 and it is quite heavy.",
     "What digital piano did I buy?", ["Korg B1", "Yamaha P-45", "Roland FP-10"], "user bought a digital piano: {v}"),
    ("commute", "My podcast queue is great for the {v} each way to the office.",
     "How long is my commute to work?", ["45 minutes", "30 minutes", "an hour"], "user commute time is {v}"),
    ("pet", "Bubbles, my {v}, keeps hiding behind the new castle decoration.",
     "What kind of pet is Bubbles?", ["betta fish", "goldfish", "hamster"], "user pet Bubbles is a {v}"),
    ("employer", "Onboarding at {v} took forever, so many security trainings.",
     "Where do I work now?", ["Northwind Bank", "Contoso Labs", "Fabrikam"], "user employer is {v}"),
    ("dog_name", "Walking {v} in the rain was a mess, he rolled in every puddle.",
     "What is my dog's name?", ["Rex", "Milo", "Biscuit"], "user dog is named {v}"),
    ("camera", "Looking for a flash that works with my {v} for indoor shots.",
     "Which camera do I use?", ["Sony A7R IV", "Canon R6", "Nikon Z6"], "user camera is {v}"),
]
KU = [  # changing attribute: old value then new value
    ("home city", "Getting used to the traffic here in {v} after the move.", "Which city do I live in now?",
     ["Haifa", "Tel Aviv", "Jerusalem", "Eilat"], "user lives in {v}"),
    ("gym days", "My gym schedule is {v} now, which fits better with work.", "Which days do I go to the gym?",
     ["Monday and Thursday", "Tuesday and Friday", "weekends"], "user goes to the gym on {v}"),
    ("tank size", "Upgraded the aquarium again, it is a {v} tank now.", "How big is my fish tank?",
     ["10-gallon", "20-gallon", "30-gallon"], "user fish tank size is {v}"),
]
TR = [  # same event type twice at different dates; the question picks one by relative time
    ("museum", "I went to the {v} with my dad today, he loved it.", "Which museum did I visit with my dad {when}?",
     ["science museum", "history museum", "art museum"], "user visited the {v} with dad"),
    ("restaurant", "Had dinner at {v} tonight, the pasta was excellent.", "Which restaurant did I eat at {when}?",
     ["Luigi's", "Roscioli", "Trattoria Sole"], "user ate dinner at {v}"),
]
MS = [  # items accumulated across sessions; question counts them
    ("instruments", "I have been playing my {v} a lot lately.", "How many musical instruments do I currently own?",
     ["Korg B1 piano", "Fender Stratocaster", "Yamaha FG800 guitar", "Pearl drum set"], "user owns a {v}"),
]
ABS = [
    ("How many fish are in my 50-gallon tank?", "fish tank 10-gallon"),
    ("What is my cat's name?", "dog Rex"),
    ("Which violin do I own?", "piano Korg"),
]


def _session(r, topic=None, n=None):
    name, lines = topic or r.choice(FILLER_TOPICS)
    turns = []
    for i in range(n or r.randint(2, 4)):
        q, a = r.sample(range(0, len(lines), 2), 1)[0], None
        turns.append({"role": "user", "content": lines[q] + f" (note {r.randint(1, 999)})"})
        turns.append({"role": "assistant", "content": lines[q + 1] + " " + r.choice(
            ["Let me know if you want more detail.", "Happy to help further.", "Hope that helps!", ""])})
    return turns


def _evidence(r, text, facts, version=None):
    t = [{"role": "user", "content": text, "has_answer": True, "_facts": [facts]}]
    if version:
        t[0]["_version"] = version
    t.append({"role": "assistant", "content": r.choice(["That sounds great.", "Good to know!", "Nice, enjoy it."])})
    return _session(r, n=1) + t + _session(r, n=1)


def make(seed=0, n_per_type=20, haystack=40):
    r = random.Random(seed)
    out = []
    qd = dt.datetime(2024, 6, 1, 12)
    for qtype in ["single-session-user", "knowledge-update", "temporal-reasoning", "multi-session", "abstention"]:
        for k in range(n_per_type):
            dates = sorted(qd - dt.timedelta(days=r.randint(1, 150), hours=r.randint(0, 20)) for _ in range(haystack))
            sessions = [_session(r) for _ in range(haystack)]
            answer_ids, qid = [], f"{qtype[:3]}_{seed}_{k}"
            if qtype == "single-session-user":
                attr, tpl, q, vals, fact = r.choice(IE); v = r.choice(vals)
                i = r.randrange(haystack); sessions[i] = _evidence(r, tpl.format(v=v), fact.format(v=v)); answer_ids = [i]
                ans = v
            elif qtype == "knowledge-update":
                attr, tpl, q, vals, fact = r.choice(KU); old, new = r.sample(vals, 2)
                i, j = sorted(r.sample(range(haystack), 2))
                sessions[i] = _evidence(r, tpl.format(v=old), fact.format(v=old), attr)
                sessions[j] = _evidence(r, tpl.format(v=new), fact.format(v=new), attr)
                answer_ids, ans = [j], new
                out_old = i
                for t in sessions[i]:
                    t.pop("has_answer", None)  # the old value is stale: tracked separately as _stale_session
            elif qtype == "temporal-reasoning":
                attr, tpl, q, vals, fact = r.choice(TR); a, b = r.sample(vals, 2)
                i, j = sorted(r.sample(range(haystack), 2))
                while (dates[j] - dates[i]).days < 20:
                    i, j = sorted(r.sample(range(haystack), 2))
                target = r.choice([i, j])
                weeks = max(1, round((qd - dates[target]).days / 7))
                q = q.format(when=f"{weeks} weeks ago" if weeks > 1 else "last week")
                sessions[i] = _evidence(r, tpl.format(v=a), fact.format(v=a))
                sessions[j] = _evidence(r, tpl.format(v=b), fact.format(v=b))
                answer_ids, ans = [target], (a if target == i else b)
                for t in sessions[j if target == i else i]:
                    t.pop("has_answer", None)  # the other event is a distractor, not evidence
            elif qtype == "multi-session":
                attr, tpl, q, vals, fact = r.choice(MS); items = r.sample(vals, 3)
                idx = sorted(r.sample(range(haystack), 3))
                for i, v in zip(idx, items):
                    sessions[i] = _evidence(r, tpl.format(v=v), fact.format(v=v))
                answer_ids, ans = idx, str(len(items))
            else:
                q, near = r.choice(ABS)
                i = r.randrange(haystack)
                sessions[i] = _evidence(r, f"Quick update on my {near}, all good.", f"user mentions {near}")
                for t in sessions[i]:
                    t.pop("has_answer", None)
                answer_ids, ans, qid = [], "The information is not in the history.", qid + "_abs"
            rec = {"question_id": qid, "question_type": qtype, "question": q, "answer": ans,
                   "question_date": qd.strftime("%Y/%m/%d (%a) %H:%M"),
                   "haystack_session_ids": [f"s{seed}_{k}_{x}" for x in range(haystack)],
                   "haystack_dates": [d.strftime("%Y/%m/%d (%a) %H:%M") for d in dates],
                   "haystack_sessions": sessions,
                   "answer_session_ids": [f"s{seed}_{k}_{x}" for x in answer_ids]}
            if qtype == "knowledge-update":
                rec["_stale_session"] = out_old
            out.append(rec)
    return out


if __name__ == "__main__":
    data = make(int(sys.argv[2]) if len(sys.argv) > 2 else 0, int(sys.argv[3]) if len(sys.argv) > 3 else 20)
    json.dump(data, open(sys.argv[1], "w"))
    print(len(data), "questions")
