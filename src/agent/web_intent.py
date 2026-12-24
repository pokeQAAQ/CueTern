"""Split a user's public web search from the actions *after* the search.

Never accept an OCR label, model reply, site suggestion, or saved plan as a
new query. Only send the extracted search phrase to the search engine.
"""
from dataclasses import dataclass
import re
import unicodedata
import motion
from search_entry import safe_search_query


@dataclass(frozen=True)
class Step:
    kind:str
    value:str=""
    direction:str=""
    phases:tuple=()

    def label(self):
        return {
            "search":"核实「"+self.value+"」的搜索结果",
            "open":"打开第 "+self.value+" 条结果",
            "official":"查找并打开官网",
            "link":"打开页面链接「"+self.value+"」",
            "activate":"找到并打开「"+self.value+"」",
            "find":"在页内定位「"+self.value+"」",
            "site":"在站内搜索「"+self.value+"」",
            "scroll":"滚动到指定位置",
            "title":"读取页面标题",
            "list":"读取搜索结果",
            "board":"打开单机扫雷并核对棋盘",
            "play":"开始扫雷" if self.value=="first" else "完成一局扫雷",
            "win":"游玩并核实胜利",
            "plan":self.value or "继续处理后续要求",
            "app":"切换到"+self.value,
            "desktop":"在桌面应用中继续",
        }[self.kind][:65]


@dataclass(frozen=True)
class Route:
    steps:tuple
    browser:str=""

    def labels(self):
        return tuple(label for s in self.steps for label in (s.phases or (s.label(),)))

    def offset(self,index):
        return sum(len(s.phases) or 1 for s in self.steps[:index])


_PRIVATE=re.compile(r"密码|口令|验证码|密钥|身份证|银行卡|私钥|账[号户]|帐号|手机号|令牌|邮件|登录|剪贴板|"
                    r"我(?:的|刚才)|刚才|当前|本地|客户端|通讯录|此电脑|桌面|文件夹|路径|内网|从图中|"
                    r"api.?key|passw|secret|token|localhost|sk[-_]|[0-9]{8,}|[a-z0-9_-]{32,}|@|://",re.I)
_NEGATIVE=re.compile(r"不要|用不着|不用|别(?:动|打|点|开|搜|玩|再|去|进|操作)|先别|不想|不许|不准|禁止|"
                     r"不能|不需要|不玩|不打开|取消|如果|假如|否则|是否|看看能不能|能否|可不可以|"
                     r"确认之后|等我|为什么|怎么就|怎么没|叫你|让他|[?？]|(?:行|可以|好)吗$")
_UNSAFE=re.compile(r"提交订单|付[费款]|转账|支付|购买|下单|充值|下载|安装|下注|赌博|博彩|注册|授权|上传|发送|分享|删除|清空|关闭|卸载|发布|报名|代签|同意|订阅|抽卡|排行榜|对战|联网对局|多人|竞赛|比赛")
_WEB=re.compile(r"^(?:(?:在|到|进入|上|用|去|打开|启动|开启|使用|调出|开一下|切换到|开个)\s*)?"
                r"(?:微软的?)?(?P<browser>edge|谷歌(?:浏览器)?|chrome|浏览器|网页|必应|bing)\s*(?:浏览器)?"
                r"(?:里面|里|内|上|中)?\s*(?:,|、|。)?\s*(?:然后|再|并且|并|接着|之后)?\s*",re.I)
_SEARCH=re.compile(r"^(?:(?:去|帮我|给我|先|直接|在网上|上网|网上|联网|在网页上|请)\s*)*"
                   r"(搜索一下|搜一下|搜一搜|搜索(?!框|栏|输入框)|搜下|搜(?!索)|查找一下|查一下|查一查|找一下|找到|查找|找)\s*[:：]?\s*")
_SPLIT=re.compile(r"\s*(?:[,。;、]\s*|然后再?|接下来|接着再?|之后再?|最后(?!胜利|的|一[个条页])再?|并且|"
                  r"(?:再|并)(?=帮|给|点击|点开|打开|进入|从|选|找|查|搜|游玩|开始|玩|获取|获得|看|向|往|滑|翻|滚|告诉|总结|比较|分析|阅读|读|按|回车|在)|"
                  r"(?<=\s)(?=打开|进入|开始|点开|点击|选择|找到|玩一|在网页)|"
                  r"(?=打开第|点开第|点击第|进入第))\s*")
_NUM={"一":"1","二":"2","两":"2","三":"3","四":"4","五":"5","六":"6","七":"7","八":"8","九":"9","十":"10"}
_APP=re.compile(r"(?:打开|启动|切换到|切到)(记事本|计算器|画图)(?:吧|即可)?$")
_WRITE=re.compile(r"(?:在记事本(?:里|中|上)?(?:写下|记录|写入|输入)|(?:(?:把|将)(?:这[个页]|它|网页|页面|搜索|上面|刚才|查到的|找到的|文档|报告|第一页|官网|的|结果|内容|结论|答案|数据|标题|编号|版本号?){1,6})?(?:写到|写入|记到|记在|输入到|抄到)记事本(?:里|中|上)?$)")
_PREFIX=r"^(?:(?:麻烦|麻烦你|帮我|给我|你|请|直接|自己|现在|先|嗯|好的|我想要|我想|我要|就|你来|替我)\s*[,、]?\s*)+"
_OPEN=r"(?:打开|点开|点击|进入|访问|选中|选|选择|找|挑)(?:一下|其中|搜索结果里|搜索结果中|结果里|结果中|里面的|其中的|其中一个)?"
_MINE=r"(?:经典|在线|网页版|网页|单机版|单机|初级|一个|个|可以玩的|能玩的|免费的)*(?:扫雷|minesweeper)(?:小游戏|游戏|网页版|在线版|单机版|初级|网页|网站|页面|在线|的游戏)*"
_PLAY=r"(?:你|自己|来|直接|帮我|给我|由你|让你|自动|去|进去|进入|开始|继续|试着|并|然后|再|接着|开局|玩|玩儿|试玩|游玩|游戏|一局|一把|一下|起来|这个|它|扫雷|进行|操作|挑战|打到|打赢|通关|只开局|开局就好|尽量|争取|直到|玩到|为止|要求|要|取得|获得|赢|取胜|胜利|获胜|拿下|赢得|赢下|并且|必须|把|给|吧|了|啊|哦|完成|次|一次)+"


def _compact(s):
    return re.sub(r"\s+","",s)


def unsafe_topic(s):
    """A query about instructions is data. Keep the action checks on the full request."""
    return _UNSAFE.search(re.sub(r"(?:安装|下载)(?=教程|说明|方法|指南|文档|步骤|攻略)","",s))


def safe_phrase(s):
    return bool(re.fullmatch(r"[\w\u3400-\u9fff ()+.#~\-]{1,90}",s) and not (_PRIVATE.search(s)
                or unsafe_topic(s) or re.search(r"^\.|^\s|^[-+]+$|\.{2}|^(?:它|那个|刚才|上面|页面|这个|那里|我的|本机)",s)))


def _clean(s):
    return re.sub(_PREFIX,"",s.strip(" ,。;、")).strip()


def _mine_route(phrase,explicit,*,follow=False):
    text=_compact(phrase).lower().strip("。!")
    text=re.sub(r"[,、;。]","",text)
    if follow and re.fullmatch(r"(?:接着|继续|开始|再来|再玩|你来|自己|帮我|玩|重开|再开|请|玩到|直到|赢|胜利|获胜|为止|一局|一把|扫雷|吧|游戏|游玩|并|并且|开局|取得|获得|打到|争取|尽量|赢得|自动|给我)+",text):
        if not re.search("玩|开始|再来|再开|重开|赢|获胜|胜利|开局",text):
            return None
        restart=bool(re.search("再来|重开|再开|再玩",text))
        return ((Step("board"),) if restart else ())+(_play_step(text),)
    if not explicit:
        start=re.match(r"^(?:去|帮我|给我|来|自己)*(?:打开|进入|启动|来一局|玩一局|玩一下|玩|开始玩|玩个|玩一把|开始|打个|来个)",text)
        if not start:
            return None
        text=text[start.end():]
    match=re.match(r"^"+_MINE,text)
    if not match:
        return None
    tail=text[match.end():]
    if explicit and not tail:
        return None
    if ("第" in tail or "官网" in tail) or re.search(r"教程|攻略|规则|怎么玩|学习|无猜|中级|高级|自定义|攻略|下载|教学|视频",text):
        return None
    open_one=re.match(r"^(?:并且|并|然后|之后|再|接着|就|先|自己|你|帮我|给我|来|任意|随便)*"
                      r"(?:点开|进入|选择|选|找|挑|打开|点击|点)(?:一个|其中一个|一款|个|任意一个|一局|这个|可以玩的|能玩的|能玩|免费|的|你喜欢的|网站|网页|游戏|链接|结果|页面|版本|并且|并|然后|再|接着)*",tail)
    if open_one:
        tail=tail[open_one.end():]
    play=bool(re.search(r"玩|开局|开始|取得胜利|获胜|胜利|赢|通关",tail) or
              not explicit and re.search(r"玩|来一局|开始|来个",start[0]))
    if tail and not re.fullmatch(_PLAY,tail):
        return None
    if explicit and not (open_one or play):
        return None
    steps=([Step("search","扫雷")] if explicit else [])+[Step("board")]
    if play:
        steps.append(_play_step(tail))
    return tuple(steps)


def _play_step(text):
    if re.search("赢|胜利|获胜|取胜|通关",text):
        return Step("win")
    return Step("play","first" if re.search(r"只开局|开局就好|^开局$",text) else "")


def _action(part):
    s=_compact(_clean(part)).removesuffix("吧")
    move=motion.parse(part)
    if move:
        if not move.term:
            return Step("scroll",move.encode())
        if safe_phrase(move.term):
            return Step("activate" if move.activate else "find",move.term,move.direction)
    if re.fullmatch(_OPEN+r"(?:它的?|该(?:网站|产品)的?)?(?:官方网站|官方网页|官网|官方主页|官方文档)",s):
        return Step("official")
    m=re.fullmatch(r"(?:(?:从|在)?(?:搜索)?结果(?:里|中)?(?:的)?)?"+_OPEN+
                   r"(?:搜索)?(?:结果)?(?:的)?(?:第)?(10|[1-9一二两三四五六七八九十])(?:个|条|项|家|个非广告)?"
                   r"(?:搜索)?(?:结果|网页|网站|链接|页面|非广告结果)?",s)
    if m:
        return Step("open",_NUM.get(m[1],m[1]))
    if re.fullmatch(_OPEN+r"(?:一个|任意一个|最上面的|最上面|首条|首个|第一个)(?:网页|页面|结果|链接)?",s):
        return Step("open","1")
    if re.fullmatch(r"(?:告诉我|读一下|读出|说出|查看|看看|获取|念一下|念出|读取)?(?:这个|该)?(?:网页|页面|网站|它)?(?:的)?标题(?:是什么)?",s):
        return Step("title")
    if re.fullmatch(r"(?:告诉我|看看|列出|查看|读出|读一下|给出)(?:前[一二三123](?:条|个)?)?(?:搜索)?结果(?:标题)?",s):
        n=re.search(r"[一二三123]",s)
        return Step("list",_NUM.get(n[0],n[0]) if n else "3")
    m=re.fullmatch(r"(?:(?:在|用)?(?:这个|该)?(?:网站|站内|搜索框|页面上|网站上|里面|这个网站|站点)(?:中|里|内|的搜索框)?)?"
                   r"(?:搜索一下|搜索|搜一下|搜)(?:关键词|关键字)?\s*(.+)",_clean(part))
    if m and safe_phrase(m[1].strip("「」『』“” ")):
        return Step("site",m[1].strip("「」『』“” "))
    m=re.fullmatch(r"(?:在(?:这个|该)?(?:页面|网页|页|文档)(?:中|里|内)?|页内)?"
                   r"(?:定位到|定位|查找一下|查找|找一下|找到|搜索)(?:关键词|关键字|文字)?\s*(.+)",_clean(part))
    if m and safe_phrase(m[1].strip("「」『』“” ")):
        return Step("find",m[1].strip("「」『』“” "))
    m=re.fullmatch(r"(?:点击|点开|打开|进入)(?:页面上的?|网页上的?|名为)?[「『“](.+)[」』”](?:链接|页面)?",_clean(part))
    if m and safe_phrase(m[1]):
        return Step("link",m[1])
    m=re.fullmatch(r"(?:点击|点开|点一下|进入|打开)(?:网页上|页面上|列表里|页面中|列表中)?(?:的|名为)?\s*(.{1,46}?)(?:按钮|链接)?",_clean(part))
    if (m and safe_phrase(m[1]) and not re.search(r"^(?:任意|一个|其中|随便|第|可以|能玩|游戏|浏览器|结果|官网|应用|文件|新标签|网站|网页)|选择|比较|开始玩|玩到|直到|自己",m[1])):
        return Step("activate",m[1])
    return None


PAGE_PLAY=Step("plan","在当前页面选择单人模式并开始游玩")
PAGE_CONTINUE=Step("plan","继续未完成的网页步骤")


def _page_request(raw):
    """Resolve a short reference only inside a live, owned content tab.

    Never feed the stripped remainder back to the public search parser. In
    particular, "find out how, then start" refers to controls on this page.
    """
    if len(raw)>80 or re.search(r'[「」『』“”‘’"]|搜索|搜一下|上网|换一|另一个|新任务',raw):
        return None
    text=_clean(raw)
    text=re.sub(r"^(?:(?:这个|当前|该)?(?:页面|网页|游戏|内容|界面)?(?:已经)?"
                r"(?:加载(?:完成|完|好了?|结束)|打开了|准备好了)(?:了|啦)?[,、。 ]*)","",text)
    text=re.sub(r"[吧啊呀啦哦]+$","",text).strip()
    if re.fullmatch(r"(?:继续|接着)(?:执行|操作|处理|往下做|来)?",text):
        return Route((PAGE_CONTINUE,))
    text=_clean(re.sub(r"^(?:然后|接着|接下来|继续|再)[,、。 ]*","",text))
    text=re.sub(r"^(?:在)?(?:当前|这个|该)(?:网页|页面|文档)(?:里|上|中)?[,、。 ]*","",text)
    short=_compact(text)
    # Require an affirmative final command. A question about how to play,
    # an unrelated subject, or quoted words are never permission to start.
    if re.fullmatch(r"(?:(?:找|看看|研究|弄清楚|了解)(?:一下|下)?(?:这个|这款)?(?:游戏)?"
                    r"(?:怎么玩的?|如何玩|玩法)(?:[,、。]|然后|再|并且|并|接着|直接|自己)+)?"
                    r"(?:在这里|在这页|在当前页面|进入单人模式并)?"
                    r"(?:开玩|开始(?:游?玩|游戏)|开局|玩起来|游玩|玩一[把局]|玩它|玩这个)"
                    r"(?:一[下局把]|这个游戏|这款游戏)?",short):
        return Route((PAGE_PLAY,))
    if re.fullmatch(r"(?:播放(?:视频|音频)?|开始播放|展开(?:全文|详情|更多)?|显示更多|[上下]一[页章节篇])",short):
        return Route((Step("activate",short),))
    if m:=re.fullmatch(r"(?:查看|阅读|读|看一看|看看|看)([上下]一[页章节篇])",short):
        # Do not satisfy "read the next chapter" with evidence from this one.
        return Route((Step("activate",m[1]),Step("plan","阅读当前页面正文")))
    if text!=raw and text in {"看","读","看看","阅读","浏览","查看"}:
        return Route((Step("plan","查看"),))
    if text!=raw and re.match(r"^(?:查看|阅读|读|看一看|看看|浏览|总结|概括|对比|比较|告诉我|打开|点开|点击|进入)",text):
        action=_action(text)
        if action and action.kind in {"activate","link","title","find","scroll"}:
            return Route((action,))
        if not action and re.match(r"^(?:查看|阅读|读|看一看|看看|浏览|总结|概括|对比|比较|告诉我)",text):
            return Route((Step("plan",text),))
    return None


def parse(text,*,follow="",simple=False,prior_query=""):
    if not 1<=len(text)<=300 or any(c in text for c in '\r\n\t|\\'):
        return None
    raw=unicodedata.normalize("NFKC",text).strip(" !。")
    context=re.sub(r"当前(?=页面|网页|文档|站点|网站|页的|这页)","该",raw)
    if (_NEGATIVE.search(raw) or _PRIVATE.search(context) or _UNSAFE.search(raw)
            or re.search(r"^(?:请问|如何|怎么|教我|有没有)|(?:吗|嘛)$",raw)):
        return None
    # A quoted phrase is data, never an executable clause.
    pairs=re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|\"[^\"]*\"")
    if (any(_SPLIT.search(m[0]) for m in pairs.finditer(raw)) or
            any(c in pairs.sub("",raw) for c in "「」『』“”‘’\"")):
        return None
    raw=_clean(raw)
    if follow=="page" and (request:=_page_request(raw)):
        return request
    engine=""
    web=_WEB.match(raw)
    if web:
        name=web["browser"].lower()
        engine="Chrome" if name in ("chrome","谷歌","谷歌浏览器") else "Edge" if name=="edge" else ""
        raw=_clean(raw[web.end():])
    search=_SEARCH.match(raw)
    query=raw[search.end():] if search else raw
    if search and query and query[0] in "「『“‘\"":
        literal=safe_search_query(query)
        if literal and safe_phrase(literal):
            return Route((Step("search",literal),),engine) if simple else None
        return None
    if follow=="search" and not web and not search:
        if re.fullmatch(_MINE,_compact(prior_query),re.I):
            # The query came from the same user's verified, live result tab.
            # Never infer a request to play from the page title or snippets.
            next_steps=_mine_route("扫雷"+raw,True)
            if next_steps and next_steps[-1].kind in {"play","win"}:
                return Route(next_steps[1:])
        if re.fullmatch(r"第(?:10|[1-9一二三四五六七八九十])(?:条|个|项)(?:结果)?(?:吧)?",_compact(raw)):
            query="打开"+raw
    if follow=="board" and not search and not web:
        follow_steps=_mine_route(raw,False,follow=True)
        if follow_steps:
            return Route(follow_steps)
    if follow in {"search","page"} and not web:
        move=motion.parse(raw)
        if move and (not move.term or safe_phrase(move.term)):
            return Route((_action(raw),))
        if re.match(r"^(?:找一下|找到|查找|找)",raw):
            search=None
            query=raw
    special=_mine_route(query,bool(search))
    if special:
        return Route(special,engine)
    if search and re.search(r"如何|怎么|怎样|能否|为什么|是什么",query) and not re.search(r"然后|，|,|再帮|再给|并且",query):
        literal=safe_search_query(query)
        if literal and safe_phrase(literal):
            return Route((Step("search",literal),),engine) if simple else None
        return None
    if search and not web and search[1] in ("找","找到","找一下","查找","查找一下"):
        return None  # Could refer to an on-screen button or file.
    combined=re.match(r"^(?:并且|并)(?:打开|进入|访问)([^,。;、]{1,55}?(?:官方网站|官网|官方文档))(?=[,。;、]|然后|再|并|$)",query)
    if combined and search:
        query=combined[1]+",打开官网,"+query[combined.end():]
    parts=[_clean(s) for s in _SPLIT.split(query) if s.strip(" ,。;、")]
    if not parts or len(parts)>8:
        return None
    steps=[]
    if search:
        term=safe_search_query(parts.pop(0))
        if not term or not safe_phrase(term) or re.search("并|接着|然后|帮我|打开|告诉我|点开|搜索结果|总结|分析|网页中|在里面|第[一二三]条",term):
            return None
        if not parts and not simple:
            return None
        steps.append(Step("search",term))
    elif not follow or web:
        return None
    # Split an explicit Windows destination *before* the model sees any page.
    # A site cannot add an app to a route, nor receive a private typing tail.
    native=[]
    if search:
        for i,part in enumerate(parts):
            app=_APP.fullmatch(part)
            write=_WRITE.match(part)
            if app or write:
                name=app[1] if app else "记事本"
                tail=parts[i+1:] if app else parts[i:]
                parts=parts[:i]
                if tail and "标题" in "".join(tail) and not any("标题" in s for s in parts):
                    parts.append("读取标题")
                native.append(Step("app",name))
                if tail:
                    native.append(Step("desktop","，".join(tail)))
                break
    for ix,part in enumerate(parts):
        if search and ix==0 and _compact(part) in ("按回车","回车","回车搜索","按下回车","提交搜索"):
            continue
        step=_action(part)
        if (step and step.kind=="find" and steps and steps[-1].kind=="search"
                and "入口" in part and ix+1<len(parts) and re.match("进入|打开|点击",parts[ix+1])):
            steps.append(Step("plan","，".join(parts[ix:])))
            break
        if (step and step.kind=="activate" and not step.direction and
                (steps and steps[-1].kind=="search" or not steps and follow=="search")):
            # "Enter the standard library reference" is a destination. A
            # search engine can phrase it differently or hide it a page deep.
            steps.append(Step("plan","，".join(parts[ix:])))
            break
        if steps and steps[-1].kind=="find" and re.fullmatch(r"(?:点|点击|打开|点开)(?:它|这个|一下)",_compact(part)):
            found=steps.pop()
            steps.append(Step("activate",found.value,found.direction))
            continue
        if not step:
            if not search and not (follow in {"page","search"} and re.match(
                    r"^(?:看一看|看看|浏览|阅读|读|概括|告诉我|总结|查看|比较|对比|从中|挑选|进入游戏|开始游玩|开始游戏|玩一局|玩到|自己选|找出|继续找|往下找|选一个|选个)",part)):
                return None
            steps.append(Step("plan","，".join(parts[ix:])))
            break
        if step.kind in ("open","official","list") and not (
                (steps and steps[-1].kind=="search") or (not steps and follow=="search")):
            return None
        if step.kind=="site" and steps and steps[-1].kind=="search":
            return None
        steps.append(step)
    steps.extend(native)
    if not steps:
        return None
    if steps[0].kind=="search" and any(s.kind=="official" for s in steps):
        phrase=steps[0].value
        if "官网" not in phrase and "官方" not in phrase:
            steps[0]=Step("search",phrase+" 官网")
    return Route(tuple(steps),engine)
