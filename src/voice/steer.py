"""Local routing of spoken corrections. No extra planner call or OS access."""
import re
import unicodedata


def key(text):
    return re.sub(r"[\s,，。.!！？?、；;：:…～~]+", "", unicodedata.normalize("NFKC", text)).lower()


def decision(action, text="", question=""):
    return dict(action=action, text=text, question=question)


def route(text, *, options=(), answering=False, pinned=False):
    """Only complete utterances can be local controls. Never approve actions by voice."""
    text = text.strip()
    raw = key(text)
    s = re.sub(r"^(?:嗯|好的?|麻烦你|请你?|那个|哎|诶)*(?=.{2,}$)", "", raw)
    s = re.sub(r"[呀啊吧呢啦嘛哈哦哇]+$", "", s)
    if not s or len(text)>4000 or "�" in text or "[听不清]" in text:
        return decision("ask", question="没听清完整要求，你想让我怎么做？")
    if re.fullmatch(r"(?:好了|先|你先|立刻|马上|现在|请)?(?:停止|取消|结束|中止|终止)(?:这个|本次|当前|这次|所有)?(?:任务|操作|执行|工作|运行)?(?:了|掉|一下)?",s) or re.fullmatch(r"(?:停{2,}|关闭语音打断|别再听了|不做了|不用了|算了|到此为止|stop|cancel)",s):
        return decision("stop",text)
    if re.fullmatch(r"(?:先|马上|现在|暂时)?(?:暂停(?:任务|执行|操作)?|停|停下|停住|别动|不要动|不要继续|别继续|别操作|不要操作|别点|别点了|不要点了|不要再点了|不许动|别再动|pause)(?:了|一下)?",s) and s not in {"停一下","先停一下","暂停一下","先暂停一下"}:
        return decision("pause",text)
    if re.fullmatch(r"(?:(?:先|你先)?(?:稍等一下|稍等|等一下|等下|等一等|等等|等会儿?|暂停一下|停一下|停一停|等我一下|慢一点|等一会儿?|wait|holdon))+",s):
        return decision("wait",text)
    if re.fullmatch(r"(?:可以|请|现在|接着)?(?:继续(?:任务|执行|操作|做|之前的任务|原任务)?|接着(?:执行|做|操作|来)|恢复(?:执行|任务)|resume|continue)(?:了)?",s):
        if answering:
            return decision("ask",question="还需要你的选择。可以说具体名称或第几个。")
        return decision("resume",text)

    if options:
        # Prefer the exact label over ordinal interpretation. Never copy an untrusted
        # model-provided option into a new user command based on a bare number.
        name = re.sub(r"^(?:我想要|我选择|我说的是|我要的是|我要|我选|选择|选|就选|就要|用)", "", s)
        labels = [key(x) for x in options]
        # A visible choice can itself start with a selection verb. Compare
        # both sides and send only the ordinal of an unambiguous option.
        if answering and not pinned and re.fullmatch(r"(?:我选|我选择|选|选择|就选|就要|就用|就是|就)这[个项条]",s):
            refs=[re.sub(r"^(?:选择|选)","",label) for label in labels]
            if refs.count(s[-2:])==1:
                return decision("submit",f"我选第{refs.index(s[-2:])+1}项")
            return decision("ask",question="请说选项名称或第几个。")
        if s in labels and labels.count(s)==1:
            name=s
        if name in labels and labels.count(name)==1:
            if name=="我先手动操作":
                return decision("pause",text)
            return decision("submit",text)
        match = re.fullmatch(r"(?:第)?([一二两三四五六七八九十]|\d{1,2})(?:个|项|条|份|种|号|个选项|个文件)?",name)
        if match or name in {"最后一个","最后一项"}:
            v = match.group(1) if match else str(len(options))
            n = int(v) if v.isdigit() else "零一二三四五六七八九十".index(v.replace("两","二"))
            if not 1<=n<=len(options):
                return decision("ask",question=f"只有 {len(options)} 个选项，你想选第几个？")
            if labels[n-1]=="我先手动操作":
                return decision("pause",text)
            return decision("submit",f"我选第{n}项")
        if any("乙组" in opt for opt in labels) and not any("一组" in opt for opt in labels) and re.search(r"(?:一|1)组",name):
            return decision("ask",question="你说的是乙组，还是第一个选项？请说第几个。")

    # Short control/denial utterances cannot be used to authorize a pending action.
    if re.fullmatch(r"(?:是|对|是的|没错|ok|好的?|行|可以|嗯+|啊+|同意|允许|确定|确认|批准|是是是|没问题|只允许这一次|可以了|执行|确认执行|确认提交|yes|no)",raw):
        return decision("ask",question="你想让我具体做哪一步？")
    if re.fullmatch(r"(?:等一下|等下|先停一下|停一下|等等|不对)?(?:你|你又|你刚才|刚刚|刚才|这个|这|那个|这次)?(?:不|不要|不行|不是|别|错了|错啦|不对|不对了|搞错了|弄错了|选错了|找错了|点错了|打开错了|开错了|看错了|理解错了|不是这个|不是那个|我说的不是这个|不应该这样|方向错了|重来|不是这一个|改一下|换一个|应该是|我要|改成|帮我|改为|我要的是|打开|换成|我想要)",s):
        return decision("ask",question="已暂停。你原本想让我做什么？")
    if not pinned and re.fullmatch(r"(?:点一下|点|点击|选|选择|打开|用|要|就是|换成|改成|就|看|我要|我说的是)?(?:这|那)(?:里|边|个|一个|个地方|儿|个文件|个按钮)?",raw):
        return decision("ask",question="你指的是哪个？可以说名称，或点准星指给我看。")
    if re.fullmatch(r"(?:谢谢|谢谢你|谢谢观看|感谢观看|大家好|再见|你好|喂|测试|测试一下|嗯嗯|好吧|哦|啊|嗯|hello|ok|okay)",raw):
        return decision("ask",question="已暂停。接下来需要我做什么？")
    if re.search(r"(?:我还没说完|等我说完|我想一下|让我想想|我自己来|我自己操作|我来操作|先不要执行|不要执行|先别执行|不要继续了|先别继续|不要再操作|不要再动|别再点了|不要再点了|不要点了|别点了|别动了|暂停任务|取消任务|停止操作|停止执行|结束任务)[啊吧了哈]*$",raw):
        return decision("pause",text)
    return decision("submit",text)
