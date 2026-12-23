#!/usr/bin/env python3
"""Bounded, provenance-preserving extraction of public website facts and image references."""
from __future__ import annotations
import argparse, json, re
from collections import deque
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urldefrag
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

PAGE_LIMIT = 8
BYTE_LIMIT = 3_000_000
PRIORITY = ("about", "service", "product", "contact", "location", "team", "gallery")
SOCIAL_HOSTS = ("facebook.", "instagram.", "linkedin.", "youtube.", "x.com", "twitter.", "pinterest.", "tiktok.")

def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()

def canonical(url):
    parts = urlsplit(urldefrag(url)[0])
    return parts._replace(fragment="", query="").geturl().rstrip("/")

def same_site(a, b):
    host = lambda u: (urlsplit(u).hostname or "").lower().removeprefix("www.")
    return host(a) == host(b) and bool(host(a))

def rank_url(url):
    path = urlsplit(url).path.lower()
    return min((i for i, word in enumerate(PRIORITY) if word in path), default=len(PRIORITY))

def absolute_http(base, value):
    if not value: return None
    result = urljoin(base, value.strip())
    return result if urlsplit(result).scheme in ("http", "https") else None

def parse_srcset(value):
    # Handles common URL + descriptor entries, including data URLs conservatively.
    output=[]
    for part in (value or "").split(","):
        bits=part.strip().split()
        if bits: output.append({"url":bits[0], "descriptor":bits[1] if len(bits)>1 else None})
    return output

class PageParser(HTMLParser):
    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url=base_url; self.links=[]; self.text=[]; self.headings=[]
        self.contact={"phones":[],"emails":[],"addresses":[],"hours":[],"social_links":[],"contact_urls":[]}
        self.forms=[]; self._heading=None; self._form=None; self._in_address=False
        self.meta=[]; self.images=[]; self.stylesheets=[]; self._title=False
    def handle_starttag(self, tag, attrs):
        a=dict(attrs); tag=tag.lower()
        if tag in ("h1","h2","h3","h4"): self._heading={"tag":tag,"text":""}
        if tag=="title": self._title=True
        if tag=="a" and a.get("href"):
            raw_href=a["href"].strip()
            if raw_href.lower().startswith("mailto:"):
                self.contact["emails"].append(raw_href[7:].split("?")[0])
            elif raw_href.lower().startswith("tel:"):
                self.contact["phones"].append(raw_href[4:].split("?")[0])
            else:
                href=absolute_http(self.base_url,raw_href)
                if href:
                    self.links.append(href)
                    if "contact" in href.lower(): self.contact["contact_urls"].append(href)
                    if any(x in (urlsplit(href).hostname or "").lower() for x in SOCIAL_HOSTS): self.contact["social_links"].append(href)
        if tag=="meta" and a.get("content"):
            self.meta.append({"name":a.get("name") or a.get("property") or a.get("itemprop") or "", "content":a["content"]})
        if tag=="link" and a.get("href") and "stylesheet" in (a.get("rel") or "").lower():
            href=absolute_http(self.base_url,a["href"])
            if href:self.stylesheets.append(href)
        if tag=="form": self._form={"action":absolute_http(self.base_url,a.get("action","")) or self.base_url,"method":a.get("method","get").lower(),"id":a.get("id"),"name":a.get("name"),"fields":[]}
        if tag in ("input","select","textarea","button") and self._form is not None:
            self._form["fields"].append({"tag":tag,"type":a.get("type","text" if tag=="input" else tag),"name":a.get("name"),"id":a.get("id"),"required":"required" in a,"placeholder":a.get("placeholder"),"autocomplete":a.get("autocomplete")})
        if tag=="address": self._in_address=True
        if tag=="img":
            src=a.get("src") or a.get("data-src") or a.get("data-lazy-src") or a.get("data-original") or a.get("data-original-src")
            self.images.append({"kind":"img","url":absolute_http(self.base_url,src),"raw_src":src,"srcset":a.get("srcset") or a.get("data-srcset"),"alt":a.get("alt",""),"width":a.get("width"),"height":a.get("height"),"loading":a.get("loading"),"class":a.get("class"),"id":a.get("id"),"discovery":"img"})
        if tag=="source" and (a.get("srcset") or a.get("src")):
            self.images.append({"kind":"source","url":absolute_http(self.base_url,a.get("src")),"srcset":a.get("srcset"),"media":a.get("media"),"type":a.get("type"),"discovery":"picture/source"})
        if tag=="video" and a.get("poster"): self.images.append({"kind":"video_poster","url":absolute_http(self.base_url,a["poster"]),"discovery":"video[poster]"})
        style=a.get("style","")
        for match in re.findall(r"""url\(\s*['"]?([^'")]+)""",style,re.I):
            self.images.append({"kind":"css_background","url":absolute_http(self.base_url,match),"discovery":"inline_style"})
        for attr in ("data-bg","data-background","data-background-image"):
            if a.get(attr):self.images.append({"kind":"lazy_background","url":absolute_http(self.base_url,a[attr]),"discovery":attr})
    def handle_endtag(self, tag):
        if tag in ("h1","h2","h3","h4") and self._heading:
            if clean(self._heading["text"]): self.headings.append({"tag":self._heading["tag"],"text":clean(self._heading["text"])})
            self._heading=None
        if tag=="title":self._title=False
        if tag=="form" and self._form is not None:self.forms.append(self._form);self._form=None
        if tag=="address":self._in_address=False
    def handle_data(self,data):
        value=clean(data)
        if not value:return
        self.text.append(value)
        if self._heading is not None:self._heading["text"]+=" "+value
        if self._in_address:self.contact["addresses"].append(value)
        for email in re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",data,re.I):self.contact["emails"].append(email)
        for phone in re.findall(r"(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}",data):self.contact["phones"].append(phone)
        # Capture visible opening-hours strings without pretending to parse a schedule.
        if re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)(day)?\b",value,re.I) and re.search(r"\b(am|pm|closed|open)\b",value,re.I):
            self.contact["hours"].append(value[:240])

def fetch_bytes(url, timeout, limit=BYTE_LIMIT):
    req=Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; LeadEvidenceBot/1.1)"})
    with urlopen(req,timeout=timeout) as response:
        data=response.read(limit+1)
        if len(data)>limit:raise ValueError("response_exceeds_byte_limit")
        return response.geturl(),response.headers,data

def extract_page(url, timeout=20):
    final,headers,raw=fetch_bytes(url,timeout)
    ctype=headers.get("Content-Type","")
    if "html" not in ctype.lower():return {"url":url,"final_url":final,"status":"non_html","content_type":ctype,"links":[],"facts":[],"contact":{},"forms":[],"source_assets":[]}
    encoding=headers.get_content_charset() or "utf-8"
    parser=PageParser(final);parser.feed(raw.decode(encoding,errors="replace"))
    facts=[]
    for key,vals in parser.contact.items():
        for val in vals:
            if clean(val):facts.append({"type":key[:-1] if key.endswith("s") else key,"value":clean(val),"source_url":final,"evidence":"visible page text or markup","confidence":"observed"})
    title=next((m["content"] for m in parser.meta if m["name"].lower() in ("title","og:title")),None)
    return {"url":url,"final_url":final,"status":"ok","content_type":ctype,"title":title,
      "meta":parser.meta,"headings":parser.headings,"text_excerpt":clean(" ".join(parser.text))[:10000],
      "facts":facts,"contact":{k:list(dict.fromkeys(v)) for k,v in parser.contact.items()},
      "forms":parser.forms,"form_presence":"present" if parser.forms else "not_detected_in_static_markup",
      "links":parser.links,"stylesheet_urls":list(dict.fromkeys(parser.stylesheets)),"source_assets":parser.images}

def enrich_stylesheet_assets(page, timeout=10, max_stylesheets=5):
    discovered=[]
    for css_url in page.get("stylesheet_urls",[])[:max_stylesheets]:
        try:
            final,headers,raw=fetch_bytes(css_url,timeout,1_000_000)
            if "css" not in headers.get("Content-Type","").lower() and not final.lower().endswith(".css"):continue
            css=raw.decode(headers.get_content_charset() or "utf-8",errors="replace")
            for match in re.findall(r"""url\(\s*['"]?([^'")]+)""",css,re.I):
                u=absolute_http(final,match)
                if u:discovered.append({"kind":"css_background","url":u,"discovery":"external_stylesheet","stylesheet_url":final})
        except Exception as exc:
            page.setdefault("extraction_warnings",[]).append({"url":css_url,"stage":"stylesheet","error_type":type(exc).__name__})
    page.setdefault("source_assets",[]).extend(discovered)
    return page

def fetch_source_facts(start_url, max_pages=PAGE_LIMIT, timeout=20):
    start=canonical(start_url)
    if urlsplit(start).scheme not in ("http","https") or not urlsplit(start).hostname:raise ValueError("start_url_must_be_http_or_https")
    queue=deque([start]);seen=set();pages=[];errors=[]
    while queue and len(seen)<max(1,min(int(max_pages),PAGE_LIMIT)):
        current=queue.popleft()
        if current in seen:continue
        seen.add(current)
        try:page=extract_page(current,timeout)
        except Exception as exc:
            errors.append({"url":current,"status":"fetch_error","error_type":type(exc).__name__,"reason":str(exc)[:180]});continue
        if page.get("status")=="ok":enrich_stylesheet_assets(page,timeout)
        pages.append(page)
        links=sorted({canonical(x) for x in page.get("links",[]) if same_site(start,x)},key=lambda x:(rank_url(x),x))
        for item in links:
            if item not in seen and item not in queue:queue.append(item)
    facts=[f for p in pages for f in p.get("facts",[])]
    contacts={}
    for p in pages:
        for k,vals in p.get("contact",{}).items():contacts.setdefault(k,[]).extend(vals)
    contacts={k:list(dict.fromkeys(v)) for k,v in contacts.items()}
    return {"schema_version":"1.1","source_url":start,"crawl_limits":{"max_pages":max(1,min(int(max_pages),PAGE_LIMIT)),"max_response_bytes":BYTE_LIMIT},
      "pages_reviewed":[{"url":p.get("final_url",p["url"]),"status":p["status"]} for p in pages],
      "facts":facts,"contact":contacts,
      "form_schema":[{"page_url":p.get("final_url"),"forms":p.get("forms",[]),"status":p.get("form_presence","unknown")} for p in pages],
      "source_assets":[{"page_url":p.get("final_url"),**asset} for p in pages for asset in p.get("source_assets",[])],
      "unsupported_or_missing":errors,"page_records":pages}

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("url");ap.add_argument("--max-pages",type=int,default=PAGE_LIMIT);ap.add_argument("--timeout",type=int,default=20);ap.add_argument("--output")
    a=ap.parse_args();result=fetch_source_facts(a.url,a.max_pages,a.timeout);rendered=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:
        with open(a.output,"w",encoding="utf-8") as f:f.write(rendered+"\n")
    else:print(rendered)
if __name__=="__main__":main()
