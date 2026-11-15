import sys, os, json
sys.path.insert(0,"/tmp/claude-0/dog")
from load import rows
import nutcracker_ai as nc
from nutcracker_ai import ClearToolResults
R,_=rows(); R=R[:711]
for x in R: x.pop("_src",None)
B=30_000; OUT="/tmp/claude-0/exp"
def wrap(s, n=1400):
    out=[]
    for line in s.split("\n"):
        while len(line)>n: out.append(line[:n]); line=line[n:]
        out.append(line)
    return "\n".join(out)
def hdr(i,role,kind,state): return f"### #{i} {role} {kind}" + (f" [{state}]" if state!="full" else "")
def view(gist):
    c=nc.NutCracker(B, model="gpt-4o", reserved_output_tokens=2048, clear_tool_results=ClearToolResults(gist_chars=gist))
    c.add_many([dict(x) for x in R]); return c.build()
NEEDLES=["12.21s","2.39-0ubuntu","2.38s","f-string expression part cannot include a backslash","1399"]
for name,gist in (("d1_gist_no_restore",96),("d2_gist_restore",96),("d3_nogist_restore",0)):
    v=view(gist); os.makedirs(f"{OUT}/{name}",exist_ok=True)
    txt="\n\n".join(hdr(i.id,i.role,i.kind,i.state)+"\n"+wrap(i.content) for i in v.items)
    open(f"{OUT}/{name}/context.txt","w").write(txt)
    print(name, len(txt), "needles visible in context:", [n for n in NEEDLES if n in txt], "entries", v.report.entries_in_view)
    if "restore" in name:
        open(f"{OUT}/{name}/restore.py","w").write(f'''import sys
sys.path.insert(0, "/tmp/claude-0/v313/lib/python3.13/site-packages")
import nutcracker_ai as nc
ctx = nc.NutCracker.load("{OUT}/session_full.json", model="gpt-4o")
print(ctx.run_restore_tool({{"id": int(sys.argv[1])}}))
''')
