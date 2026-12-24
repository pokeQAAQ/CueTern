"""Local completion checks for a reading goal. Never give raw URLs to a model."""
from dataclasses import dataclass,field
import re
from urllib.parse import parse_qsl,urlsplit
import unicodedata
import web_pages as pages

_NUM=dict(zip("一二三四五六七八九十",range(1,11)),两=2)
_COUNT=r"([一二两三四五六七八九十]|\d{1,2})"
_TOP=re.compile(r"(?:打开|点击|阅读|查看|访问|查阅|比较|对比|进入|点开)(?:搜索结果中?的?)?前"+_COUNT+
                r"(?:条|个|项|篇|家)(?:搜索)?(?:结果|网站|页面|网页|文章|链接|报告)?")
_SOURCES=re.compile(r"(?:查看|从|浏览|查阅|阅读|参考|综合|比较|对比|核对|打开|选取|找到|分别取自|至少)"
                    r"(?:其中|至少|不同的?)?"+_COUNT+r"(?:个|家|份|条|篇|处|张)?(?:不同的?|独立的?)?"
                    r"(?:来源|站点|网站|网页|页面|资料|链接|文档|报告|文章|搜索结果)")
_LINK=re.compile(r"(?:打开|点开|进入|点击|访问|查阅|阅读|浏览|通读|进入后|原文|正文|首页内容|详情页|官网|官方网站|官方站点)")
_OFFICIAL=re.compile(r"(?:查阅|进入|点击|访问|阅读|打开|查看|浏览|从|在)(?:它的|该|其)?(?:官网|官方(?:网站|站点|主页))")
_LIST=re.compile(r"(?:保留|取|取出|返回|显示|给出|挑选?|挑出|筛出|列出|选出|留下|找出|找)前?"+_COUNT+
                 r"(?:条|个|项|家|篇|份|种|名|行|款|本|位|处|张|所|点)")
_TITLE=re.compile("标题|名称|叫什么|网址|域名|链接")
_CONTENT=re.compile("正文|内容|详情|总结|分析|归纳|汇总|区别|提取|对比|比较|摘录")


def number(match):
    if not match:
        return 0
    n=match[1]
    return int(n) if n.isdigit() else _NUM[n]


def page_key(url):
    """Fragments and tracking parameters don't turn one source into several."""
    u=urlsplit(url)
    params=tuple(sorted((k,v) for k,v in parse_qsl(u.query,keep_blank_values=True)
                        if not re.match(r"utm_|gclid$|fbclid$|ref$|source$|spm$",k,re.I)))
    return (u.hostname or "",u.path.rstrip("/"),params)


def normalized(value):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",value)).casefold()


@dataclass
class Review:
    minimum:int=0
    ranked:int=0
    items:int=0
    body:bool=False
    official:bool=False
    domain:str=""
    targets:tuple|None=None
    records:dict=field(default_factory=dict,repr=False)
    landed:dict=field(default_factory=dict,repr=False)

    @classmethod
    def parse(cls,goal,query):
        raw=normalized(goal)
        top=number(_TOP.search(raw))
        amount=max(top,number(_SOURCES.search(raw)),int(bool(_LINK.search(raw))))
        official=bool(_OFFICIAL.search(raw))
        body=not _TITLE.search(raw) or bool(_CONTENT.search(raw))
        return cls(amount,top,number(_LIST.search(raw)),body,official,pages.publisher(query) if official else "")

    def bind(self,links):
        # A changing search index may not silently replace the requested ranks.
        if self.ranked and self.targets is None and links:
            self.targets=tuple(page_key(u) for _,u in links[:self.ranked])

    def landed_at(self,target,actual):
        if self.targets and page_key(target) in self.targets:
            self.landed.setdefault(page_key(actual),page_key(target))

    def remaining(self):
        used={self.landed.get(row,row) for row in self.records}
        return tuple(row for row in self.targets or () if row not in used)

    def support(self,view,listing,quote):
        if listing and self.minimum:
            return "需要先打开目标原文，搜索页摘要不能代替所要求的页面。"
        key=page_key(view.url)
        if self.ranked and self.landed.get(key,key) not in (self.targets or ()):
            return "还需要查看原始搜索结果中指定的项目。"
        if self.official:
            if self.domain and not pages.belongs(view.host,self.domain):
                return "当前域名与指定官网不符。"
            if not self.domain and not re.search("官网|官方网站|官方站点|official site",view.title,re.I):
                return "当前页面缺少可核对的官网标识。"
        if self.body and (listing or self.minimum or self.items) and normalized(quote)==normalized(view.title):
            return "还缺支持答案的正文，只有标题不能核实内容。"
        return ""

    def save(self,view,quote):
        key=page_key(view.url)
        quotes=self.records.setdefault(key,[])
        if quote in quotes:
            return False
        quotes.append(quote)
        return True

    def check(self,view,listing,quote,answer):
        issue=self.support(view,listing,quote)
        if issue:
            return issue
        n=len(set(self.records)|{page_key(view.url)})
        if n<self.minimum:
            return f"还缺 {self.minimum-n} 份独立来源。先记下当前原文，再查其他来源。"
        if self.items>1:
            # Do not count an introductory line as a requested result.
            value=re.split(r"[:：]\s*",answer,maxsplit=1)[-1] if "：" in answer[:20] else answer
            rows=[x.strip() for x in re.split(r"[\n、；;，,。]|(?:以及|和)",value) if x.strip()]
            if len(set(rows))<self.items:
                return f"要求返回 {self.items} 项，当前答案的不同项目不足。"
        return ""

    def final_page(self,view):
        return self.minimum>1 and len(set(self.records)|{page_key(view.url)})>=self.minimum

    def instruction(self,view):
        if self.minimum>1:
            if self.final_page(view):
                return "已到最后一份资料。请直接用 answer 比较各项，数字照抄，区别用文字描述，quote 必须摘自本页。"
            return (f"需 {self.minimum} 份独立原文，已记录 {len(self.records)} 份。"
                    "找到本页支持原文就用 remember 记一次，程序负责返回查下一份。")
        if self.items>1:
            return f"至少列出 {self.items} 个不同条目，用顿号分隔，保留支持答案的原文。"
        if self.minimum:
            return "需要打开指定页面，以该页面可见的原文作答。"
        return ""
