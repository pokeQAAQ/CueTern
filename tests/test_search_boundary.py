"""Do not let a failed plan paste a multi-step request into a search field."""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock,patch

import pilot
import search_entry
from search_entry import Field,SearchEntry,explicit_query,safe_search_query
import sequence


class SearchTerms(unittest.TestCase):
    def test_unpunctuated_follow_up_is_never_a_single_query(self):
        for phrase in ("红警2 找一款开始游玩记得是在线游玩","红色警戒二找个能玩的进去玩",
                       "扫雷自己选一个玩到赢","扫雷完成一局","小游戏 挑一个进去",
                       "Python 教程选一篇告诉我标题","天气选择前十个结果","资料然后帮我打开第一页"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(safe_search_query(phrase))
                self.assertIsNone(pilot.parse("搜索"+phrase,True))
                self.assertNotEqual(explicit_query("搜索"+phrase),phrase)
                self.assertIsNone(sequence.compile_steps("新建标签页，然后搜索"+phrase))
                self.assertIsNone(pilot.revise_search("改成搜索"+phrase,"天气"))

    def test_question_is_data_only_with_explicit_search(self):
        for query in ("如何打开浏览器","扫雷怎么玩","红警2 怎么开始游玩","如何安装 Python 3.12",
                      "红警2 网页版 在线玩","DeepSeek V4 Flash","C++ 教程","Python 3.12 文档"):
            with self.subTest(query=query):
                self.assertEqual(safe_search_query(query),query)
                req=pilot.parse("搜索 "+query,True)
                self.assertEqual((req.kind,req.value),("search",query))
                self.assertEqual(explicit_query("搜索 "+query),query)
        self.assertIsNone(pilot.parse("怎么开始游玩红警2",True))
        self.assertIsNone(safe_search_query("如何打开浏览器然后帮我进入游戏"))

    def test_quotes_belong_to_the_user(self):
        literal="扫雷，然后打开第一条"
        for left,right in (("「","」"),("“","”"),('"','"'),("'","'"),("『","』")):
            text=left+literal+right
            self.assertEqual(safe_search_query(text),literal)
            term=pilot.parse("搜索"+text,True)
            self.assertEqual((term.kind,term.value),("search",literal))
            self.assertIsNone(sequence.compile_steps("新建标签页，然后搜索"+text))
        for raw in ("「天气","“天气」","「天气」然后打开官网","「密码」","测试\n按回车","javascript:alert(1)"):
            self.assertIsNone(safe_search_query(raw))

    def test_negative_drafts_and_questions_do_not_request_an_enter(self):
        for request in ("不要搜索扫雷","先别搜索新闻","为什么要搜索天气","搜索天气不要回车",
                        "只在搜索框里输入天气","在搜索框填入天气，不需要回车",
                        "在站内搜索框输入游戏找款可以玩的然后按回车"):
            self.assertEqual(explicit_query(request),"",request)
        self.assertEqual(explicit_query("在搜索框输入「搜索词」，然后按回车"),"搜索词")


class ModelBoundary(unittest.IsolatedAsyncioTestCase):
    tail="红警2 找一款开始游玩记得是在线游玩"

    def entry(self,goal,*,resumed=False):
        work=NS(utterance="继续" if resumed else goal,mode="continue" if resumed else "new",goal=goal)
        job=NS(live=True,demo=False,point=None,dialog=NS(work=work,restored=False),
               pilot=None,kill=NS(stopped=False),web_result=None)
        return SearchEntry(job)

    async def test_failed_plan_and_resume_cannot_paste_the_instruction(self):
        for resumed in (True,False):
            entry=self.entry("打开浏览器，搜索"+self.tail,resumed=resumed)
            entry.query=""  # Exercise the failed-parser path on purpose.
            entry.focus=AsyncMock(return_value=None)
            for value in (self.tail,self.tail.replace(" ",""),"“"+self.tail+"”"):
                self.assertFalse(await entry.prepare(NS(verb="type",args=dict(text=value))))
                self.assertTrue(entry.rejection)
                self.assertFalse(await entry.prepare(NS(verb="press",args=dict(keys=["return"]))))
                self.assertFalse(entry.pending)
            self.assertTrue(await entry.prepare(NS(verb="type",args=dict(text="红警2 在线玩"))))
            self.assertFalse(entry.pending)
            self.assertFalse(entry.rejection)

    async def test_focus_protects_reworded_instruction_but_not_notes(self):
        entry=self.entry("搜索红警2，然后找一个能玩的")
        entry.focus=AsyncMock(return_value=Field(7,"a",True,"地址栏","urlbar",""))
        cmd=NS(verb="type",args=dict(text="红警2 找一款开始游戏"))
        self.assertFalse(await entry.prepare(cmd))
        entry.job.web_result="一个普通的网页标题"
        self.assertTrue(await entry.prepare(cmd))
        note=self.entry("在记事本输入“搜索"+self.tail+"”")
        note.focus=AsyncMock(return_value=None)
        self.assertTrue(await note.prepare(cmd))

    async def test_declined_search_and_draft_cannot_be_submitted_by_model(self):
        field=Field(7,"a",True,"地址栏","urlbar","")
        typed=NS(verb="type",args=dict(text="天气"))
        submit=NS(verb="press",args=dict(keys=["return"]))
        for text,can_type in (("不要搜索天气",False),("只在搜索框里输入天气，不要按回车",True)):
            entry=self.entry(text)
            entry.focus=AsyncMock(return_value=field)
            self.assertEqual(await entry.prepare(typed),can_type)
            self.assertFalse(entry.pending)
            self.assertFalse(await entry.prepare(submit))
            self.assertTrue(entry.rejection)
        literal=self.entry("搜索「不要搜索天气」")
        self.assertEqual(literal.query,"不要搜索天气")
        self.assertFalse(literal.no_search)

    async def test_only_the_proven_literal_can_get_a_return(self):
        entry=self.entry("搜索「"+self.tail+"」")
        field=Field(7,"a",True,"地址栏","urlbar",self.tail)
        entry.focus=AsyncMock(return_value=field)
        entry.same=AsyncMock(return_value=True)
        typed=NS(verb="type",args=dict(text=self.tail))
        submit=NS(verb="press",args=dict(keys=["return"]))
        with patch.object(search_entry.win32gui,"GetForegroundWindow",return_value=7):
            self.assertTrue(await entry.prepare(typed))
            entry.delivered(typed)
            self.assertTrue(await entry.prepare(submit))
            self.assertTrue(entry.permits(submit))
            entry.delivered(submit)
            self.assertFalse(await entry.prepare(typed))
            self.assertFalse(await entry.prepare(submit))
