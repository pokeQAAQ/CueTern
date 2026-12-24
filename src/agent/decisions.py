"""Separate a routine, grounded navigation step from the consequences of a task."""
import re
from freefall.decide.local import risky
import win32gui
import launch,mumu
from locator import RISKY,root_at
from steer import key

# The title screen in MuMu is often a single canvas with no child UIA buttons.
_GAME=re.compile(r"(?:请|轻轻|轻|请轻|请先)?(?:点击|轻触|点按|触摸|触碰|触屏|点击任意|点一下)?(?:游戏界面|游戏画面|游戏屏幕|屏幕任意位置|画面任意位置|任意位置|任意处|屏幕|画面|标题画面|游戏标题画面)(?:开始游戏|进入游戏|继续|开始)?|(?:点击|轻触|点按|触摸)?(?:开始游戏|进入游戏|启动游戏)|taptostart|tapthescreen|touchscreen|touchtostart|tapanywhere(?:tostart)?|startgame")
# Even when the task wording says "don't send", a generic "OK" may send.
_AMBIGUOUS=re.compile(r"^(?:确定|是|好|好的|允许|是的|继续|确定继续|接受|同意|下一步|完成|应用|执行|保存|开始|关闭|前往|ok|yes|go|confirm|continue|apply|save|next|done|allow)$")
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


def action_name(label,reason):
    # Never read untrusted app or model text as the authorization phrase.
    for value in (label or "",reason or ""):
        for pattern,name in (
            ("密码|验证码|密钥|口令|password|secure.field","凭据"),
            ("签名|签字|代签|signature","签名"),
            ("付款|支付|转账|充值|扣款|payment|checkout|pay\\b","付款"),
            ("购买|订阅|下单|buy\\b|purchase","购买"),
            ("花费|消耗|召唤|抽卡|抽取|兑换","消耗"),
            ("删除|清空|移除|丢弃|delet|remove","删除"),
            ("卸载|uninstall","卸载"),("安装|install","安装"),
            ("授权|绑定|authorize","授权"),("登录|登陆|credentials|sign.in","登录"),
            ("发送|发出|send|resend","发送"),("提交|submit","提交"),
            ("分享|发布|上传|publish|upload","发布"),
            ("重置|reset","重置"),("关闭|退出|quit|clos","关闭"),
            ("覆盖|overwrite","覆盖"),("同意|协议","同意"),
        ):
            if re.search(pattern,value,re.I):
                return name
    return "这一步"


def reply(text,phrase):
    """Only the full requested action can grant the pending one-shot decision."""
    s=key(text)
    if not phrase or not s:
        return "repeat"
    if s==phrase and not re.search(r"[?？]",text):
        return "accept"
    if re.fullmatch(r"(?:不要|别|先别|不同意|取消|拒绝|不准|不允许|不行|不用|不确认|不可以|算了|不)(?:了|吧|这步|这一步|操作|执行|继续|确认|"+re.escape(phrase[2:])+r")?(?:了|吧)?",s):
        return "refuse"
    if re.fullmatch(r"(?:确认|确定|同意|好|好的|可以|是|嗯+|允许|继续|你自己处理|自己处理|执行|没听清|把选项再说一遍|再说一遍|再说一次|重复一遍|什么|请重复|请再说一遍|只允许这一次|第.个|确认.{0,10}|确定.{0,10})",s):
        return "repeat"
    return "other"


def cue(name):
    if name=="这一步":
        return "这一步需要你的决定。要继续，请说确认，后面加上这一步。"
    return "接下来是"+name+"操作。要继续，请说确认，再加上动作名称。否则说取消。"
