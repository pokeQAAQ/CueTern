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
 const blocked=/人机验证|验证你是人类|确认你不是机器人|人机身份验证|验证您是真人|正在验证您|just a moment|verify you are human|captcha|unusual traffic|访问受限/i;
 const missing=/ERR_[A-Z_]{4,}|页面不存在|页面未找到|404 not found|page not found/i;
 return {url:location.href.slice(0,2049), title:document.title.trim().slice(0,140),
  visible:text.length, blocked:blocked.test(document.title+' '+text.slice(0,130)),missing:missing.test(document.title+' '+text.slice(0,130)),links};
})()"""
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
 const area=document.querySelector('#search-results,[data-search-results]');
 const root=area||document.querySelector('main,[role=main]')||document.body;
 const shown=e=>!e.closest('[hidden],[inert],[aria-hidden=true]') && e.getClientRects().length &&
   getComputedStyle(e).visibility==='visible' && getComputedStyle(e).opacity!=='0';
 if(!shown(root)) return '';
 const text=root.innerText.trim().slice(0,8000);
 if(!text) return '';
 const loading=/searching\b|preparing search|正在搜索|搜索中|正在检索|加载中/i.test(text.slice(0,180));
 const target=term.toLowerCase().replace(/\s+/g,'');
 const includes=s=>s.toLowerCase().replace(/\s+/g,'').includes(target);
 if(area) {
   // Sphinx and other client-side indexes render an invisible heading
   // permalink long before any results exist. Some stream useful rows
   // while the heading still says "searching".
   const rows=area.querySelectorAll('a[href]');
   for(let i=0;i<Math.min(rows.length,300);i++){
     const a=rows[i], href=(a.getAttribute('href')||'').trim();
     if(!href || href==='#' || !shown(a) || a.closest('form,[download]')) continue;
     const title=a.innerText.trim();
     if(title && (!loading || includes(title))) return 'results';
   }
 }
 if(loading) return '';
 if(/no results|did not match|找不到相关|没有找到|没有相关结果|没有匹配到|未找到相关|无匹配结果/i.test(text.slice(0,500))) return 'empty';
 return /search|results|搜索|查找|检索/i.test(document.title+' '+text.slice(0,250)) && includes(text)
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
        if state and state.get("missing"):
            raise WebError("这个链接没有返回可用的网页。")
        if state and public_url(state["url"]) and state["title"] and state["visible"]>=3:
            page=Page(state["url"],clean(state["title"]),tuple((clean(t),u) for t,u in state["links"]))
            if page==previous and (not query or matches(page,query)):
                return page
            previous=page
        await asyncio.sleep(.16)
    if query:
        raise Unavailable("没有读到可用的搜索结果。")
    raise WebError("网页还没有显示可读内容。")


async def search(browser,check,term):
    check()
    await browser.navigate("https://cn.bing.com/search?"+urlencode({"q":term}))
    return await ready(browser,check,query=term)


_TERM_FIELDS=frozenset(("q","s","query","search","keyword","keywords","wd"))


def search_destination(page,forms,term):
    """A plain same-origin GET search. Never submit a page's hidden fields."""
    choices=set()
    for action,name in forms:
        if not public_url(action) or name.lower() not in _TERM_FIELDS:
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
    return result,await wait_for_results(browser,check,term)


async def wait_for_results(browser,check,term,*,seconds=18):
    """Observe one submitted search, including on resume. Never submit it again."""
    check()
    initial=await browser.frame()
    url=initial.get("url","")
    if initial.get("loaderId")!=browser.document or not public_url(url):
        raise PageChanged("站内搜索页面已经切换。")
    params=parse_qs(urlsplit(url).query)
    if not any(v==[term] and k.lower() in _TERM_FIELDS for k,v in params.items()):
        raise PageChanged("站内搜索词已经改变，没有沿用原结果。")
    deadline=time.monotonic()+seconds
    delay=.12
    while time.monotonic()<deadline:
        check()
        outcome=await browser.read(_RESULTS,argument=term)
        check()
        if outcome in ("results","empty"):
            current=await browser.frame()
            check()
            if (current.get("loaderId")!=initial["loaderId"] or
                    current.get("url","").split("#")[0]!=url.split("#")[0]):
                raise PageChanged("等待时搜索页面已经切换，未沿用原结果。")
            return outcome
        await asyncio.sleep(delay)
        delay=min(.42,delay*1.25)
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


async def on_page(browser,check,page,step,progress=None):
    import web_view
    check()
    if step.kind=="title":
        return "页面标题是「"+page.title+"」。"
    if step.kind=="list":
        titles=[title for title,_ in page.links[:int(step.value)]]
        if len(titles)<int(step.value):
            raise Unavailable("未读到足够的搜索结果。")
        return "　".join(f"{i}. {s[:38]}" for i,s in enumerate(titles,1))
    if step.kind=="find":
        if await web_view.seek(browser,check,page.url,step.value,direction=step.direction,progress=progress):
            return "已在页面中定位「"+step.value+"」。"
        raise Unavailable("已经滚动查找，仍未匹配「"+step.value+"」。")
    if step.kind=="scroll":
        return await web_view.scroll(browser,check,page.url,step.value,progress=progress)
    raise Unavailable("下一步需要观察当前页面。")
