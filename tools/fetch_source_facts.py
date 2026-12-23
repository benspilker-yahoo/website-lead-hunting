#!/usr/bin/env python3
"""Fetch a bounded set of same-site pages and emit auditable structured business facts."""
from __future__ import annotations
import argparse, json, re
from collections import deque
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urldefrag
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

PAGE_LIMIT = 8
PRIORITY = ("about", "service", "product", "contact", "location", "team")

def clean(value):
    return re.sub(r"\\s+", " ", str(value or "")).strip()

def canonical(url):
    parts = urlsplit(urldefrag(url)[0])
    return parts._replace(fragment="", query="").geturl().rstrip("/")

def same_site(a, b):
    return (urlsplit(a).hostname or "").lower().removeprefix("www.") == (urlsplit(b).hostname or "").lower().removeprefix("www.")

def rank_url(url):
    path = urlsplit(url).path.lower()
    return min((i for i, word in enumerate(PRIORITY) if word in path), default=len(PRIORITY))

class PageParser(HTMLParser):
    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url=base_url; self.links=[]; self.text=[]; self.headings=[]
        self.contact={"phones":[],"emails":[],"addresses":[],"hours":[],"social_links":[],"contact_urls":[]}
        self.forms=[]; self._heading=None; self._form=None; self._label=None; self._in_address=False
        self.meta=[]; self.images=[]; self._picture=False
    def handle_starttag(self, tag, attrs):
        a=dict(attrs); tag=tag.lower()
        if tag in ("h1","h2","h3","h4") : self._heading={"tag":tag,"text":""}
        if tag=="a" and a.get("href"):
            href=urljoin(self.base_url,a["href"]); self.links.append({"url":href,"text":""})
            if "contact" in href.lower(): self.contact["contact_urls"].append(href)
            if any(x in (urlsplit(href).hostname or "") for x in ("facebook.","instagram.","linkedin.","youtube.","x.com","twitter.")): self.contact["social_links"].append(href)
            if href.startswith("mailto:"): self.contact["emails"].append(href[7:].split("?")[0])
            if href.startswith("tel:"): self.contact["phones"].append(href[4:].split("?")[0])
        if tag=="meta" and a.get("content"): self.meta.append({"name":a.get("name") or a.get("property") or "", "content":a["content"]})
        if tag=="form": self._form={"action":urljoin(self.base_url,a.get("action","")),"method":a.get("method","get").lower(),"fields":[]}
        if tag in ("input","select","textarea","button") and self._form is not None:
            self._form["fields"].append({"tag":tag,"type":a.get("type","text" if tag=="input" else tag),"name":a.get("name"),"id":a.get("id"),"required":"required" in a,"placeholder":a.get("placeholder")})
        if tag=="label": self._label=""
        if tag=="address": self._in_address=True
        if tag=="img":
            src=a.get("src") or a.get("data-src") or a.get("data-lazy-src") or a.get("data-original")
            self.images.append({"kind":"img","url":urljoin(self.base_url,src) if src else None,"raw_src":src,"srcset":a.get("srcset") or a.get("data-srcset"),"alt":a.get("alt",""),"width":a.get("width"),"height":a.get("height"),"loading":a.get("loading"),"discovery":"img"})
        if tag=="source" and (a.get("srcset") or a.get("src")):
            self.images.append({"kind":"source","url":urljoin(self.base_url,a.get("src","")) if a.get("src") else None,"srcset":a.get("srcset"),"media":a.get("media"),"type":a.get("type"),"discovery":"picture/source"})
        if tag=="video" and a.get("poster"): self.images.append({"kind":"video_poster","url":urljoin(self.base_url,a["poster"]),"discovery":"video[poster]"})
        if tag=="div" or tag=="section":
            style=a.get("style","")
            for match in re.findall(r"background(?:-image)?\\s*:[^;]*url\\(['\\"]?([^'\\")]+)",style,re.I):
                self.images.append({"kind":"css_background","url":urljoin(self.base_url,match),"discovery":"inline_style"})
    def handle_endtag(self, tag):
        if tag in ("h1","h2","h3","h4") and self._heading:
            if clean(self._heading["text"]): self.headings.append({"tag":self._heading["tag"],"text":clean(self._heading["text"])})
            self._heading=None
        if tag=="form" and self._form is not None: self.forms.append(self._form); self._form=None
        if tag=="address": self._in_address=False
    def handle_data(self,data):
        value=clean(data)
        if not value:return
        self.text.append(value)
        if self._heading is not None:self._heading["text"]+=" "+value
        if self._label is not None:self._label+=value
        if self._in_address:self.contact["addresses"].append(value)
        for email in re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,}",data,re.I):self.contact["emails"].append(email)
        for phone in re.findall(r"(?:\\+?1[ .-]?)?\\(?\\d{3}\\)?[ .-]\\d{3}[ .-]\\d{4}",data):self.contact["phones"].append(phone)

def extract_page(url, timeout=20):
    req=Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; LeadEvidenceBot/1.0)"})
    with urlopen(req,timeout=timeout) as response:
        final=response.geturl(); ctype=response.headers.get("Content-Type","")
        if "html" not in ctype.lower(): return {"url":url,"final_url":final,"status":"non_html","content_type":ctype}
        raw=response.read(3_000_000)
        encoding=response.headers.get_content_charset() or "utf-8"
        html=raw.decode(encoding,errors="replace")
    parser=PageParser(final); parser.feed(html)
    facts=[]
    for key,vals in parser.contact.items():
        for val in vals:
            if clean(val): facts.append({"type":key[:-1] if key.endswith("s") else key,"value":clean(val),"source_url":final,"evidence":"page markup/text"})
    return {"url":url,"final_url":final,"status":"ok","content_type":ctype,"title":next((m["content"] for m in parser.meta if m["name"].lower()=="title"),None),
        "meta":parser.meta,"headings":parser.headings,"text_excerpt":clean(" ".join(parser.text))[:6000],
        "facts":facts,"contact":{k:list(dict.fromkeys(v)) for k,v in parser.contact.items()},
        "forms":parser.forms,"form_presence":"present" if parser.forms else "not_detected",
        "links":[x["url"] for x in parser.links],"source_assets":parser.images}

def fetch_source_facts(start_url, max_pages=PAGE_LIMIT, timeout=20):
    start=canonical(start_url); queue=deque([start]); seen=set(); pages=[]; errors=[]
    while queue and len(pages)<max(1,min(int(max_pages),PAGE_LIMIT)):
        current=queue.popleft()
        if current in seen:continue
        seen.add(current)
        try: page=extract_page(current,timeout)
        except (URLError,HTTPError,TimeoutError,ValueError) as exc:
            errors.append({"url":current,"status":"fetch_error","error_type":type(exc).__name__});continue
        pages.append(page)
        links=sorted({canonical(x) for x in page.get("links",[]) if x.startswith(("http://","https://")) and same_site(start,x)},key=lambda x:(rank_url(x),x))
        for link in links:
            if link not in seen and link not in queue:queue.append(link)
    all_facts=[f for p in pages for f in p.get("facts",[])]
    contacts={}
    for p in pages:
        for k,vals in p.get("contact",{}).items():contacts.setdefault(k,[]).extend(vals)
    contacts={k:list(dict.fromkeys(v)) for k,v in contacts.items()}
    return {"schema_version":"1.0","source_url":start,"pages_reviewed":[{"url":p.get("final_url",p["url"]),"status":p["status"]} for p in pages],
        "facts":all_facts,"contact":contacts,"form_schema":[{"page_url":p.get("final_url"),"forms":p.get("forms",[]),"status":p.get("form_presence","unknown")} for p in pages],
        "source_assets":[{"page_url":p.get("final_url"),**asset} for p in pages for asset in p.get("source_assets",[])],
        "unsupported_or_missing":errors,"page_records":pages}

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("url");ap.add_argument("--max-pages",type=int,default=PAGE_LIMIT);ap.add_argument("--timeout",type=int,default=20);ap.add_argument("--output")
    a=ap.parse_args(); result=fetch_source_facts(a.url,a.max_pages,a.timeout); rendered=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:open(a.output,"w",encoding="utf-8").write(rendered+"\\n")
    else:print(rendered)
if __name__=="__main__":main()
