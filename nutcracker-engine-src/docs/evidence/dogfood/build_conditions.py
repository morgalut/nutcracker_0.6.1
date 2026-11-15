import sys, os, json, textwrap
sys.path.insert(0,"/tmp/claude-0/dog")
from load import rows
import nutcracker_ai as nc
from nutcracker_ai import ClearToolResults
R,_=rows(); R=R[:711]
for x in R: x.pop("_src",None)
B=30_000
OUT="/tmp/claude-0/exp"
def wrap(s, n=1400):
    out=[]
    for line in s.split("\n"):
        while len(line)>n: out.append(line[:n]); line=line[n:]
        out.append(line)
    return "\n".join(out)
def write(name, blocks):
    os.makedirs(f"{OUT}/{name}",exist_ok=True)
    txt="\n\n".join(blocks)
    open(f"{OUT}/{name}/context.txt","w").write(txt)
    return len(txt)
def hdr(i,role,kind,state): return f"### #{i} {role} {kind}" + (f" [{state}]" if state!="full" else "")
# full session saved for the restore tool
full=nc.NutCracker(50_000_000, model="gpt-4o")
full.add_many([dict(x) for x in R]); full.save(f"{OUT}/session_full.json")
tok=lambda s: nc.estimate_tokens(s)  # placeholder, replaced below
import nutcracker_ai._core as core
def count(s): return core.count_tokens("o200k_base", s)
# C1 naive tail
sel=[]; used=0
for i in range(len(R)-1,-1,-1):
    x=R[i]; t=count(x["content"])+8
    if used+t>B-2048: break
    sel.append(i); used+=t
sel.reverse()
sizes={}
sizes["c1_naive_tail"]=write("c1_naive_tail",[hdr(i+1,R[i]["role"],R[i].get("kind","message"),"full")+"\n"+wrap(R[i]["content"]) for i in sel])
def nc_view(**kw):
    c=nc.NutCracker(B, model="gpt-4o", reserved_output_tokens=2048, **kw)
    c.add_many([dict(x) for x in R]); return c.build()
def render(v):
    return [hdr(i.id,i.role,i.kind,i.state)+"\n"+wrap(i.content) for i in v.items]
v_old=nc_view(user_importance=0, clear_tool_results=ClearToolResults(clear_inputs=False, clear_down_to=0.0))
sizes["c2_nutcracker_rev4"]=write("c2_nutcracker_rev4",render(v_old))
v_new=nc_view()
sizes["c3_nutcracker_new"]=write("c3_nutcracker_new",render(v_new))
sizes["c4_nutcracker_new_restore"]=write("c4_nutcracker_new_restore",render(v_new))
open(f"{OUT}/c4_nutcracker_new_restore/restore.py","w").write(f'''import sys, json
sys.path.insert(0, "/tmp/claude-0/v313/lib/python3.13/site-packages")
import nutcracker_ai as nc
ctx = nc.NutCracker.load("{OUT}/session_full.json", model="gpt-4o")
print(ctx.run_restore_tool({{"id": int(sys.argv[1])}}))
''')
summary={}
for n,v in (("c2",v_old),("c3",v_new)):
    r=v.report; summary[n]={"tokens_in_view":r.tokens_in_view,"entries_in_view":r.entries_in_view,"of":r.entries_total,
      "user_msgs_in_view":sum(1 for i in v.items if i.role=="user" and i.kind=="message")}
summary["c1"]={"entries_in_view":len(sel),"tokens":used}
summary["user_msgs_total"]=sum(1 for x in R if x["role"]=="user")
summary["chars"]=sizes
json.dump(summary,open(f"{OUT}/summary.json","w"),indent=1); print(json.dumps(summary,indent=1))
