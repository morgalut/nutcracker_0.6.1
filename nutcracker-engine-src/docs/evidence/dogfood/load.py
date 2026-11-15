import json, sys, time, collections
import nutcracker_ai as nc
import os
F=os.environ.get("NC_TRANSCRIPT","/tmp/claude-0/exp/snapshot.jsonl")

def blocks_text(c):
    if isinstance(c, str): return c
    out=[]
    for b in c or []:
        if isinstance(b, dict) and b.get("type")=="text": out.append(b.get("text",""))
        elif isinstance(b, str): out.append(b)
    return "\n".join(out)

def rows():
    seen_calls=set(); res=[]; thinking=0
    for line in open(F):
        try: d=json.loads(line)
        except Exception: continue
        t=d.get("type"); m=d.get("message") or {}; c=m.get("content")
        if t=="assistant" and isinstance(c,list):
            for b in c:
                k=b.get("type")
                if k=="text" and b.get("text","").strip():
                    res.append({"role":"assistant","content":b["text"],"_src":"assistant_text"})
                elif k=="tool_use":
                    cid=b["id"]
                    if cid in seen_calls: continue
                    seen_calls.add(cid)
                    res.append({"role":"assistant","kind":"tool_call","tool_name":b["name"],"tool_call_id":cid,"content":json.dumps(b.get("input",{}),ensure_ascii=False),"_src":"tool_call"})
                elif k=="thinking": thinking+=len(b.get("thinking",""))
        elif t=="user":
            if isinstance(c,str):
                if c.strip(): res.append({"role":"user","content":c,"_src":"user"})
            elif isinstance(c,list):
                for b in c:
                    if b.get("type")=="tool_result":
                        txt=blocks_text(b.get("content"))
                        if not txt.strip(): txt="(empty)"
                        res.append({"role":"tool","kind":"tool_result","tool_call_id":b["tool_use_id"],"content":txt,"_src":"tool_result"})
                    elif b.get("type")=="text" and b.get("text","").strip():
                        res.append({"role":"user","content":b["text"],"_src":"user"})
    return res, thinking

if __name__=="__main__":
    r,th=rows(); c=collections.Counter(x["_src"] for x in r)
    chars=collections.Counter()
    for x in r: chars[x["_src"]]+=len(x["content"])
    print(c, dict(chars), "thinking chars not representable:", th)
