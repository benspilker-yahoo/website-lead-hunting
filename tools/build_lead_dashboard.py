#!/usr/bin/env python3
"""Generate the private ChatGPT lead-hunting dashboard from operations records."""
import argparse, csv, json, os, statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

def load(path):
    try:
        value=json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value,dict) else {}
    except (OSError,json.JSONDecodeError): return {}

def jsonl(path):
    rows=[]
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row=json.loads(line)
                if isinstance(row,dict): rows.append(row)
            except json.JSONDecodeError: pass
    except OSError: pass
    return rows

def dt(value):
    if not isinstance(value,str) or not value: return None
    try:
        result=datetime.fromisoformat(value.replace("Z","+00:00"))
        return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result
    except ValueError: return None

def stamp(value): return value.astimezone(timezone.utc).isoformat(timespec="seconds") if value else ""

def terminal(value): return str(value or "").lower() not in {"","pending","queued","running","in_progress","planned"}

def batch_rows(root):
    result=[]
    for manifest_path in (root/"runs").glob("*/RUN_MANIFEST.json"):
        manifest=load(manifest_path); folder=manifest_path.parent
        summary=load(folder/"RUN_SUMMARY.json"); progress=load(folder/"LOCATION_CATEGORY_PROGRESS.json")
        queries=jsonl(folder/"QUERY_LEDGER.jsonl")
        lifecycle=manifest.get("lifecycle") if isinstance(manifest.get("lifecycle"),dict) else {}
        starts=[dt(q.get("started_at")) for q in queries if dt(q.get("started_at"))]
        ends=[dt(q.get("finished_at") or q.get("timestamp")) for q in queries if dt(q.get("finished_at") or q.get("timestamp"))]
        start=dt(lifecycle.get("started_at")) or (min(starts) if starts else None)
        end=dt(lifecycle.get("finished_at")) or (max(ends) if ends else None)
        failures=[str(q.get("error")) for q in queries if q.get("error")]
        failures += [str(e) for e in summary.get("errors",[]) if e]
        terminal_count=sum(1 for q in queries if terminal(q.get("terminal_status")))
        active=str(lifecycle.get("status") or progress.get("status") or summary.get("progress_status") or "").lower() in {"in_progress","running"}
        if active and start: end=datetime.now(timezone.utc)
        seconds=int((end-start).total_seconds()) if start and end else None
        status=lifecycle.get("status") or progress.get("status") or summary.get("progress_status") or "unknown"
        result.append({"run_key":manifest.get("run_key",folder.name),"category":(manifest.get("categories") or [""])[0],
          "cities":", ".join(manifest.get("locations") or []),"status":status,
          "processed_queries":lifecycle.get("completed_count",terminal_count),
          "expected_queries":lifecycle.get("target_count") or progress.get("total_queries") or summary.get("expected_queries") or len(queries),
          "completed_count":lifecycle.get("completed_count",terminal_count),"failed_count":lifecycle.get("failed_count",progress.get("errors",0)),
          "pending_count":lifecycle.get("pending_count",progress.get("pending",0)),
          "attempt_count":lifecycle.get("attempt_count",0),"failure_category":lifecycle.get("failure_category") or "",
          "failure_details":lifecycle.get("failure_details") or "; ".join(dict.fromkeys(failures)),
          "source_run_ids":lifecycle.get("source_run_ids",[]),
          "started_at":stamp(start),"finished_at":stamp(end),"duration_seconds":seconds,
          "failure_reason":"; ".join(dict.fromkeys(failures))})
    return sorted(result,key=lambda r:r["started_at"],reverse=True)

def assessment_rows(root):
    grouped=defaultdict(dict)
    for path in (root/"scores"/"visual_review_replicates").glob("*/replicate-*.json"):
        record=load(path)
        if not record.get("assessment_id") or not record.get("candidate_id"):
            continue
        provider=str(record.get("provider") or "Unknown")
        key=(provider,str(record["candidate_id"]),str(record["assessment_id"]),str(record.get("capture_fingerprint") or ""))
        try: replicate=int(record.get("replicate"))
        except (TypeError,ValueError): continue
        result=record.get("result") if isinstance(record.get("result"),dict) else {}
        review=result.get("review") if isinstance(result.get("review"),dict) else {}
        attempt=record.get("attempt_status") if isinstance(record.get("attempt_status"),dict) else {}
        valid=(str(attempt.get("status") or "").lower()=="passed"
               and str(result.get("status") or "").lower()=="passed"
               and str(result.get("scorecard_validation_status") or review.get("scorecard_validation_status") or "").lower()=="valid")
        score=review.get("visual_opportunity_score")
        if not isinstance(score,(int,float)) or isinstance(score,bool): score=None
        grouped[key][replicate]={"status":str(result.get("status") or attempt.get("status") or "unknown"),
          "valid":valid,"score":score,"outcome":str(result.get("site_outcome") or review.get("site_outcome") or "unknown").lower(),
          "model":((review.get("nim_replicate") or {}).get("model") if isinstance(review.get("nim_replicate"),dict) else None),
          "scorer_version":((review.get("score_calibration") or {}).get("version") if isinstance(review.get("score_calibration"),dict) else None),
          "website_url":review.get("website_url") or "","source_run_key":record.get("source_run_key") or "",
          "source_run_id":str(record.get("source_run_id") or "")}

    def packed_row(provider,candidate_id,assessment_id,fingerprint,replicates,attempt=None,
                   source_run_key="",summary_status="",candidate_context=None,retry_state=""):
        ordered=[replicates.get(i,{"status":"missing","valid":False,"score":None,"outcome":"missing","model":None,"scorer_version":None,"website_url":"","source_run_key":"","source_run_id":""}) for i in range(1,4)]
        valid=[r for r in ordered if r["valid"]]
        scores=[r["score"] for r in valid if r["score"] is not None]
        outcomes=Counter(r["outcome"] for r in valid)
        attempt=attempt if isinstance(attempt,dict) else {}
        status=str(attempt.get("status") or summary_status or ("passed" if len(valid)==3 else "partial" if valid else "not run"))
        if status not in {"passed","failed","retry-needed","not run","partial","unknown"}:
            status="unknown"
        execution=str(attempt.get("review_execution_status") or ("completed" if status=="passed" else "incomplete" if status in {"failed","retry-needed"} else "not run"))
        validation=str(attempt.get("scorecard_validation_status") or ("valid" if len(valid)==3 else "invalid" if status in {"failed","retry-needed"} else "not available"))
        error=attempt.get("error")
        if isinstance(error,list): error="; ".join(str(item) for item in error if item)
        if isinstance(error,dict): error=json.dumps(error,ensure_ascii=False)
        attempt_records=attempt.get("attempts",[]) if isinstance(attempt.get("attempts"),list) else []
        session_attempt_count=0
        for item in attempt_records:
            if isinstance(item,dict):
                try: session_attempt_count+=max(1,int(item.get("attempt") or 1))
                except (TypeError,ValueError): session_attempt_count+=1
        candidate_context=candidate_context if isinstance(candidate_context,dict) else {}
        return {"provider":provider,"candidate_id":candidate_id,"assessment_id":assessment_id,
          "capture_fingerprint":fingerprint,"source_run_key":next((r["source_run_key"] for r in ordered if r.get("source_run_key")),""),
          "website_url":next((r["website_url"] for r in ordered if r.get("website_url")),"") or str(candidate_context.get("website_url") or candidate_context.get("final_url") or candidate_context.get("canonical_url") or ""),
          "model":next((r["model"] for r in ordered if r.get("model")),""),
          "scorer_version":next((r["scorer_version"] for r in ordered if r.get("scorer_version")),""),
          "valid_replicates":len(valid),"required_replicates":3,
          "replicate_statuses":" / ".join(r["status"] for r in ordered),
          "replicate_scores":" / ".join("" if r["score"] is None else str(r["score"]) for r in ordered),
          "mean_replicate_score":round(statistics.mean(scores),1) if scores else "",
          "outcome_counts":dict(outcomes),"outcome_summary":"; ".join(f"{n} {outcome}" for outcome,n in sorted(outcomes.items())) or "No valid outcomes",
          "assessment_status":status,"execution_status":execution,"scorecard_validation_status":validation,
          "retry_status":str(retry_state or ("resolved" if status=="passed" else status)),
          "failure_class":str(attempt.get("failure_class") or ""),"latest_error":str(error or ""),
          "attempt_count":session_attempt_count,
          "automatic_retry_round":attempt.get("automatic_retry_round",""),
          "review_workflow_run_id":str(attempt.get("review_workflow_run_id") or ""),
          "reviewed_at":str(attempt.get("reviewed_at") or ""),"source_run_key":source_run_key or next((r["source_run_key"] for r in ordered if r.get("source_run_key")),"")}

    # Candidate ledgers and batch summaries are authoritative for failed and
    # interrupted assessments; replicate files intentionally contain only valid scores.
    rows=[]; consumed=set()
    for folder in sorted((root/"runs").iterdir()) if (root/"runs").is_dir() else []:
        if not folder.is_dir(): continue
        summary=load(folder/"CHATGPT_VISUAL_REVIEW_BATCH.json")
        ledger={str(row.get("candidate_id")):row for row in jsonl(folder/"CANDIDATE_LEDGER.jsonl") if row.get("candidate_id")}
        retry_queue=load(folder/"CHATGPT_VISUAL_REVIEW_RETRY_QUEUE.json")
        retry_states={str(entry.get("candidate_id")):str(entry.get("status") or "")
                      for entry in retry_queue.get("entries",[]) if isinstance(entry,dict) and entry.get("candidate_id")}
        candidate_ids=summary.get("candidate_ids") if isinstance(summary.get("candidate_ids"),list) else []
        if not candidate_ids:
            candidate_ids=[cid for cid,row in ledger.items() if isinstance(row.get("chatgpt_visual_review_last_attempt"),dict)]
        status_by_id={}
        for label,ids in (summary.get("candidate_ids_by_status") or {}).items():
            if isinstance(ids,list):
                for cid in ids: status_by_id[str(cid)]=str(label)
        for candidate_id in map(str,candidate_ids):
            candidate=ledger.get(candidate_id,{})
            attempt=candidate.get("chatgpt_visual_review_last_attempt") if isinstance(candidate,dict) else {}
            expected_run_id=str(summary.get("review_workflow_run_id") or "")
            if not isinstance(attempt,dict) or (expected_run_id and str(attempt.get("review_workflow_run_id") or "") != expected_run_id):
                attempt={}
            source_run_key=folder.name
            source_run_id=str(summary.get("source_lead_hunt_run_id") or (attempt.get("source_lead_hunt_run_id") if attempt else ""))
            exact_key=("ChatGPT",candidate_id,str(attempt.get("assessment_id") or ""),str(attempt.get("capture_fingerprint") or "")) if attempt else None
            score_key=exact_key if exact_key in grouped else None
            if not score_key and attempt and attempt.get("status")=="passed" and not attempt.get("assessment_id"):
                compatible=[key for key in grouped if key[0]=="ChatGPT" and key[1]==candidate_id
                            and any(r.get("source_run_key")==source_run_key and (not source_run_id or r.get("source_run_id")==source_run_id) for r in grouped[key].values())]
                if len(compatible)==1: score_key=compatible[0]
            replicates=grouped.get(score_key,{}) if score_key else {}
            if score_key: consumed.add(score_key)
            candidate_context={"website_url":candidate.get("website_url") or candidate.get("final_url") or candidate.get("canonical_url") or ""}
            rows.append(packed_row("ChatGPT",candidate_id,
                str((attempt or {}).get("assessment_id") or (score_key[2] if score_key else f"workflow-{expected_run_id or 'unrecorded'}")),
                str((attempt or {}).get("capture_fingerprint") or (score_key[3] if score_key else "")),replicates,attempt,
                source_run_key,status_by_id.get(candidate_id,"not run"),candidate_context,
                retry_states.get(candidate_id) or ("resolved" if status_by_id.get(candidate_id)=="passed" else status_by_id.get(candidate_id,"not run"))))

    for key,replicates in grouped.items():
        if key in consumed: continue
        provider,candidate_id,assessment_id,fingerprint=key
        rows.append(packed_row(provider,candidate_id,assessment_id,fingerprint,replicates,source_run_key=""))
    return sorted(rows,key=lambda r:(r["provider"],r["candidate_id"],r["assessment_id"]))

def assessment_summary(rows):
    providers={}
    for provider in sorted({r["provider"] for r in rows}):
        subset=[r for r in rows if r["provider"]==provider]
        outcomes=Counter()
        for row in subset:
            outcomes.update(row["outcome_counts"])
        providers[provider]={"assessment_sets":len(subset),"candidates":len({r["candidate_id"] for r in subset}),
          "complete_sets":sum(r["valid_replicates"]==r["required_replicates"] for r in subset),
          "valid_replicates":sum(r["valid_replicates"] for r in subset),
          "statuses":dict(Counter(r.get("retry_status") or r.get("assessment_status") or "unknown" for r in subset)),
          "outcomes":dict(outcomes)}
    return providers

def is_test_campaign(state):
    key=str(state.get("campaign_key") or "").lower()
    run_type=str(state.get("run_type") or "").lower()
    markers=("e2e","test","smoke","pilot","xvfb","selector","mapfix","heromedia","cap10")
    return any(marker in key or marker in run_type for marker in markers)

def campaign_view(states,root):
    production=[state for state in states if not is_test_campaign(state)]
    active=[state for state in production if str(state.get("status") or "").lower() in {"active","running","in_progress","paused"}]
    candidates=active or production
    campaign=max(candidates,key=lambda x:dt(x.get("updated_at")) or datetime.min.replace(tzinfo=timezone.utc)) if candidates else {}
    updated=dt(campaign.get("updated_at"))
    age_hours=max(0,int((datetime.now(timezone.utc)-updated).total_seconds()//3600)) if updated else None
    categories=campaign.get("categories") or []; cities=campaign.get("city_names") or []
    completed=set()
    for item in campaign.get("completed_categories",[]):
        try: completed.add(int(item.get("index") if isinstance(item,dict) else item))
        except (TypeError,ValueError): pass
    index=campaign.get("current_category_index")
    try: index=int(index)
    except (TypeError,ValueError): index=None
    current_key=str(campaign.get("current_run_key") or "")
    queries=jsonl(root/"runs"/current_key/"QUERY_LEDGER.jsonl") if current_key else []
    by_city={str(q.get("location")):q for q in queries if q.get("location")}
    matrix=[]
    for category in categories:
        if not isinstance(category,dict): continue
        try: ci=int(category.get("index"))
        except (TypeError,ValueError): continue
        for city in cities:
            city=str(city); query=by_city.get(city) if ci==index else None
            if campaign.get("status")=="complete" or ci in completed: state="complete"
            elif ci==index and query and terminal(query.get("terminal_status")):
                state="failed" if query.get("error") or str(query.get("terminal_status")).lower() in {"error","failed","blocked"} else "complete"
            elif ci==index: state="in progress"
            else: state="not started"
            matrix.append({"category_index":ci,"category":category.get("business_type",""),"city":city,"status":state,
              "query_status":(query or {}).get("terminal_status",""),"failure_reason":(query or {}).get("error","")})
    processed=sum(1 for r in matrix if r["status"] in {"complete","failed"})
    current=[r for r in matrix if r["category_index"]==index]
    current_done=sum(1 for r in current if r["status"] in {"complete","failed"})
    view={k:campaign.get(k) for k in ["campaign_key","status","stage","region","created_at","updated_at","current_category_index","current_category","current_run_key","pause_reason","city_names"]}
    view.update({"category_count":len(categories),"city_count":len(cities),"processed_pairs":processed,"total_pairs":len(matrix),
      "progress_pct":round(processed*100/len(matrix),1) if matrix else 0,"current_category_processed":current_done,
      "current_category_total":len(current),"current_category_pct":round(current_done*100/len(current),1) if current else 0,
      "updated_hours_ago":age_hours,"stale":age_hours is None or age_hours>=24})
    attention=[]
    for item in production:
        if str(item.get("status") or "").lower() in {"active","running","in_progress","paused"}:
            attention.append({"campaign_key":item.get("campaign_key"),"status":item.get("status"),"stage":item.get("stage"),
              "updated_at":item.get("updated_at"),"pause_reason":item.get("pause_reason"),"current_run_key":item.get("current_run_key")})
    attention.sort(key=lambda x:dt(x.get("updated_at")) or datetime.min.replace(tzinfo=timezone.utc),reverse=True)
    return view,matrix,attention

def workflow_failure_rows(root):
    rows=[]
    for path in (root/"runs"/"_assessment_workflow_failures").glob("*.json"):
        record=load(path)
        if not record: continue
        record.setdefault("record_file",path.name)
        rows.append(record)
    return sorted(rows,key=lambda x:dt(x.get("recorded_at")) or datetime.min.replace(tzinfo=timezone.utc),reverse=True)

def build(root):
    states=[]
    for path in root.rglob("CITY_CAMPAIGN_STATE.json"):
        state=load(path)
        if state: states.append(state)
    campaign,matrix,attention=campaign_view(states,root)
    assessments=assessment_rows(root)
    workflow_failures=workflow_failure_rows(root)
    return {"generated_at":stamp(datetime.now(timezone.utc)),"source_revision":os.environ.get("GITHUB_SHA",""),
      "campaign":campaign,"campaign_attention":attention,"category_city":matrix,"batches":batch_rows(root),
      "assessments":assessments,"assessment_summary":assessment_summary(assessments),
      "workflow_failures":workflow_failures}

def write_csv(path,rows,fields):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore"); w.writeheader(); w.writerows(rows)

def render(data):
    packed=json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("</","<\\/")
    html = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ChatGPT Lead Hunting</title><style>
body{margin:0;background:#f3f6fa;color:#17283d;font:15px/1.45 system-ui,sans-serif}header{background:#17314e;color:white;padding:24px 5vw}main{max-width:1400px;margin:auto;padding:24px}h1{margin:0 0 4px}section{background:white;border:1px solid #dce4ed;border-radius:10px;padding:18px;margin:14px 0}.cards{display:flex;gap:12px;flex-wrap:wrap}.card{background:#f6f8fb;border:1px solid #e1e7ef;border-radius:8px;padding:14px;min-width:170px}.card b{font-size:24px;display:block}.muted{color:#62738a;font-size:13px}.bar{height:10px;background:#e7edf4;border-radius:9px;overflow:hidden;margin:10px 0}.bar i{display:block;height:100%;background:#2670cf}table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:8px;border-bottom:1px solid #e7edf3;vertical-align:top}th{background:#f4f7fa;position:sticky;top:0}.scroll{overflow:auto;max-height:560px;border:1px solid #e0e7ef;border-radius:7px}.pill{border-radius:15px;padding:3px 8px;background:#edf2f7}.complete{color:#11734e;background:#e5f5ec}.failed{color:#ad3038;background:#fdebed}.in.progress{color:#9a6100;background:#fff4dc}input{padding:9px;border:1px solid #ccd7e4;border-radius:6px;width:min(100%,400px);margin:0 0 10px}.reason{white-space:normal;min-width:230px}a{color:#1b64bb}.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:20px}.chart{background:#fafbfd;border:1px solid #e4eaf1;border-radius:8px;padding:14px}.chart h3{margin:0 0 12px;font-size:16px}.chartrow{display:grid;grid-template-columns:minmax(95px,150px) 1fr 48px;align-items:center;gap:9px;margin:9px 0;font-size:13px}.chartlabel{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.track{height:14px;background:#e8eef5;border-radius:8px;overflow:hidden}.fill{height:100%;background:#3478c8;border-radius:8px}.fill.alt{background:#23a078}.fill.warn{background:#d99a2b}.fill.bad{background:#cf5961}.chartvalue{text-align:right;font-variant-numeric:tabular-nums}
</style><header><h1>Lead-Hunting Observability</h1><div>Private campaign progress and ChatGPT/NIM visual-assessment results</div></header><main><div class="muted" id="generated"></div><section id="summary"></section><section><h2>Visual assessments by provider</h2><div class="cards" id="assessmentSummary"></div><p class="muted">Each row is one provider assessment on a captured website. Replicate scores and outcomes are shown separately; the mean is descriptive and is not presented as the provider's final aggregate score.</p><input id="af" placeholder="Filter provider, candidate, URL, outcome, or version"><div class="scroll" id="assessments"></div></section><section><h2>Campaign progress charts</h2><div class="charts"><div class="chart" id="coverageChart"></div><div class="chart" id="categoryChart"></div><div class="chart" id="durationChart"></div></div></section><section><h2>Category × city progress</h2><input id="f" placeholder="Filter category, city, or status"><div class="scroll" id="matrix"></div></section><section><h2>Lead-hunt batches</h2><div class="scroll" id="batches"></div></section><div class="muted">Generated from private campaign checkpoints, query ledgers, run summaries, query timestamps, and provider-specific visual replicate records. Failed campaign queries remain separate from completed assessments.</div></main><script>const D=__DATA__;const esc=x=>String(x==null?'':x).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));const table=(rows,cols)=>'<table><thead><tr>'+cols.map(c=>'<th>'+c[1]+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+cols.map(c=>{let v=r[c[0]]||'';if(c[0]==='status')v='<span class="pill '+esc(r.status)+'">'+esc(r.status)+'</span>';return '<td>'+((c[0]==='status')?v:esc(r[c[0]]))+'</td>'}).join('')+'</tr>').join('')+'</tbody></table>';const tally=(rows,key)=>Object.entries(rows.reduce((a,r)=>{let k=String(r[key]||'unknown');a[k]=(a[k]||0)+1;return a},{})).sort((a,b)=>b[1]-a[1]);const chart=(id,title,rows)=>{let max=Math.max(1,...rows.map(x=>Number(x[1])||0));document.getElementById(id).innerHTML='<h3>'+esc(title)+'</h3>' +(rows.length?rows:[['No data',0]]).map((x,i)=>'<div class="chartrow"><span class="chartlabel" title="'+esc(x[0])+'">'+esc(x[0])+'</span><div class="track"><div class="fill '+(i===0?'alt':i===1?'warn':i===2?'bad':'')+'" style="width:'+Math.max(0,(Number(x[1])||0)*100/max)+'%"></div></div><span class="chartvalue">'+esc(x[1])+'</span></div>').join('')};let M=D.category_city||[],B=D.batches||[],A=D.assessments||[];chart('coverageChart','Category-city cells by state',tally(M,'status'));chart('categoryChart','Cells by category',tally(M,'category'));const durations=B.filter(r=>Number.isFinite(Number(r.duration_seconds))).sort((a,b)=>Number(b.duration_seconds)-Number(a.duration_seconds)).slice(0,8).map(r=>[String(r.category||r.run_key||'Batch'),Math.round(Number(r.duration_seconds)/60)]);chart('durationChart','Longest batch duration (minutes)',durations);document.getElementById('generated').textContent='Generated '+new Date(D.generated_at).toLocaleString()+' · '+D.source_revision;let C=D.campaign||{};document.getElementById('summary').innerHTML='<h2>Current campaign</h2><div class="cards"><div class="card"><b>'+esc(C.progress_pct||0)+'%</b><span>Overall category-city progress</span></div><div class="card"><b>'+esc(C.processed_pairs||0)+' / '+esc(C.total_pairs||0)+'</b><span>Terminal cells of '+esc(C.category_count||0)+' categories × '+esc(C.city_count||0)+' cities</span></div><div class="card"><b>'+esc(C.current_category_pct||0)+'%</b><span>Current category: '+esc((C.current_category||{}).business_type||'—')+'</span></div></div><div class="bar"><i style="width:'+Math.min(100,C.progress_pct||0)+'%"></i></div><p>'+esc(C.campaign_key||'No campaign checkpoint found')+' · '+esc(C.status||'')+' / '+esc(C.stage||'')+' · current run '+esc(C.current_run_key||'—')+'</p>'+(C.pause_reason?'<p><b>Pause reason:</b> '+esc(C.pause_reason)+'</p>':'');const providerCards=Object.entries(D.assessment_summary||{}).map(([p,s])=>'<div class="card"><b>'+esc(p)+'</b><span>'+esc(s.assessment_sets)+' assessment sets across '+esc(s.candidates)+' candidates</span><br><span>'+esc(s.complete_sets)+' complete · '+esc(s.valid_replicates)+' valid replicates</span><br><span>Outcomes: '+esc(Object.entries(s.outcomes||{}).map(([k,v])=>k+' '+v).join(' · ')||'none')+'</span></div>').join('');document.getElementById('assessmentSummary').innerHTML=providerCards||'<div class="muted">No visual assessment records found.</div>';const AC=[['provider','Provider'],['candidate_id','Candidate'],['website_url','Website'],['model','Model'],['scorer_version','Scorer version'],['valid_replicates','Valid / 3'],['replicate_scores','Replicate scores'],['mean_replicate_score','Mean score*'],['outcome_summary','Replicate outcomes'],['source_run_key','Source run']];function drawAssessments(){let q=document.getElementById('af').value.toLowerCase();document.getElementById('assessments').innerHTML=table(A.filter(r=>Object.values(r).join(' ').toLowerCase().includes(q)),AC)}drawAssessments();document.getElementById('af').addEventListener('input',drawAssessments);const MC=[['category','Category'],['city','City'],['status','State'],['query_status','Query state'],['failure_reason','Failure reason']];function draw(){let q=document.getElementById('f').value.toLowerCase();document.getElementById('matrix').innerHTML=table(M.filter(r=>Object.values(r).join(' ').toLowerCase().includes(q)),MC)}draw();document.getElementById('f').addEventListener('input',draw);document.getElementById('batches').innerHTML=table(B,[['run_key','Batch/run key'],['category','Category'],['cities','Cities'],['status','State'],['processed_queries','Processed queries'],['expected_queries','Expected queries'],['started_at','Started UTC'],['finished_at','Finished UTC'],['duration_seconds','Duration seconds'],['failure_reason','Failure reason']]);</script></html>"""
    enhancements = """const campaignData=D.campaign||{};const campaignAttention=D.campaign_attention||[];
const updated=campaignData.updated_at?new Date(campaignData.updated_at).toLocaleString():"No production checkpoint found";
const age=campaignData.updated_hours_ago==null?"":` · ${campaignData.updated_hours_ago}h ago`;
document.getElementById('summary').innerHTML='<h2>'+(['active','running','in_progress','paused'].includes(String(campaignData.status||'').toLowerCase())?'Active or paused production campaign':'Latest production campaign')+'</h2><div class="cards"><div class="card"><b>'+esc(campaignData.progress_pct||0)+'%</b><span>Overall category-city progress</span></div><div class="card"><b>'+esc(campaignData.processed_pairs||0)+' / '+esc(campaignData.total_pairs||0)+'</b><span>Terminal cells of '+esc(campaignData.category_count||0)+' categories × '+esc(campaignData.city_count||0)+' cities</span></div><div class="card"><b>'+esc(campaignData.current_category_pct||0)+'%</b><span>Current category: '+esc((campaignData.current_category||{}).business_type||'—')+'</span></div></div><div class="bar"><i style="width:'+Math.min(100,campaignData.progress_pct||0)+'%"></i></div><p>'+esc(campaignData.campaign_key||'No production campaign checkpoint found')+' · '+esc(campaignData.status||'')+' / '+esc(campaignData.stage||'')+' · current run '+esc(campaignData.current_run_key||'—')+'</p><p><b>Last checkpoint:</b> '+esc(updated)+esc(age)+(campaignData.stale?' · <span class="pill warn">STALE</span>':'')+'</p>'+(campaignData.pause_reason?'<p><b>Pause reason:</b> '+esc(campaignData.pause_reason)+'</p>':'')+(campaignAttention.length?'<h3>Active or paused production campaigns</h3>'+table(campaignAttention,[['campaign_key','Campaign'],['status','State'],['stage','Stage'],['updated_at','Last update'],['pause_reason','Pause reason'],['current_run_key','Current run']]):'');
const statusCounts=Object.entries(D.assessment_summary||{}).map(([p,s])=>'<div class="card"><b>'+esc(p)+'</b><span>'+esc(s.assessment_sets)+' assessment records · '+esc(s.complete_sets)+' complete · '+esc(s.valid_replicates)+' valid replicates</span><br><span>States: '+esc(Object.entries(s.statuses||{}).map(([k,v])=>k+' '+v).join(' · ')||'none')+'</span><br><span>Outcomes: '+esc(Object.entries(s.outcomes||{}).map(([k,v])=>k+' '+v).join(' · ')||'none')+'</span></div>').join('');document.getElementById('assessmentSummary').innerHTML=statusCounts||'<div class="muted">No visual assessment records found.</div>';
const assessmentCols=[['assessment_status','Assessment'],['execution_status','Execution'],['retry_status','Retry state'],['provider','Provider'],['candidate_id','Candidate'],['website_url','Website'],['valid_replicates','Valid / 3'],['replicate_statuses','Replicate states'],['replicate_scores','Scores'],['mean_replicate_score','Mean score'],['failure_class','Failure class'],['latest_error','Latest error'],['attempt_count','Sessions'],['automatic_retry_round','Retry round'],['review_workflow_run_id','Review run'],['reviewed_at','Updated'],['outcome_summary','Valid outcomes'],['source_run_key','Source run']];
function drawEnhancedAssessments(){const q=document.getElementById('af').value.toLowerCase();const rows=(D.assessments||[]).filter(r=>Object.values(r).join(' ').toLowerCase().includes(q));document.getElementById('assessments').innerHTML=table(rows,assessmentCols)}drawEnhancedAssessments();document.getElementById('af').addEventListener('input',drawEnhancedAssessments);
const failureSection=document.createElement('section');failureSection.innerHTML='<h2>Assessment workflow failures</h2><p class="muted">Failures recorded before candidate-level results could be merged.</p><div class="scroll" id="workflowFailures"></div>';const batchesSection=document.getElementById('batches').parentElement;document.querySelector('main').insertBefore(failureSection,batchesSection);const WF=[['status','Status'],['failed_stages','Failed stages'],['run_key','Run key'],['selected_count','Selected'],['workflow_run_id','Workflow run'],['recorded_at','Recorded'],['workflow_run_url','Run link']];const failures=(D.workflow_failures||[]).map(r=>({...r,failed_stages:Object.entries(r.failed_stages||{}).map(([k,v])=>k+': '+v).join(' · ')}));document.getElementById('workflowFailures').innerHTML=table(failures,WF);
"""
    return html.replace("__DATA__",packed).replace("</script></html>",enhancements+"</script></html>")

def main():
    p=argparse.ArgumentParser();p.add_argument("--operations",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    data=build(a.operations);a.output.mkdir(parents=True,exist_ok=True)
    (a.output/"snapshot.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (a.output/"index.html").write_text(render(data),encoding="utf-8")
    write_csv(a.output/"category_city_progress.csv",data["category_city"],["category_index","category","city","status","query_status","failure_reason"])
    write_csv(a.output/"lead_hunt_batches.csv",data["batches"],["run_key","category","cities","status","processed_queries","expected_queries","completed_count","failed_count","pending_count","attempt_count","failure_category","failure_details","source_run_ids","started_at","finished_at","duration_seconds","failure_reason"])
    write_csv(a.output/"visual_assessments.csv",data["assessments"],["assessment_status","execution_status","retry_status","provider","candidate_id","assessment_id","source_run_key","website_url","model","scorer_version","valid_replicates","required_replicates","replicate_statuses","replicate_scores","mean_replicate_score","failure_class","latest_error","attempt_count","automatic_retry_round","review_workflow_run_id","reviewed_at","outcome_summary"])
    write_csv(a.output/"assessment_workflow_failures.csv",data["workflow_failures"],["status","workflow","workflow_run_id","workflow_run_url","run_key","source_lead_hunt_run_id","selected_count","failed_stages","recorded_at"])

if __name__=="__main__": main()
