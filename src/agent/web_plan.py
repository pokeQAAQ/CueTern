"""Turn a public query and its follow-up goals into observable web stages."""
from dataclasses import replace
import re
import goal
import surface
from goal import Outline,compact,safe_steps as _safe_task_steps
from pace import shorten
from search_entry import safe_search_query,work_start,needs_answer
import web_intent as web


_ATTACHED=re.compile(r"(?:当前(?:页|窗|应用|界面|游戏|浏览器)|本地|文件夹|桌面|资源管理器|模拟器|搜索框|地址栏|输入框|输入文字|打字|粘贴|键入|站内(?:搜|查|找)|页内(?:搜|查|找|定位)|此电脑|在(?:这个|该|此)窗口|我的(?:文件|游戏|电脑|设备)|内网|APP里)",re.I)
_SPEECH=re.compile(r"(?:帮我|给我|你来|麻烦|请|能不能|想要|我要|我想|记住|记得|我要的是|注意|找一[款个家]|找个|挑一[个款家]|选一[款个家]|选个|任选|随便找|任意一|自己(?:去|来|找|选)|接下来|然后|接着|最后|开始游玩|玩一[把局]|玩到|帮忙|我要玩|顺便|再帮|打开它|告诉我|对比一下|比较一下|帮我把)")
_PLAY=re.compile(r"游玩|开始游戏|开始玩|玩一(?:把|局|下)|(?:开|来|打)一[局把]|开局|试玩|玩起来|玩到|打到|打赢|玩赢|赢一[局把]|直到赢|玩(?:个|玩|网页版|在线版)|(?:在线|上网|我想|我要|直接|帮我|进去|自己|打开就)玩|通关|获胜|胜利")
_WIN=re.compile("胜利|获胜|通关|打赢|玩赢|取得胜利|赢(?:一局|一把|一下|了|为止|下|得)|直到赢|玩到赢|取胜")
_EXPLICIT=re.compile("浏览器|远程网页|上网|网上|在线|网络上|联网|网站|网页|官网|必应|bing|chrome|edge|百度|搜索|搜一搜|搜一下|查一下|帮我搜|^搜|^查找|^查询|帮我查|查一查|帮我找一下|帮我找个|给我找一款|找一家",re.I)
_LEARN=re.compile("教程|攻略|教学|技巧|规则|玩法|怎么|如何|怎样|为什么|能否|有没有|能不能玩|[?？]|[吗嘛]$|只(?:用|看|查|找|搜)|能玩(?:的)?[吗嘛]")
_NEGATIVE=re.compile("别(?:开|玩|点|进|动|找|搜)|不要|不用|禁止|不许|取消|不需要|暂时不|别再|不要再|不想|不准|如果|假如|否则|等我|不玩|不打开")
_NO_INSTALL=re.compile("(?:免|不用|不需要|不能|不要|无需|不想|不必)(?:再)?(?:下载安装|下载|安装|登录|注册|付费|充值|花钱|客户端)")
_DETAIL=re.compile(r"(?:找一[个款家]|选一[个款家]|随便找|挑一[个款家]|给我找|找个|能直接|能在.{1,8}玩|支持|只要|记住|记得|挑选|筛选|比较|对比|总结|整理|告诉我|分析|打开它|推荐一个|找出|找到|核实|然后|接着|顺便|最后|并且|依次|开始|一直|直到|再(?:看|查|帮|打|点|进|给|找|告)|并(?:进入|查看|比较|打开|找|游玩|告诉|选)|[，,。;；、])")
_LEADING=re.compile(r"^(?:(?:打开|进入|使用|用|在|启动|先去|切换到)?(?:默认)?(?:谷歌浏览器|浏览器|chrome|edge|必应|Bing|网页|网上|上网|官网|在线|联网)(?:中|里|上|内)?|(?:你|请|先|帮我|麻烦你?|直接|我想要?|我要|给我|去|替我|再|然后|接着|打开|搜索一下|搜索|搜一下|搜|查一下|查询|查找|找一下|找一个|找一款|找个|找|挑选|挑一个|选一款|玩一下|玩|看看|一下|能玩|能直接玩|能在线玩|可以玩|可以在线玩|可以直接玩|的|一款|一个|个|来个)|[\s,。!、：:;])+",
                    re.I)
_BOUNDARY=re.compile(r"[,，；;。!！、]|(?:帮我|给我|记得|记住|要能|一定|找一[款个家]|找个|选个|挑个|选一[个款家]|找出|找到|自己|并且|然后|接着|最后|开始|开一局|玩一局|游玩|进入|并(?:开始|打开|玩|选择)|打开第|打开(?:一|它)|直到|玩到|获得胜利|获胜|打赢|在线玩|网页(?:上|直接)?玩|告诉我|对比|比较|阅读|总结|整理|核对|点击|试一试|试玩|可以直接|挑一[款个])")
_MORE=re.compile(r"(?:找个|找一款|挑一个|选一个|换一款|换一个|这个|它|继续|就要|记得|我要的是|我是说|上个|刚才的|开始玩|开始游玩|在线玩|直接玩|玩一局|开始游戏)")
def _subject(value,source):
    """The model may extract a span. It cannot invent new search words."""
    value=re.sub(r"\s+"," ",value.strip(" 「」『』“”‘’\"'，。,!"))
    if not value or len(value)>54:
        return ""
    # "Python 文档 标准库" can be grounded across the user's verb "找出".
    tail=compact(source)
    for term in value.split():
        key=compact(term)
        if not key or key not in tail:
            return ""
        tail=tail.partition(key)[2]
    if (_SPEECH.search(value) or _DETAIL.search(value) or _BOUNDARY.search(value)
            or not web.safe_phrase(value) or not safe_search_query(value)):
        return ""
    if re.fullmatch(r"(?:在线|网页|网页版|网站|游戏|这个|一个|任选|随便|一款|一款游戏|能玩的|免费|任意|搜索|找个|这款|网站名|第一个|推荐|资料)",value):
        return ""
    return value


def topic_hint(raw,playing):
    core=re.sub(r"^(?:帮忙|麻烦一下|你能不能|你能|你帮忙|来帮我)","",raw)
    if playing:
        core=_NO_INSTALL.sub("",core)
        core=re.sub(r"网页(?:游戏版|版本|版)|在线(?:版本|版)|浏览器(?:版本|版)|单机版","",core)
    core=re.sub(r"^((?:请|帮我|给我|先)*)(?:上网|在网上|网上|到网上)查(?!看|找|询|一下)",r"\1搜索",core)
    core=_LEADING.sub("",core.strip(" ,，。"))
    core=re.sub(r"^(?:在)?(?:网上|网络上)?(?:搜一下|查找|搜索|查询|查一下)","",core)
    core=re.sub(r"^(?:一把|一局|一款|一个|直接玩|来一局|打一局)","",core) if playing else core
    start=work_start(core)
    if start is not None:
        core=core[:start]
    core=_BOUNDARY.split(core,1)[0]
    if playing:
        core=re.sub(r"(?:的?网页版|的?网页游戏|的?在线版|在线|免费|单机|的游戏|游戏|然后|并|玩|帮我|给我|直接|的|再|能|一款|一个|找)$","",core.strip())
    else:
        core=re.sub(r"(?:再|并|替我|帮我)$","",core.strip())
    core=re.sub(r"(?:你|你先|你帮|那你|帮我|请你)$","",core.strip())
    return _subject(core,raw)


def _eligible_web(s):
    stripped=_NO_INSTALL.sub("",s).replace("要不要","是否")
    if (_ATTACHED.search(s) or _NEGATIVE.search(stripped) or web.unsafe_topic(stripped)
            or web._PRIVATE.search(stripped.replace("当前页面","该页面"))):
        return False
    return bool(_EXPLICIT.search(s) or re.match(r"^(?:给我|帮我|请|麻烦)*找[两三四五六七八九十\d]+(?:家|处|所|座)",s)
                or _PLAY.search(s) and re.search(r"^(?:请|帮我|给我|你|直接|先|我要|我想|可以)*找",s))


def _is_play(s):
    if re.search(r"(?:搜索|搜一下|搜一搜|^搜|查一下)",s) and not re.search(
            r"开始|玩一|开局|开一|来一|打赢|玩赢|赢一[局把]|直到赢|获得胜利|获胜|游玩|试玩|进去玩|自己玩|进去来",s):
        return False
    intent=re.sub(r"(?:(?:能|可以|支持|供人)(?:直接|在线|在网页|在浏览器|免费)*)?(?:在线玩|直接玩|游玩)(?=的)|可玩(?:的)?","",s)
    return bool(_PLAY.search(intent) and not _LEARN.search(s) and not _NEGATIVE.search(_NO_INSTALL.sub("",s)))


def _suffix(query,playing,s):
    if playing and "在线玩" not in query and "网页" not in query:
        return query+" 在线玩 网页版"
    if "官网" in s and "官网" not in query and "官方" not in query:
        return query+" 官网"
    return query


def _anchor(existing):
    if existing and existing.steps[0].kind=="search":
        return existing.steps[0].value
    return ""


def _phases(advice,action):
    """Map the model's subtasks to milestones the executor can verify."""
    def pick(pattern,standard):
        for row in advice:
            if (len(row)<=20 and re.search(pattern,row) and not _SPEECH.search(row)
                    and not re.search("已完成|已经|已进入|已开局|网络对战|联机|多人|登录|对局|http|[\\/]",row)):
                return row
        return standard
    if action in ("play","win"):
        labels=(pick(r"(?:筛选|选择|确定|挑选).*(?:版本|入口|网站|网页|在线玩)","筛选可以在线玩的版本"),
                pick(r"(?:核实|确认|检查).*(?:进入游戏|开局|开始游戏|启动成功)","进入单人模式并核实开局"))
        if action=="win":
            labels+=(pick("(核实|确认|验证).*(胜利|获胜|通关|取胜)","游玩并核实是否获胜"),)
        return labels
    return (pick(r"(?:筛选|选择|查找|找到).{1,13}(?:资料|网页|页面|入口|网站|链接)","选择符合条件的入口"),
            pick("(核实|确认|检查|核对|提取|阅读|读取|比较|总结|汇总|归纳).+",
                 "核对内容并回答" if action=="read" else "核实目标页面"))


def build(raw,obj,existing,prior="",*,owned=True):
    playing=_is_play(raw)
    win=playing and bool(_WIN.search(raw))
    action="win" if win else "play" if playing else "read" if needs_answer(raw) else (
        "open" if re.search(r"打开|找到|选择|进入|选一|找一|挑一|点击",raw) else "search")
    public=bool(obj and obj["scope"]=="web")
    after=goal.exact(raw,obj.get("after","")) if public else ""
    prefix=raw.rpartition(after)[0].strip(" ,，;。") if after else ""
    # A second goal may have unfamiliar wording. It must still be a literal
    # suffix of the user's request, with the subject grounded before it.
    split=bool(prefix and len(after)>=2 and _subject(obj["topic"],prefix))
    suggested=_subject(obj["topic"],prefix if split else raw) if public else ""
    hint=topic_hint(prefix if split else raw,playing)
    original=_anchor(existing)
    precise=_subject(original,raw)
    if playing:
        # Never drop identifiers, e.g. the 2 in a game title or a specific variant.
        if hint and (not suggested or (compact(suggested) in compact(hint)
                    and re.search(r"\d|[一二三四五六七八九十]|[IiⅤⅣ]{2,}",hint[len(suggested):]))
                    or re.search("网页版|在线版|游玩|选一|找一|开始",suggested)):
            suggested=hint
        if suggested and re.search(r"(?:网页|在线|浏览器|单机)版$",suggested):
            suggested=re.sub(r"(?:网页|在线|浏览器|单机)版$","",suggested).strip()
    elif existing and len(existing.steps)>1 and precise and not _DETAIL.search(precise):
        suggested=precise
    topic=suggested or hint or precise
    if prior and _MORE.search(raw) and (not topic or topic in {"记得","这个","帮我","打开","来个","在线的","一款","刚才那个"}):
        topic=prior
    if not topic:
        return None
    query=_suffix(topic,playing,raw)
    if not web.safe_phrase(query):
        return None
    conditions=goal.conditions(obj,raw)
    advice=_safe_task_steps(obj,raw) if obj and obj["scope"]=="web" else ()
    query_step=web.Step("search",query)
    engine=existing.browser if existing else ("Chrome" if re.search("Chrome|谷歌浏览器",raw,re.I) else
                                              "Edge" if re.search("Edge",raw,re.I) else "")
    reuse=bool(owned and prior and compact(topic)==compact(prior) and not re.search("重新搜|再搜|再查|重搜",raw))
    if playing:
        original_goal=raw
        target="选择可在浏览器直接在线玩的单人入口，进入并开始游玩"
        if win:
            target+="，核实是否获胜"
        if _NO_INSTALL.search(raw):
            target+="，排除需要下载、安装或登录的选项"
        phases=_phases(advice,action)
        if not win and surface.after_entry(raw):
            phases+=("按要求继续操作并核实结果",)
        steps=(web.Step("plan",target+"。用户原始要求为「"+original_goal+"」",phases=phases),)
        if existing and len(existing.steps)>1 and existing.steps[1].kind in {"open","official","link"}:
            # An explicit search rank belongs to the original results, never
            # to a new search with additional qualifiers.
            query_step=existing.steps[0]
            steps=(existing.steps[1],web.Step("plan",target+"。用户要求为「"+raw+"」",phases=phases[1:]))
            reuse=False
        title=shorten(("在线玩" if not win else "挑战")+topic+(" · 争取获胜" if win else ""))
    else:
        if obj and obj["scope"]=="web" and action=="search":
            # Keep a goal the model separated from a long unfamiliar query,
            # even when this is the first time we have seen the wording.
            shorter=suggested and compact(suggested)!=compact(hint or original) and (
                    compact(hint or original).startswith(compact(suggested)))
            if split or shorter or _DETAIL.search(raw):
                if obj["aim"] in ("read","compare","organize"):
                    action="read"
                elif obj["aim"]=="open":
                    action="open"
                elif split or shorter:
                    action="read"
        if existing and len(existing.steps)>1 and (precise or original.endswith(" 官网")):
            steps=existing.steps[1:]
            query_step=web.Step("search",query if suggested!=precise else original)
        elif action!="search":
            steps=(web.Step("plan",raw),)
        else:
            steps=()
        verb="查找 " if steps else "搜索 "
        if action=="read":
            verb="对比 " if re.search("对比|比较",raw) else "整理 " if re.search("整理|提取|汇总|归纳|筛选|排序",raw) else "查阅 "
        title=shorten(verb+topic)
        if len(steps)==1 and steps[0].kind=="plan":
            phases=_phases(advice,action)
            steps=(replace(steps[0],phases=phases),)
    if reuse and not steps:
        return None
    route=web.Route((() if reuse else (query_step,))+steps,engine)
    alias=goal.expanded_name(topic,obj.get("alias")) if obj and obj["scope"]=="web" else ""
    return Outline("web",topic,action,conditions,route.labels(),title,route,bool(obj and (suggested or advice)),
                   reuse,advice,alias=alias)
