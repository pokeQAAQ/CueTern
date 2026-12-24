"""Short, verified web steps with a live, cancellable continuation.

The cursor belongs to one conversation and one ephemeral browser session. Never
persist a URL, browser handle, or page-provided command in the checkpoint.
"""
import asyncio
from dataclasses import dataclass
import time
from urllib.parse import urlsplit,parse_qs

import win32gui
from freefall.act.interrupt import UserInputMonitor
from freefall.redact import redact

import mine_web
import launch
import web_agent
import web_intent
import web_pages
from web_session import Browser,WebError,PageChanged
from native_tasks import completed,local_plan
from pilot import browser_at


@dataclass
class Cursor:
    flow:object
    route:web_intent.Route
    index:int=0
    query:str=""
    kind:str=""
    target:str=""
    document:str=""
    page:web_pages.Page|None=None
    stamp:float=0
    receipt:str=""
    # Only in memory. A navigation can complete after speech cancelled its
    # waiter. Observe that destination before deciding whether to advance.
    inflight:str=""
    trail:web_agent.Trail|None=None
    app_ticket:object=None
    app_window:int=0
    previous_result:str=""
    observed:int=0
    page_bound:bool=False
    outline:object=None

    @property
    def pending(self):
        return self.index<len(self.route.steps)


class WebTasks:
    def __init__(self,base,*,headless=False):
        self.browser=Browser(base,headless=headless)
        self.cursor=None
        self.match=None

    async def close(self):
        self.cursor=None
        if self.match:
            await self.match.close()
            self.match=None
        await self.browser.close()

    def _front(self,job):
        if getattr(self.browser,"headless",False):
            return True
        hwnd=self.browser.window()
        return bool(hwnd and win32gui.GetForegroundWindow() in (hwnd,job.panel))

    def select(self,job):
        if not job.live or job.demo or job.point:
            self.cursor=None
            return None
        flow=job.dialog.work
        strategy=getattr(job,"strategy",None)
        if strategy and strategy.scope=="desktop":
            self.cursor=None
            return None
        planned=strategy.route if strategy else None
        c=self.cursor
        browser=self.browser
        if (not c or c.flow is not flow or not browser.alive or c.target!=browser.target or
                job.dialog.after_stop or time.monotonic()-c.stamp>300):
            self.cursor=c=None
        if flow.mode in {"continue","retry"}:
            if c:
                if c.kind=="page" and c.pending and not c.app_window and not self._front(job):
                    raise PageChanged("刚才的网页已离开前台，未操作其他窗口。")
                return c
            # A stopped worker can't restore a tab. A user-requested retry of
            # a public search with no forms can safely start with a fresh view.
            if not c and flow.goal and not job.dialog.after_stop:
                route=planned or web_intent.parse(flow.goal)
                if planned and strategy.reuse:
                    return None
                if route and (all(s.kind not in {"plan","app","desktop"} for s in route.steps) or
                              (route.steps[0].kind=="search" and all(s.kind in {"search","plan","open","official","find","scroll","title"} for s in route.steps))):
                    return Cursor(flow,route)
            return None
        if flow.mode!="new" or flow.revise_window:
            self.cursor=None
            return None
        # Preserve the existing in-place shortcut for a simple search in the
        # foreground browser. Compound searches never rely on address focus.
        simple=not flow.sequence and not browser_at(win32gui.GetForegroundWindow())
        route=planned or web_intent.parse(flow.utterance,follow=c.kind if c else "",simple=simple,
                               prior_query=c.query if c else "")
        if planned and strategy.reuse and not c:
            return None
        if not route:
            self.cursor=None
            return None
        if (c and route.steps[0].kind=="activate" and (flow.action or launch.app_request(flow.utterance) or
                (flow.sequence and flow.sequence.steps[0].action))):
            self.cursor=None
            return None
        # Don't scroll an old private tab when the user is now looking at a
        # different app. Explicit result selections still name this session.
        if c and route.steps[0].kind in {"activate","find","scroll","plan","link","title"} and not self._front(job):
            if c.kind=="page" and (route.steps[0].kind in {"plan","title"} or len(route.steps)>1):
                raise PageChanged("刚才的网页已离开前台，未操作其他窗口。")
            self.cursor=None
            return None
        if c and (route.steps[0].kind not in {"search","board"} or
                  route.steps[0].kind=="board" and c.kind in {"board","search"}):
            page_bound=c.kind=="page" and not planned
            if page_bound and route.steps==(web_intent.PAGE_CONTINUE,) and not c.pending:
                return c
            if (page_bound and c.pending and len(route.steps)==1 and
                    (route.steps[0]==web_intent.PAGE_CONTINUE or
                     web_agent.same_objective(c.route.steps[c.index],route.steps[0]))):
                # A posted action is still awaiting its receipt. Navigator
                # observes it before doing anything else. Keep the original
                # checklist, evidence, selected mode and unfulfilled goals.
                c.page_bound=True
                if c.trail:
                    c.trail.waits=c.trail.repeats=0
                return c
            return Cursor(flow,route,query=c.query,kind=c.kind,target=c.target,
                          document=c.document,page=c.page,stamp=c.stamp,page_bound=page_bound)
        return Cursor(flow,route)

    async def execute(self,job):
        import skirmish
        if skirmish.requested(job):
            job.in_match=True
            if job.dialog.work.mode=="new":
                if self.match:
                    await self.match.close()
                self.match=skirmish.Session(self.browser.base,self.browser.headless)
                self.cursor=None
            if not self.match or (self.match.job and self.match.job.dialog.work is not job.dialog.work):
                return "partial","原对局已不可用，没有自动重开。"
            def active():
                if job.kill.stopped or not job.panel or not win32gui.IsWindow(job.panel):
                    raise asyncio.CancelledError
            monitor=None
            try:
                active()
                if not job.by_call:
                    monitor=UserInputMonitor(job.kill,on_kill=lambda:job.loop.call_soon_threadsafe(
                        job.abort,"stopped","已通过双击 Esc 停止。")).start()
                    if monitor.error:
                        return "paused","无法接收紧急停止按键，已暂停。"
                return await self.match.run(job,active)
            except WebError as exc:
                return "partial",str(exc)
            finally:
                if monitor:
                    monitor.stop()
        try:
            c=self.select(job)
        except PageChanged as exc:
            self.cursor=None
            return "partial",str(exc)
        if not c:
            return None
        if not c.pending:
            return "done",c.receipt
        outline=getattr(job,"strategy",None)
        if outline and getattr(outline,"scope","")=="web" and outline.route==c.route:
            c.outline=outline
        elif not outline and c.outline:
            # Work.begin clears the old strategy for a new utterance. Restore
            # its verified title and conditions only on this same live cursor.
            job.strategy=c.outline
            job.caption=job.dialog.caption=c.outline.title
        def check():
            if job.kill.stopped or not job.panel or not win32gui.IsWindow(job.panel):
                raise asyncio.CancelledError
        check()
        monitor=None
        if not job.by_call:
            monitor=UserInputMonitor(job.kill,on_kill=lambda:job.loop.call_soon_threadsafe(
                job.abort,"stopped","已通过双击 Esc 停止。")).start()
            if monitor.error:
                monitor.stop()
                return "paused","无法接收紧急停止按键，已暂停。"
        try:
            if not c.target:
                job.progress("准备独立网页窗口")
                try:
                    await self.browser.start(c.route.browser)
                except WebError:
                    self.cursor=None
                    job.progress("切换到桌面操作")
                    return None  # Existing browser/vision path, before any navigation.
                c.target=self.browser.target
                self.cursor=c
                hwnd=self.browser.window()
                if hwnd:
                    job.focus_target(hwnd)
            else:
                if not c.inflight and not (c.trail and c.trail.pending) and c.document:
                    frame=await self.browser.frame()
                    if (c.document!=frame.get("loaderId") or
                            c.kind=="page" and c.page and frame.get("url",c.page.url)!=c.page.url):
                        raise PageChanged("页面已经切换，之前的位置不再适用。")
                if not c.app_window:
                    await self.browser.call("Page.bringToFront")
            check()
            self.cursor=c
            c.stamp=time.monotonic()
            c.flow.sequence=None
            c.flow.last_search=None
            c.flow.android=False
            steps=c.route.steps
            labels=list(c.route.labels())
            job.dialog.long=job.dialog.long or len(labels)>2
            if job.dialog.plan.steps!=labels:
                local_plan(job,labels)
            job.dialog.plan.done=c.route.offset(c.index)+c.observed
            job.publish()
            return await self._run(job,c,check)
        except PageChanged as exc:
            self.cursor=None
            return "partial",str(exc)
        except WebError as exc:
            return "partial",(c.receipt+" " if c.receipt else "")+str(exc)
        finally:
            c.stamp=time.monotonic()
            if monitor:
                monitor.stop()

    async def _handoff(self,job,c,check,tail):
        """Bind residual planning to this exact window, not a random foreground."""
        browser=self.browser
        check()
        async def same_page():
            frame=await browser.frame()
            check()
            if (browser.target!=c.target or c.document!=frame.get("loaderId") or
                    c.page and frame.get("url",c.page.url)!=c.page.url):
                raise PageChanged("网页已经切换，未将剩余操作交给其他页面。")
        await same_page()
        hwnd=browser.window()
        if not hwnd:
            return "partial",c.receipt or "网页已变化，暂未核实下一步。"
        await browser.call("Page.bringToFront")
        for tick in range(30):
            check()
            if hwnd==win32gui.GetForegroundWindow():
                await same_page()
                if hwnd!=win32gui.GetForegroundWindow() or browser.window()!=hwnd:
                    raise PageChanged("目标窗口已更改，未点击其他窗口。")
                job.web_window=hwnd
                job.web_tail=tail
                job.opened=browser.name
                # The visual path inherits the receipts and the bound window.
                # Never let it replay the browser launch or prior search.
                return None
            if tick in (0,12):
                job.focus_target(hwnd)
            await asyncio.sleep(.05)
        return "partial",c.receipt+" 未能切回对应网页。"

    async def _explore(self,job,c,check,step):
        def stage(event):
            check()
            if not step.phases or event not in {"entered","playing"}:
                return
            mark=min(len(step.phases)-1,2 if event=="playing" else 1)
            if mark<=c.observed:
                return
            c.observed=mark
            job.dialog.plan.done=c.route.offset(c.index)+mark
            job.publish()
            job.progress(step.phases[mark])
        job.web_stage=stage
        navigator=web_agent.Navigator(job,self.browser,c,check,step)
        result=await navigator.run()
        if result is None:
            # A canvas with no usable elements still benefits from vision.
            tail="，".join((getattr(navigator,"tail","") or s.value) if i==c.index and s.kind=="plan"
                          else s.value if s.kind=="plan" else s.label()
                          for i,s in enumerate(c.route.steps[c.index:],c.index))
            return await self._handoff(job,c,check,tail)
        return result

    async def _app(self,job,c,check,name):
        """Only the original user's destination, never a site or model suggestion."""
        if name not in launch.EARLY:
            raise WebError("目标应用不在可核实的范围内。")
        check()
        if not c.app_ticket:
            c.previous_result=redact(c.receipt)[:300]
            c.app_ticket=await asyncio.to_thread(launch.begin,name,cancelled=lambda:job.kill.stopped)
        check()
        if not c.app_ticket:
            raise WebError("暂时没有找到"+name+"。")
        c.app_window=await launch.verify(c.app_ticket,job,job.focus_target)
        check()
        if not c.app_window:
            raise WebError(name+" 还没有可用窗口。")
        return "已切换到"+name+"。"

    async def _adopt(self,c,step,check):
        """Resume a just-issued navigation without replaying the previous action."""
        browser=self.browser
        dest=urlsplit(c.inflight)
        if step.kind=="board" and c.inflight==mine_web.SITE:
            await mine_web.observe(browser,check,seconds=7)
            c.kind,c.page="board",None
            return "已接上刚才的单机扫雷棋盘。"
        page=await web_pages.ready(browser,check,query=c.query if step.kind=="search" else "")
        if step.kind=="search":
            c.kind,c.page="search",page
            return f"已核实 {len(page.links)} 条搜索结果。"
        actual=urlsplit(page.url)
        if (dest.hostname!=actual.hostname or dest.path.rstrip("/")!=actual.path.rstrip("/") or
                (dest.scheme=="https" and actual.scheme!="https") or
                any(parse_qs(actual.query).get(k)!=v for k,v in parse_qs(dest.query).items())):
            raise PageChanged("页面已切换，未重复打开旧链接。")
        c.kind,c.page="page",page
        if step.kind=="site":
            state=await web_pages.wait_for_results(browser,check,step.value)
            return "站内未找到相关结果。" if state=="empty" else "已接上站内搜索结果。"
        return "已打开 "+page.host+"。"

    async def _run(self,job,c,check):
        browser=self.browser
        steps=c.route.steps
        while c.pending:
            check()
            step=steps[c.index]
            # Plan provides the exact local step count. Do not present it as
            # a model turn or as a token limit in the expanded panel.
            job.turn=0
            job.progress(step.phases[c.observed] if step.phases else step.label())
            navigation=browser.navigation
            try:
                if step.kind=="app":
                    try:
                        receipt=await self._app(job,c,check,step.value)
                    except OSError:
                        return "partial","已保留网页结果，无法启动"+step.value+"。"
                elif step.kind=="desktop":
                    name=c.app_ticket.name
                    if c.app_window not in await asyncio.to_thread(launch.windows,name):
                        return "partial","原来的"+name+"窗口已经关闭。"
                    check()
                    job.web_window=c.app_window
                    job.web_tail=step.value
                    job.web_result=c.previous_result
                    job.opened=name
                    return None
                elif step.kind in ("plan","activate") or c.trail:
                    result=await self._explore(job,c,check,step)
                    if not result or result[0]!="done":
                        return result
                    receipt=result[1]
                elif c.inflight:
                    receipt=await self._adopt(c,step,check)
                    c.inflight=""
                elif step.kind=="search":
                    c.query=step.value
                    try:
                        c.page=await web_pages.search(browser,check,c.query)
                    except WebError:
                        if len(steps)<2 or steps[1].kind!="board":
                            raise
                        # The user requested any playable site. A known, solo
                        # entry is available even if the search engine is down.
                        check()
                        c.route=web_intent.Route(steps[1:],c.route.browser)
                        steps=c.route.steps
                        local_plan(job,[s.label() for s in steps])
                        job.progress("搜索没有返回可读结果，改用单机入口",True)
                        continue
                    c.kind="search"
                    receipt=f"已核实 {len(c.page.links)} 条搜索结果。"
                elif step.kind=="board":
                    await mine_web.open_grid(browser,check)
                    c.kind="board"
                    c.page=None
                    receipt="已打开单机扫雷，初级 9 × 9，10 颗雷。"
                elif step.kind in {"play","win"}:
                    state=await mine_web.observe(browser,check)
                    def show(game,count,guess):
                        text=f"第 {game} 局 · 安全格 {count}/71"
                        if not count:
                            text=f"重新开局 · 第 {game} 局"
                        elif guess:
                            text+=" · 已选风险较低的一格"
                        job.progress(text)
                    status,receipt=await mine_web.play(browser,check,state,win=step.kind=="win",
                                                       progress=show,first_only=step.value=="first")
                    if status!="done":
                        return status,receipt
                elif step.kind in {"open","official","link"}:
                    if not c.page:
                        raise web_pages.Unavailable("需要查看当前页面。")
                    c.page=await web_pages.follow(browser,check,c.page,c.query,step)
                    c.kind="page"
                    receipt="已打开 "+c.page.host+"。"
                elif step.kind=="site":
                    if not c.page:
                        raise web_pages.Unavailable("需要查看当前网页。")
                    c.page,outcome=await web_pages.site_search(browser,check,c.page,step.value)
                    receipt=("站内没有找到" if outcome=="empty" else "已看到站内搜索结果")+f"「{step.value}」。"
                else:
                    if not c.page:
                        raise web_pages.Unavailable("需要查看当前页面。")
                    receipt=await web_pages.on_page(browser,check,c.page,step,job.progress)
            except asyncio.CancelledError:
                if not c.trail and browser.navigation!=navigation and step.kind in {"search","open","official","link","site","board"}:
                    c.inflight=browser.destination
                raise
            except web_pages.Unavailable:
                result=await self._explore(job,c,check,step)
                if not result or result[0]!="done":
                    return result
                receipt=result[1]
            check()
            c.index+=1
            c.observed=0
            c.trail=None
            c.document=browser.document
            c.stamp=time.monotonic()
            c.receipt=receipt
            completed(job,c.route.offset(c.index),receipt)
            if c.pending:
                job.progress(receipt,True)
        job.sayback=c.receipt[:120] if step.kind in {"play","win","board","find","scroll","search","open","official","activate","plan"} else ""
        return "done",c.receipt
