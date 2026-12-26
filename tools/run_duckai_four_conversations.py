#!/usr/bin/env python3
"""Four isolated Duck.ai conversations, four screenshots each, one aggregate."""
import argparse,json,subprocess,sys
from pathlib import Path

def load(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def dump(p,v):
 p=Path(p); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(json.dumps(v,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")

def main():
 p=argparse.ArgumentParser()
 for x in ("output-dir","runner","input-file","instructions-file","context-file"): p.add_argument("--"+x,required=True)
 p.add_argument("--source-run-id",default="51887359242")
 a=p.parse_args(); root=Path(a.output_dir); ctx=load(a.context_file)
 groups={}
 for s in ctx.get("screenshots",[]): groups.setdefault(s["page"],[]).append(s)
 if len(groups)!=4 or any(len(v)!=4 for v in groups.values()): raise SystemExit("Expected four page groups with four screenshots each.")
 allresp=[]; allatt=[]; metas=[]; nets=[]
 for page,items in groups.items():
  key=page.lower(); names={x["filename"] for x in items}
  gd=root/"conversations"/key; gd.mkdir(parents=True,exist_ok=True)
  gc=dict(ctx); gc["screenshots"]=items; gc["upload_images"]=[x for x in ctx.get("upload_images",[]) if x.get("filename") in names]
  if len(gc["upload_images"])!=4: raise SystemExit(f"{page}: image context mismatch.")
  gc["capture_limitations"]=list(ctx.get("capture_limitations",[]))+[f"Only the four {page} screenshots are attached in this independent conversation; the other three page groups are evaluated in separate isolated conversations."]
  cp=gd/"context.json"; dump(cp,gc)
  out=gd/"response.md"; mp=gd/"metadata.json"; net=gd/"network.log"
  cmd=[sys.executable,a.runner,"--stage-name",f"creative_stone_{key}","--input-file",a.input_file,"--instructions-file",a.instructions_file,"--context-file",str(cp),"--output-file",str(out),"--metadata-output-file",str(mp),"--success-screenshot",str(gd/"response.png"),"--error-screenshot",str(gd/"error.png"),"--network-log","--network-log-file",str(net),"--user-data-dir",str(gd/"fresh-guest-profile"),"--no-response-followup","--wait-seconds","180","--timeout-ms","240000","--post-response-wait-seconds","3","--response-settle-seconds","3","--max-settle-wait-seconds","45","--chunks","3","--chunk-mode","rubric_then_evidence"]
  for n in sorted(names): cmd += ["--image-file",str(root/"images"/n)]
  rc=subprocess.run(cmd,check=False).returncode
  if rc: raise SystemExit(f"{page} isolated Duck.ai conversation failed ({rc}); refusing aggregate.")
  if not out.is_file() or not mp.is_file(): raise SystemExit(f"{page}: response or metadata missing.")
  response=out.read_text(encoding="utf-8"); md=load(mp); attachments=md.get("image_attachments",[])
  if len(attachments)!=4 or any(x.get("status")!="uploaded" or x.get("confirmation")!="duckai-image-root" for x in attachments): raise SystemExit(f"{page}: four image uploads were not UI-confirmed.")
  if not response.strip(): raise SystemExit(f"{page}: empty Duck.ai response.")
  cid=f"isolated-guest-session-{key}-{a.source_run_id}"
  allresp.append(f"## Independent conversation: {page}\nScreenshots: "+", ".join(sorted(names))+"\n\n"+response)
  allatt.extend(attachments)
  metas.append({"page_group":page,"conversation_key":cid,"status":"completed","image_count":4,"images":sorted(names),"fresh_browser_profile":True,"thread_reused":False,"rubric_version":"v28","response_file":str(out),"metadata_file":str(mp)})
  if net.is_file(): nets.append(f"\n===== {page} isolated conversation =====\n"+net.read_text(encoding="utf-8",errors="replace"))
 (root/"response.md").write_text("\n\n".join(allresp)+"\n",encoding="utf-8")
 dump(root/"metadata.json",{"provider":"Duck.ai","conversation_groups":metas,"image_attachments":allatt,"conversation_count":4,"image_count":len(allatt),"all_conversations_isolated":len({x["conversation_key"] for x in metas})==4,"rubric_version":"v28"})
 (root/"duckai"/"network.log").parent.mkdir(parents=True,exist_ok=True)
 (root/"duckai"/"network.log").write_text("\n".join(nets),encoding="utf-8")
 print(json.dumps({"conversations":len(metas),"images":len(allatt),"groups":metas},indent=2))
if __name__=="__main__": main()
