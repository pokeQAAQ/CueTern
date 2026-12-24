"""A short-lived, per-command receipt for search text and its one Return."""
import asyncio
from dataclasses import dataclass
import re
import time
import unicodedata

import win32gui
from locator import RISKY,field_match


_QUOTES={"「":"」","“":"”","‘":"’",'"':'"',"'":"'", "『":"』"}
_NEGATED=re.compile(r"不要|不用|不准|不能|不需要|别(?:再|去|搜|查|开|玩|点|动)|先别|取消|"
                    r"先不(?:搜|查|开|玩)|等我|暂停|算了|不想|不许|不打开|不玩|不执行")
_TAIL=re.compile(r"然后|接着|接下来|顺便|同时|最后(?:再|帮|把|告诉|总结|列出|找到|点击)|之后(?:再|帮|给|去|点)|"
                 r"并(?:且|帮|给|从|把|将|选|找|挑|用|在|打|点|进|开|看|查|搜|玩|读|写|总|告|游|启)|"
                 r"再(?:点|开|按|把|将|找|查|打|发|输|搜|选|挑|进|去|写|读|给|帮|玩)|"
                 r"帮我|替我|给我|告诉我|记得|记住|注意是|要求是|我要你|需要你|你来|你自己|"
                 r"必须是|一定要|一直(?:到|玩)|直到|为止|结果(?:里|中)|自己(?:选|挑|找|开|玩|操作)|"
                 r"只需|如果|假如|否则|等一下|按(?:下)?回车|搜索框|地址栏|搜索结果中")
_ACTION=re.compile(r"打开|点开|点击|点进|进去|进入|启动|按下|切换到|输入到|写入|截图|读出|列出|滚动到|"
                   r"找(?:个|家|款|到|一下|一(?:款|个|家|条|篇|份|下|种|页|部))|"
                   r"(?:挑|选)(?:选|择)?(?:个|款|一[个家款条篇种]|其中|出|第|前|合适|最|可|能|要)|"
                   r"(?:开始|直接|接着|继续|自动|自己|进去|进入|随便|替我|帮我)(?:游戏|游玩|玩|开局|一局|找|选|操作)|"
                   r"玩到|(?:玩|开|来|完成|赢|打)一[局把场盘]|第一条|最上面|第[一二三四五六七八九十\d]+个(?:结果|网站|页面)")
_QUESTION=re.compile(r"如何|怎样|怎么|为什么|是什么|有什么|有哪些|在哪里|在哪儿|什么是|什么时候|"
                     r"多少|多少钱|哪个好|哪一款|有何|谁是|^(?:how|what|why|where|when|which)\b",re.I)
# A boundary on *work*, not on the subject being searched. Keep this single
# definition shared by the fast path, the planner and the answer verifier.
_WORK=re.compile(r"(?:再|并且?|然后|依次|分别|逐一|逐个|只|仅|从中)?(?:提取|摘录|汇总|归纳|概括|整理|列出|读出|"
                 r"找出|给出|筛选|筛出|保留|选出|比较|对比|统计|核对|总结|分析|查阅|标出|排除|过滤掉|"
                 r"按(?:照)?[^，,。;；]{1,13}?(?:排序|排列|升序|降序|排[列一下]|从[高低大小多少新旧远近]到)|"
                 r"(?:取|返回|显示|挑|看)(?:出)?前[一二两三四五六七八九十\d]+|"
                 r"(?:做|汇总|整理|列|排|制|转)成(?:一个|一份|一张)?(?:表|清单|列表)|"
                 r"(?:用|写成|简化成)[一二两三四五六七八九十几\d]+(?:句话?|段话?|个?字|行字)|"
                 r"挑(?:出|选|[一二两三四五六七八九十几\d]|(?=[\u3400-\u9fff]{1,12}的$))|"
                 r"分别(?:打开|查看|进入|阅读)|逐[个一](?:打开|查看|进入|阅读))")
_RESPONSE=re.compile(r"告诉我|回答|哪[里个些]|什么|怎么|如何|几点|时间|多少|阅读|读取|介绍|区别|"
                     r"查明|查看|看看|解释|念出|编号|查到|说出|翻译|核实内容")


def work_start(phrase):
    """Find an unquoted continuation. Quoted queries and how-to questions are data."""
    value=phrase.strip()
    if value and value[0] in _QUOTES and value.endswith(_QUOTES[value[0]]):
        return None
    match=_WORK.search(phrase)
    if not match:
        return None
    question=_QUESTION.search(phrase)
    if ((question and question.start()<match.start()) or re.search(r"(?:的?方法|教程|技巧|示例|指南|原理|攻略)$",value)) and not _TAIL.search(phrase):
        return None
    return match.start()


def needs_answer(phrase):
    return work_start(phrase) is not None or bool(_RESPONSE.search(phrase))


def simple_topic(phrase):
    """Fast path only for short topics or literal questions, never a whole utterance."""
    value=phrase.strip()
    if _QUESTION.search(value) and safe_search_query(value):
        return True
    return (work_start(value) is None and
            (len(re.sub(r"\s+","",value))<=7 or
             (len(value.split())<=4 and len(re.findall(r"[\u3400-\u9fff]",value))<=3)))
_SEARCH_CONTEXT=re.compile(r"搜(?:索|一下|一搜)|(?:搜索|查找|地址)(?:框|栏)|(?:上网|网上|网页|浏览器|必应|百度|^)(?:里|中)?(?:搜|查一下)")
_NO=r"(?:不要|不用|无需|不许|禁止|别|先不|不需要|取消)(?:再|给我|帮我|去|继续|上网|联网|直接)*"
_NO_SEARCH=re.compile(_NO+r"(?:搜(?:索|一下|一搜)?|查找|查一下)")
_NO_SUBMIT=re.compile(_NO+r"(?:按下?|敲|点(?:击)?|自动)?(?:回车|提交|搜索按钮|enter)|"
                      r"只(?:在[^，,。]{0,15}?(?:搜索框|搜索栏|地址栏)(?:中|里|内)?)?(?:输入|填入|填写|键入)",re.I)


def _direct_search(text):
    import web_intent
    request=web_intent._clean(unicodedata.normalize("NFKC",text))
    web=web_intent._WEB.match(request)
    search=web_intent._SEARCH.match(request[web.end():] if web else request)
    return bool(search and (web or search[1].startswith(("搜","查一下","查一查"))))


def safe_search_query(text:str)->str|None:
    """Validate one candidate query. Never guess a prefix or execute a suffix.

    Call with the *user's* quotation marks intact for a literal. A question
    about an action can itself be a query. A subsequent instruction cannot.
    """
    if not isinstance(text,str) or not 1<=len(text)<=96 or any(c in text for c in "\r\n\t|\\"):
        return None
    raw=text.strip()
    quoted=bool(raw and raw[0] in _QUOTES)
    if quoted:
        if len(raw)<3 or raw[-1]!=_QUOTES[raw[0]]:
            return None
        raw=raw[1:-1].strip()
    s=unicodedata.normalize("NFKC",raw)
    if not re.fullmatch(r"[\w .#+~(),、。?!-]{1,90}",s) or not re.search(r"\w",s) or s[0]=="." or ".." in s:
        return None
    import web_intent
    compact=s.replace(" ","")
    if web_intent._PRIVATE.search(compact) or RISKY.search(s):
        return None
    if quoted:
        return raw
    if _NEGATED.search(compact) or _TAIL.search(compact) or re.search(r"[,、。!]|[?].",s) or work_start(s) is not None:
        return None
    question=_QUESTION.search(compact) or _QUESTION.search(s)
    if question and not _ACTION.search(compact[:question.start()]):
        return raw
    if ("?" in s or _ACTION.search(compact) or web_intent.unsafe_topic(compact)
            or re.search(r"^(?:我的|我刚|这个|那个|上个|页面|文件夹|这里|那里|它$)|"
                         r"里面|以及|翻译|分析|总结|预览|网站里|的页面|看看能不能|能否|可否|是吗|是否|"
                         r"点错|点完|点过|点了|点好|点这里|点那里",compact)):
        return None
    return raw


def explicit_query(text):
    """Match a direct search or a named search box with an explicit submit."""
    import pilot
    import web_intent
    if (not text or len(text)>300 or web_intent._PRIVATE.search(text)
            or any(c in text for c in "\r\n\t|")):
        return ""
    single=pilot.parse(text,True)
    if single and single.kind=="search":
        return single.value
    if web_intent._NEGATIVE.search(text):
        return ""
    direct=web_intent.parse(text,simple=True)
    if direct and direct.steps[0].kind=="search":
        value=direct.steps[0].value
        if value in text and web_intent.safe_phrase(value) and safe_search_query(value):
            return value
    m=re.search(r"(?:搜索框|搜索栏|搜索输入框|搜索框里|查找框|地址栏)(?:里|内|中)?\s*[,，]?\s*"
                r"(?:输入一下|输入|键入|填入|写入)\s*(.{1,92}?)\s*[,，]?\s*"
                r"(?:然后|并且|并|再|之后)?\s*(?:按下|按|敲|点击)?(?:回车键?|提交搜索|搜索按钮|进行搜索)"
                r"(?:[ ，,。!！]|然后|并|再|后|$)",text)
    return (safe_search_query(m[1]) or "") if m else ""


def enter(cmd):
    return cmd.verb=="press" and cmd.args.get("keys") in (["return"],["enter"])


def search_control(el):
    """Windows search role, or corroborating exact automation ID and caption."""
    if not el.get("runtime") or not field_match(el,"search"):
        return False
    if el.get("searchRole"):
        return True
    aid=re.sub(r"[-_ ]","",el.get("aid") or "").lower()
    name=re.sub(r"\s+","",el.get("name") or "").lower()
    return bool(aid in {"searchbox","searchfield","searchinput","searchtextbox","findbox","findtext","findinpage"}
                and re.fullmatch(r"(?:(?:站内|系统|页面|网页|应用|本页)?(?:搜索|查找)(?:栏|框|输入框)?|search(?:box|field)?|findinpage)",name))


@dataclass(frozen=True)
class Field:
    hwnd:int
    runtime:str
    address:bool
    name:str
    aid:str
    query:str


class SearchEntry:
    def __init__(self,job):
        self.job=job
        self.pending=self.current=self.sent=None
        self.command=None
        self.until=0
        self.blocked=False
        self.query=""
        self.rejection=""
        flow=job.dialog.work
        self.source=flow.goal or flow.utterance
        self.direct=_direct_search(self.source)
        self.search_goal=self.direct or bool(_SEARCH_CONTEXT.search(self.source))
        if job.live and not job.demo and not job.point and not job.dialog.restored and flow.mode=="new":
            self.query=explicit_query(flow.utterance)
        request=re.sub(r"\s+","",self.source)
        # Quoted user text may itself describe a forbidden action. It is data.
        self.no_search=not self.query and self.search_goal and bool(_NO_SEARCH.search(request))
        self.draft=not self.query and self.search_goal and bool(_NO_SUBMIT.search(request))

    async def focus(self,query):
        import pilot
        import web_intent
        job=self.job
        hwnd=win32gui.GetForegroundWindow()
        if job.kill.stopped or not hwnd or hwnd==job.panel or not job.locator:
            return None
        data=await job.locator.native.ask(dict(op="focus",x=0,y=0))
        if not data or hwnd!=win32gui.GetForegroundWindow() or job.kill.stopped:
            return None
        el=data[0]
        name,aid=el.get("name") or "",el.get("aid") or ""
        if (el.get("secure") or not el.get("enabled") or el.get("role") not in {"Edit","ComboBox"}
                or RISKY.search(name+" "+aid) or web_intent._PRIVATE.search(name)):
            return None
        address=bool(el.get("toolbar") and pilot.browser_at(hwnd) and field_match(el,"address"))
        runtime=el.get("runtime","")
        if not address and not search_control(el):
            return None
        return Field(hwnd,runtime,address,name,aid,query)

    async def same(self,origin):
        if not origin or time.monotonic()>self.until:
            return False
        if await self.focus(origin.query)!=origin:
            return False
        req=dict(op="sameQuery" if origin.address else "sameSearch",query=origin.query,
                 runtime=origin.runtime,hwnd=origin.hwnd)
        result=await self.job.locator.native.ask(req)
        return (result==[True] and not self.job.kill.stopped and
                win32gui.GetForegroundWindow()==origin.hwnd and time.monotonic()<=self.until)

    async def prepare(self,cmd):
        self.command=self.current=None
        self.rejection=""
        job=self.job
        p=job.pilot
        if ((self.no_search and not self.draft and cmd.verb=="type" or
             (self.no_search or self.draft) and enter(cmd)) and await self.focus("")):
            self.invalidate()
            self.rejection="用户只要求填写，不能提交搜索。" if self.draft else "用户明确要求不要搜索。"
            return False
        if p and not p.disabled and p.issued:
            # LocalPilot verifies the toolbar and the exact query before and
            # after gate evaluation. It owns its own sequence receipts.
            if p.intent.kind=="search" and (cmd.verb=="type" or enter(cmd)):
                if not (p.field and p.check() and p.hwnd==win32gui.GetForegroundWindow()
                        and ((cmd.verb=="type" and p.step==2 and cmd.args.get("text")==p.intent.value)
                             or (enter(cmd) and p.step==3))):
                    self.invalidate()
                    return False
                self.command=cmd
            return True
        if cmd.verb=="type" and self.search_goal and getattr(job,"web_result",None) is None:
            proposed=cmd.args.get("text","")
            # A failed plan is not permission to submit the whole instruction.
            # Only a literal proven from the user's own wording can contain a
            # chain of commands. The model cannot add quotes to evade this.
            candidate=proposed.strip().strip("「」『』“”‘’\"'")
            if proposed and proposed!=self.query and not safe_search_query(candidate):
                echo=self.direct and re.sub(r"\s+","",candidate) in re.sub(r"\s+","",self.source)
                if echo or await self.focus(proposed):
                    self.invalidate()
                    self.rejection="未把整句要求输入搜索框。只提取主题关键词搜索，找到结果后再逐步执行剩余要求。"
                    return False
            if not self.query:
                self.blocked=False
        if enter(cmd) and self.blocked:
            return False
        if not self.query:
            return True
        if cmd.verb=="type" and cmd.args.get("text")==self.query:
            self.pending=None
            field=await self.focus(self.query)
            if field:
                if self.sent and self.sent.hwnd==field.hwnd:
                    self.invalidate()
                    return False
                self.command,self.current=cmd,field
                self.blocked=False
        elif enter(cmd) and self.pending:
            for delay in (0,.07,.14):
                if delay:
                    await asyncio.sleep(delay)
                if await self.same(self.pending):
                    self.command,self.current=cmd,self.pending
                    return True
            self.invalidate()
            return False
        elif cmd.verb in {"press","click","double","type","drag","hold"}:
            self.pending=None
            self.blocked=False
        return True

    def invalidate(self):
        self.pending=self.current=self.command=None
        self.blocked=True

    def delivered(self,cmd):
        if not self.current:
            return
        if cmd.verb=="type":
            self.until=time.monotonic()+8
            self.pending=self.current
        elif enter(cmd):
            self.sent=self.current
            self.blocked=True
            self.pending=None
        self.current=self.command=None

    def permits(self,cmd):
        return (self.command is cmd and not self.job.kill.stopped and
                (not self.current or self.current.hwnd==win32gui.GetForegroundWindow()))
