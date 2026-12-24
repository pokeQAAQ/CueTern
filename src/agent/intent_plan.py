"""Understand one user goal before deciding whether or what to type.

A plan is a set of intentions, never executable code. The local adapters
retain control of the browser, keyboard, completion checks and cancellation.
Only the user's text can contribute search terms. No page is read at this stage.
"""
import asyncio
from dataclasses import replace
import json
import re
import time
import unicodedata

import win32gui
from freefall.types import Message
import web_intent as web
import goal
import deliberation as deep
from goal import Outline,decode
import web_plan
from search_entry import simple_topic,work_start


def _cursor(job):
    cur=getattr(getattr(job,"web",None),"cursor",None)
    if (not cur or cur.flow is not job.dialog.work or getattr(job.dialog,"after_stop",False)
            or time.monotonic()-cur.stamp>300 or not job.web.browser.alive or cur.target!=job.web.browser.target):
        return None
    return cur


def _prior(job):
    cur=_cursor(job)
    if not cur or cur.kind!="search" or not cur.query:
        return ""
    return re.sub(r"\s+在线玩 网页版$","",cur.query)


def _last_local(job):
    # A normal browser doesn't expose an owned tab. Reuse its last verified
    # phrase only in that same window and start a dedicated search if needed.
    last=getattr(job.dialog.work,"prior_search",None)
    if not last:
        return ""
    from pilot import browser_at
    query,hwnd,name,stamp=last
    if (time.monotonic()-stamp>75 or hwnd!=win32gui.GetForegroundWindow() or
            not name or browser_at(hwnd)!=name or not web.safe_phrase(query)):
        return ""
    return web_plan._subject(query,query)


def candidate(job):
    """Plan new goals by default. Leave exact shortcuts and live follow-ups intact."""
    flow=job.dialog.work
    pending=getattr(flow,"planning",None)
    if (pending and getattr(flow,"rejoining",False) and not flow.strategy
            and not flow.effect and not job.dialog.after_stop and job.live and not job.demo
            and not job.dialog.restored and not job.point and pending[0]==flow.goal==job.request):
        return pending
    if not (job.live and not job.demo and flow.mode=="new" and not job.point
            and not flow.revise_window and not job.dialog.restored):
        return None
    source=job.request.strip()
    raw=unicodedata.normalize("NFKC",source).strip(" 。!！")
    if (not 3<=len(raw)<=500 or goal.PRIVATE.search(raw) or any(c in raw for c in "\r\n\t|\\")
            or flow.sequence or flow.action and not flow.action.tail):
        return None
    if re.search(r"^(?:请问|如何|怎么|为什么|能否|是否|有没有|你觉得|告诉我怎么|教我|请教)",raw):
        return None
    import pilot,launch
    direct=pilot.parse(source,True)
    route=web.parse(raw,simple=True)
    if (route and len(route.steps)==1 and route.steps[0].kind=="search" and
            re.search(r"""(?:搜索|搜一下|搜|查找)\s*(?:「[^」]*」|『[^』]*』|“[^”]*”|"[^"]*"|‘[^’]*’)$""",raw)):
        return None
    playing=web_plan._is_play(raw)
    # Quoted data and explicit one-step gestures must not be reinterpreted.
    if re.search(r"原封不动|照原样|原话|原文搜索|按字面|原句|这句原文",raw):
        return None
    if direct and (direct.kind!="search" or (not playing and simple_topic(direct.value)
                                             and not web_plan._DETAIL.search(direct.value))):
        return None
    if (app:=launch.app_request(source)) and not app[1]:
        return None
    if (not playing and route and len(route.steps)==1 and route.steps[0].kind=="search"
            and simple_topic(route.steps[0].value) and not web_plan._DETAIL.search(web_plan._LEADING.sub("",raw))):
        return None
    if route and (len(route.steps)>1 and all(step.kind!="plan" for step in route.steps)
                  or route.steps[0].kind in {"board","play","win"}
                  or any(step.kind in {"desktop","app"} for step in route.steps)):
        return None
    if re.fullmatch(r"""(?:请|帮我|给我|先|直接)*(?:搜索|搜一下|搜|查找|输入|打字|键入)\s*(?:「[^」]*」|『[^』]*』|“[^”]*”|"[^"]*"|‘[^’]*’)""",raw):
        return None
    if (re.match(r"^(?:请|帮我|你|再|先)*(?:搜索|搜一下|搜|查找|查一下)",raw)
            and (web_plan._LEARN.search(raw) or raw.endswith(("方法","示例","指南")))
            and work_start(raw) is None and not re.search(r"然后|接着|告诉我|总结|分析|对比|并打开",raw)):
        return None
    cur=_cursor(job)
    current=_prior(job) or _last_local(job)
    new_lookup=bool(re.search(r"搜索(?!结果|页|框|栏)|搜一下|搜一搜|查询|查一下|换个主题|重新搜|^搜",raw))
    prior=current if current and not new_lookup and web_plan._MORE.search(raw) else ""
    page_reference=bool(cur and cur.kind=="page" and re.search(
        r"(?:在)?(?:当前|这个|该)(?:网页|页面)(?:里|上|中)?(?:查询|查看|阅读|打开|点击|浏览|看看|播放)",raw))
    if cur and not (prior and playing) and (page_reference or not goal.local_context(source)):
        continuation=web.parse(raw,follow=cur.kind,prior_query=cur.query)
        if continuation and continuation.steps[0].kind!="search":
            return None
    # Private/application-local work must not be promoted into a public search
    # by either the model or a parser matching an embedded "search" verb.
    if playing and not cur and not prior:
        import skirmish
        if skirmish.subject(raw):
            return source,"web",route,""
    direct_query=bool(route and route.steps[0].kind=="search")
    public=((direct_query or not goal.local_context(source)) and (web_plan._eligible_web(raw) or
                bool(prior and playing and not web_plan._ATTACHED.search(raw) and not web._UNSAFE.search(web_plan._NO_INSTALL.sub("",raw)))))
    if public and (playing or route or work_start(raw) is not None or web_plan._DETAIL.search(raw) or len(raw)>12):
        return source,"web",route,prior
    if (len(raw)<6 and not re.search("打开|启动|切到|进入|发送|整理|筛选|汇总",raw)
            or re.fullmatch(r"(?:嗯|好的|好吧|谢谢|加油|行|知道了|那就好|明白|可以|继续吧|就这样|你自己处理)[吧呀啊。! ]*",raw)):
        return None
    return source,"desktop",None,""


async def understand(job,info=None):
    """One short text-only call per new ambiguous goal. Reuse it across a pause."""
    flow=job.dialog.work
    if flow.mode in {"retry","continue"} and not job.dialog.after_stop and flow.strategy and job.live and not job.point:
        return flow.strategy
    info=info or candidate(job)
    if not info:
        return None
    raw,scope,existing,prior=info
    # The active request can be interrupted before the first token. No
    # operation has been attempted yet. Keep only this session's input.
    flow.planning=info
    model=job.web_model()
    obj=None
    named=""
    if scope=="desktop":
        import app_windows
        named=await asyncio.to_thread(app_windows.mentioned,job)
        if job.kill.stopped or job.reason:
            raise asyncio.CancelledError
        if named:
            import field_action
            if app_windows.open_only(raw,named):
                flow.strategy=Outline("desktop","","open",(),("核实应用已在前台",),
                                      "打开 "+named,app=named)
                flow.planning=None
                return flow.strategy
            if field_action.literal(raw,named):
                # Both literals come from one instruction. No model needs the
                # destination or the text to prepare this sequence.
                flow.strategy=field_action.outline(named)
                flow.planning=None
                return flow.strategy
    if model:
        job.progress("正在理解你的目标，拆分步骤")
        payload={"用户要求":goal.external_text(raw),"可用范围":scope}
        if named:
            import field_action
            payload["用户要求"]=field_action.planning_text(raw,named)
            payload["原话中已核实的应用名"]=named
        if prior:
            payload["刚才在同一个标签页搜索的主题"]=prior
        msgs=[Message("system",goal.INSTRUCTIONS),Message("user",json.dumps(payload,ensure_ascii=False,separators=(",",":")))]
        try:
            if getattr(model,"can_think",False):
                job.progress("正在思考完成条件和步骤")
                # Reserve extended deliberation for multi-step or ambiguous
                # goals. A short plan still needs space for its actual answer.
                careful=(len(raw)>44 or prior or flow.recovery.attempts or
                         re.search(r"对比|比较|总结|分类|分析|同时|分别|另外|找出|逐一|每个|如果|直到",raw))
                if scope=="web" and web_plan._is_play(raw) and not careful:
                    # Exact, single-purpose navigation needs a compact outline.
                    # Save the long reasoning budget for the actual play.
                    obj=decode(await model.query(msgs,(),360))
                else:
                    obj=decode(await model.query(msgs,(),280,level=deep.PLAN if careful else deep.STEP))
                if not obj and not job.kill.stopped and not job.reason:
                    obj=decode(await model.query(msgs,(),360))
            else:
                async with asyncio.timeout(9):
                    obj=decode(await model.query(msgs,(),280))
        except (TimeoutError,ValueError,RuntimeError,OSError):
            obj=None
        if job.kill.stopped or job.reason:
            raise asyncio.CancelledError
    if scope=="web":
        import skirmish
        if not obj and not job.web and getattr(getattr(job,"entry",None),"query",""):
            # An unambiguous search can still use the local focused field.
            return None
        if prior and prior not in {_prior(job),_last_local(job)}:
            return None
        if not prior and (subject:=skirmish.subject(raw)):
            plan=skirmish.outline(raw,subject,obj,existing)
        elif obj and obj["scope"]=="desktop" and not existing and not prior:
            plan=goal.desktop(raw,obj)
        else:
            plan=web_plan.build(unicodedata.normalize("NFKC",raw).strip(" 。!！"),obj,existing,prior,owned=bool(prior and _prior(job)))
            if plan and obj and obj.get("check") and goal.plausible(obj["check"],raw):
                plan=replace(plan,check=obj["check"])
    else:
        plan=goal.desktop(raw,obj)
        if named:
            if plan:
                plan=replace(plan,app=named)
            else:
                plan=Outline("desktop","","other",goal.conditions(None,raw),
                             ("核实目标应用","根据要求操作并核对结果"),goal.caption(raw),
                             app=named,draft=goal.forbid_submit(raw))
    if plan and not job.kill.stopped:
        flow.strategy=plan
    if not job.kill.stopped:
        flow.planning=None
    return plan
