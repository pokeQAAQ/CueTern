"""Short spoken follow-ups in a live, owned page. All windows and controls are fake."""
import asyncio
import json
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch

from dialog import Conversation
import goal
import intent_plan
import web_agent
import web_intent
import web_pages
import web_tasks
import web_view


TOPIC="流萤岛5"
QUERY=TOPIC+" 在线玩 网页版"
URL="https://play.example.org/room"
PAGE=web_pages.Page(URL,TOPIC+" 网页版",())
WINDOW=127


class Tab:
    """A loaded single-player page, possibly interrupted before receipt of a press."""
    target="owned"
    document="current"
    url=URL
    name="测试浏览器"
    alive=True
    headless=False
    navigation=0

    def __init__(self,phase=1):
        self.phase=phase
        self.presses=[]
        self.call=AsyncMock()

    def window(self):
        return WINDOW

    async def frame(self):
        return dict(loaderId=self.document,url=self.url)

    async def start(self,*args):
        raise AssertionError("A continuation must not reopen the browser")

    async def navigate(self,*args):
        raise AssertionError("A continuation must not navigate away from the page")

    def view(self):
        caption=("单人模式","开始游戏","暂停游戏")[self.phase]
        body=("请选择模式","准备就绪","第 1 回合")[self.phase]
        button=web_view.Control(10+self.phase,caption,"","button")
        return web_view.View(URL,self.document,PAGE.title,(body,),(button,),(),self.phase==2)

    async def read(self,script,*,argument):
        assert argument["op"]=="press" and argument["url"]==URL
        button=self.view().controls[0]
        assert argument["id"]==button.id and argument["label"]==button.label and self.phase<2
        self.presses.append(button.label)
        self.phase+=1
        return vars(button)


class Article(Tab):
    title="海岸观测手册"
    lines=("第一章使用浮标计时。","第二章根据潮位校正。")

    def __init__(self,stalled):
        super().__init__(0)
        self.stalled=stalled

    def view(self):
        button=web_view.Control(4,"下一章","","button")
        return web_view.View(URL,self.document,self.title,(self.lines[self.phase],),(button,),(),False)

    async def read(self,script,*,argument):
        button=self.view().controls[0]
        assert argument["url"]==URL and argument["label"]==button.label
        if argument["op"]=="press":
            assert argument["id"]==button.id
            self.presses.append(button.label)
            if not self.stalled:
                self.phase=1
        else:
            assert argument["op"]=="locate"
        return vars(button)


class Rejoin(unittest.IsolatedAsyncioTestCase):
    async def follow(self,phrase,*,status="partial",opened=False,posted=False,win=False,
                     active=WINDOW,expired=False,changed="",phase=1):
        tab=Tab(0 if opened else phase)
        with patch.object(web_tasks,"Browser",return_value=tab):
            web=web_tasks.WebTasks("unused")
        dialog=Conversation()
        task="打开第一条结果" if opened else "进入单人模式并开始游玩"+("，核实是否获胜" if win else "")
        dialog.submit(dict(live=True,spoken=True,text="搜索"+QUERY+"，"+task))
        phases=("选择单人入口","核实开局")+(("核实胜利",) if win else ())
        step=web_intent.Step("open","1") if opened else web_intent.Step("plan",task,phases=phases)
        route=web_intent.Route((web_intent.Step("search",QUERY),step))
        dialog.work.strategy=goal.Outline("web",TOPIC,"open" if opened else "win" if win else "play",
                                          (),route.labels(),"操作"+TOPIC,route)
        dialog.plan.steps=list(route.labels())
        dialog.plan.done=2
        dialog.complete(status,"目标页面已打开。")
        trail=web_agent.Trail(solo_host=PAGE.host,advances=2,last_action="单人模式",stages={"entered"})
        if posted:
            tab.phase=0
            before=tab.view()
            trail=web_agent.Trail(pending="button",pending_from=URL,last_action="单人模式",
                                  before_press=(before.signature,before.title))
            tab.phase=2
        web.cursor=web_tasks.Cursor(dialog.work,route,index=2 if opened else 1,
            kind="page",query=QUERY,target=tab.target,document=tab.document,page=PAGE,
            stamp=time.monotonic()-(600 if expired else 0),receipt="目标页面已打开。",
            observed=0 if opened else 1,trail=None if opened else trail)
        if changed:
            setattr(tab,changed,"changed")
        with (patch.object(web_tasks.win32gui,"GetForegroundWindow",return_value=active),
              patch.object(web_tasks.win32gui,"IsWindow",return_value=True),
              patch.object(web_tasks,"browser_at",return_value="Edge"),
              patch("app_windows.mentioned",return_value=""),
              patch.object(web_pages,"search",side_effect=AssertionError("do not repeat a search")),
              patch.object(web_pages,"ready",return_value=PAGE),
              patch.object(web_view,"observe",side_effect=lambda *_:tab.view()),
              patch.object(asyncio,"sleep",new=AsyncMock())):
            dialog.submit(dict(live=True,spoken=True,text=phrase))
            job=NS(web=web,dialog=dialog,request=dialog.work.goal,live=True,by_call=True,panel=999,
                   point=None,demo=False,reason=None,kill=NS(stopped=False),strategy=None,
                   web_model=lambda:None,web_window=0,web_tail="",opened="",publish=lambda:None,
                   progress=lambda *args:None)
            info=intent_plan.candidate(job)
            if info or dialog.work.mode in {"retry","continue"}:
                job.strategy=await intent_plan.understand(job,info)
            result=await web.execute(job)
        return job,tab,result

    async def test_short_speech_uses_the_selected_mode_in_the_existing_document(self):
        for phrase in ("直接开玩吧","加载完成开始玩吧","你自己找怎么玩的 然后开始玩","开始游戏","继续"):
            with self.subTest(phrase=phrase):
                job,tab,result=await self.follow(phrase)
                self.assertEqual(tab.presses,["开始游戏"],result)
                self.assertEqual(result[0],"done",result)
                self.assertEqual(job.web.cursor.query,QUERY)
                self.assertIn("第 1 回合",result[1])

    async def test_finished_navigation_needs_a_fresh_action_not_the_old_receipt(self):
        job,tab,result=await self.follow("直接开玩吧",status="done",opened=True)
        self.assertEqual(tab.presses,["单人模式","开始游戏"],result)
        self.assertEqual(result[0],"done",result)
        self.assertEqual(job.web.cursor.target,"owned")

    async def test_spoken_followup_observes_an_already_posted_button_once(self):
        job,tab,result=await self.follow("加载完成开始玩吧",status="paused",posted=True)
        self.assertFalse(tab.presses)
        self.assertTrue(result and result[0]=="done",result)
        self.assertIn("第 1 回合",result[1])

    async def test_pending_visual_objective_remains_bound_to_the_same_browser(self):
        job,tab,result=await self.follow("直接开玩吧",win=True,phase=2)
        self.assertFalse(tab.presses)
        self.assertIsNone(result)
        self.assertEqual(job.web_window,WINDOW)
        self.assertIn("获胜",job.web_tail)

    async def test_never_adopt_a_stale_or_abandoned_page(self):
        for args in (dict(active=400),dict(expired=True),dict(changed="document"),
                     dict(changed="url"),dict(changed="target"),dict(status="stopped")):
            with self.subTest(args=args):
                job,tab,result=await self.follow("直接开玩吧",**args)
                self.assertFalse(tab.presses)
                self.assertFalse(job.web_window or job.web_tail)
                self.assertFalse(result and result[0]=="done",result)
                if args.get("changed") in ("url","document") or "active" in args:
                    self.assertTrue(result and result[0]=="partial",result)

    async def test_plain_continue_cannot_bring_an_inactive_tab_back_to_the_front(self):
        job,tab,result=await self.follow("继续",active=400)
        self.assertEqual(result[0],"partial")
        self.assertFalse(tab.presses)
        tab.call.assert_not_awaited()

    async def test_a_question_or_negative_is_not_a_play_request(self):
        for phrase in ("这游戏怎么玩？","先不要开始玩，只告诉我玩法","别开玩，先等等"):
            with self.subTest(phrase=phrase):
                job,tab,result=await self.follow(phrase)
                self.assertFalse(tab.presses)
                self.assertFalse(job.web_window or job.web_tail)

    async def article(self,phrase,*,pending=False,stalled=False,select=False):
        tab=Article(stalled)
        page=web_pages.Page(URL,tab.title,())
        with patch.object(web_tasks,"Browser",return_value=tab):
            web=web_tasks.WebTasks("unused")
        dialog=Conversation()
        goal_text="阅读手册并告诉我计时方法"
        dialog.submit(dict(live=True,text="搜索"+tab.title+"，"+goal_text))
        route=web_intent.Route((web_intent.Step("search",tab.title),web_intent.Step("plan",goal_text)))
        outline=goal.Outline("web",tab.title,"read",(),route.labels(),"查阅海岸观测手册",route)
        dialog.work.strategy=outline
        dialog.complete("partial" if pending else "done","已经打开手册。")
        web.cursor=web_tasks.Cursor(dialog.work,route,index=1 if pending else 2,
            kind="page",query=tab.title,target=tab.target,document=tab.document,page=page,
            stamp=time.monotonic(),receipt="已经打开手册。",outline=outline)
        async def respond(*args,**kwargs):
            line=tab.lines[tab.phase]
            return json.dumps(dict(action="answer",quote=line,text=line),ensure_ascii=False)
        model=NS(query=AsyncMock(side_effect=respond))
        with (patch.object(web_tasks.win32gui,"GetForegroundWindow",return_value=WINDOW),
              patch.object(web_tasks.win32gui,"IsWindow",return_value=True),
              patch.object(web_tasks,"browser_at",return_value="Edge"),
              patch.object(web_pages,"search",side_effect=AssertionError("no public query")),
              patch.object(web_view,"observe",side_effect=lambda *_:tab.view()),
              patch.object(asyncio,"sleep",new=AsyncMock())):
            dialog.submit(dict(live=True,spoken=True,text=phrase))
            job=NS(web=web,dialog=dialog,request=dialog.work.goal,live=True,by_call=True,panel=999,
                   point=None,demo=False,reason=None,kill=NS(stopped=False),strategy=None,
                   web_model=lambda:model,web_window=0,web_tail="",opened="",publish=lambda:None,
                   progress=lambda *args:None)
            if select:
                return job,tab,web.select(job)
            self.assertIsNone(intent_plan.candidate(job),"must stay in the current tab")
            result=await web.execute(job)
        return job,tab,result

    async def test_resume_reading_reuses_the_question_and_evidence_scope(self):
        for phrase in ("继续阅读","加载好了，接着看","页面加载完成，继续操作吧"):
            with self.subTest(phrase=phrase):
                job,tab,result=await self.article(phrase,pending=True)
                self.assertEqual(result,("done",tab.lines[0]))
                self.assertIs(job.strategy,job.web.cursor.outline)
                self.assertEqual(job.dialog.plan.done,2)
                self.assertFalse(tab.presses)

    async def test_title_and_next_chapter_are_new_actions_on_the_same_tab(self):
        for phrase in ("页面加载好了，查看标题","在当前页面查看标题"):
            with self.subTest(phrase=phrase):
                job,tab,result=await self.article(phrase)
                self.assertIn(tab.title,result[1])
                job.web_model().query.assert_not_awaited()
        job,tab,result=await self.article("继续阅读下一章")
        self.assertEqual(tab.presses,["下一章"])
        self.assertEqual(result,("done",tab.lines[1]))
        self.assertEqual(job.dialog.plan.done,2)

    async def test_an_unchanged_next_chapter_button_cannot_answer_from_the_previous_page(self):
        job,tab,result=await self.article("继续阅读下一章",stalled=True)
        self.assertEqual(tab.presses,["下一章"])
        self.assertEqual(result[0],"partial")
        job.web_model().query.assert_not_awaited()

    async def test_new_application_and_new_subject_do_not_reuse_the_tab(self):
        job,tab,cursor=await self.article("打开计算器",pending=True,select=True)
        self.assertIsNone(cursor)
        self.assertIsNone(job.web.cursor)
        job,tab,cursor=await self.article("搜索植物手册，打开第一条结果",pending=True,select=True)
        self.assertEqual(cursor.route.steps[0].value,"植物手册")
        self.assertFalse(cursor.query or cursor.target or cursor.trail or cursor.outline)
