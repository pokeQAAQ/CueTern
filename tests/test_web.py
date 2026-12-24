"""Offline public-navigation, entry-receipt and visible-clue regression cases."""
import asyncio
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock,Mock,patch
from urllib.parse import parse_qs,urlsplit

import worker
import web_intent as intent
import web_tasks
import web_pages as pages
import web_session
import search_entry
import mine_web
import mine_solver as solver
from test_handsfree import make_job
from test_targeting import field


def kinds(text,**kw):
    route=intent.parse(text,**kw)
    return [s.kind for s in route.steps] if route else []


class UnderstandWeb(unittest.TestCase):
    def test_compound_and_speech(self):
        for text in ("搜索扫雷 然后打开一个自己开始游玩并获得胜利","在网页上搜索扫雷，打开任意一个，开始游戏，打到赢为止",
                     "打开浏览器，找到扫雷，打开其中一个并开始游玩，直到获得胜利",
                     "帮我打开浏览器搜一下扫雷，随便打开一个，然后自己玩到赢为止",
                     "去网上搜索扫雷，自己选一个进去玩到赢"):
            self.assertEqual(kinds(text),["search","board","win"],text)
        for text in ("搜索扫雷并开始游玩","打开浏览器 找到扫雷并开始游玩","搜索一下扫雷然后随便选一个进去开始玩"):
            self.assertEqual(kinds(text),["search","board","play"],text)
        self.assertEqual(kinds("打开扫雷"),["board"])
        self.assertEqual(kinds("来一局扫雷"),["board","play"])
        self.assertEqual(kinds("开始玩",follow="board"),["play"])
        self.assertEqual(kinds("再来一局",follow="board"),["board","play"])
        self.assertEqual(kinds("再来一局"),[])
        self.assertEqual(kinds("继续玩到赢",follow="board"),["win"])
        self.assertEqual(kinds("继续游戏并取得胜利",follow="board"),["win"])
        self.assertEqual(kinds("打开一个自己开始玩到赢",follow="search",prior_query="扫雷"),["board","win"])
        self.assertEqual(kinds("打开一个自己开始玩到赢",follow="search",prior_query="扫雷教程"),[])
        self.assertEqual(kinds("搜索扫雷"),[])
        self.assertEqual(kinds("搜索扫雷",simple=True),["search"])

    def test_no_play_for_ambiguous_or_different_goal(self):
        for text in ("怎么打开扫雷","搜索扫雷教程，打开第一条","不要玩扫雷","搜扫雷的玩法然后告诉我",
                     "搜索扫雷并打开第一条结果","搜索扫雷对战并开始游玩","浏览器搜索扫雷攻略视频然后播放",
                     "搜扫雷然后下载并安装","为什么我说玩扫雷就没反应了","打开扫雷中级游戏并获胜","上网搜索扫雷怎么玩",
                     "搜索扫雷然后打开一个，不要开始玩","我让他搜索扫雷并开始游玩怎么就没反应了",
                     "搜索“扫雷然后打开一个自己开始游玩并获得胜利”","只打开扫雷不需要你玩"):
            self.assertFalse({"win","play"}.intersection(kinds(text,simple=True)),text)

    def test_web_steps_and_boundaries(self):
        route=intent.parse("打开 Edge 浏览器，搜 Python 3 文档，打开第二条，然后在站内搜索 pathlib，再在页内查找 Path，往下翻一页，告诉我标题")
        self.assertEqual(route.browser,"Edge")
        self.assertEqual([(s.kind,s.value) for s in route.steps],[
            ("search","Python 3 文档"),("open","2"),("site","pathlib"),("find","Path"),
            ("scroll","down"),("title","")])
        self.assertEqual(kinds("搜索并打开微软官网，读取标题"),["search","official","title"])
        self.assertEqual(kinds("搜索微软，打开官网，点击「Windows」"),["search","official","link"])
        self.assertEqual(kinds("搜索天文台，列出前三条结果"),["search","list"])
        self.assertEqual(kinds("打开第二条",follow="search"),["open"])
        self.assertEqual(kinds("第二条",follow="search"),["open"])
        self.assertEqual(kinds("打开第二条"),[])
        self.assertEqual(kinds("在页内查找 星图",follow="page"),["find"])
        self.assertEqual(kinds("回到顶部",follow="page"),["scroll"])

    def test_only_public_phrase_goes_to_search_engine(self):
        r=intent.parse("搜一下 Python 3.12 然后打开第一条，再比较其中的三个方法")
        self.assertEqual(r.steps[0].value,"Python 3.12")
        self.assertEqual(r.steps[-1].kind,"plan")
        self.assertEqual(r.steps[-1].value,"比较其中的三个方法")
        for q in ("搜索我的邮件然后打开第二条","搜索剪贴板内容然后打开第一个","搜索密码然后按回车",
                  "搜索第一行\n打开网页","搜索本地文件，然后打开第一条","搜索账号，然后打开第一条",
                  "如果可以搜索新闻，再打开第一条","搜索天气，不要打开","搜索密钥并打开第一条",
                  "搜索“猫并打开第一条”","搜索天气然后点开第一条并提交订单","搜索天气然后下载一个"):
            self.assertIsNone(intent.parse(q,simple=True),q)

    def test_ordinary_edit_and_question_are_not_search_authority(self):
        self.assertEqual(search_entry.explicit_query("在站内搜索框里输入周末活动，然后按回车，查看列表"),"周末活动")
        self.assertEqual(search_entry.explicit_query("搜索冬至，然后告诉我时间"),"冬至")
        for text in ("在聊天框里输入周末活动然后按回车","在搜索框输入周末活动不要回车",
                     "请问为什么在搜索框输入新闻然后按回车没反应","搜索框里填好就行"):
            self.assertEqual(search_entry.explicit_query(text),"",text)
        self.assertTrue(search_entry.search_control(dict(field(1,2),runtime="7.1")))
        self.assertFalse(search_entry.search_control(dict(field(1,2,name="Search notes",aid="notes"),runtime="7.1")))
        self.assertFalse(search_entry.search_control(dict(field(1,2),runtime="")))


class PublicLinks(unittest.TestCase):
    def test_only_http_and_https(self):
        self.assertTrue(web_session.public_url("https://docs.python.org/3/"))
        for url in ("file:///C:/notes","http://localhost","https://127.0.0.1/",
                    "https://user:pwd@example.org/","javascript:void(0)","edge://version",
                    "http://127.1","http://[::1]/","https://docs.local/","https://example.org:8080",
                    "https://example.org/file.exe","https://example.org\\@attacker.com"):
            self.assertFalse(web_session.public_url(url),url)
        self.assertFalse(pages.navigable("https://www.example.org/logout"))
        self.assertTrue(pages.navigable("https://github.com/login"))
        self.assertFalse(pages.belongs("python.org.example.com","python.org"))
        self.assertTrue(pages.belongs("docs.python.org","python.org"))

    def test_results_must_match_actual_query(self):
        p=pages.Page("https://cn.bing.com/search?q=Open+Source","Search",(("Item","https://example.org/"),))
        self.assertTrue(pages.matches(p,"Open Source"))
        self.assertFalse(pages.matches(p,"Source"))
        self.assertFalse(pages.matches(pages.Page(p.url,p.title,()),"Open Source"))
        self.assertFalse(pages.matches(pages.Page("https://example.org/search?q=Open+Source","Search",p.links),"Open Source"))

    def test_only_a_unique_same_origin_get_search(self):
        page=pages.Page("https://docs.python.org/3/","Python",())
        form=("https://docs.python.org/3/search.html","q")
        dest,key=pages.search_destination(page,[form,form],"hello world")
        self.assertEqual(key,"q")
        self.assertEqual(parse_qs(urlsplit(dest).query),{"q":["hello world"]})
        for forms in ([],[("https://other.example.org/search","q")],[(page.url+"signup","q")],
                      [(form[0]+"?key=abc","q")],[(form[0],"pass")],[form,(page.url+"find","s")]):
            with self.assertRaises(pages.Unavailable):
                pages.search_destination(page,forms,"hello")


class VisibleClues(unittest.TestCase):
    def test_center_and_safe_neighbors(self):
        b=[-1]*81
        self.assertEqual(solver.choose(b),solver.Move(40))
        b[0]=0
        move=solver.choose(b)
        self.assertIn(move.cell,(1,9,10))
        self.assertFalse(move.guess)

    def test_subset_and_forced_mine(self):
        b=[-1]*81
        b[0]=1
        b[1]=1
        move=solver.choose(b)
        self.assertIn(move.cell,(2,11))
        self.assertFalse(move.guess)
        b[1]=3
        move=solver.choose(b)
        self.assertTrue(move.guess)
        self.assertNotIn(move.cell,(2,11))

    def test_bad_info_or_no_more_moves(self):
        with self.assertRaises(ValueError):
            solver.choose([0]*81)
        with self.assertRaises(ValueError):
            solver.choose([8]+[-1]*80)
        self.assertIsNone(solver.choose([0]*71+[-1]*10))

    def test_requires_result_and_all_safe_cells(self):
        end=mine_web.Position((0,)*71+(-1,)*10,(),"用时 0:11 完成！")
        self.assertTrue(end.won)
        self.assertFalse(mine_web.Position((-1,)*81,(),end.status).won)
        self.assertFalse(mine_web.Position(end.board,(),"").won)
        self.assertFalse(mine_web.Position(end.board,(),"砰！你踩到地雷了。").won)

    def test_reject_unknown_accessibility_or_reordered_cells(self):
        view=dict(field=[(f"第 {i//9+1} 行，第 {i%9+1} 列：未翻开",10,20) for i in range(81)],status="")
        self.assertEqual(mine_web.decode(view).board,(-1,)*81)
        view["field"][4]=view["field"][2]
        with self.assertRaises(ValueError):
            mine_web.decode(view)

class WebJobs(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(worker,"send"))
        self.enterContext(patch.object(worker.win32gui,"GetForegroundWindow",return_value=111))
        self.enterContext(patch.object(worker.win32gui,"IsWindow",return_value=True))
        self.enterContext(patch.object(web_tasks,"browser_at",return_value=""))
        self.web=web_tasks.WebTasks(Path("unused"),headless=True)
        self.browser=self.web.browser=NS(
            alive=True,navigation=0,target="tab",document="results",window=Mock(return_value=0),
            start=AsyncMock(),frame=AsyncMock(return_value={"loaderId":"results"}),call=AsyncMock())
        self.page=pages.Page("https://cn.bing.com/search?q=Python","Python",
                             (("Home","https://www.python.org/"),("Docs","https://docs.python.org/")))
        self.search=self.enterContext(patch.object(pages,"search",new=AsyncMock(return_value=self.page)))
        self.follow=self.enterContext(patch.object(pages,"follow",new=AsyncMock(
            return_value=pages.Page("https://docs.python.org/","Documentation",()))))

    async def run_step(self,text,dialog=None):
        job=make_job(text,dialog)
        job.web=self.web
        with patch.object(worker,"make_backend",side_effect=AssertionError("unexpected screen capture")):
            job.task=asyncio.create_task(job.work())
            await asyncio.wait_for(job.finish(),2)
        return job

    async def test_user_only_followup_and_no_saved_tabs(self):
        job=await self.run_step("搜索 Python")
        self.assertEqual(job.dialog.status,"done")
        next_job=await self.run_step("打开第二条",job.dialog)
        self.assertEqual(next_job.dialog.status,"done")
        self.assertIn("docs.python.org",next_job.dialog.reply)
        self.assertEqual(next_job.dialog.meter.calls,0)
        self.search.assert_awaited_once()
        self.browser.start.assert_awaited_once()
        self.follow.assert_awaited_once()
        self.assertEqual(self.follow.await_args.args[-1].value,"2")
        self.assertNotIn("https://",str(next_job.dialog.snapshot()))
        repeated=await self.run_step("继续",next_job.dialog)
        self.assertEqual(repeated.dialog.status,"done")
        self.follow.assert_awaited_once()
        self.search.assert_awaited_once()

    async def test_changed_document_invalidates_old_destination(self):
        first=await self.run_step("搜索 Python")
        self.browser.frame.return_value={"loaderId":"other-document"}
        second=await self.run_step("打开第二条",first.dialog)
        self.assertEqual(second.dialog.status,"partial")
        self.follow.assert_not_awaited()

    async def test_interrupt_during_navigation_uses_committed_page(self):
        async def interrupted(*args):
            self.browser.navigation+=1
            self.browser.destination="https://docs.python.org/"
            self.browser.document="new"
            raise asyncio.CancelledError
        self.follow.side_effect=interrupted
        job=make_job("搜索 Python，然后打开第二条，告诉我标题")
        job.web=self.web
        with self.assertRaises(asyncio.CancelledError):
            await job.work()
        job.dialog.complete("paused","")
        self.assertEqual(job.dialog.plan.done,1)
        doc=pages.Page("https://docs.python.org/","Documentation",())
        with patch.object(pages,"ready",new=AsyncMock(return_value=doc)):
            done=await self.run_step("继续",job.dialog)
        self.assertEqual(done.dialog.status,"done")
        self.assertEqual(done.dialog.plan.done,3)
        self.assertIn("Documentation",done.dialog.reply)
        self.search.assert_awaited_once()
        self.follow.assert_awaited_once()

    async def test_genuine_stop_never_auto_replays_cursor(self):
        first=await self.run_step("搜索 Python")
        first.dialog.complete("stopped","")
        second=make_job("打开第二条",first.dialog)
        self.assertIsNone(self.web.select(second))
        self.follow.assert_not_awaited()

    async def test_no_web_route_from_preview_or_pinned_target(self):
        for field_name,value in (("point",(12,13,1)),("live",False),("demo",True)):
            job=make_job("搜索 Python，然后打开第二条")
            setattr(job,field_name,value)
            self.assertIsNone(self.web.select(job))
        self.browser.start.assert_not_awaited()

    async def test_win_requires_a_verified_end_state(self):
        initial=mine_web.Position((-1,)*81,((18,18),)*81,"")
        won=mine_web.Position((0,)*71+(-1,)*10,(),"用时 0:47 完成！")
        lost=mine_web.Position((0,)*12+(-1,)*69,(),"砰！你踩到地雷了。")
        self.browser.click=AsyncMock()
        with (patch.object(mine_web,"observe",new=AsyncMock(side_effect=[initial,lost,initial,won])),
              patch.object(mine_web,"open_grid",new=AsyncMock(return_value=initial)) as restart):
            status,summary=await mine_web.play(self.browser,lambda:None,initial,win=True,progress=Mock())
        self.assertEqual(status,"done")
        self.assertIn("第 2 局",summary)
        self.assertEqual(self.browser.click.await_count,2)
        restart.assert_awaited_once()

    async def test_no_click_on_occluded_target_or_cancellation(self):
        blocked=mine_web.Position((-1,)*81,(None,)*81,"")
        self.browser.click=AsyncMock()
        with patch.object(mine_web,"observe",new=AsyncMock(return_value=blocked)):
            with self.assertRaises(web_session.WebError):
                await mine_web.play(self.browser,lambda:None,blocked,win=False,progress=Mock())
            with self.assertRaises(asyncio.CancelledError):
                check=Mock(side_effect=asyncio.CancelledError)
                await mine_web.play(self.browser,check,blocked,win=False,progress=Mock())
        self.browser.click.assert_not_awaited()
