"""Resolve each action locally. This layer never opens an approval prompt."""
from dataclasses import replace
from freefall.safety import SafetyGate
import re
from freefall.decide.local import risky
import win32gui
import launch,mumu
from locator import RISKY,root_at,owns_point
from steer import key

# The title screen in MuMu is often a single canvas with no child UIA buttons.
_GAME=re.compile(r"(?:请|轻轻|轻|请轻|请先)?(?:点击|轻触|点按|触摸|触碰|触屏|点击任意|点一下)?(?:游戏界面|游戏画面|游戏屏幕|屏幕任意位置|画面任意位置|任意位置|任意处|屏幕|画面|标题画面|游戏标题画面)(?:开始游戏|进入游戏|继续|开始)?|(?:点击|轻触|点按|触摸)?(?:开始游戏|进入游戏|启动游戏)|taptostart|tapthescreen|touchscreen|touchtostart|tapanywhere(?:tostart)?|startgame")
# Even when the task wording says "don't send", a generic "OK" may send.
_AMBIGUOUS=re.compile(r"^(?:确定|是|好|好的|允许|是的|继续|确定继续|接受|同意|下一步|完成|应用|执行|保存|开始|前往|ok|yes|go|confirm|continue|apply|save|next|done|allow)$")
_HIGH=re.compile(r"凭据|密码|口令|验证码|密钥|令牌|扣款|下单|续费|订阅|清除|清理|移除|丢弃|覆盖|兑换|同意|授权|充值|付费|花费|购买|支付|付款|转账|注销|绑定|注册|签署|登录|登陆|安装|卸载|分享|发表|永久|删除|上传|消耗|召唤|抽卡|付[费款]|抽取|签约|发送|提交|重置|不可撤销|confirm|checkout|purchase|redeem|subscribe|sign.?in|password|authorize",re.I)


def game_window(hwnd):
    try:
        path=launch.identity(hwnd)
        return bool(path and path.name.lower()=="mumunxdevice.exe" and path.is_relative_to(mumu.DEVICE))
    except Exception:
        return False


def routine_click(job,cmd,hit,label):
    """Allow a second, target-only assessment, never override a deny or a hard floor."""
    if (cmd.verb not in ("click","double") or cmd.args.get("button","left")!="left"
            or not hit or not hit.label or not job.live or job.demo or not job.locator.checked):
        return False
    name=key(hit.label)
    if not name or _AMBIGUOUS.fullmatch(name):
        return False
    metadata=hit.element or {}
    if metadata.get("secure") or metadata.get("enabled") is False:
        return False
    for s in (hit.label,label,metadata.get("name",""),metadata.get("aid","")):
        if s and (RISKY.search(s) or _HIGH.search(s) or risky(s)):
            return False
    window=job.locator.last_window
    if (not window or window!=win32gui.GetForegroundWindow() or window==job.panel
            or root_at((hit.x,hit.y))!=window or not job.locator.verify()):
        return False
    if hit.method=="局部复核":
        # A remote description alone is insufficient. Limit this path to
        # explicit title-screen text in the verified Android window.
        return bool(_GAME.fullmatch(name) and game_window(window))
    if hit.method in ("控件","输入框","窗口控件"):
        return bool(metadata and metadata.get("enabled") and job.locator.bound==window)
    if hit.method in ("本机文字","图标文字"):
        return bool(_GAME.fullmatch(name) or re.search(
            r"搜索框|地址栏|查找|返回|主页|首页|目录|详情|预览|切换|查看|标签页|选项卡|模拟器|浏览器|图标|菜单|设置|列表|游戏大厅|游戏主页",name)
            or name in {"fgo","mumu","edge","chrome","firefox","命运冠位指定"})
    return False


def only_score(verdict):
    return bool(verdict and verdict.action=="confirm" and not verdict.force and
                verdict.reason.startswith("risk ") and verdict.backend.startswith("local"))


_CLOSE=re.compile(
    r"(?:(?:点击|点按|点|轻触|关闭)?(?:左上|右上|左下|右下)?(?:角|方)?(?:的)?"
    r"(?:(?:游戏|活动|系统|登录)?(?:公告|弹窗|弹框|浮窗|提示|广告|通知|弹层|对话框)(?:的)?)?"
    r"(?:关闭|关掉|叉号?|叉叉|小叉|[×✕✖x]|close|dismiss)(?:[×✕✖x]|按钮|键|图标|符号|窗口)?|"
    r"关闭(?:当前|本次|这个)?(?:游戏|活动)?(?:公告|通知|弹窗|提示|弹框|弹层|广告)|"
    r"知道了|我知道了|稍后再说|以后再说|暂不|暂时不要|跳过|返回游戏|nothanks|notnow|skip)")
_OVERLAY=re.compile(r"公告|弹窗|弹框|广告|通知|提示|遮挡|弹层|浮层|游戏界面|返回游戏|左上|左下|右下")
_DIRECT_CLOSE=re.compile(r"(?:关掉|关闭|退出|关上|关了)(?:这个|当前|前台|最前面|这个前台|当前的)?(?:应用程序|窗口|软件|程序|应用|标签页|选项卡|网页|页面|浏览器|游戏)|(?:把)?(?:这个|当前|前台|最前面)?(?:窗口|应用|软件|程序|标签页|选项卡|网页|浏览器|游戏)(?:关掉|关闭|关了|退出)|alt\+?f4|ctrl\+?w")
_NEGATIVE=re.compile(r"不|别|勿|禁止|取消|稍后|以[后前]|之前|先看|查看|找到|检查|只读|预览|如果|如何|询问|让你|说了|告诉我|[?？]|不要|never|don'?t|do not|without|cancel",re.I)
_CREDENTIAL=re.compile(r"密码|验证码|口令|令牌|密钥|签名|签字|代签|password|secure.field|credentials?|signature|sends again|unreadable",re.I)
_ACTIONS=re.compile(r"发送|发出|提交|删除|清空|移除|覆盖|重置|购买|支付|付款|转账|下单|充值|订阅|消费|消耗|抽卡|兑换|卸载|安装|登录|登陆|退出|同意|授权|发布|分享|绑定|上传|注销|丢弃|不保存|send|submit|delete|pay|buy|install|upload|publish|purchase|remove|authorize|overwrite|reset|checkout|discard",re.I)
_PERMISSION=re.compile(
    r"请(?:你|您|先|再次|明确|帮我|再)?确认|(?:输入|说出?|回答|回复|选择)[「『“\" ]*(?:确认|允许)|"
    r"仅允许这一次|只允许这一次|同意继续|请批准|需要.{0,5}许可|可以吗[?？]?|"
    r"(?:继续|执行|确认|同意|允许|关闭|退出|删除|提交|跳过|操作|点[击按]|按下).{0,18}(?:吗|么)[?？]?$|"
    r"(?:是否|要不要|可否|能否|可以(?:继续|执行|帮你|替你|吗)|要我|需要我|允许我|确定要|同意我|要继续|要执行|要关闭|要退出).{0,38}(?:[?？]|吗|么|｜)|"
    r"(?:需要|等待|请求).{0,8}(?:确认|批准|授权|许可)|可能改变当前内容|(?:确认|同意|允许|确定).{0,12}[｜|].{0,8}(?:取消|拒绝|否)|"
    r"请(?:手动|自行|自己)(?:完成|操作|点击|点一下|确认)|"
    r"\b(?:please confirm|shall i|do you want me to|may i|are you sure|confirm to proceed)\b",re.I)
_CHOICE=re.compile(r"哪(?:一|个|些|家|位|种|项|里|个位置)|选谁|还是|选什么|哪个|which\b",re.I)


def asks_permission(text):
    """Separate requests for approval from questions that supply missing data."""
    head,*choices=re.split(r"[｜|]",text)
    if choices and _CHOICE.search(head):
        # A statement of uncertainty can precede a data question. Keep every
        # option intact so an actual approval choice is still detected.
        question=re.sub(r"(?:不|无法|尚未|还没)确定","没看清",head)
        text="｜".join([question,*choices])
    if choices and any(key(s) in {"拒绝","否","取消","先不","不允许","不同意","暂不","停止"} for s in choices):
        if re.search("是否|允许|确认|继续|确定|批准|同意|拒绝|许可|要不要",text):
            return True
    if re.search("继续还是取消|取消还是继续|确认还是取消|同意还是拒绝|允许还是拒绝",head):
        return True
    if _CHOICE.search(head) and not re.search(r"确认[这该]|是否|要不要|[｜|](?:取消|拒绝|否)$",text):
        return False
    return bool(_PERMISSION.search(text))


def request(job):
    # A screen, a prior assistant message or a restored plan cannot add scope.
    flow=job.dialog.work
    if job.dialog.restored or flow.mode in {"retry","continue","handled","choice","clarify"}:
        return ""
    return flow.utterance or job.request


def requested_close(text):
    text=key(text) if not _NEGATIVE.search(text) else ""
    return bool(text and not _OVERLAY.search(text) and _DIRECT_CLOSE.search(text))


def wants_dismiss(text):
    return bool(not _NEGATIVE.search(text) and _OVERLAY.search(text) and
                re.search("关掉|关闭|收起|返回游戏|跳过|点.*叉",text))


def named_action(text,caption):
    """A verb alone is not a match for a different consequence or target."""
    if not text or _NEGATIVE.search(text) or len(text)>110 or not caption:
        return False
    name=key(caption)
    req=key(text).strip("‘’“”「」").removesuffix("吧")
    req=re.sub(r"^(?:请|帮我|给我|麻烦你|直接|现在|你|先|把)*","",req)
    req=re.sub(r"^(?:点击|点按|单击|点一下|点|按下|按)(?:一下|这个|那个)?","",req)
    req=req.removesuffix("按钮").strip("‘’“”「」")
    return bool(name and req==name and _ACTIONS.search(name))


def title_close(hwnd,hit):
    """Distinguish the window's caption button from an in-app close affordance."""
    element=hit.element or {}
    if element.get("role")=="TitleBar" or key(element.get("aid","")) in {"windowclose","closewindow","systemclosebutton"}:
        return True
    try:
        left,top,right,bottom=win32gui.GetWindowRect(hwnd)
        return hit.x>=right-min(105,(right-left)*.16) and hit.y<=top+min(55,(bottom-top)*.14)
    except Exception:
        return True


def grounded(job):
    loc=job.locator
    if not loc or not loc.checked or not loc.last_window:
        return None
    hit=loc.checked[2]
    target=loc.last_window
    if (target==job.panel or target!=win32gui.GetForegroundWindow()
            or not owns_point(job,target,(hit.x,hit.y),root_at((hit.x,hit.y))) or not loc.verify()):
        return None
    data=hit.element or {}
    if data.get("secure") or data.get("enabled") is False:
        return None
    return hit


_READ_VIEW=re.compile(r"(?:查看|查询)?(?:登[录陆](?:记录|历史|状态|设备列表)|支付(?:记录|历史|明细|状态)|"
                      r"购买(?:记录|历史)|订阅状态|订单(?:详情|状态|记录|列表)|充值记录|下载记录|安装记录|"
                      r"发送记录|已发送|提交记录|上传记录|授权记录|删除记录列表)")


def read_only_view(job,hit,v):
    """Exact evidence for a status/history tab, including a credential-word false positive."""
    name=key(hit.label)
    if (not _READ_VIEW.fullmatch(name) or hit.role not in {"Button","TabItem","ListItem","MenuItem","Hyperlink"}
            or hit.method not in {"本机文字","控件","窗口控件"}):
        return False
    data=hit.element or {}
    if data.get("name") and key(data["name"])!=name:
        return False
    aid=data.get("aid") or ""
    if aid and (_ACTIONS.search(aid) or _CREDENTIAL.search(aid)) and not re.search(
            "status|history|detail|record|列表|记录|状态|明细",aid,re.I):
        return False
    target=re.sub("^(查看|查询)","",name)
    if target not in key(job.request) or re.search(r"(?:不要|不用|别|禁止|不准).{0,6}"+re.escape(target),key(job.request)):
        return False
    if not v.force:
        return v.action=="allow" or only_score(v) or v.reason=="target consequence"
    # A general secure-focus, resend or mixed-target decision remains blocked.
    return v.reason=="target consequence" or bool(re.fullmatch(
        r'always asks: (?:credentials|payment): (?:button|tabitem|menuitem|listitem|hyperlink) "'+
        re.escape(hit.label)+r'"',v.reason,re.I))


def click_allowed(job,cmd,v):
    hit=grounded(job)
    if not hit:
        return False
    data=hit.element or {}
    name=key(hit.label or "")
    actual=data.get("name") or hit.label
    single=cmd.verb=="click" and cmd.args.get("button","left")=="left"
    if single and read_only_view(job,hit,v):
        return True
    if not name or _CREDENTIAL.search(v.reason+" "+name+" "+actual):
        return False
    label=" ".join((hit.label,actual,data.get("aid") or ""))
    danger=bool(RISKY.search(label) or _HIGH.search(label) or _ACTIONS.search(label))
    if _CLOSE.fullmatch(name) and not danger:
        if not single or v.force or (actual!=hit.label and not _CLOSE.fullmatch(key(actual))):
            return False
        if title_close(job.locator.last_window,hit):
            return requested_close(request(job))
        # A crop match must be independent of the initial suggested position.
        return hit.method!="局部复核" or game_window(job.locator.last_window) or bool(
            _OVERLAY.search(job.request) or re.search("关[闭掉]|点.*叉",job.request))
    if danger or v.force:
        action=getattr(job,"field_action",None)
        if (action and action.button is cmd and not job.kill.stopped
                and (only_score(v) or v.action=="allow" or v.reason=="target consequence")
                and action.eligible(job,cmd,hit)):
            return True
        return bool(single and hit.method in {"控件","窗口控件"} and data.get("enabled")
                    and job.locator.bound==job.locator.last_window
                    and named_action(request(job),actual) and key(actual)==name)
    if v.action=="allow":
        return True
    if not only_score(v) or risky(label):
        return False
    if _AMBIGUOUS.fullmatch(name):
        return bool(single and key(request(job)) in ("点击"+name,"点"+name,"按"+name)
                    and hit.method!="局部复核")
    if hit.method=="本机布局":
        visual=getattr(getattr(job,"field_path",None),"visual",None)
        return bool(single and visual and visual.choice in (("消息输入框","editor",visual.editor),
                                                            ("消息输入框","reveal",visual.editor))
                    and hit.role=="Edit" and hit.label=="消息输入框" and (hit.x,hit.y)==visual.editor.point
                    and visual.current(job) and job.locator.verify())
    if hit.method=="局部复核":
        return bool(_GAME.fullmatch(name) and game_window(job.locator.last_window))
    return hit.method in {"控件","窗口控件","输入框","本机文字","图标文字"}


class AutomaticGate(SafetyGate):
    """Keep upstream checks and ordered key bookkeeping without a human callback."""
    def __init__(self,job,*args,**kwargs):
        self.job=job
        super().__init__(*args,confirm=None,confirmations=True,**kwargs)

    def ordered_verdict(self,cmd,v):
        v=super().ordered_verdict(cmd,v)
        if v.action=="deny" or not self.live:
            return v
        job=self.job
        if (getattr(job,"field_action",None) and cmd.verb in {"press","hold"}
                and (set(cmd.args.get("keys",()))|{cmd.args.get("key")}) & {"return","enter"}):
            # A single verified button is the only terminal action in this flow.
            return replace(v,action="deny",reason="unverified shortcut",confirmed=False)
        if getattr(job,"draft",False):
            # "Fill only" also constrains later model turns. A control or a
            # keyboard shortcut can both submit a form, even at a low score.
            blocked=(cmd.verb in {"press","hold"} and
                     bool((set(cmd.args.get("keys",()))|{cmd.args.get("key")}) & {"return","enter"}))
            if cmd.verb in ("click","double"):
                evidence=grounded(job)
                if evidence:
                    label=" ".join((evidence.label or "",(evidence.element or {}).get("name") or "",
                                    (evidence.element or {}).get("aid") or ""))
                    blocked=bool(re.search(r"发[送表布出]|提交|上传|投递|分享|确认提交|submit|send|publish|upload|share",
                                           label,re.I) or _AMBIGUOUS.fullmatch(key(evidence.label or "")))
            if blocked:
                return replace(v,action="deny",reason="draft only",confirmed=False)
        if (cmd.verb=="scroll" and getattr(job,"scroll_ticket",None) and not job.kill.stopped
                and not self.held_keys() and not self.mouse_held() and only_score(v)
                and cmd.args.get("dx")==0 and cmd.args.get("dy")==job.scroll_ticket.amount):
            return replace(v,action="allow",reason="checked scroll region",confirmed=False)
        entry=getattr(job,"entry",None)
        if (cmd.verb in {"type","press"} and entry and entry.permits(cmd)
                and not self.held_keys() and not self.mouse_held()
                and (v.action=="allow" or only_score(v)) and not v.force):
            return replace(v,action="allow",reason="verified search field",confirmed=False)
        if cmd.verb in ("click","double"):
            ok=not job.kill.stopped and click_allowed(job,cmd,v)
        elif v.action=="confirm":
            ok=False
            if not v.force and not job.kill.stopped and cmd.verb=="press" and not self.held_keys():
                keys={"ctrl" if key=="control" else key for key in cmd.args["keys"]}
                if keys in ({"alt","f4"},{"ctrl","w"}):
                    text=request(job)
                    tab=bool(re.search(r"选项卡|标签页|网页|页面|ctrl\+?w",key(text)))
                    ok=requested_close(text) and tab==(keys=={"ctrl","w"})
                elif only_score(v):
                    ok=keys in ({"esc"},{"escape"},{"tab"},{"alt","left"},{"alt","right"},
                                {"ctrl","l"},{"ctrl","k"},{"ctrl","t"},{"ctrl","f"},
                                {"ctrl","tab"},{"ctrl","shift","tab"},{"pageup"},{"pagedown"})
        elif job.skips and cmd.verb in {"press","hold"} and (
                set(cmd.args.get("keys",()))|{cmd.args.get("key")}) & {"space","return","enter","delete"}:
            ok=False  # No unlabeled shortcut around a skipped control.
        else:
            return v
        return replace(v,action="allow" if ok else "deny",reason="grounded" if ok else "outside task",
                       confirmed=False)
