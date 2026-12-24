"""Local task captions and progress-earned continuation. No model call for UI."""
from collections import deque
from io import BytesIO
import re
import unicodedata

from PIL import Image,ImageChops
from freefall.redact import redact
import motion


_PRIVATE=re.compile(r"密码|口令|验证码|校验码|密钥|私钥|银行卡|身份证|收件|转账|手机号|电话号码|住址|"
                    r"用户名|账[户号]|帐号|联系人|电子邮箱|聊天记录|password|secret|api.?key|token|"
                    r"sk[-_]|ghp_|github_pat_|https?://|[A-Za-z]:[\\/]|\\\\|@|(?:\d[ -]?){8,}|"
                    r"[a-z0-9_-]{32,}",re.I)
_PREFIX=re.compile(r"^(?:(?:你好|麻烦你?|请你?|帮我|帮忙|给我|自己|咱们|我想要?|我要你?|你来|你|现在|直接|先|嗯|去|替我|自动|负责|一下)[ ，,]*)+")
_PLAY=re.compile("游玩|开局|开始玩|开始游戏|玩一局|获胜|胜利|打赢|通关")
_CHAIN=re.compile(r"然后再?|最后|接着|之后|并且|(?:再|并)(?=搜|打|点|翻|找|看|读|进|开|游|告|查|启|选|写|记|获|玩|把|将)|[。，,、；;\n]")
_BROWSER=re.compile(r"^(?:在|使用|用|进入|打开|启动|开启)?\s*(?:默认的?|微软)?\s*"
                    r"(?:浏览器|网页|(?:Edge|Chrome|谷歌|必应)\s*(?:浏览器)?)(?:里|上|中)?\s*"
                    r"(?=$|搜索|查找|搜一下|找一下|查一下|找到|帮我)",re.I)
_SEARCH=re.compile(r"^(?:继续|接着)?(?:联网|上网|网上|在网上)?(?:查找一下|搜索一下|搜一搜|搜一下|搜索|搜|查一下|找到|查找|找一下)\s*")
_WRITE=re.compile(r"输入(?!框|法|设备)|填写|填入|粘贴|键入|写入|写下|写到|写在|记到|记在|复制|发送|发给|发消息|发短信|发邮件|发一?(?:条|个|段|句)|发(?:个)?通知|发到")
_CORRECTION=re.compile(r"(?:^|[,。]\s*)(?:我说的是|我要的是|我想要的是|改成|改为|换成|换到|改用)\s*([^,。]+)")
_HIDDEN=re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]+")
_LONG=re.compile(r"直到|一直|持续|批量|全部|所有|每一|依次|复杂任务|最终|完成为止|取得胜利|获胜|通关|从头到尾|一个个|一一检查|逐一")
_MARKS=re.compile(r"[\x00-\x1f\x7f|｜]+")


def enduring(goal):
    return bool(_LONG.search(goal))


def shorten(s,width=27):
    out=""
    used=0
    for c in s:
        used+=1 if unicodedata.east_asian_width(c) in {"Na","H","N"} else 2
        if used>width:
            return out.strip(" ·,.，。、")+"…"
        out+=c
    return out


def caption(goal):
    """Summarize the requested objective, never reuse a site's text or a model guess."""
    s=_HIDDEN.sub("",unicodedata.normalize("NFKC",goal.strip()[:4000]))
    if _PRIVATE.search(s) or redact(s)!=s:
        return "处理当前任务"
    # Content may precede the verb in Chinese ("把…输入到…"). Never echo
    # either the message, its recipient or a selection copied from a document.
    write=_WRITE.search(s)
    if write:
        if write[0].startswith("发"):
            return "暂不发送消息" if re.search("不要|别发|先不|不用",s[:write.end()]) else "发送消息"
        if write[0]=="复制":
            return "复制内容"
        if "记事本" in s:
            if re.search("搜索|查找|阅读|查阅",s[:write.start()]):
                return "查阅资料并做笔记"
            return "在记事本记录文字"
        if "搜索框" in s and "搜索" in s[write.end():]:
            return "搜索并打开结果" if re.search("点开|打开|进入",s[write.end():]) else "搜索资料"
        return "填写文字" if write[0]=="填写" else "输入文字"
    s=_MARKS.sub(" ",s[:420])
    move=motion.parse(s)
    if move and move.term:
        return shorten(("找到并打开" if move.activate else "查找")+move.term)
    s=re.sub(r"\s+"," ",s).strip(" ,!?。")
    correction=_CORRECTION.search(s)
    if correction:
        change=correction[1].strip()
        if not re.match("打开|进入|启动|阅读|查看|点击|查找|搜索",change):
            return shorten("改为 "+change)
        s=change
    parts=[_PREFIX.sub("",p.strip()) for p in _CHAIN.split(s) if p.strip()]
    parts=[p for p in parts if p]
    while len(parts)>1 and _BROWSER.fullmatch(parts[0]):
        parts.pop(0)
    main=parts[0] if parts else s
    main=_PREFIX.sub("",_BROWSER.sub("",main)) or main
    main=re.sub(r"^(?:在|从)?(?:当前|这个|该)(?:窗口|页面|应用|屏幕|界面)(?:中|里|上)?(?=找到|查找|打开|查看|查阅)","",main) or main
    if len(parts)>1 and re.match("找到|查找|查看",main):
        output=re.fullmatch(r"(?:告诉我|读出|读取|核实|查明|显示)(?:它的|对应的|该项的)?([^，。!?]{2,9})",parts[-1])
        if output and not _PRIVATE.search(output[1]):
            topic=re.sub("^(?:找到|查找|查看)","",main).partition("的")[0]
            if topic and len(topic)<12:
                return shorten("查看"+topic+" · "+output[1])
    if len(parts)>1 and _SEARCH.fullmatch(main) and parts[1].startswith(("打开","进入","点开","启动")):
        parts.pop(0)
        main=parts[0]
    term=_SEARCH.sub("",main).strip(" 「」\"“”")
    if term and _SEARCH.match(main):
        term=re.sub(r"(?<=\S)(?:找到|进入|打开)$","",term)
        term=re.sub(r"(?<=[\u4e00-\u9fff])(?=\d)"," ",term)
        if _PLAY.search(s):
            title="查找并启动"+term
        elif "官网" in s and not re.search("文档|告诉我|标题|版本|对比|查找|总结",s):
            title="打开"+term.removesuffix("官网")+"官网"
        elif re.search("告诉我|阅读|分析|列出|标题|版本|总结|文档|比较|查看|介绍",s):
            title="查阅 "+term
        else:
            title="搜索 "+term
    elif (len(parts)>1 and all(re.fullmatch(r"(?:打开|启动)?(?:计算器|画图|记事本)(?:和(?:计算器|画图|记事本))*",p) for p in parts)):
        title="打开"+"、".join(re.sub("^打开|^启动","",p).replace("和","、") for p in parts)
    elif re.match(r"^(?:打开|进入|启动)\s*(?:MuMu|雷电|夜神|安卓|逍遥|模拟器)",main,re.I) and len(parts)>1:
        app=re.sub(r"^(?:打开|进入|启动)\s*|模拟器$","",main).strip()
        tail=",".join(parts[1:])
        destination=re.search(r"(?:启动|进入|打开|找到|点开)\s*([\w .+-]{2,32}?)(?=一直|直到|玩到|,|并|然后|$)",tail)
        action="启动" if re.search("打开|进入|启动|点开",tail) else "查找"
        title=(app or "模拟器")+" · "+action+" "+destination[1].strip() if destination else main
    elif len(parts)>1 and main.startswith(("阅读","查看","打开","核对")) and len(main)>13:
        name=re.search(r"(?:里的|中的|里|中|「|“)([^「」“”，, ]{1,8}?(?:小组|组|团队|部门|项目|分部))",main)
        field=re.search("交付编号|订单编号|编号|版本号|标题|更新时间|截止时间|总数|价格",parts[-1])
        title="查看"+name[1]+field[0] if name and field else main
    elif len(parts)>1 and main.startswith(("打开","启动")) and parts[-1].startswith(("启动","打开","进入")):
        title=main+" · "+parts[-1] if len(parts[-1])>2 else main
    elif re.search("上滑|下滑|上翻|下翻|滚动",s) and re.search("找到|查找|看到",s):
        target=re.split("找到|查找|看到",s)[-1]
        title="查找"+_CHAIN.split(target)[0].strip(" ,「」")
    else:
        title=main
    return shorten(title.strip(" ,。") or "处理当前任务")


def sample(frame):
    """Small visual signature, in RAM. Ignore cursors and single blinking pixels."""
    try:
        with Image.open(BytesIO(frame.jpeg)) as im:
            im.draft("L",(128,72))
            return im.convert("L").resize((72,42),Image.Resampling.BILINEAR)
    except (AttributeError,OSError,TypeError,ValueError):
        return None


def distinct(a,b):
    if a is None or b is None:
        return False
    delta=ImageChops.difference(a,b)
    return sum(delta.histogram()[15:])>=27


class Momentum:
    """Renew time and turns on corroborated progress, never on chat or waits.

    Compare against several older screens, so A -> B -> A doesn't buy more
    turns. A real scroll has a second, independent position receipt from UIA.
    """
    def __init__(self):
        self.recent=deque(maxlen=20)
        self.changes=deque(maxlen=12)
        self.renewed=0
        self.positions=deque(maxlen=40)

    def advance(self,turn,frame,position=None):
        current=sample(frame)
        visual=current is not None and bool(self.recent) and all(distinct(current,x) for x in self.recent)
        if current is not None and (not self.recent or visual):
            self.recent.append(current)
        changed=bool(position and position not in self.positions)
        if changed:
            self.positions.append(position)
        if (visual or changed) and (not self.changes or self.changes[-1]!=turn):
            self.changes.append(turn)
            return True
        return False

    def extend(self,turn,used,turns,seconds):
        fresh=[n for n in self.changes if n>self.renewed and n>=turn-12]
        if len(fresh)<2 or fresh[-1]<turn-5:
            return None
        if turns-turn>5 and seconds-used>75:
            return None
        self.renewed=turn
        return max(turns,turn+20),max(seconds,int(used)+260)
