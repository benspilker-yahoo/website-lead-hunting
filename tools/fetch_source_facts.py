#!/usr/bin/env python3
"""Bounded extraction of visible website facts, structured metadata, and independent image references."""
from __future__ import annotations
import argparse, json, re
from collections import deque
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urldefrag
from urllib.request import Request, urlopen
PAGE_LIMIT=8
BYTE_LIMIT=3_000_000
PRIORITY=("about","service","product","contact","location","team","gallery")
SOCIAL_HOSTS=("facebook.","instagram.","linkedin.","youtube.","x.com","twitter.","pinterest.","tiktok.")
HIDDEN_TAGS={"script","style","noscript","template","svg","canvas"}
PLACEHOLDER_EMAILS={"user@domain.com","email@example.com","name@example.com","test@test.com"}
BAD_EMAIL_HOSTS={"sentry.wixpress.com","wixpress.com","example.com","domain.com","localhost"}
def clean(v): return re.sub(r"\s+"," ",str(v or "")).strip()
def canonical(u):
 p=urlsplit(urldefrag(u)[0]);return p._replace(fragment="",query="").geturl().rstrip("/")
def normalized_host(u): return (urlsplit(u).hostname or "").lower().removeprefix("www.")
def same_site(a,b): return bool(normalized_host(a)) and normalized_host(a)==normalized_host(b)
def rank_url(u):
 path=urlsplit(u).path.lower();return min((i for i,w in enumerate(PRIORITY) if w in path),default=len(PRIORITY))
def absolute_http(base,value):
 if not value:return None
 result=urljoin(base,value.strip());return result if urlsplit(result).scheme in ("http","https") else None
def valid_email(value):
 value=clean(value).strip(".,;:()<>[]{}").lower()
 if value in PLACEHOLDER_EMAILS or len(value)>254 or value.count("@")!=1:return None
 local,host=value.rsplit("@",1)
 if not local or len(local)>64 or host in BAD_EMAIL_HOSTS or "." not in host or ".." in value:return None
 if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_\`{|}~-]+",local):return None
 if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}",host):return None
 return value
def valid_phone(value):
 digits=re.sub(r"\\D","",value or "")
 if len(digits)==11 and digits.startswith("1"):digits=digits[1:]
 if len(digits)!=10 or digits[0] in "01" or digits[3] in "01" or digits[3:6]=="555" or len(set(digits))==1:return None
 return digits
def parse_srcset(value):
 out=[]
 for part in (value or "").split(","):
  bits=part.strip().split()
  if bits:out.append({"url":bits[0],"descriptor":bits[1] if len(bits)>1 else None})
 return out
class PageParser(HTMLParser):
 def __init__(self,base_url):
  super().__init__(convert_charrefs=True);self.base_url=base_url;self.links=[];self.text=[];self.headings=[]
  self.contact={"phones":[],"emails":[],"addresses":[],"hours":[],"social_links":[],"contact_urls":[]}
  self.forms=[];self._heading=None;self._form=None;self._in_address=False;self.meta=[];self.jsonld=[];self.images=[];self.stylesheets=[];self._title=False;self._suppressed=[];self._jsonld_parts=[];self._jsonld_depth=0
 def handle_starttag(self,tag,attrs):
  a=dict(attrs);tag=tag.lower()
  if self._suppressed:
   if tag not in {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}:self._suppressed.append(tag)
   return
  if tag in HIDDEN_TAGS:
   self._suppressed.append(tag)
   if tag=="script" and "ld+json" in (a.get("type") or "").lower():self._jsonld_depth=len(self._suppressed);self._jsonld_parts=[]
   return
  style=(a.get("style") or "").lower().replace(" ","")
  if "hidden" in a or (a.get("aria-hidden") or "").lower()=="true" or "display:none" in style or "visibility:hidden" in style:
   self._suppressed.append(tag);return
  if tag in ("h1","h2","h3","h4"):self._heading={"tag":tag,"text":""}
  if tag=="a" and a.get("href"):
   raw=a["href"].strip()
   if raw.lower().startswith("mailto:"):
    e=valid_email(raw[7:].split("?")[0])
    if e:self.contact["emails"].append(e)
   elif raw.lower().startswith("tel:"):
    ph=valid_phone(raw[4:].split("?")[0])
    if ph:self.contact["phones"].append(ph)
   else:
    href=absolute_http(self.base_url,raw)
    if href:
     self.links.append(href)
     if "contact" in href.lower():self.contact["contact_urls"].append(href)
     if any(x in (urlsplit(href).hostname or "").lower() for x in SOCIAL_HOSTS):self.contact["social_links"].append(href)
  if tag=="meta" and a.get("content"):self.meta.append({"name":a.get("name") or a.get("property") or a.get("itemprop") or "","content":a["content"]})
  if tag=="link" and a.get("href") and "stylesheet" in (a.get("rel") or "").lower():
   h=absolute_http(self.base_url,a["href"])
   if h:self.stylesheets.append(h)
  if tag=="form":self._form={"action":absolute_http(self.base_url,a.get("action","")) or self.base_url,"method":a.get("method","get").lower(),"id":a.get("id"),"name":a.get("name"),"fields":[]}
  if tag in ("input","select","textarea","button") and self._form is not None:self._form["fields"].append({"tag":tag,"type":a.get("type","text" if tag=="input" else tag),"name":a.get("name"),"id":a.get("id"),"required":"required" in a,"placeholder":a.get("placeholder"),"autocomplete":a.get("autocomplete")})
  if tag=="address":self._in_address=True
  if tag=="img":
   src=a.get("src") or a.get("data-src") or a.get("data-lazy-src") or a.get("data-original") or a.get("data-original-src")
   self.images.append({"kind":"img","url":absolute_http(self.base_url,src),"raw_src":src,"srcset":a.get("srcset") or a.get("data-srcset"),"alt":a.get("alt",""),"width":a.get("width"),"height":a.get("height"),"loading":a.get("loading"),"class":a.get("class"),"id":a.get("id"),"discovery":"img"})
  if tag=="source" and (a.get("srcset") or a.get("src")):self.images.append({"kind":"source","url":absolute_http(self.base_url,a.get("src")),"srcset":a.get("srcset"),"media":a.get("media"),"type":a.get("type"),"discovery":"picture/source"})
  if tag=="video" and a.get("poster"):self.images.append({"kind":"video_poster","url":absolute_http(self.base_url,a["poster"]),"discovery":"video[poster]"})
  for m in re.findall(r"""url\\(\\s*['"]?([^'")]+)""",a.get("style",""),re.I):self.images.append({"kind":"css_background","url":absolute_http(self.base_url,m),"discovery":"inline_style"})
  for attr in ("data-bg","data-background","data-background-image"):
   if a.get(attr):self.images.append({"kind":"lazy_background","url":absolute_http(self.base_url,a[attr]),"discovery":attr})
 def handle_endtag(self,tag):
  tag=tag.lower()
  if self._suppressed:
   if tag in self._suppressed:
    while self._suppressed:
     popped=self._suppressed.pop()
     if popped=="script" and self._jsonld_parts:
      try:self.jsonld.append(json.loads("".join(self._jsonld_parts)))
      except Exception:self.jsonld.append({"_parse_error":True,"raw_length":len("".join(self._jsonld_parts))})
      self._jsonld_parts=[]
     if popped==tag:break
   return
  if tag in ("h1","h2","h3","h4") and self._heading:
   if clean(self._heading["text"]):self.headings.append({"tag":self._heading["tag"],"text":clean(self._heading["text"])})
   self._heading=None
  if tag=="form" and self._form is not None:self.forms.append(self._form);self._form=None
  if tag=="address":self._in_address=False
 def handle_data(self,data):
  if self._suppressed:
   if self._jsonld_depth and len(self._suppressed)==self._jsonld_depth:self._jsonld_parts.append(data)
   return
  value=clean(data)
  if not value:return
  self.text.append(value)
  if self._heading is not None:self._heading["text"]+=" "+value
  if self._in_address:self.contact["addresses"].append(value)
  for raw in re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,}",data,re.I):
   e=valid_email(raw)
   if e:self.contact["emails"].append(e)
  for raw in re.findall(r"(?:\\+?1[ .-]?)?\\(?\\d{3}\\)?[ .-]\\d{3}[ .-]\\d{4}",data):
   ph=valid_phone(raw)
   if ph:self.contact["phones"].append(ph)
  if re.search(r"\\b(mon|tue|wed|thu|fri|sat|sun)(day)?\\b",value,re.I) and re.search(r"\\b(am|pm|closed|open)\\b",value,re.I):self.contact["hours"].append(value[:240])
def fetch_bytes(url,timeout,limit=BYTE_LIMIT):
 req=Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; LeadEvidenceBot/1.2)"})
 with urlopen(req,timeout=timeout) as response:
  data=response.read(limit+1)
  if len(data)>limit:raise ValueError("response_exceeds_byte_limit")
  return response.geturl(),response.headers,data
def extract_page(url,timeout=20,expected_site=None):
 final,headers,raw=fetch_bytes(url,timeout)
 if expected_site and not same_site(expected_site,final):
  return {"url":url,"final_url":final,"status":"off_domain_redirect_rejected","redirect_rejected":True,"expected_host":normalized_host(expected_site),"final_host":normalized_host(final),"content_type":headers.get("Content-Type",""),"links":[],"facts":[],"contact":{},"forms":[],"source_assets":[]}
 ctype=headers.get("Content-Type","")
 if "html" not in ctype.lower():return {"url":url,"final_url":final,"status":"non_html","content_type":ctype,"links":[],"facts":[],"contact":{},"forms":[],"source_assets":[]}
 parser=PageParser(final);parser.feed(raw.decode(headers.get_content_charset() or "utf-8",errors="replace"))
 contacts={k:list(dict.fromkeys(v)) for k,v in parser.contact.items()};facts=[]
 for key,vals in contacts.items():
  for val in vals:
   if clean(val):facts.append({"type":key[:-1] if key.endswith("s") else key,"value":clean(val),"source_url":final,"evidence":"visible text or explicit contact markup","confidence":"observed"})
 return {"url":url,"final_url":final,"status":"ok","content_type":ctype,"title":next((m["content"] for m in parser.meta if m["name"].lower() in ("title","og:title")),None),"structured_metadata":{"meta":parser.meta,"json_ld":parser.jsonld},"headings":parser.headings,"text_excerpt":clean(" ".join(parser.text))[:10000],"facts":facts,"contact":contacts,"forms":parser.forms,"form_presence":"present" if parser.forms else "not_detected_in_static_markup","links":parser.links,"stylesheet_urls":list(dict.fromkeys(parser.stylesheets)),"source_assets":parser.images}
def enrich_stylesheet_assets(page,timeout=10,max_stylesheets=5):
 discovered=[]
 for css_url in page.get("stylesheet_urls",[])[:max_stylesheets]:
  try:
   final,headers,raw=fetch_bytes(css_url,timeout,1_000_000)
   if "css" not in headers.get("Content-Type","").lower() and not final.lower().endswith(".css"):continue
   css=raw.decode(headers.get_content_charset() or "utf-8",errors="replace")
   for m in re.findall(r"""url\\(\\s*['"]?([^'")]+)""",css,re.I):
    u=absolute_http(final,m)
    if u:discovered.append({"kind":"css_background","url":u,"discovery":"external_stylesheet","stylesheet_url":final})
  except Exception as exc:page.setdefault("extraction_warnings",[]).append({"url":css_url,"stage":"stylesheet","error_type":type(exc).__name__})
 page.setdefault("source_assets",[]).extend(discovered);return page
def fetch_source_facts(start_url,max_pages=PAGE_LIMIT,timeout=20):
 start=canonical(start_url)
 if urlsplit(start).scheme not in ("http","https") or not urlsplit(start).hostname:raise ValueError("start_url_must_be_http_or_https")
 queue=deque([start]);seen=set();pages=[];errors=[];redirects=[]
 while queue and len(seen)<max(1,min(int(max_pages),PAGE_LIMIT)):
  current=queue.popleft()
  if current in seen:continue
  seen.add(current)
  try:page=extract_page(current,timeout,expected_site=start)
  except Exception as exc:errors.append({"url":current,"status":"fetch_error","error_type":type(exc).__name__,"reason":str(exc)[:180]});continue
  if page.get("redirect_rejected"):redirects.append({k:page.get(k) for k in ("url","final_url","expected_host","final_host","status")})
  if page.get("status")=="ok":enrich_stylesheet_assets(page,timeout)
  pages.append(page)
  links=sorted({canonical(x) for x in page.get("links",[]) if same_site(start,x)},key=lambda x:(rank_url(x),x))
  for item in links:
   if item not in seen and item not in queue:queue.append(item)
 facts=[f for p in pages for f in p.get("facts",[])];contacts={}
 for p in pages:
  for k,vals in p.get("contact",{}).items():contacts.setdefault(k,[]).extend(vals)
 contacts={k:list(dict.fromkeys(v)) for k,v in contacts.items()}
 return {"schema_version":"1.2","source_url":start,"crawl_limits":{"max_pages":max(1,min(int(max_pages),PAGE_LIMIT)),"max_response_bytes":BYTE_LIMIT},"pages_reviewed":[{"url":p.get("final_url",p["url"]),"requested_url":p["url"],"status":p["status"]} for p in pages],"redirects_rejected":redirects,"facts":facts,"contact":contacts,"form_schema":[{"page_url":p.get("final_url"),"forms":p.get("forms",[]),"status":p.get("form_presence","unknown")} for p in pages],"structured_metadata":[{"page_url":p.get("final_url"),**p.get("structured_metadata",{})} for p in pages if p.get("structured_metadata")],"source_assets":[{"page_url":p.get("final_url"),**asset} for p in pages for asset in p.get("source_assets",[])],"unsupported_or_missing":errors,"page_records":pages}
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("url");ap.add_argument("--max-pages",type=int,default=PAGE_LIMIT);ap.add_argument("--timeout",type=int,default=20);ap.add_argument("--output");a=ap.parse_args();result=fetch_source_facts(a.url,a.max_pages,a.timeout);rendered=json.dumps(result,ensure_ascii=False,indent=2)
 if a.output:
  with open(a.output,"w",encoding="utf-8") as f:f.write(rendered+"\\n")
 else:print(rendered)
if __name__=="__main__":main()
