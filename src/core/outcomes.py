"""Short desktop receipts. Never relay raw executor errors or model claims of success."""
import re


REASONS = {
    "window": "目标窗口已变化，取消了旧窗口的操作。",
    "changed": "画面或控件位置持续变化，旧操作已取消。",
    "covered": "悬浮窗仍挡住目标，未点击。",
    "search": "搜索框或内容已变化，未重复提交。",
    "query": "没能提取可靠的搜索词，未输入整句指令。",
    "field": "没能核实输入位置，已跳过这次输入。",
    "field_changed": "输入前焦点变了，未向其他输入框写入。",
    "input_pending": "输入可能已经生效，未能重新核对原输入框，没有重复输入或提交。",
    "input_sent": "已输入一次，暂时无法核对输入框内容，没有重复输入或提交。",
    "target": "没能定位到可操作的目标控件。",
    "disabled": "目标控件暂时不可用，未点击。",
    "sensitive": "未能核实敏感操作的目标或范围，已跳过这一步。",
    "secure": "输入框受保护，未输入内容。",
    "refused": "这一步与可核实的任务范围不符，已跳过。",
    "key": "无法核实按键会触发什么操作，已跳过。",
    "send": "未能核实发送目标或操作范围，已跳过这次发送。",
    "resend": "检测到可能重复发送，未再次提交。",
    "pending_effect": "已触发操作，暂未看到应用返回结果。为避免重复，已保留当前界面。",
    "different_text": "输入框中的文字和要求不一致，已保留现场，没有追加或提交。",
    "draft": "已按要求保留草稿，未提交。",
    "dispatch": "应用未返回可靠的操作结果，未重复执行。",
    "idle": "等待多次后，界面仍没有变化。",
    "loop": "操作回到了同一页面，已停止来回点击。",
    "repeat": "模型反复给出相同操作，未继续重复。",
    "retype": "检测到重复输入，已停止追加文字。",
    "narration": "模型连续只报告进度，没有给出下一步操作。",
    "permission": "模型只给出了确认请求，没有提供下一步操作。",
    "unverified": "当前画面无法证实任务已完成。",
    "max_turns": "已达到本轮操作步数上限，未能核实结果。",
    "timeout": "本轮任务已超时，未能核实结果。",
    "zoom_timeout": "局部画面复核超时，未点击。",
    "no_step": "没能找到可执行的下一步。",
    "existing_body": "当前对象下已有相同的文字，未重复发送。",
    "duplicate_target": "搜索到多个同名对象，无法区分，未输入正文。",
    "result_changed": "上次的匹配列表已变化，没有沿用之前的选择，未输入正文。",
    "incomplete_list": "应用返回的控件列表不完整，无法核实唯一目标。",
    "submit_unavailable": "原文已写入，找不到唯一可核实的发送按钮，保留了草稿。",
    "target_header": "当前标题与指定对象不一致，未继续输入。",
    "login": "应用正在等待登录，未继续操作。",
    "query_occupied": "应用内搜索框已有其他内容，未覆盖。",
    "draft_present": "编辑框里已有草稿，已保留原文，未追加或发送。",
    "editor_unreadable": "应用未提供可核对的编辑框，未写入正文。",
    "label": "已看到位置，但没有读到能核对的控件名，未使用旧坐标。",
}


def locate(reason, fallback="target"):
    """Only retain the category, never the label, screenshot text or field contents."""
    text = str(reason)
    for marker, code in (
        ("回到了相同", "loop"), ("没有变化", "idle"), ("已处理", "repeat"),
        ("缺少点击对象","label"), ("悬浮窗", "covered"), ("整句", "query"), ("搜索", "search"),
        ("编辑框已变", "field_changed"), ("输入框", "field"), ("窗口", "window"), ("不能点击", "disabled"),
        ("超时", "zoom_timeout"), ("变化", "changed"), ("改变", "changed"),
    ):
        if marker in text:
            return code
    return fallback


def refused(cmd, why, label, assessment=""):
    if "not sent again" in why or "sends again" in assessment:
        return "resend"
    if "not in front" in why or "destination changed" in why:
        return "window"
    if "protected input" in why or "secure field" in why:
        return "secure"
    if " failed:" in why:
        return "dispatch"
    if re.search(r"发送|群发|\bsend\b", label, re.I):
        return "send"
    if re.search(r"密码|验证码|口令|支付|付款|购买|转账|删除|授权|提交|发布|登录|"
                 r"\b(credentials?|payment|password|delete|publish|submit)\b", label+" "+assessment, re.I):
        return "sensitive"
    if cmd.verb in {"click", "double"} and not label:
        return "target"
    return {"press":"key", "hold":"key", "type":"field"}.get(cmd.verb, "refused")


# Only generic UI captions can be repeated. A task step or clicked item may
# otherwise include a chat title, recipient, message body, filename or secret.
_CAPTION = re.compile(
    r"(?:进入|核实|核对|查看|打开|切换到|查找|选择|确认|检查|搜索|定位|展开|关闭|返回|等待)?"
    r"(?:目标|应用|当前|项目|交付|任务|搜索|游戏|浏览器|文件|页面|列表|设置|窗口|控件|报告|订单|操作){0,2}"
    r"(?:详情|列表|页面|入口|窗口|编号|状态|名称|选项|结果|按钮|菜单|设置|预览|进度|控件|信息|页面加载)"
)


def progress(job):
    plan = job.dialog.plan
    if plan.steps:
        count = f"清单进度 {plan.done}/{len(plan.steps)}"
        if 0 <= plan.done < len(plan.steps):
            step = plan.steps[plan.done]
            if _CAPTION.fullmatch(step):
                count += "，待核实「"+step+"」"
        return count+"。"
    if job.live and job.last_target and _CAPTION.fullmatch(job.last_target):
        return "上次操作「"+job.last_target+"」。"
    if job.live and job.opened:
        return "已核实目标应用启动。"
    return ""


def receipt(job, explanation):
    """Keep a previous skip visible even if a subsequent independent step fails."""
    skipped = getattr(job, "skip_reason", "") if job.skips else ""
    if skipped in REASONS and REASONS[skipped] != explanation:
        explanation += REASONS[skipped]
    return explanation + progress(job)


def partial(job, reason=""):
    cause = reason or getattr(job, "blocker", "") or getattr(job, "skip_reason", "")
    pending=getattr(getattr(job.dialog,"work",None),"pending_write",None)
    if pending:
        cause="input_sent" if getattr(pending,"sent",False) else "input_pending"
    elif cause in {"target","changed","no_step","field"} and getattr(job,"edit_issue",""):
        cause=job.edit_issue
    if not cause:
        cause = "refused" if job.skips else "no_step"
    return "partial", receipt(job, REASONS.get(cause, REASONS["no_step"]))


def incomplete(job, result):
    """The engine may include typed text in result.error and unfinished work in summary."""
    status = result.status
    detail = str(getattr(result, "error", "") or "")
    if status == "stuck":
        if "every line was refused" in detail:
            return partial(job, getattr(job, "skip_reason", "") or "refused")
        return partial(job, "retype" if "same text" in (getattr(result, "stuck_reason", "") or "") else "repeat")
    if status == "unverified":
        cause = ("retype" if "same text" in detail else
                 "idle" if "changed nothing" in detail else "unverified")
        text = partial(job, cause)[1]
        return ("partial" if job.skips else status), text
    if status == "max_turns":
        return partial(job, getattr(job, "blocker", "") or status)
    if status == "timeout":
        return partial(job, status)
    if status == "done" and job.skips:
        return partial(job, getattr(job, "skip_reason", "") or "refused")
    if status=="done" and (getattr(job,"blocker","") or getattr(job,"edit_issue","")):
        claim=str(getattr(result,"summary","") or "")
        if re.search("未执行|没有执行|尚未完成|未能完成|无法继续|无法执行|没能完成|未完成任务",claim):
            return partial(job)
    return None


def failure(error, model=False):
    """Map a provider or local exception without echoing any of its data."""
    text = str(error or "")[:1024]
    if isinstance(error, BaseException):
        text = type(error).__name__+" "+text
    for pattern, explanation in (
        (r"no frames captured|stopped sending the screen|capture lost", "无法持续获取屏幕画面，操作已停止。"),
        (r"悬浮窗已关闭", "悬浮窗已关闭，操作已停止。"),
        (r"紧急停止监听", "无法启动紧急停止监听，实操已取消。"),
        (r"离线测试禁止实操", "离线测试禁止实操。"),
        (r"no DeepSeek API key", "尚未配置 DeepSeek API Key。"),
        (r"\b401\b|authentication|invalid api key", "DeepSeek 密钥未通过验证。请检查 API 配置。"),
        (r"\b402\b|insufficient balance", "DeepSeek 账户余额不足，已暂停请求。"),
        (r"\b429\b|rate limit", "DeepSeek 暂时限流，请稍后再试。"),
        (r"returned no text|not valid json|could not read the model|reply unreadable", "模型没有返回可识别的操作。"),
        (r"timed? out|timeout|超时", "模型请求超时。" if model else "等待操作结果超时。"),
        (r"connecterror|connection|network|remoteprotocolerror|proxyerror", "连接中断，未收到完整结果。"),
    ):
        if re.search(pattern, text, re.I):
            return explanation
    if model:
        return "模型服务暂时不可用。" if re.search(r"\b5\d\d\b", text) else "模型请求失败，未能继续规划。"
    return "本机执行出错，未能核实操作结果。"
