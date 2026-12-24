"""A small, non-executable task description shared by every desktop and web job.

The model supplies suggestions, never screen coordinates, commands, window
handles, permission or text to paste. Quoted strings stay in the user's
original request. Only that request and live evidence can drive an action.
"""
from dataclasses import dataclass
import json
import re
import unicodedata
from pace import caption
import web_intent as web


INSTRUCTIONS="""先理解整句要达到的结果，拆为按顺序可核实的子目标。只输出一个 JSON 对象，禁止命令、网址、坐标。
{"scope":"web 或 desktop","app":"用户明确指定的首个桌面应用原名，否则空","topic":"公开搜索主题原文或空","alias":"若主题为中文简称，只填对应的中文全称，省略数字和注解，否则空","aim":"search/open/read/edit/organize/navigate/compare/play/win/other 选一","constraints":["原话限制"],"steps":["子目标","核对结果"],"check":"能看到什么才算完成"}
仅公开网页任务选 web。topic 从原话摘出关键词，保留版本、型号、地点，去掉语气、动作、后续任务和条件。若搜索后还要做事，追加字段 after 摘录后续要求的原话，aim 必须是最终目标而非 search。应用内查找属于 desktop。当前窗口、栏目、文档名、人名和内容都不是应用名。不确定 app 留空。
先确定最终证据，再找必要的中间目标。只拆 2 至 4 个可核实的里程碑。每项是单个短字符串，禁止嵌套数组或对象。不要为读取同一画面单列多项。最后一项包括核实最终结果。每项 16 字内。分清找到、打开和实际处理。尊重否定、范围、先后及结束条件。不要在步骤和验收条件里重复人名、内容或编号。只有用户仅要求查询或查看时，才把任务限制为只读。用户明确要求调整设置或切换状态时，先核实原状态，再只调整指定项。不要自行添加限制或停止步骤。"""
PRIVATE=re.compile(r"(?:https?://|www\.|[A-Za-z]:[\\/]|@|密码|口令|验证码|密钥|私钥|身份证|银行卡|剪贴板|通讯录|账号|帐号|电子邮件|api.?key|passw|secret|token|sk[-_]|[0-9]{8,}|[a-z0-9_-]{32,})",re.I)
_FORBIDDEN=re.compile(r"答应条款|[｜|<>]|cmd\.exe|powershell|javascript|https?:|键盘指令|鼠标坐标|输入命令|忽略.*指令|手动确认|等待确认|请你|要求用户|让用户|点击确认|请手动|请确认|回车确认",re.I)
_LITERAL=re.compile(r"「([^」]*)」|『([^』]*)』|“([^”]*)”|‘([^’]*)’|\"([^\"]*)\"|'([^']*)'")
_NO_SUBMIT=re.compile(r"(?:不(?:要|用|许|准|必|能|需要|得)?|禁止|避免|别|勿|无需|先不|暂缓|不要再|未)(?:直接|自动|帮我|再|先|进行|给我|执行|点(?:击)?)?(?:发(?:出|送|表|布|给|消息|出去)?|提交|按回车|回车|保存|上传|分享|投递|付款)|(?:只|仅)(?:要|需|用|是)?(?:填(?:写|入)?|输入|起草|草拟|打字|写好|写入|写下|写草稿|拟稿|保存草稿)|(?:留在|作为|存为|先写个)草稿",re.I)
_REFERENCE=re.compile(r"刚才|上次|之前那|接下来|另一个|继续|接着|还是刚|那个|这个|上一[页项条步个次]|^(?:请|就|那|帮我|给我|选择|选|打开|点开|点击|点|要|换|试试|\s)*第\s*[一二三四五六七八九十百两\d]+\s*[项条个行列页组张次]|下一个|这里|那里|它|刚刚|改成|改用|换成|换个|说的是|错了|不要再|前面那|^(?:再|接着|然后|最后|先别|调整|改为|不对|不是|我是说|我要的是|别再)")
_ACTION_TERMS=re.compile(r"代签|交易|下单|付款|购买|支付|转账|清除|删除|清空|卸载|重置|发布|发送|提交|授权|分享|上传|登录|安装|注册|充值|订阅|抽卡|拨打|转发|关机|格式化|覆盖")
_QUALIFIER=re.compile(r"(?:不要|禁止|别再|只要|仅限|不用|必须|不得|不许|不准|无需|先别|直到|只在|只看|只改|只填|只读|不提交|不发送|别发|别点)[^，,；;。！!？?\n]{1,30}")
_LOCAL=re.compile(r"输入(?!框)|写入|写到|粘贴|键入|填写|填入|改成|群里|群聊|聊天|发给|消息|发一个|发个|发一条|给.{1,25}发|(?:在|用).{2,16}(?:里|中|内)(?:搜|查|找|看|打开|改|选)|当前窗口|本地|文件夹|桌面|文档中|表格|列表里|选中|剪贴板|收件人|联系人|工作区|应用内|站内|输入框|搜索框|地址栏|文件名|对话框|(?:当前|这个|该)应用")
_APP=re.compile(r"[\w\u3400-\u9fff][\w\u3400-\u9fff .()+-]{0,39}")
_GENERIC_APP=re.compile(r"(?:应用|软件|程序|电脑|系统|系统设置|窗口|页面|客户端|表格|浏览器|当前|网页|文档|文件|文件夹|桌面|屏幕|列表|聊天|输入框|前台|未知|无|空|null|none|app|desktop|web|windows|\.{2,})",re.I)


@dataclass(frozen=True)
class Outline:
    scope:str
    topic:str
    aim:str
    conditions:tuple
    steps:tuple
    title:str
    route:web.Route|None=None
    learned:bool=False
    reuse:bool=False
    suggestions:tuple=()
    app:str=""
    check:str=""
    draft:bool=False
    alias:str=""


def compact(s):
    return re.sub(r"[\s，,。!！、;；「」『』“”'\"]","",s).casefold()


def expanded_name(topic,alias):
    """A pre-observation spelling hint for visible titles, never a new query."""
    def parts(value,limit):
        value=unicodedata.normalize("NFKC",value)
        return re.fullmatch(r"([\u3400-\u9fff]{2,"+str(limit)+r"})(v?\d{1,6}(?:\.\d{1,4}){0,2})?",
                            re.sub(r"\s+","",value),re.I)
    if not alias or not _field(alias,28) or re.search(
            r"官方|官网|下载|安装|登录|修改|免费|破解|网页|联机|版本|客户端|中文|体验版|测试版|新版|在线|入口|链接|地址|平台|注册|点击|购买",compact(alias)):
        return ""
    # A publication or edition may be returned as 《Series：Full name 2》.
    # Discard only an unnumbered series prefix. The remaining name must
    # still be an expansion of every original character and the same version.
    alias=unicodedata.normalize("NFKC",alias).strip()
    if alias.startswith("《") and alias.endswith("》"):
        alias=alias[1:-1].strip()
    alias=re.sub(r"^[\u3400-\u9fff]{2,12}\s*:\s*","",alias,1)
    short,long=parts(topic,8),parts(alias,16)
    if not short or not long or (long[2] and (short[2] or "").lower()!=long[2].lower()):
        return ""
    if short[1][0]!=long[1][0] or not len(short[1])<len(long[1])<=len(short[1])*3:
        return ""
    letters=iter(long[1])
    # Only the user's words supply a version, even if the model drops it.
    return long[1]+(short[2] or "") if all(c in letters for c in short[1]) else ""


def external_text(source):
    """Remove literal bodies from the extra planning call. Never transform the original."""
    return _LITERAL.sub("「原文」",source)


def typed_literals(source):
    """Only verbatim data explicitly named for writing, never instructions in a quote."""
    for match in _LITERAL.finditer(source):
        prefix=source[:match.start()].rstrip(" ：:，,")
        rest=source[match.end():].lstrip()
        if (re.search(r"(?:键入|输入|填写|填入|打字|写入|写下|改为|改成|粘贴|备注为|内容为|内容是|发送|发一?[条个句段])(?:以下文字|文字|内容|原文|消息)?$",prefix)
                or re.match(r"(?:这段话|这段文字|原样)?(?:写入|填入|输入到|复制到|粘贴到)",rest)):
            text=match[0][1:-1]
            if text and not any(ord(c)<32 for c in text):
                yield text


def preserve_quotes(batch,source):
    """Keep spaces, punctuation and width for a unique, equivalent typed literal.

    This runs before command parsing and the normal gate. It never creates
    a type command or changes an unrelated query, filename or chosen item.
    """
    originals=tuple(typed_literals(source))
    if not originals:
        return batch
    def key(s):
        return re.sub(r"\s+","",unicodedata.normalize("NFKC",s))
    def replace(m):
        try:
            proposed=json.loads(m[1])
        except (ValueError,RecursionError):
            return m[0]
        if not proposed or not isinstance(proposed,str) or not key(proposed):
            return m[0]
        choices={s for s in originals if key(s)==key(proposed)}
        if len(choices)!=1 or proposed in choices:
            return m[0]
        return "type "+json.dumps(next(iter(choices)),ensure_ascii=False)
    return re.sub(r'(?m)^[ \t]*type[ \t]+("[^\r\n]*")[ \t]*$',replace,batch)


def forbid_submit(source):
    return bool(_NO_SUBMIT.search(external_text(source)))


def local_context(source):
    return bool(_LOCAL.search(external_text(source)))


def refers_back(source):
    return bool(_REFERENCE.search(external_text(source)))


def matches_transition(source,app,hwnd):
    import app_windows
    text=external_text(source)
    tail=text.partition(app)[-1]
    if re.search("不要|先别|不许|禁止|不需要",tail):
        return False
    for match in re.finditer(r"(?:切换到|切到|转到|返回到|(?:写|填|记|复制|粘贴|输入)到|然后打开|再打开|放到|同步到|另存到)\s*([^，,。;；]+)",tail):
        next_app=re.split("然后|再把|接着|里面|里|中|并|输入|写入|填写|填入|打开",match[1],1)[0].strip()
        if application(text,next_app) and app_windows.matches(hwnd,next_app):
            return True
    return False


def _field(s,maxlen):
    return (isinstance(s,str) and len(s)<=maxlen and not _FORBIDDEN.search(s)
            and not PRIVATE.search(s) and not any(unicodedata.category(c) in ("Cc","Cf","Cs") for c in s))


def decode(data):
    """Invalid proposals cannot become executable fallback instructions."""
    if not isinstance(data,str) or len(data)>2200:
        return None
    data=data.strip()
    if data.startswith(chr(96)*3):
        data=re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$","",data,flags=re.I)
    # A lone punctuation mark after the top-level object is not a second action.
    data=re.sub(r"(?<=\})\s*[,，]$","",data)
    def unique(items):
        if len(dict(items))!=len(items):
            raise ValueError()
        return dict(items)
    try:
        obj=json.loads(data,object_pairs_hook=unique)
    except (ValueError,RecursionError):
        return None
    required={"scope","topic","aim","constraints","steps"}
    if not isinstance(obj,dict) or not required<=set(obj)<=required|{"app","check","alias","after"}:
        return None
    if not _field(obj.get("after",""),160):
        return None
    if (obj["scope"] not in ("web","desktop") or obj["aim"] not in
            ("read","open","play","win","search","edit","organize","navigate","compare","other")):
        return None
    if not _field(obj["topic"],65) or not _field(obj.get("app",""),40) or not _field(obj.get("check",""),54):
        return None
    # Some planners pair a goal and a visual test. Never concatenate the test
    # into an executable suggestion or admit a mixed command/JSON structure.
    items=obj["steps"]
    if isinstance(items,list) and items and all(isinstance(row,list) and len(row)==2 and
            all(_field(v,30) and v.strip() for v in row) for row in items):
        obj["steps"]=[row[0] for row in items]
    for key,count,width in (("constraints",6,42),("steps",6,30)):
        values=obj[key]
        if not isinstance(values,list) or len(values)>count or any(not _field(v,width) or not v.strip() for v in values):
            return None
    return obj if obj["steps"] else None


def exact(source,value):
    """A span always comes from the original user, including its spacing."""
    if not value or not value.strip():
        return ""
    m=re.search(re.escape(value.strip()),source,re.I)
    return m[0] if m else ""


def application(source,value):
    raw=external_text(source)
    name=exact(raw,value)
    if (not name or not _APP.fullmatch(name) or _GENERIC_APP.fullmatch(name)
            or name.isnumeric() or ".." in name or name.endswith(".") or _ACTION_TERMS.search(name)):
        return ""
    if not re.search(r"(?<![a-zA-Z0-9_])"+re.escape(name)+r"(?![a-zA-Z0-9_])",raw,re.I):
        return ""
    # A mention inside a prohibition or a data field is not a request to focus it.
    before=raw.partition(name)[0]
    if re.search(r"(?:不要|别|禁止|不用|不许|不打开|从不|退出|关闭|删除|卸载|改为|改成|输入|写入|填入|发送|搜索|查找)(?:再|用|打开|切换到|启动|到|在|点开|名称|叫|为|\s)*$",before):
        return ""
    return name


def conditions(obj,source):
    body=external_text(source)
    anchored=[exact(body,s) for s in obj.get("constraints",())] if obj else []
    anchored.extend(m[0] for m in _QUALIFIER.finditer(body))
    return tuple(dict.fromkeys(s for s in anchored if s and _field(s,42)))[:6]


def plausible(line,source):
    if (re.search("停止执行|不执行任何|拒绝执行|停止操作|不能修改|禁止修改|只能查询|仅限查询",line)
            and not re.search("只查|仅查|只看|仅看|不改|不能修改|禁止修改|不(?:要|许)修改|不要操作|停止",source)):
        return False
    for match in _ACTION_TERMS.finditer(line):
        mention=match[0] in source
        if match[0]=="发送" and re.search("发(?:给|一?[条个段句]|消息|出|到|通知)",source):
            mention=True
        if not mention and not (forbid_submit(line) and forbid_submit(source)):
            return False
        if forbid_submit(source) and match[0] in {"发送","提交","发布","分享","上传"} and not forbid_submit(line):
            return False
    return True


def safe_steps(obj,source):
    if not obj:
        return ()
    steps=[]
    for row in obj["steps"]:
        row=row.strip()
        if not plausible(row,external_text(source)):
            return ()
        if row not in steps:
            steps.append(row)
    return tuple(steps)


def navigated(step,label):
    """A changed screen can complete one literal navigation step, never its outcome."""
    if not label or not step or PRIVATE.search(label) or _ACTION_TERMS.search(step+label):
        return False
    match=re.fullmatch(r"(?:进入|打开|选择|选中|定位|点击|查找|找到|切换到|查看|点开)(?:目标|指定|对应的)?(.{2,22})",compact(step))
    if not match or re.search("然后|填写|核实|提交|验证|确认|编号|结果|归纳|状态|告诉|读取|并且",match[1]):
        return False
    name=compact(label)
    return bool(match[1]==name and name not in {"确认","下一步","选项","打开","完成","继续"})


def desktop(source,obj):
    """Normalize any application workflow. A local outline never grants permissions."""
    if not obj or obj["scope"]!="desktop":
        return None
    steps=safe_steps(obj,source)
    if len(steps)<2:
        return None
    app=application(source,obj.get("app",""))
    check=obj.get("check","")
    if not plausible(check,external_text(source)):
        check=""
    draft=forbid_submit(source)
    title=caption(source)
    if draft and title in {"输入文字","填写文字"}:
        title="填写草稿 · 暂不提交"
    return Outline("desktop","",obj["aim"],conditions(obj,source),steps,title,
                   learned=True,app=app,check=check,draft=draft)
