#!/usr/bin/env python3
"""Polite, sequential reachability audit for the 76-site prospect CSV."""
import csv, json, socket, ssl, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

SOURCE = Path("data/external/website-quality-report/expanded-prospect-review-list.csv")
OUT = Path("artifacts/prospect-reachability")
TIMEOUT = 15
RETRIES = 1
BETWEEN_PROBES_SECONDS = 2
BETWEEN_DOMAINS_SECONDS = 8
UA = "HometownRedesign-ProspectReachabilityAudit/1.0"
PARKED_MARKERS = ("domain for sale", "buy this domain", "this domain is parked",
                  "parked free", "domain parking", "hugedomains", "sedo.com",
                  "dan.com", " afternic ")

def probe(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA}, method="GET")
    try:
        with urllib.request.build_opener().open(req, timeout=TIMEOUT) as res:
            body = res.read(16384)
            sample = body.decode("utf-8", "ignore").lower()
            parked = any(x in sample for x in PARKED_MARKERS)
            content_type = res.headers.get("Content-Type", "")
            valid = 200 <= res.status < 300 and len(body) > 0 and not parked
            return dict(url=url,status=res.status,final_url=res.geturl(),bytes=len(body),
                        content_type=content_type,error_type="",error="",serves_content=valid,
                        parked_suspected=parked)
    except urllib.error.HTTPError as e:
        try: body=e.read(4096)
        except Exception: body=b""
        sample=body.decode("utf-8","ignore").lower()
        parked=any(x in sample for x in PARKED_MARKERS)
        return dict(url=url,status=e.code,final_url=e.geturl(),bytes=len(body),
                    content_type=e.headers.get("Content-Type","") if e.headers else "",
                    error_type="HTTP_STATUS",error=str(e),serves_content=False,parked_suspected=parked)
    except ssl.SSLCertVerificationError as e:
        return dict(url=url,status="",final_url="",bytes=0,content_type="",
                    error_type="TLS_CERTIFICATE_VERIFICATION",error=str(e),
                    serves_content=False,parked_suspected=False)
    except ssl.SSLError as e:
        return dict(url=url,status="",final_url="",bytes=0,content_type="",
                    error_type="TLS_ERROR",error=str(e),serves_content=False,
                    parked_suspected=False)
    except (urllib.error.URLError,TimeoutError,socket.timeout,OSError) as e:
        reason=getattr(e,"reason",e)
        if isinstance(reason,ssl.SSLCertVerificationError): kind="TLS_CERTIFICATE_VERIFICATION"
        elif isinstance(reason,ssl.SSLError): kind="TLS_ERROR"
        else: kind=type(reason).__name__
        return dict(url=url,status="",final_url="",bytes=0,content_type="",error_type=kind,
                    error=str(reason),serves_content=False,parked_suspected=False)
def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with SOURCE.open(encoding="utf-8",newline="") as f: prospects=list(csv.DictReader(f))
    results=[]
    print(f"Auditing {len(prospects)} domains; 4 probes per domain, sequential only.")
    print(f"Waits: {BETWEEN_PROBES_SECONDS}s between probes; {BETWEEN_DOMAINS_SECONDS}s between domains.")
    for i,row in enumerate(prospects,1):
        raw=row["lead_website"].strip()
        host=urlparse(raw if "://" in raw else "https://"+raw).hostname
        if not host: host=raw.replace("/","")
        hosts=list(dict.fromkeys([host, ("www."+host if not host.startswith("www.") else host[4:])]))
        probes=[]
        print(f"[{i}/{len(prospects)}] {host}",flush=True)
        for h in hosts:
            for scheme in ("http","https"):
                p=probe(f"{scheme}://{h}/")
                probes.append(p)
                print(f"  {scheme}://{h}: status={p['status']} error={p['error_type']} content={p['serves_content']} parked={p['parked_suspected']}",flush=True)
                if len(probes)<4: time.sleep(BETWEEN_PROBES_SECONDS)
        live=[p for p in probes if p["serves_content"]]
        http_live=any(p["serves_content"] and p["url"].startswith("http://") for p in probes)
        https_live=any(p["serves_content"] and p["url"].startswith("https://") for p in probes)
        tls_failure=any(p["error_type"] in ("TLS_CERTIFICATE_VERIFICATION","TLS_ERROR") for p in probes if p["url"].startswith("https://"))
        parked=any(p["parked_suspected"] for p in probes)
        if live and parked and not https_live: status="MANUAL_REVIEW_PARKED_SIGNAL"
        elif live and http_live and not https_live and tls_failure: status="LIVE_HTTP_TLS_PROBLEM"
        elif live: status="LIVE"
        elif parked: status="PARKED_OR_MANUAL_REVIEW"
        elif all(p["error_type"]=="HTTP_STATUS" and p["status"] in (404,410) for p in probes): status="DEAD_NOT_FOUND"
        elif any(p["error_type"]=="HTTP_STATUS" and p["status"] in (404,410) for p in probes) and not any(p["error_type"] not in ("HTTP_STATUS","") for p in probes): status="NO_WORKING_HOMEPAGE"
        elif all(p["error_type"] in ("ConnectionRefusedError","TimeoutError","gaierror","URLError","") for p in probes): status="INCONCLUSIVE_NETWORK"
        else: status="NO_WORKING_HOMEPAGE_OR_INCONCLUSIVE"
        score="100" if status=="LIVE_HTTP_TLS_PROBLEM" else ""
        result={**row,"audited_domain":host,"reachability_status":status,
                "http_only":str(status=="LIVE_HTTP_TLS_PROBLEM").lower(),
                "technical_problem_score_override":score,
                "working_url":live[0]["final_url"] if live else "",
                "probe_details_json":json.dumps(probes,separators=(",",":")),
                "checked_at_utc":datetime.now(timezone.utc).isoformat()}
        results.append(result)
        if i<len(prospects): time.sleep(BETWEEN_DOMAINS_SECONDS)
    fields=list(results[0].keys())
    with (OUT/"all-76-reachability-audit.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(results)
    with (OUT/"all-76-reachability-audit.json").open("w",encoding="utf-8") as f: json.dump(results,f,indent=2)
    keep=[r for r in results if r["reachability_status"] in ("LIVE","LIVE_HTTP_TLS_PROBLEM")]
    with (OUT/"verified-live-prospects.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(keep)
    counts={}
    for r in results: counts[r["reachability_status"]]=counts.get(r["reachability_status"],0)+1
    print("SUMMARY",json.dumps(counts,sort_keys=True),flush=True)
    print(f"Verified live candidates: {len(keep)} / {len(results)}",flush=True)

if __name__=="__main__": main()
