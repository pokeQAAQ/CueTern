"""Task continuity, scroll targeting and constrained model-navigation contracts."""
import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock,Mock,patch

import worker
import intents
import motion
import pace
import pilot
import web_agent as agent
import web_intent
import web_pages
import web_tasks
import web_view as ui
from web_session import PageChanged
from dialog import Conversation
from test_handsfree import make_job


class Instructions(unittest.TestCase):
    def test_movement_and_activation_are_different(self):
        for phrase,move in [
            ("自己往下滑动两屏",motion.Motion("down",2)),
            ("麻烦你往下翻 3 页吧",motion.Motion("down",3)),
            ("一直往下滑到最底部",motion.Motion("end")),
            ("回到顶部",motion.Motion("start")),
            ("滑动屏幕往上翻",None),
            ("把这个列表往上滚动一点",motion.Motion("up",small=True)),
            ("往下找蓝海组",motion.Motion("down",term="蓝海组")),
            ("一直往下滑直到看到项目列表然后点击它",motion.Motion("down",term="项目列表",activate=True)),
            ("向下滚动直到找到并点开项目",motion.Motion("down",term="项目",activate=True)),
            ("往下滑动屏幕找一下预告片，然后点开它",motion.Motion("down",term="预告片",activate=True)),
            ("往下翻直到看到「目录」为止",motion.Motion("down",term="目录")),
        ]:
            self.assertEqual(motion.parse(phrase),move,phrase)
            if not move:
                continue
            self.assertEqual(pilot.parse(phrase,False).scroll,move)
            step=web_intent.parse(phrase,follow="page").steps[0]
            self.assertEqual(step.kind,"activate" if move.activate else "find" if move.term else "scroll")
            if not move.term:
                self.assertEqual(motion.Motion.decode(step.value),move)

    def test_no_fragment_can_turn_a_negative_or_question_into_input(self):
        for s in ("怎么往下滑","不要自己下滑","不要往下滚动","输入「向上滑」","先别翻到最底部",
                  "我说的是不要往上滚","往下滑一万页","往下滑找到项目然后删除",
                  "为什么你不会自己往下滑动","向上滑？","如果加载了往下滚","往下翻找到项目，然后输入名字"):
            self.assertIsNone(motion.parse(s),s)
        self.assertIsNone(pilot.parse("往下滑，然后点击付款"))
        self.assertIsNone(pilot.parse("往下找到密码框并点击"))
        for bad in ("down:0:0","up:999:0","sideways","down:2:2"):
            with self.assertRaises(ValueError):
                motion.Motion.decode(bad)

    def test_continue_with_particles_retains_goal_and_checked_steps(self):
        goal="打开浏览器，搜索 Python 文档，然后告诉我版本号"
        for phrase in ("继续啊","继续呀","请你继续执行吧","你自己继续往下找","接着来呗","继续别停","恢复任务"):
            d=Conversation()
            d.submit(dict(live=True,text=goal))
            d.plan.update("计划｜搜索文档｜查看版本")
            d.plan.update("完成｜1｜结果已出现")
            d.complete("partial","仍在处理")
            d.submit(dict(live=True,text=phrase,spoken=True))
            self.assertEqual(d.work.goal,goal,phrase)
            self.assertEqual(d.plan.done,1)
            self.assertIn("Python",d.caption)
        for s in ("继续，但是换成PDF","继续搜索其他词","继续打开第二个文件","别继续","先不要继续"):
            self.assertNotEqual(intents.command(s),"continue",s)

    def test_task_caption_updates_on_new_goal_not_answer(self):
        d=Conversation()
        d.submit(dict(live=True,text="请打开浏览器，搜索风塔7，然后开始游戏"))
        self.assertEqual(d.caption,"查找并启动风塔 7")
        d.complete("asked","是哪一项？")
        d.submit(dict(live=True,text="我选第2项"))
        self.assertEqual(d.caption,"查找并启动风塔 7")
        d.complete("done","ok")
        d.submit(dict(live=True,text="往下翻三页"))
        self.assertIn("三页",d.caption)
        self.assertNotIn("保密文字",pace.caption("在记事本里输入保密文字"))
        self.assertNotIn("123456",pace.caption("填写验证码 123456"))
        self.assertTrue(pace.enduring("一直做下去直到完成"))
        self.assertFalse(pace.enduring("打开浏览器"))

    def test_autonomy_only_renews_on_progress(self):
        m=pace.Momentum()
        for i in range(1,13):
            m.advance(i,None,"same screen")
        self.assertIsNone(m.extend(11,172,12,180))
        for i in range(13,16):
            m.advance(i,None,"screen"+str(i))
        turns,seconds=m.extend(16,159,20,180)
        self.assertGreater(turns,20)
        self.assertGreater(seconds,180)
        self.assertIsNone(m.extend(turns-1,seconds-10,turns,seconds))
        m=pace.Momentum()
        for i in range(1,20):
            m.advance(i,None,i%2)
        self.assertIsNone(m.extend(19,170,20,180))

    def test_real_compound_goals_stay_in_the_owned_tab(self):
        for s in ("打开浏览器，搜索航路谜题3，然后开始游戏直到胜利",
                  "搜索 Python 文档，进入标准库参考，告诉我这页的标题",
                  "搜索 Python 官方文档，打开官网，然后告诉我当前文档的版本号"):
            route=web_intent.parse(s)
            self.assertEqual(route.steps[0].kind,"search",s)
            self.assertEqual(route.steps[-1].kind,"plan",s)
            self.assertNotIn("然后",route.steps[0].value)
        self.assertIsNone(web_intent.parse("搜索当前文档",simple=True))
        self.assertEqual(agent.targets("打开交付归档中「青云组」的报告"),["青云组"])
        self.assertEqual(agent.targets("阅读交付归档里的北方组的最终报告"),["北方组"])

    def test_desktop_destination_comes_only_from_a_users_complete_clause(self):
        for suffix in ("把页面标题写到记事本","打开记事本，把页面标题写进去","在记事本里写下标题"):
            route=web_intent.parse("搜索 Python 教程，打开第一条结果，然后"+suffix)
            self.assertEqual([s.kind for s in route.steps],["search","open","title","app","desktop"])
            self.assertEqual(route.steps[0].value,"Python 教程")
            self.assertEqual(route.steps[-2].value,"记事本")
            self.assertNotIn("写",route.steps[-1].label())
        for phrase in ("搜索记事本教程","搜索 Python，然后告诉我如何写入记事本",
                       "搜索 Python，打开记事本教程","搜索 Python，不要打开计算器"):
            route=web_intent.parse(phrase,simple=True)
            self.assertFalse(route and any(s.kind in {"app","desktop"} for s in route.steps))


class NavigationBoundaries(unittest.TestCase):
    def test_numbered_actions_only(self):
        self.assertEqual(agent.decision('{"action":"open","id":7}'),dict(action="open",id=7))
        for raw in ('{"action":"open","id":true}','{"action":"open","id":-1}',
                    '{"action":"open","id":1,"url":"https://example.org/"}',
                    '{"action":"click","x":30,"y":12}','{"action":"type","text":"abc"}',
                    'click 50 50','[{"action":"back"}]','{"action":"answer","text":"ok"}',
                    'not json',None,'{"action":[]}','{"action":"open","id":"3"}'):
            self.assertIsNone(agent.decision(raw),raw)

    def test_site_text_cannot_issue_actions(self):
        for c in (ui.Control(1,"立即支付","","button"),
                  ui.Control(2,"继续","https://example.org/checkout/","link"),
                  ui.Control(3,"登录","","tab"),ui.Control(4,"删除","","button"),
                  ui.Control(5,"打开","https://example.org/%64elete?id=2","link"),
                  ui.Control(6,"立即下载","","button"),
                  ui.Control(7,"进入","file:///public","link"),
                  ui.Control(8,"显示更多","https://example.org/setup.exe","link"),
                  ui.Control(9,"多人对战","","button"),
                  ui.Control(10,"继续","https://example.org/go?token=abc","link")):
            self.assertFalse(ui.allowed(c,play=True,explicit=c.label),c)
        self.assertTrue(ui.allowed(ui.Control(11,"展开全部","","button")))
        self.assertFalse(ui.allowed(ui.Control(12,"开始游戏","","button")))
        self.assertTrue(ui.allowed(ui.Control(12,"开始游戏","","button"),play=True))

    def test_no_claim_of_victory_or_fabricated_number(self):
        view=ui.View("https://example.org/","doc","资料",("交付编号 A9-1202",),(),())
        report={"action":"answer","quote":"交付编号 A9-1202","text":"编号为 A9-1203"}
        t=agent.Trail(advances=4)
        self.assertIsNone(agent._outcome("告诉我编号",True,False,view,t,report))
        report.update(text="编号为 A9-1202")
        self.assertEqual(agent._outcome("告诉我编号",True,False,view,t,report),report["text"])
        for number in ("A9-12","A9-1202X","1202","9-1202"):
            report["text"]="编号为 "+number
            self.assertIsNone(agent._outcome("告诉我编号",True,False,view,t,report))
        report.update(quote="资料",text="编号为 A9-1202")
        self.assertIsNone(agent._outcome("告诉我编号",True,False,view,t,report))
        self.assertFalse(agent.proof(view,"资料交付编号"))
        t.evidence.append("交付编号 A9-1202")
        self.assertTrue(agent._outcome("比较编号",True,False,view,t,report))
        self.assertIsNone(agent._outcome("开始游戏直到胜利",False,True,view,t,dict(action="finish",quote="资料")))
        self.assertIsNone(agent._outcome("开始游戏",False,True,view,t,dict(action="finish",quote="资料")))
        self.assertFalse(agent.proof(view,"胜利"))

    def test_no_full_link_in_model_input(self):
        url="https://example.org/demo?ticket=private"
        c=ui.Control(1,"资料","https://example.org/details?user=123","link")
        view=ui.View(url,"doc","资料",("user@invalid.org","https://example.org/account?id=35",),(c,),())
        payload=agent._brief(view,[agent.Choice(c)],agent.Trail(),"查看资料","资料","",False)
        for s in ("?ticket","?user","?id","user@"):
            self.assertNotIn(s,str(payload))

    def test_full_document_title_can_include_version_missing_in_the_heading(self):
        view=ui.View("https://example.org/help","doc","库参考 — 文档 3.15.3",("库参考",),(),())
        t=agent.Trail(advances=2)
        goal="找到库参考并进入，告诉我页面标题"
        report=dict(action="answer",quote="库参考",text="页面标题是「库参考 — 文档 3.15.3」。")
        self.assertEqual(agent._outcome(goal,True,False,view,t,report),report["text"])
        for wrong in ("库参考 — 文档 3.15.33","库参考 — 文档 3.15","库参考 — 文档 3.15.3，编号 A7"):
            report["text"]=wrong
            self.assertIsNone(agent._outcome(goal,True,False,view,t,report))
        report["text"]=view.title
        self.assertIsNone(agent._outcome("告诉我编号",True,False,view,t,report))

    def test_only_matching_observed_results_are_candidates(self):
        url="https://search.example.org/results"
        target="https://games.example.org/play"
        page=web_pages.Page(url,"结果",(("轨道谜城 4 单人网页版",target),))
        view=ui.View(url,"doc",page.title,(),(),())
        choices=agent._choices(page,view,agent.Trail(),"轨道谜城4 在线玩 网页版",True)
        self.assertEqual([(c.control.href,c.source) for c in choices],[(target,"result")])
        for s in ("轨道谜城 4 攻略","轨道谜城4多人对战","轨道谜城 4 修改版","其他游戏","轨道谜城40"):
            self.assertEqual(agent._choices(page,view,agent.Trail(),s,True),[],s)
        empty=web_pages.Page(url,"结果",())
        self.assertEqual(agent._choices(empty,view,agent.Trail(),"轨道谜城 4",True),[])

    def test_partial_item_numbers_do_not_override_explicitly_requested_products(self):
        page=web_pages.Page("https://example.org/items","产品目录",())
        wrong=[ui.Control(i+1,label,page.url+"/"+str(i),"link") for i,label in enumerate(
               ("型号 A8-1016","型号 A8-101V","型号 A8-１０１．２","型号 BA8-101"))]
        right=ui.Control(5,"产品 A8-101 详情",page.url+"/details","link")
        for controls,expected in ((wrong,[]),(wrong+[right],[right])):
            view=ui.View(page.url,"doc",page.title,(),tuple(controls),())
            choices=agent._choices(page,view,agent.Trail(),"",False,requested=("A8-101",))
            self.assertEqual([c.control for c in choices],expected)
            results=web_pages.Page(page.url,"搜索结果",tuple((c.label,c.href) for c in controls))
            choices=agent._choices(results,view,agent.Trail(),"型号",False,requested=("A8-101",))
            self.assertEqual([c.control.href for c in choices],[c.href for c in expected])


class CancelAndChange(unittest.IsolatedAsyncioTestCase):
    async def test_verified_browser_to_desktop_transfer_and_resume(self):
        j=make_job("搜索 Python 教程，打开第一条结果，然后把页面标题记到记事本")
        web=web_tasks.WebTasks("unused",headless=True)
        page=web_pages.Page("https://cn.bing.com/search?q=test","结果",(("入门","https://example.org/"),))
        target=web_pages.Page("https://example.org/","学习手册",())
        b=web.browser=NS(alive=True,headless=True,target="tab",document="d",window=lambda:0,
              navigation=0,frame=AsyncMock(return_value=dict(loaderId="d")),call=AsyncMock(),start=AsyncMock())
        with (patch.object(worker,"send"),patch.object(worker.win32gui,"IsWindow",return_value=True),
              patch.object(worker.Job,"web_model",side_effect=AssertionError("no web model needed")),
              patch.object(web_pages,"search",new=AsyncMock(return_value=page)) as search,
              patch.object(web_pages,"follow",new=AsyncMock(return_value=target)) as navigate,
              patch.object(worker.launch,"begin",return_value=NS(name="记事本")) as begin,
              patch.object(worker.launch,"verify",new=AsyncMock(return_value=778)),
              patch.object(worker.launch,"windows",return_value=[778]) as windows):
            for i in range(2):
                j.by_call=True
                self.assertIsNone(await web.execute(j))
                self.assertEqual(j.dialog.plan.done,4)
                self.assertEqual(j.web_window,778)
                self.assertEqual(j.opened,"记事本")
                self.assertIn("学习手册",j.web_result)
                self.assertNotIn("学习手册",j.web_tail)
                self.assertNotIn("https://",str(j.dialog.snapshot()))
                j.dialog.complete("paused","插话")
                j=make_job("继续啊",j.dialog)
            windows.return_value=[887]
            self.assertEqual((await web.execute(j))[0],"partial")
            self.assertFalse(j.web_window)
            search.assert_awaited_once()
            navigate.assert_awaited_once()
            begin.assert_called_once()
            b.call.assert_not_awaited()

    async def test_short_wait_does_not_erase_scan_progress(self):
        j=make_job("往下找资料")
        with patch.object(worker,"send") as send:
            j.progress("正在向下找「资料」 · 4")
            j.log("dispatch 0 scroll 500 400 0 120")
            j.log("dispatch 0 wait 180")
            j.log("turn 4")
            self.assertEqual(send.call_count,1)
            j.log("dispatch 0 wait 1200")
            self.assertEqual(send.call_args.kwargs["text"],"等待界面响应")
            self.assertEqual(j.turn,1)
    async def test_link_cancelled_before_and_after_dispatch(self):
        page=web_pages.Page("https://example.org/","目录",())
        dest=web_pages.Page(page.url+"report?no=1","报告",())
        item=ui.Control(2,"报告",dest.url,"link")
        view=ui.View(page.url,"one",page.title,(),(item,),())
        step=web_intent.Step("activate","报告")
        c=web_tasks.Cursor(None,web_intent.Route((step,)),page=page,document="one")
        b=NS(navigation=0,document="one",read=AsyncMock(return_value=vars(item)))
        j=NS(progress=Mock())
        nav=agent.Navigator(j,b,c,lambda:None,step)
        with patch.object(ui,"activate",side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError):
                await nav.apply(view,agent.Choice(item))
        self.assertFalse(c.trail.pending or c.trail.attempts or c.trail.visited or c.trail.history)
        async def sent(url):
            b.navigation+=1
            b.document="two"
            raise asyncio.CancelledError
        b.navigate=AsyncMock(side_effect=sent)
        with self.assertRaises(asyncio.CancelledError):
            await nav.apply(view,agent.Choice(item))
        self.assertEqual(c.trail.pending,dest.url)
        with patch.object(web_pages,"ready",return_value=dest):
            state,receipt=await agent.Navigator(j,b,c,lambda:None,step).run()
        self.assertEqual(state,"done")
        self.assertIn("报告",receipt)
        self.assertEqual(c.page,dest)
        b.navigate.assert_awaited_once_with(dest.url)
        self.assertFalse(c.trail.pending)

    async def test_paused_tab_with_another_reports_query_is_not_the_destination(self):
        step=web_intent.Step("activate","结果")
        c=web_tasks.Cursor(None,web_intent.Route((step,)))
        nav=agent.Navigator(NS(),NS(document="second"),c,lambda:None,step)
        c.trail.pending_from="https://example.org/"
        c.trail.pending=c.trail.pending_from+"data?record=2"
        other=web_pages.Page(c.trail.pending_from+"data?record=20","结果",())
        with patch.object(web_pages,"ready",return_value=other), self.assertRaises(PageChanged):
            await nav.run()

    async def test_same_page_button_receipt_is_adopted_exactly_once(self):
        step=web_intent.Step("activate","展开")
        page=web_pages.Page("https://example.org/","目录",())
        old=ui.View(page.url,"doc",page.title,("简介",),(),())
        new=ui.View(page.url,"doc",page.title,("详细信息",),(),())
        for view,status in ((old,"partial"),(new,"done")):
            c=web_tasks.Cursor(None,web_intent.Route((step,)),page=page,document="doc")
            nav=agent.Navigator(NS(),NS(document="doc"),c,lambda:None,step)
            c.trail.pending_from=page.url
            c.trail.pending="button"
            c.trail.last_action="展开"
            c.trail.before_press=(old.signature,old.title)
            with (patch.object(web_pages,"ready",return_value=page),patch.object(ui,"observe",return_value=view),
                  patch.object(ui,"activate",side_effect=AssertionError("double press"))):
                self.assertEqual((await nav.run())[0],status)
            self.assertFalse(c.trail.pending or c.trail.before_press)

    async def test_stale_link_never_navigates(self):
        url="https://example.org/"
        item=ui.Control(3,"更多",url+"other","link")
        view=ui.View(url,"a","页面",(),(item,),())
        b=NS(document="a",navigate=AsyncMock(),read=AsyncMock(return_value={"missing":True}))
        with self.assertRaises(ui.Stale):
            await ui.activate(b,lambda:None,view,item)
        b.navigate.assert_not_awaited()
        b.document="b"
        with self.assertRaises(PageChanged):
            await ui.activate(b,lambda:None,view,item)
        b.navigate.assert_not_awaited()

    async def test_cancel_after_verification_does_not_navigate(self):
        url="https://example.org/"
        item=ui.Control(3,"更多",url+"other","link")
        b=NS(document="a",navigate=AsyncMock(),read=AsyncMock(return_value=vars(item)))
        with self.assertRaises(asyncio.CancelledError):
            await ui.activate(b,Mock(side_effect=[None,asyncio.CancelledError]),ui.View(url,"a","页面",(),(item,),()),item)
        b.navigate.assert_not_awaited()

    async def test_live_search_does_not_reenter_address_bar_after_partial(self):
        j=make_job("打开浏览器，搜索云岛漫游7，然后开始游戏直到胜利")
        web=web_tasks.WebTasks("unused",headless=True)
        target=web_pages.Page("https://games.example.org/","网页客户端",())
        item=ui.Control(4,"云岛漫游 7 单人网页版",target.url,"link")
        page=web_pages.Page("https://search.example.org/results","结果",((item.label,target.url),))
        b=web.browser=NS(alive=True,headless=True,target="tab",document="doc",window=lambda:0,
              navigation=0,frame=AsyncMock(return_value=dict(loaderId="doc")),call=AsyncMock(),
              navigate=AsyncMock(),read=AsyncMock(return_value=vars(item)),start=AsyncMock())
        def view(*args):
            if not b.navigate.await_count:
                return ui.View(page.url,"doc",page.title,(),(),())
            return ui.View(target.url,"doc",target.title,("Locate original game assets",),(),())
        model=NS(query=AsyncMock(return_value='{"scope":"web","topic":"云岛漫游7","aim":"win","constraints":[],"steps":["找到网页版","进入单机游戏","争取获胜"]}'))
        with (patch.object(worker,"send"),patch.object(worker.win32gui,"IsWindow",return_value=True),
              patch.object(worker.Job,"web_model",return_value=model),
              patch.object(web_pages,"search",new=AsyncMock(return_value=page)) as search,
              patch.object(web_pages,"ready",new=AsyncMock(return_value=target)),
              patch.object(ui,"observe",new=AsyncMock(side_effect=view)),
              patch.object(worker,"make_backend",side_effect=AssertionError("unexpected desktop capture"))):
            for attempt in range(2):
                if attempt:
                    j=make_job("继续啊",j.dialog)
                j.web=web
                j.by_call=True
                j.task=asyncio.create_task(j.work())
                await j.finish()
                self.assertEqual(j.dialog.status,"partial",j.dialog.reply)
                self.assertEqual(j.dialog.plan.done,1)
                self.assertIn("原版游戏文件",j.dialog.reply)
                self.assertNotIn("https://",str(j.dialog.snapshot()))
            search.assert_awaited_once()
            model.query.assert_awaited_once()
            self.assertEqual(search.await_args.args[2],"云岛漫游7 在线玩 网页版")
            self.assertEqual(model.query.await_args.args[1],())
            self.assertEqual([call.kwargs["argument"]["op"] for call in b.read.await_args_list],["locate","verify"])
            b.navigate.assert_awaited_once_with(target.url)
