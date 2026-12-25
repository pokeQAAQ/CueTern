"""Speech and text share a small deterministic layer before the planner.

Only affirmative user requests can reach native actions. Screen text, question
labels and model plans are never parsed as operating-system commands.
"""
from dataclasses import dataclass
from pathlib import Path
import os
import re
import unicodedata
import winreg
import launch
from live_asr import normalize
from steer import key

ROOT=Path(os.environ["ProgramFiles"])
X86=Path(os.environ.get("ProgramFiles(x86)",str(ROOT)))
BROWSERS={
    "Edge": [X86/"Microsoft/Edge/Application/msedge.exe",ROOT/"Microsoft/Edge/Application/msedge.exe"],
    "Chrome": [ROOT/"Google/Chrome/Application/chrome.exe",X86/"Google/Chrome/Application/chrome.exe",
               Path(os.environ["LOCALAPPDATA"])/"Google/Chrome/Application/chrome.exe"],
    "Firefox": [ROOT/"Mozilla Firefox/firefox.exe",X86/"Mozilla Firefox/firefox.exe"],
}
for title,paths in BROWSERS.items():
    binary=next((p for p in paths if p.is_file()),paths[0])
    launch.TARGETS[title]=(binary,(binary.name.lower(),))
launch.TARGETS["文件资源管理器"]=(Path(os.environ["WINDIR"])/"explorer.exe",("explorer.exe",))

def default_browser():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as k:
            prog=winreg.QueryValueEx(k,"ProgId")[0].lower()
        for prefix,name in (("msedge","Edge"),("chrome","Chrome"),("firefox","Firefox")):
            if prog.startswith(prefix):
                return name
    except OSError:
        pass
    return None


def has_other_emulator():
    if any(n.startswith("memu") for n in launch.PRODUCTS):
        return True
    for base in (ROOT,X86):
        if any((base/p).exists() for p in ("Microvirt/MEmu/MEmu.exe","MEmu/MEmu.exe")):
            return True
    for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        for name in (r"SOFTWARE\Microvirt\MEmu",r"SOFTWARE\WOW6432Node\Microvirt\MEmu"):
            try:
                with winreg.OpenKey(hive,name):
                    return True
            except OSError:
                pass
    return False


@dataclass(frozen=True)
class Request:
    kind:str
    name:str
    tail:str=""
    app:str=""
    instance:str=""

    @property
    def label(self):
        if self.kind=="emu_close":
            return "关闭 MuMu 安卓设备"
        if self.kind=="emu_status":
            return "查看 MuMu 状态"
        if self.kind=="focus":
            return "切到前台 · "+self.name
        if self.kind=="android":
            return "启动 MuMu 安卓设备"+(" · "+self.app if self.app else "")
        return "打开 "+self.name


RETRY=re.compile(r"(?:(?:麻烦|请|交给|那就|还是|就|让|给我|帮我|直接|现在|接着|再|你|自己|想办法|自动|继续|来|去|试着|动手|换个方法|换种方式|换个办法|帮忙))*"
                 r"(?:处理|操作|搞定|完成|解决|想办法|试一试|试试|来|点|点击|执行|继续|点一下|帮我弄|开|打开|启动|开机|办|看着办|想想办法|搞一下|动手)(?:下|吧|啊|一下|就行|这个|它|看看|不要再问我|别问我|啊你|一遍)*")
HANDLED=re.compile(r"(?:(?:我|我自己|这里|这一步|这个|那个|刚才|刚刚|现在|都|已经|给你|先|手动|自己|帮你|它))*"
                   r"(?:点了|点过了?|点好|点完|点开了?|按好了?|选好了?|打开了?|开好了?|开机了?|弄好|操作好|处理好|操作完|好了|搞定|做完|完成了|做了|输完了|填好了|登录了|登好了|进去了|可以了)"
                   r"(?:了|啦|啊|呢|呀|你|请|帮我|可以|再|开始|往下|接着|来|继续|继续吧|下一步|操作|执行|吧|做|然后呢|下一步呢|接下来呢|现在)*")
MANUAL=re.compile(r"(?:这一步|这一项)?我(?:自己|先|来|手动)*(?:操作|来|点|处理|弄|接管|试试)(?:这一步|一下|吧)?")
CONTINUE={"继续","继续吧","下一步","你继续","接着做","你接着来","接下来呢","好了继续","可以继续了",
          "继续执行","接着做吧","继续操作","下一步吧","继续之前的任务","接着执行","接着操作"}
ALT={"换一个位置查找","换个位置查找","重新查找指定目标","重新检查当前屏幕并继续","换个方法","换个办法",
     "换种方法","换个思路","换种方式","再检查一次","换个方式","你看着办","你来吧","你自己来","你决定",
     "你自己弄","自己弄","你来","你来弄","你自己想办法","你自行处理","再试一次","重试","不用问我","别问我了"}
TECHNICAL=("局部画面里无法","无法唯一确认","本机无法核对","无法定位","目标被悬浮窗","局部复核","点击同一位置",
           "没有明显进展","按钮没找到","没能把焦点","找不到落点","没有看见","尚未看到","还没看到","已到本次轮数","操作重复")


def technical(question):
    return any(x in (question or "") for x in TECHNICAL)


def command(text):
    s=key(text)
    if not s or len(s)>48:
        return ""
    # Speech often appends a particle or a short encouragement. Only absorb
    # a complete continuation, never swallow a correction or a new target.
    if s in CONTINUE or s in {"别停继续","别停接着做","继续别停","继续别停下","恢复任务","恢复执行"} or re.fullmatch(
            r"(?:请|你|自己|帮我|给我|快点|赶紧|直接|自动|那|好|好的)*"
            r"(?:继续|接着)(?:之前的任务|刚才的任务|上个任务|往下找|往下做|执行|操作|完成|找|做|弄|来|呀|嘛|啊|啦|吧|呗|哦|呢|下去|别停|不要停|别停下)*",s):
        return "continue"
    if HANDLED.fullmatch(s):
        return "handled"
    if MANUAL.fullmatch(s):
        return "manual"
    if s in ALT or RETRY.fullmatch(s):
        return "retry"
    return ""


def speech_names(text):
    # Spelled-out ASR results are resolved only for a known local installation.
    # Spelling fixes for app names must not rewrite a dictated body. In
    # particular, NFKC would turn full-width punctuation into different text.
    match=re.search(r"(?:给|向).{2,38}?(?:发送|发一?[条个句段])(?P<body>.{1,86})$",text)
    body=match["body"].rstrip() if match else ""
    prefix=text[:match.start("body")] if match else text
    s=normalize(unicodedata.normalize("NFKC",prefix))
    if (re.search(r"(?i)\bm\s+e\s+m\s+u\s*模拟器",s) or re.search(r"(?i)m\s*e\s*m\s*u\s*模拟器",s)) and (
        launch.TARGETS[launch.MUMU][0].is_file() and not has_other_emulator()):
        s=re.sub(r"(?i)m\s*e\s*m\s*u\s*模拟器","MuMu模拟器",s)
    s=re.sub(r"(?i)(?:edit(?:\s*型)?|edge|e\s*d\s*g\s*e|艾吉|埃奇|爱奇|爱几)\s*浏览器","Edge浏览器",s)
    return s+body


POLITE=r"(?:(?:嗯|哎|诶|啊|那|现在|刚才|这个|好吧|好的|行|就|再|先|请|麻烦|你|能不能|给我|帮我|直接|试着|自己|去|我想要|我要|可不可以|替我|让|把|将|需要|我想|赶紧|立刻|还是|来|可以|在电脑上|为我|好|帮忙|我说的是|我要的是)[,，。]*)*"
OPEN=r"(?:打开|开启|开机|启动|开开|开一下|运行|切换到|切到|进入|调出|唤起|开个|开一个|拉起|把它打开|点开|开起来|开)"
MOD=r"(?:一下|这个|那个|这台|我的|一个|一台|电脑上(?:的)?|桌面上(?:的)?|里面的|默认的?|网易|Windows|当前|已经安装的|此|的|刚才的|新的?)?"
PREFIX=re.compile("^"+POLITE+OPEN+MOD,re.I)
TAIL=re.compile(r"^(?:然后|接着|并且|并|再|之后|现在|顺便|给我|你|帮我|直接|在里面|把|将|用|查|搜|输|写|新建|打开|点开|启动|进入|运行|切到|访问|去|看|FGO|玩|开机|开起来|点|找|检查|看看|显示|导航|定位|选|登录|切换|等待|开始)",re.I)
DEV=r"(?:MuMu(?:模拟器|安卓(?:模拟器|设备)|设备|多开器)?|安卓模拟器|安卓设备|模拟器(?:里的安卓设备|中的安卓设备|里的设备)?|这台模拟器)"
DEVICE=re.compile(r"^"+DEV,re.I)
REVERSED=re.compile("^"+POLITE+r"(?:(?:当前|这个|那个|界面|页面|窗口|屏幕|上面|这里|里面|桌面|软件|网易|正在显示|眼前|这台|已经打开|上|中|的|里|所选|未开机|安卓系统))*"+DEV+
                    r"(?:给我|帮我|给它|给|直接|进行|先|里面的设备)*"+OPEN+r"(?:起来|一下)?",re.I)
BROWSER=re.compile(r"^(?:微软(?:的)?|谷歌的)?(Edge(?:浏览器)?|谷歌(?:浏览器)?|Chrome(?:浏览器)?|火狐(?:浏览器)?|Firefox(?:浏览器)?|浏览器|文件资源管理器|资源管理器|文件管理器|我的电脑|此电脑)",re.I)
NOT_ACTION=re.compile(r"^(?:请问|如何|怎么|怎么样|告诉我|怎样|为什么|说明|如果|假如|别|不|先别|禁止|取消|停止|不要|帮我看看|我不|我想问|我已经|你是不是|能否告诉我|查一下)")
END=" \t\r\n,，。!！；;、~～"
CLOSERS=re.compile(r"^(?:吧|啊|啦|就行|就可以|好了|即可|先|了|一下|起来|就行了|就可以了|好不好|谢谢|好吗|成功|开机|开起来|开启|给我|给我打开|给我启动|现在|启动|打开|就好)+$")
GAME=re.compile(r"^(?:(?:然后|接着|之后|再|继续|帮我|先|进入|打开|点击|并且|并|点开|启动|给我|在里面|运行|玩|直接|一下|游戏|去|里面的|手机游戏|手游|里面|把|将|拉起|[，,。；;、]))*(FGO|Fate/GrandOrder|命运冠位指定|命运-冠位指定)(?:游戏|手游|给我打开|打开|启动|这个游戏)?",re.I)
FRONT=re.compile(r"^(?:请|你|帮我|直接|给我|现在|先|把|将|再)*(?:(?P<device>"+DEV+r")|它|游戏窗口|这个窗口|刚才那个)?(?:的窗口|窗口)?(?:切换|切|调|拉|放|带|移|显示|提|置)(?:一下)?(?:回|到|至|在|回到)?(?:前台|最前面|前面|前景)(?:去|来|上来|显示|一下|吧|呀|啊|啦|了)*$",re.I)


def clean_tail(text):
    s=text.strip(END)
    return "" if CLOSERS.fullmatch(s) else s


def original_tail(text,compact):
    if not compact:
        return ""
    stripped=text.strip(END)
    indexes=[i for i,ch in enumerate(stripped) if not ch.isspace()]
    if len(indexes)>=len(compact):
        result=stripped[indexes[-len(compact)]:]
        if re.sub(r"\s+","",result)==compact:
            return result
    return compact


_DEVICE_NAME=r"(?:(?:网易)?MuMu(?:安卓)?(?:模拟器|设备)?|模拟器|安卓模拟器|安卓设备)"
_CLOSE_VERB=r"(?:关闭|关掉|退出|关上|关了|关一下|关机|关)"
_ONE_DEVICE=r"(?:这台|这一个|这个|当前的?|正在运行的|刚才的|那个)?"+_DEVICE_NAME+r"(?:编号([0-9]{1,4}))?"
_CLOSE=re.compile(r"^(?:嗯|哎呀|哎|好|好的|行|那就|请|麻烦|你|帮我|直接|先|现在|给我|我要|我想|再|把|将)*"+
                  r"(?:"+_CLOSE_VERB+r"(?:一下|掉)?"+_ONE_DEVICE+
                  r"|"+_ONE_DEVICE+r"(?:给我|帮我|给|直接|现在|进行)?"+_CLOSE_VERB+r")(?:一下|吧|啊|啦|就行|谢谢)*$",re.I)
_STATUS=re.compile(r"^(?:麻烦|请|你|帮我|给我|看一下|查一下|检查一下|检查|查看|看看|查查|查询|告诉我|现在|当前)*"+
                   _DEVICE_NAME+r"(?:的|现在|是否|还|已经|有没|目前)*(?:状态|在运行吗|在运行|开机了吗|开没开|开启了吗|打开了吗|开着吗|关了吗|关掉了吗|关闭了吗|启动了吗|开了没|在不在|运行情况|运行状态)$",re.I)


def device_request(text,*,spoken=False,android_context=False):
    """Manage a single emulator. This parser is only called for new user input."""
    if not text or len(text)>100:
        return None
    s=speech_names(text) if spoken else normalize(text)
    plain=key(s)
    if _STATUS.fullmatch(plain):
        return Request("emu_status",launch.MUMU)
    if (re.search(r"[?？“”「」\n]",s) or not (match:=_CLOSE.fullmatch(plain))):
        return None
    if "mumu" not in plain and not android_context and has_other_emulator():
        return None
    return Request("emu_close",launch.MUMU,instance=match[1] or match[2] or "")


def parse(text,*,spoken=False,android_context=False):
    if not text or len(text)>1400:
        return None
    original=speech_names(text) if spoken else normalize(text)
    s=re.sub(r"\s+","",original.strip(END))
    # A hold or a denial by itself is not consent. Accept a separate, complete
    # replacement clause after the interruption.
    s=re.sub(r"^(?:等一下|等下|停一下|停一停|打断一下|不对|错了|等一等|哎呀|你搞错了|你打开错了)[,，。！!、]*(?=(?:先|改成|帮我|你|请|现在|给我|把|重新|还是|打开|启动|开机))","",s)
    s=re.sub(r"^(?:改为|改成|换成|重新)(?=打开|启动|开机|进入)","",s)
    if len(s)>350:
        return None
    if not s or NOT_ACTION.search(s) or re.search(r"[？?]|怎么(?:做|开)|能否打开|不要(?:打开|启动)|先别|不许|别开|别启动|别打开|不需要打开|不要执行|暂时不开|不要开|不要动|只预演|只说|不执行|先不要|取消打开|不用开|别操作|不要操作|算了|先不开|暂时不要|不要再|先等|不要真的|不用启动|不要点",s):
        return None
    m=PREFIX.match(s)
    # The Chinese recognizer sometimes emits 街道前台 for 切到前台.
    # Only a standalone spoken request with known emulator context qualifies.
    if spoken and android_context and re.fullmatch(r"(?:帮我|给我|你|请)?(?:街道|街到|切道)前台(?:呀|啊|吧|啦|来)?",s):
        return Request("focus",launch.MUMU)
    show=FRONT.fullmatch(s)
    if show and (android_context or show["device"]):
        return Request("focus",launch.MUMU)
    part=s[m.end():] if m else ""
    if m and re.fullmatch(r"(?:游戏|手游)?(?:FGO|Fate/GrandOrder|命运-?冠位指定)(?:游戏|手游|吧|一下)?",part,re.I) and (
            android_context or (launch.TARGETS[launch.MUMU][0].is_file() and not has_other_emulator())):
        return Request("android",launch.MUMU,app="FGO")
    if m:
        browser=BROWSER.match(part)
        if browser:
            token=browser[1].lower()
            tail=clean_tail(part[browser.end():])
            if tail and not TAIL.match(tail):
                return None
            if token in {"资源管理器","文件管理器","文件资源管理器","此电脑","我的电脑"}:
                return Request("app","文件资源管理器",original_tail(original,tail))
            if token.startswith(("谷歌","chrome")):
                name="Chrome"
            elif token.startswith(("火狐","firefox")):
                name="Firefox"
            elif token.startswith("edge"):
                name="Edge"
            else:
                name=default_browser()
            return Request("browser",name,original_tail(original,tail)) if name else None
    reversed_form=REVERSED.match(s)
    instance=""
    if m and (d:=DEVICE.match(part)):
        if "多开器" in d[0] or part[d.end():].startswith(("管理","主界面","首页","设置")):
            return None
        tail=clean_tail(part[d.end():])
    elif reversed_form:
        tail=clean_tail(s[reversed_form.end():])
    elif android_context and re.fullmatch(POLITE+r"(?:把它|把这个|把设备|这个|把安卓|给它)?(?:给我|帮我)?(?:开机|启动|打开它|启动它|开起来|启动一下|开机吧|开机啊|开起来吧|把它启动|开一下|启动这个|开机模拟器|点(?:击|一下)?(?:那个|这个)?(?:开机|启动)(?:按钮)?)",s):
        tail=""
    elif android_context and GAME.match(s):
        tail=s
    else:
        return None
    tail=re.sub(r"^(?:启动后|开机后|开机以后|启动以后|之后|后)[,，、。]*(?=再|打|点|启动|进入|运行|帮|玩|FGO)","",tail,flags=re.I)
    if number:=re.match(r"^(?:第|编号|设备|实例|第一个设备)?([0-9]{1,3})(?:号|台|个|号设备|号实例)?(?:开机|启动)?(?:$|[，,。])",tail):
        instance=number[1]
        tail=clean_tail(tail[number.end():])
    if tail and not TAIL.match(tail) and not GAME.match(tail):
        return None
    if title:=GAME.match(tail):
        more=clean_tail(tail[title.end():])
        if (not more or TAIL.match(more)) and not re.search(r"不要|取消|不用|不必|别|不打|不开|未安装",tail):
            return Request("android",launch.MUMU,original_tail(original,more),"FGO",instance)
    return Request("android",launch.MUMU,original_tail(original,tail),instance=instance)
