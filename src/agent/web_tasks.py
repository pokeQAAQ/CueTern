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

import mine_web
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

    @property
    def pending(self):
        return self.index<len(self.route.steps)


class WebTasks:
    def __init__(self,base,*,headless=False):
        self.browser=Browser(base,headless=headless)
        self.cursor=None

    async def close(self):
        self.cursor=None
        await self.browser.close()

    def select(self,job):
        if not job.live or job.demo or job.point:
            self.cursor=None
            return None
        flow=job.dialog.work
        c=self.cursor
        browser=self.browser
        if (not c or c.flow is not flow or not browser.alive or c.target!=browser.target or
                job.dialog.after_stop or time.monotonic()-c.stamp>300):
            self.cursor=c=None
        if flow.mode in {"continue","retry"}:
            if c:
                return c
            # A stopped worker can't restore a tab. A user-requested retry of
            # a public search with no forms can safely start with a fresh view.
            if not c and flow.goal and not job.dialog.after_stop:
                route=web_intent.parse(flow.goal)
                if route and all(s.kind!="plan" for s in route.steps):
                    return Cursor(flow,route)
            return None
        if flow.mode!="new" or flow.revise_window:
            self.cursor=None
            return None
        # Preserve the existing in-place shortcut for a simple search in the
        # foreground browser. Compound searches never rely on address focus.
        simple=not flow.sequence and not browser_at(win32gui.GetForegroundWindow())
        route=web_intent.parse(flow.utterance,follow=c.kind if c else "",simple=simple,
                               prior_query=c.query if c else "")
        if not route:
            self.cursor=None
            return None
        if c and (route.steps[0].kind not in {"search","board"} or
                  route.steps[0].kind=="board" and c.kind in {"board","search"}):
            return Cursor(flow,route,query=c.query,kind=c.kind,target=c.target,
                          document=c.document,page=c.page,stamp=c.stamp)
        return Cursor(flow,route)

    async def execute(self,job):
        c=self.select(job)
        if not c:
            return None
        if not c.pending:
            return "done",c.receipt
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
                if not c.inflight and c.document and c.document!=(await self.browser.frame()).get("loaderId"):
                    self.cursor=None
                    return "partial","页面已经切换，之前的位置不再适用。"
                await self.browser.call("Page.bringToFront")
            check()
            self.cursor=c
            c.stamp=time.monotonic()
            c.flow.sequence=None
            c.flow.last_search=None
            c.flow.android=False
            steps=c.route.steps
            job.dialog.long=job.dialog.long or len(steps)>2
            job.dialog.plan.done=c.index
            local_plan(job,[s.label() for s in steps])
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
        hwnd=browser.window()
        if not hwnd:
            return "partial",c.receipt or "网页已变化，暂未核实下一步。"
        await browser.call("Page.bringToFront")
        for tick in range(30):
            check()
            if hwnd==win32gui.GetForegroundWindow():
                job.web_window=hwnd
                job.web_tail=tail
                job.opened=browser.name
                self.cursor=None
                return None
            if tick in (0,12):
                job.focus_target(hwnd)
            await asyncio.sleep(.05)
        return "partial",c.receipt+" 未能切回对应网页。"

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
            if not await browser.read(web_pages._RESULTS,argument=step.value):
                raise WebError("站内搜索仍在加载，未重复提交。")
            return "已接上站内搜索结果。"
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
            job.progress(step.label())
            navigation=browser.navigation
            try:
                if c.inflight:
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
                elif step.kind=="plan":
                    return await self._handoff(job,c,check,step.value)
                else:
                    if not c.page:
                        raise web_pages.Unavailable("需要查看当前页面。")
                    receipt=await web_pages.on_page(browser,check,c.page,step)
            except asyncio.CancelledError:
                if browser.navigation!=navigation and step.kind in {"search","open","official","link","site","board"}:
                    c.inflight=browser.destination
                raise
            except web_pages.Unavailable:
                tail="，".join(s.value if s.kind=="plan" else s.label() for s in steps[c.index:])
                return await self._handoff(job,c,check,tail)
            check()
            c.index+=1
            c.document=browser.document
            c.stamp=time.monotonic()
            c.receipt=receipt
            completed(job,c.index,receipt)
            if c.pending:
                job.progress(receipt,True)
        job.sayback=c.receipt if step.kind in {"play","win","board","find","scroll","search","open","official"} else ""
        return "done",c.receipt
