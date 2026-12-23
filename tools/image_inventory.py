#!/usr/bin/env python3
"""Build a deduplicated image/source-asset inventory from structured page records."""
from __future__ import annotations
import argparse,json,re
from urllib.parse import urljoin,urlsplit
from urllib.request import Request,urlopen
from urllib.error import URLError,HTTPError

def parse_srcset(value):
    results=[]
    for part in (value or "").split(","):
        bits=part.strip().split()
        if bits:results.append({"url":bits[0],"descriptor":bits[1] if len(bits)>1 else None})
    return results

def inventory_from_facts(facts, probe_metadata=False, timeout=12):
    records={}
    for page in facts.get("page_records",[]):
        page_url=page.get("final_url") or page.get("url")
        for asset in page.get("source_assets",[]):
            raw=asset.get("url")
            candidates=[]
            if raw:candidates.append({"url":raw,"variant":"primary"})
            for item in parse_srcset(asset.get("srcset")):candidates.append({"url":urljoin(page_url,item["url"]),"variant":item["descriptor"] or "srcset"})
            for item in candidates:
                url=item["url"]
                if not url or url.startswith("data:"):continue
                entry=records.setdefault(url,{"url":url,"discovered_on":[],"kinds":[],"alt_texts":[],"variants":[],"discovery_methods":[],"metadata":{"status":"not_probed"}})
                entry["discovered_on"].append(page_url);entry["kinds"].append(asset.get("kind","img"))
                if asset.get("alt"):entry["alt_texts"].append(asset["alt"])
                entry["variants"].append(item["variant"]);entry["discovery_methods"].append(asset.get("discovery","markup"))
    output=[]
    for entry in records.values():
        for key in ("discovered_on","kinds","alt_texts","variants","discovery_methods"):entry[key]=list(dict.fromkeys(entry[key]))
        if probe_metadata:entry["metadata"]=probe_image(entry["url"],timeout)
        output.append(entry)
    return {"schema_version":"1.0","source_url":facts.get("source_url"),"asset_count":len(output),"assets":output}

def probe_image(url,timeout):
    try:
        req=Request(url,method="HEAD",headers={"User-Agent":"Mozilla/5.0"})
        with urlopen(req,timeout=timeout) as r:return {"status":"ok","http_status":r.status,"content_type":r.headers.get("Content-Type"),"content_length":r.headers.get("Content-Length"),"last_modified":r.headers.get("Last-Modified")}
    except (HTTPError,URLError,TimeoutError) as exc:return {"status":"unavailable","error_type":type(exc).__name__}

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("facts_json");ap.add_argument("--probe-metadata",action="store_true");ap.add_argument("--output")
    a=ap.parse_args();facts=json.load(open(a.facts_json,encoding="utf-8"));result=inventory_from_facts(facts,a.probe_metadata);rendered=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:open(a.output,"w",encoding="utf-8").write(rendered+"\\n")
    else:print(rendered)
if __name__=="__main__":main()
