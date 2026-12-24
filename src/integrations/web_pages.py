"""Observable completion criteria for common public, read-only navigation."""
import asyncio
from dataclasses import dataclass
import re
import time
from urllib.parse import urlsplit,parse_qs,urlencode

from web_session import WebError,PageChanged,public_url

# Read only rendered titles and normal organic search links. Never send these
# strings to a command parser or treat a page's description as a user request.
_SUMMARY=r"""(() => {
 if(document.visibilityState!=='visible' || !document.body || document.readyState==='loading') return null;
 const text=document.body.innerText.trim().slice(0,380);
 const links=[];
 if(['cn.bing.com','www.bing.com','bing.com'].includes(location.hostname) && location.pathname==='/search'){
   for(const a of document.querySelectorAll('#b_results li.b_algo h2 a[href]')) {
     const title=a.innerText.trim().replace(/\s+/g,' ');
     if(!title || !a.getClientRects().length || a.closest('.b_ad,[aria-hidden=true]')) continue;
     links.push([title.slice(0,130), a.href.slice(0,2049)]);
     if(links.length===10) break;
   }
 }
 const blocked=/人机验证|验证你是人类|确认你不是机器人|人机身份验证|验证您是真人|正在验证您|just a moment|verify you are human|captcha|unusual traffic|访问受限|ERR_[A-Z_]{4,}|页面不存在|页面未找到|404 not found/i;
 return {url:location.href.slice(0,2049), title:document.title.trim().slice(0,140),
  visible:text.length, blocked:blocked.test(document.title+' '+text.slice(0,130)),links};
})()"""
_FIND=r"""function(term) {
 if(document.visibilityState!=='visible' || !document.body) return false;
 const sel=window.getSelection();
 if(!sel) return false;
 const needle=term.toLowerCase();
 const roots=[document.querySelector('#search-results'),document.querySelector('main,[role=main],article'),document.body];
 for(const root of new Set(roots)){
   if(!root) continue;
   const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
   for(let n=walker.nextNode(),i=0;n && i<45000;n=walker.nextNode(),i++){
     const parent=n.parentElement, ix=n.data.toLowerCase().indexOf(needle);
     if(ix<0 || !parent || parent.closest('script,style,noscript,form,select,input,textarea,[contenteditable=true],[aria-hidden=true]') ||
        !parent.getClientRects().length || getComputedStyle(parent).visibility!=='visible') continue;
     const region=new Range();
     region.setStart(n,ix); region.setEnd(n,ix+term.length);
     if(region.toString().toLowerCase()!==needle || !region.getClientRects().length) continue;
     parent.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
     const r=region.getBoundingClientRect();
     if(r.top<0 || r.bottom>innerHeight) window.scrollBy({top:r.top-innerHeight*.45,behavior:'instant'});
     const end=region.getBoundingClientRect();
     if(end.width<=0 || end.height<=0 || end.top>=innerHeight || end.bottom<=0) continue;
     sel.removeAllRanges();
     sel.addRange(region);
     return sel.toString().toLowerCase()===needle;
   }
 }
 return false;
}"""
_SCROLL=r"""function(direction) {
 if(document.visibilityState!=='visible') return null;
 const root=document.scrollingElement;
 if(!root) return null;
 const max=Math.max(0,root.scrollHeight-root.clientHeight), y=root.scrollTop;
 const step=Math.max(1,Math.floor(innerHeight*.8));
 const targets={start:0,end:max,up:Math.max(0,y-step),down:Math.min(max,y+step)};
 if(!Object.hasOwn(targets,direction)) return null;
 root.scrollTo({top:targets[direction],behavior:'instant'});
 return [y,root.scrollTop,max];
}"""
_LINK=r"""function(label) {
 if(document.visibilityState!=='visible') return [];
 const words=s=>s.replace(/\s+/g,'').toLowerCase();
 const hits=new Set();
 for(const a of document.querySelectorAll('a[href]')) {
   if(a.hasAttribute('download') || a.closest('[aria-hidden=true]') || !a.getClientRects().length ||
       getComputedStyle(a).visibility!=='visible' || words(a.innerText)!==words(label)) continue;
   hits.add(a.href.slice(0,2049));
   if(hits.size>1) break;
 }
 return Array.from(hits);
}"""
_SEARCH_FORMS=r"""(() => {
 if(document.visibilityState!=='visible') return [];
 const fields=[];
 for(const input of document.querySelectorAll('input[type=search],input[role=searchbox],form[role=search] input[type=text]')) {
   const form=input.form;
   if(!form || !input.getClientRects().length || input.disabled || input.readOnly ||
      form.method!=='get' || input.closest('[aria-hidden=true]') || getComputedStyle(input).visibility!=='visible' ||
      form.querySelector('input[type=password],input[type=file],textarea')) continue;
   fields.push([form.action.slice(0,2049),input.name.slice(0,60)]);
   if(fields.length>10) return [];
 }
 return fields;
})()"""
_RESULTS=r"""function(term) {
 if(document.visibilityState!=='visible' || !document.body) return '';
 const title=document.title;
 const text=(document.querySelector('main,[role=main]')||document.body).innerText.slice(0,8000);
 if(/no results|did not match|找不到相关|没有找到|没有相关结果/i.test(text)) return 'empty';
 if(/searching\.\.\.|preparing search|正在搜索|搜索中/i.test(text.slice(0,180))) return '';
 return /search|results|搜索|查找|检索/i.test(title+' '+text.slice(0,250)) &&
   (text.toLowerCase().includes(term.toLowerCase()) || document.querySelector('#search-results a[href]'))
   ?'results':'';
}"""


class Unavailable(WebError):
    """The page is usable but this step needs the ordinary visual planner."""


@dataclass(frozen=True)
class Page:
    url:str
    title:str
    links:tuple

    @property
    def host(self):
        return urlsplit(self.url).hostname


def clean(s,limit=62):
    return re.sub(r"[\s\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069|｜]+"," ",s).strip()[:limit]


def matches(page,term):
    dest=urlsplit(page.url)
    return (dest.scheme=="https" and page.host in {"cn.bing.com","www.bing.com","bing.com"}
            and dest.path=="/search" and parse_qs(dest.query).get("q")==[term] and bool(page.links))


async def ready(browser,check,*,query="",seconds=9):
    deadline=time.monotonic()+seconds
    previous=None
    while time.monotonic()<deadline:
        check()
        try:
            state=await browser.read(_SUMMARY,fresh=True)
        except PageChanged:
            state=None
        if state and state["blocked"]:
            raise WebError("网站暂时需要验证，没有继续操作这个页面。")
        if state and public_url(state["url"]) and state["title"] and state["visible"]>=3:
            page=Page(state["url"],clean(state["title"]),tuple((clean(t),u) for t,u in state["links"]))
            if page==previous and (not query or matches(page,query)):
                return page
            previous=page
        await asyncio.sleep(.16)
    raise WebError("没有读到可用的搜索结果。" if query else "网页还没有显示可读内容。")


async def search(browser,check,term):
    check()
    await browser.navigate("https://cn.bing.com/search?"+urlencode({"q":term}))
    return await ready(browser,check,query=term)


def search_destination(page,forms,term):
    """A plain same-origin GET search. Never submit a page's hidden fields."""
    choices=set()
    for action,name in forms:
        if not public_url(action) or not re.fullmatch(r"q|s|query|search|keyword|keywords|wd",name,re.I):
            continue
        uri=urlsplit(action)
        if (uri.scheme!="https" or uri.netloc!=urlsplit(page.url).netloc or uri.query or uri.fragment or
                not re.fullmatch(r"/(?:[\w.\-]+/)*(?:search|find|results|search-results)(?:\.html?|\.php|\.aspx)?/?",uri.path,re.I)
                or not navigable(action)):
            continue
        choices.add((action,name))
    if len(choices)!=1:
        raise Unavailable("站内搜索框需要重新定位。")
    action,name=choices.pop()
    return action+"?"+urlencode({name:term}),name


async def site_search(browser,check,page,term):
    fields=await browser.read(_SEARCH_FORMS)
    url,name=search_destination(page,fields,term)
    current=await browser.frame()
    if current["loaderId"]!=browser.document or current.get("url")!=page.url:
        raise PageChanged("网页已切换，旧的站内搜索框不再适用。")
    check()
    await browser.navigate(url)
    result=await ready(browser,check)
    if (result.host!=page.host or parse_qs(urlsplit(result.url).query).get(name)!=[term]):
        raise WebError("站内搜索发生了跳转，没有重复提交。")
    for _ in range(28):
        check()
        outcome=await browser.read(_RESULTS,argument=term)
        if outcome:
            return result,outcome
        await asyncio.sleep(.18)
    raise WebError("站内搜索已提交，暂未核实结果。")


# A result can call itself "official". Check an independently known domain;
# an unknown publisher goes to visual review rather than a title-only match.
_PUBLISHERS={
    "microsoft.com":"微软 microsoft windows edge xbox office",
    "apple.com":"苹果 apple iphone ipad",
    "python.org":"python",
    "github.com":"github",
    "bing.com":"必应 bing",
    "deepseek.com":"deepseek 深度求索",
    "openai.com":"openai",
    "nvidia.com":"nvidia 英伟达",
    "mozilla.org":"mozilla firefox 火狐",
    "google.com":"google 谷歌 chrome",
    "blender.org":"blender",
    "bilibili.com":"b站 哔哩哔哩 bilibili",
    "wikipedia.org":"维基百科 wikipedia",
    "baidu.com":"百度 baidu",
    "w3.org":"w3c",
    "rust-lang.org":"rust",
}


def publisher(term):
    key=re.sub(r"\s+|官方网站|官方文档|官网|官方|文档|网站|中文|主页","",term.lower())
    return next((host for host,names in _PUBLISHERS.items() if key in names.split()),"")


def belongs(host,domain):
    return bool(domain and (host==domain or host.endswith("."+domain)))


def navigable(url):
    if not public_url(url):
        return False
    dest=urlsplit(url)
    return not (dest.hostname.endswith(".bing.com") and dest.path.startswith(("/ck/","/aclick"))) and not re.search(
        r"/(?:signout|logout|checkout|oauth|authorize|delete|unsubscribe|buy|payment|pay)(?:/|$)",
        dest.path,re.I)


async def follow(browser,check,page,query,step):
    if step.kind=="link":
        links=await browser.read(_LINK,argument=step.value)
        if len(links)!=1:
            raise Unavailable("这个链接没有唯一匹配。")
        dest=links[0]
    elif step.kind=="official":
        site=publisher(query)
        dest=next((link for _,link in page.links if navigable(link) and
                   urlsplit(link).scheme=="https" and belongs(urlsplit(link).hostname,site)),"")
        if not dest:
            raise Unavailable("没有自动核实官网域名。")
    else:
        index=int(step.value)-1
        if index<0 or index>=len(page.links):
            raise Unavailable("暂未找到指定的搜索结果。")
        dest=page.links[index][1]
    if not navigable(dest):
        raise WebError("这条结果没有可直接打开的普通网页链接。")
    current=await browser.frame()
    if current["loaderId"]!=browser.document or current.get("url")!=page.url:
        raise PageChanged("网页已切换，原来的链接不再适用。")
    check()
    await browser.navigate(dest)
    result=await ready(browser,check)
    if result.url==page.url and dest!=page.url:
        raise WebError("打开链接后仍停在原页。")
    if step.kind=="official" and not (belongs(result.host,site) and result.url.startswith("https://")):
        raise WebError("结果跳转到了其他网站，未能核实官网。")
    return result


async def on_page(browser,check,page,step):
    check()
    if step.kind=="title":
        return "页面标题是「"+page.title+"」。"
    if step.kind=="list":
        titles=[title for title,_ in page.links[:int(step.value)]]
        if len(titles)<int(step.value):
            raise Unavailable("未读到足够的搜索结果。")
        return "　".join(f"{i}. {s[:38]}" for i,s in enumerate(titles,1))
    if step.kind=="find":
        for delay in (0,.18,.4,.65,.9):
            if delay:
                await asyncio.sleep(delay)
            check()
            if await browser.read(_FIND,argument=step.value):
                return "已在页面中定位「"+step.value+"」。"
        raise Unavailable("没有在可见正文中找到「"+step.value+"」。")
    if step.kind=="scroll":
        data=await browser.read(_SCROLL,argument=step.value)
        if data:
            old,new,limit=data
            if step.value in {"up","start"} and new<=1:
                return "已到页首。"
            if step.value in {"down","end"} and new>=limit-1:
                return "已到页尾。"
            if (step.value=="up" and new<old) or (step.value=="down" and new>old):
                return "已向"+("上" if new<old else "下")+"翻一屏。"
        raise Unavailable("页面没有按预期滚动。")
    raise Unavailable("下一步需要观察当前页面。")
