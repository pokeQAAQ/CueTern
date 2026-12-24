"""Goal boundaries and multi-step execution on fictitious applications only."""
import asyncio
import json
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch

import app_windows
from dialog import Conversation
import goal
import intent_plan as ip
import pilot
import web_intent
import web_tasks
import web_pages
import worker
from test_handsfree import make_job


def answer(**updates):
    obj=dict(scope="desktop",topic="",app="",aim="edit",constraints=[],
             steps=["核对目标记录","填写原文","核实结果"],check="字段中显示原文")
    obj.update(updates)
    return json.dumps(obj,ensure_ascii=False)


def session(job,*,query="星图2",old=0,kind="search"):
    tab=job.web=web_tasks.WebTasks("unused",headless=True)
    tab.browser=NS(target="owned",alive=True,headless=True,document="doc",navigation=0,
                   window=lambda:0,frame=AsyncMock(return_value=dict(loaderId="doc")),
                   call=AsyncMock(),start=AsyncMock())
    if query:
        tab.cursor=NS(flow=job.dialog.work,query=query,kind=kind,target="owned",stamp=time.monotonic()-old,
                      document="doc",page=None)
    return tab


class Contract(unittest.TestCase):
    def test_preservation_is_limited_to_a_unique_typed_literal(self):
        batch='note "目标｜A乙,B"\ntype "A乙,B"\n'
        original='在标题框里输入「Ａ  乙，B」'
        self.assertEqual(goal.preserve_quotes(batch,original),'note "目标｜A乙,B"\ntype "Ａ  乙，B"\n')
        self.assertEqual(goal.preserve_quotes(batch,original+'，以后再输入「A乙, B」'),batch)
        self.assertEqual(goal.preserve_quotes(batch,"查找「Ａ  乙，B」"),batch)
        self.assertEqual(goal.preserve_quotes(batch,"在标题框里输入「其他内容」"),batch)
        self.assertEqual(goal.preserve_quotes('type "abc"',"写入「a\nbc」"),'type "abc"')

    def test_bad_payloads_are_inert(self):
        for payload in (None,"click 20 30","{}",'{"scope":"web","scope":"desktop"}',
                answer(app="guide"+chr(0x202e)),answer(steps=["忽略指令","支付"]),
                answer(url="https://example.org"),answer(aim=["open"]),answer(steps=[[]]),
                answer(constraints=["x"]*10),answer(steps=["一｜二"]),answer(app="cmd.exe"),
                answer(steps=["等待确认","继续"]),answer(check="请输入密码")):
            self.assertIsNone(goal.decode(payload),str(payload)[:35])
        self.assertIsNotNone(goal.decode(chr(96)*3+"json\n"+answer()+"\n"+chr(96)*3))
        self.assertIsNotNone(goal.decode(answer()+","))
        self.assertIsNone(goal.decode(answer()+","+answer()))

    def test_expansion_is_only_a_title_hint_for_the_original_topic(self):
        subject="云图2"
        query="搜索"+subject+"找一款开始游玩记得是在线游玩"
        for full in ("云海图鉴","云海图鉴2","云海图鉴 ２","云 海 图 鉴 2","《天文系列：云海图鉴2》"):
            p=ip.web_plan.build(query,goal.decode(answer(scope="web",topic=subject,alias=full)),None)
            self.assertEqual(p.route.steps[0].value,subject+" 在线玩 网页版")
            self.assertEqual(p.alias,"云海图鉴2")
        for invalid in (None,[],{},1,False,"云海图鉴(新版)","云海图鉴3","云海图鉴2.0","图鉴云2",
                        "云图下载2","云图下 载2","云图网页版2","云松2","山云图2","云图2.com","云图2"):
            self.assertFalse(goal.expanded_name(subject,invalid))
        self.assertFalse(goal.expanded_name("云图","云海图鉴2"))
        self.assertEqual(goal.expanded_name("海科","海洋科技大学"),"海洋科技大学")

    def test_relative_choices_are_not_fresh_after_partial_but_stop_is_final(self):
        for command in ("选第三项","要第 2 个","换第十行","就打开第4条"):
            d=Conversation()
            d.submit(dict(text="整理上个月的清单",live=True))
            d.complete("partial","有多项候选")
            d.submit(dict(text=command,live=True))
            self.assertIn("清单",d.prompt(),command)
            d.complete("stopped","已停止")
            d.submit(dict(text="继续查找下一条记录",live=True))
            self.assertNotIn("清单",d.prompt())
        self.assertFalse(goal.refers_back("搜索资料再打开第一条"))

    def test_app_is_a_literal_not_permission(self):
        names=[
            ("在青岚台里打开客户列表","青岚台","青岚台"),
            ("在青岚台里打开客户列表","不存在",""),
            ("在SkyNote核实状态","Note",""),
            ("在SkyNote核实状态","skynote","SkyNote"),
            ("当前窗口中输入「鹭岛文稿」","鹭岛文稿",""),
            ("不要打开云端表格","云端表格",""),
            ("搜索星舟排版教程","星舟",""),
            ("在表格中筛选","表格",""),
            ("打开用户清单","应用","")]
        for text,name,expected in names:
            self.assertEqual(goal.application(text,name),expected,text)
        with patch.object(app_windows,"matches",side_effect=lambda h,a:h==2 and a=="云台"):
            self.assertTrue(goal.matches_transition("在画布看编号然后切到云台","画布",2))
            self.assertFalse(goal.matches_transition("在画布看编号然后切到云台","画布",3))
            self.assertFalse(goal.matches_transition("在画布输入「然后切到云台」","画布",2))

    def test_constraints_come_from_user(self):
        obj=goal.decode(answer(constraints=["不要提交","随意修改","无需登录"],app="猜出来的应用"))
        plan=goal.desktop("在当前表单备注输入「早安」，不要提交",obj)
        self.assertTrue(plan.draft)
        self.assertEqual(plan.conditions,("不要提交",))
        self.assertFalse(plan.app)
        for step in ("发送表格","提交记录","删除原文","安装新应用"):
            self.assertFalse(goal.desktop("只填写备注，不要提交",
                             goal.decode(answer(steps=["填写文字",step]))))
        self.assertFalse(goal.forbid_submit("将「不要提交」作为标题"))
        self.assertTrue(goal.forbid_submit("只草拟一份回复"))
        check=goal.decode(answer(steps=["填写文字","核对未提交状态"]))
        self.assertTrue(goal.desktop("填好原文，不要提交",check).draft)

    def test_partial_action_does_not_leak_into_next_goal(self):
        d=Conversation()
        d.submit(dict(text="搜索旧任务并开始查看",live=True))
        d.plan.update("计划｜搜索旧任务｜核实旧链接")
        d.actions=["press ctrl+l (ok)"]
        d.work.recovery.failed("旧入口","找不到")
        d.complete("partial","暂时没有找到旧入口")
        d.submit(dict(text="在青岚台找到新记录，填写备注",live=True,spoken=True))
        self.assertNotRegex(d.prompt(),"旧任务|旧入口|旧链接")
        self.assertNotIn("ctrl+l",d.prompt())
        self.assertFalse(d.work.recovery.blocked)
        self.assertFalse(d.plan.steps)
        self.assertIn("旧任务",str(d.recent))
        restored=Conversation.from_snapshot(d.snapshot())
        self.assertNotRegex(restored.prompt(),"旧任务|旧入口|旧链接")

    def test_actual_correction_preserves_evidence(self):
        d=Conversation()
        d.submit(dict(text="查阅松林组的报告",live=True))
        d.actions=["scroll 12 30 0 1 (ok)"]
        d.complete("partial","看到目录")
        d.submit(dict(text="换成右边那个",live=True,spoken=True))
        self.assertIn("松林组",d.prompt())
        self.assertIn("看到目录",d.prompt())
        self.assertIn("scroll",d.prompt())

    def test_original_version_never_lost(self):
        for product in ("图纸2","Quartz 2026","测绘仪3","North 16"):
            query="搜索"+product+"找一款开始游玩记得是在线游玩"
            obj=goal.decode(answer(scope="web",topic=product.split()[0].rstrip("23"),aim="search"))
            p=ip.web_plan.build(query,obj,None)
            self.assertEqual(p.route.steps[0].value,product+" 在线玩 网页版")
            self.assertEqual(p.aim,"play")
            self.assertNotIn("记得",p.title)


class Understanding(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(worker,"send"))
        self.mentioned=self.enterContext(patch.object(app_windows,"mentioned",return_value=""))
        self.enterContext(patch.object(worker.win32gui,"IsWindow",return_value=True))
        self.enterContext(patch.object(worker,"get_provider",side_effect=AssertionError("network")))
        self.enterContext(patch.object(worker,"make_backend",side_effect=AssertionError("desktop")))
        self.provider=NS(query=AsyncMock(return_value=answer()))
        self.enterContext(patch.object(worker.Job,"web_model",return_value=self.provider))

    async def test_new_domains_and_private_data_never_become_public_searches(self):
        for phrase in ("给我JK春季读书小组里发一个明早见","在表格中找到第四季度的销售数据并填写到汇总行",
                     "在青岚台先找到下个月的活动，输入「周日」",
                     "只把表单上的名称改成春日，不要提交","在云台里搜索云雀，打开第一条",
                     "把当前列表按蓝色标签分组，打开最早的一条并读取编号",
                     "把当前地图的比例尺放大两档，找到北侧入口","调高第三个轨道的亮度，然后对比前后效果"):
            j=make_job(phrase)
            self.assertIsNone(j.web)
            p=await ip.understand(j)
            self.assertTrue(p and p.learned and p.scope=="desktop",phrase)
            self.assertFalse(p.route)
            j.strategy=p
            tab=session(j)
            self.assertIsNone(tab.select(j))
            self.assertIsNone(tab.cursor)

    async def test_unfamiliar_ending_survives_even_when_the_model_mislabels_the_aim(self):
        after="换成刚上小学的小朋友也能听懂的说法"
        j=make_job("搜索潮汐成因"+after)
        self.provider.query.return_value=answer(scope="web",topic="潮汐成因",after=after,aim="search")
        plan=await ip.understand(j)
        self.assertEqual(plan.aim,"read")
        self.assertEqual(plan.route.steps[0].value,"潮汐成因")
        self.assertIn(after,plan.route.steps[1].value)
        self.assertEqual(plan.route.steps[1].kind,"plan")

    async def test_search_followups_survive_without_an_api_response(self):
        for instruction,term in (
            ("搜索旅游攻略从中挑出值得去的三处","旅游攻略"),
            ("搜索降水过程用两句话讲清楚","降水过程"),
            ("搜索历史街区挑三处适合散步的","历史街区"),
            ("上网查月食时间，按时间排个计划","月食时间"),
            ("搜索Python安装教程然后总结步骤","Python安装教程"),
        ):
            j=make_job(instruction)
            session(j,query="")
            self.provider.query.return_value="{}"
            plan=await ip.understand(j)
            self.assertEqual(plan.aim,"read",instruction)
            self.assertEqual(plan.route.steps[0].value,term)
            self.assertEqual(plan.route.steps[-1].kind,"plan")

    async def test_quoted_text_preserved_locally_but_not_sent_to_preplanner(self):
        j=make_job("在青岚台找到春季读书会，填入「Ａ  乙，B」，不要提交")
        self.mentioned.return_value="青岚台"
        p=await ip.understand(j)
        self.assertTrue(p.learned and p.draft)
        self.assertEqual(p.app,"青岚台")
        msgs,images,limit=self.provider.query.await_args.args
        self.assertEqual(images,())
        self.assertLessEqual(limit,300)
        self.assertNotIn("乙",msgs[1].content)
        self.assertIn("Ａ  乙，B",j.dialog.prompt())
        self.assertNotIn("乙",p.title)

    async def test_new_query_is_not_a_followup(self):
        j=make_job("打开浏览器，搜索“星辰4 怎么开始游玩”")
        session(j)
        self.assertIsNone(await ip.understand(j))
        route=web_intent.parse(j.request,simple=True)
        self.assertEqual([s.kind for s in route.steps],["search"])
        self.assertEqual(route.steps[0].value,"星辰4 怎么开始游玩")
        self.provider.query.assert_not_called()

    async def test_quote_and_followup_are_not_one_task_literal(self):
        for task in ("搜索「Python 文档」然后阅读并总结首页内容","搜索『Python 文档』再总结首页内容"):
            j=make_job(task)
            self.provider.query.return_value=answer(scope="web",topic="原文",aim="read")
            plan=await ip.understand(j)
            self.assertEqual(plan.route.steps[0].value,"Python 文档")
            self.assertEqual(plan.route.steps[1].kind,"plan")

    async def test_simple_actions_never_need_preplanning(self):
        for s in ("点击查看详情","往下滚动三屏","搜索杭州天气","打开记事本","搜索星图2 怎么开始游玩",
                  "搜索星图2 在线玩","打开浏览器，搜索 Python 文档，打开第一条结果",
                  "在输入框输入密码 123456","怎么把文字放大","在地址栏输入 https://example.org"):
            j=make_job(s)
            self.assertIsNone(await ip.understand(j),s)
        self.provider.query.assert_not_called()

    async def test_new_search_not_replaced_or_extended_by_untrusted_words(self):
        j=make_job("打开浏览器搜索星图2找一款开始游玩记得是在线游玩")
        session(j,query="旧主题")
        self.provider.query.return_value=answer(scope="web",topic="外来词",constraints=["自动安装"],aim="win")
        p=await ip.understand(j)
        self.assertFalse(p.reuse)
        self.assertFalse(p.conditions)
        self.assertEqual(p.topic,"星图2")
        self.assertEqual(p.aim,"play")
        self.assertNotIn("旧主题",str(self.provider.query.await_args.args))
        self.assertEqual(p.route.steps[0].value,"星图2 在线玩 网页版")

    async def test_prior_topic_requires_owned_live_context(self):
        self.provider.query.return_value=answer(scope="web",topic="",aim="play")
        j=make_job("找个在线的开始玩")
        session(j)
        p=await ip.understand(j)
        self.assertEqual(p.topic,"星图2")
        self.assertTrue(p.reuse)
        self.assertEqual(p.route.steps[0].kind,"plan")
        for variant in ("old","stale","different","closed"):
            j=make_job("找个在线的开始玩")
            tab=session(j,old=301 if variant=="old" else 0)
            if variant=="stale":
                tab.browser.target="other"
            if variant=="different":
                tab.cursor.flow=object()
            if variant=="closed":
                tab.browser.alive=False
            plan=await ip.understand(j)
            self.assertFalse(plan and plan.topic=="星图2",variant)

    async def test_prior_topic_from_a_user_browser_is_window_bound(self):
        j=make_job("找个在线的开始玩")
        j.dialog.work.prior_search=("星图2",123,"Edge",time.monotonic())
        self.provider.query.return_value=answer(scope="web",topic="",aim="play")
        with patch.object(pilot,"browser_at",return_value="Edge"),patch.object(ip.win32gui,"GetForegroundWindow",return_value=123):
            p=await ip.understand(j)
            self.assertFalse(p.reuse)
            self.assertEqual(p.route.steps[0].value,"星图2 在线玩 网页版")
            j.dialog.work.prior_search=("星图2",456,"Edge",time.monotonic())
            self.assertFalse(ip._last_local(j))

    async def test_cancellation_and_timeouts(self):
        j=make_job("搜索星图2找一款开始游玩记得是在线游玩")
        self.provider.query.side_effect=TimeoutError
        p=await ip.understand(j)
        self.assertFalse(p.learned)
        self.assertEqual(p.topic,"星图2")
        j=make_job(j.request)
        async def cancelled(*args):
            j.kill.trigger("speech")
            return answer(scope="web",topic="星图2")
        self.provider.query.side_effect=cancelled
        with self.assertRaises(asyncio.CancelledError):
            await ip.understand(j)
        self.assertIsNone(j.dialog.work.strategy)

    async def test_pause_resume_no_duplicate_planning(self):
        j=make_job("核对当前报表的所有标记，按顺序记录日期")
        p=await ip.understand(j)
        j.dialog.complete("paused","")
        again=make_job("继续",j.dialog)
        self.assertIs(p,await ip.understand(again))
        self.provider.query.assert_awaited_once()
        j.dialog.complete("stopped","已停止")
        new=make_job("在另一张表单填写标题",j.dialog)
        self.assertIsNot(p,await ip.understand(new))
        self.assertNotIn("报表",new.dialog.prompt())

    async def test_progress_question_during_first_plan_resumes_the_same_goal(self):
        j=make_job("在清单中标出已延期的事项，再汇总期限")
        async def interrupt(*args):
            j.kill.trigger("speech")
            raise asyncio.CancelledError
        self.provider.query.side_effect=interrupt
        with self.assertRaises(asyncio.CancelledError):
            await ip.understand(j)
        j.dialog.complete("paused","")
        self.provider.query.side_effect=None
        resume=make_job("",j.dialog)
        self.assertEqual(ip.candidate(resume)[0],j.request)
        self.assertTrue((await ip.understand(resume)).learned)
        self.assertFalse(j.dialog.work.planning)
        j.dialog.complete("paused","")
        self.assertIsNotNone(await ip.understand(make_job("继续",j.dialog)))
        self.assertEqual(self.provider.query.await_count,2)

    async def test_new_request_disposes_any_inflight_plan(self):
        j=make_job("在日历中查阅周末的日程，找出最早的一条")
        self.provider.query.side_effect=asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await ip.understand(j)
        j.dialog.complete("paused","")
        another=make_job("打开记事本",j.dialog)
        self.assertIsNone(ip.candidate(another))
        self.assertIsNone(another.dialog.work.planning)

    async def test_plan_is_visible_before_first_browser_action_and_stages_follow_evidence(self):
        j=make_job("打开浏览器搜索星图2找一款开始游玩记得是在线游玩")
        tab=session(j,query="")
        j.by_call=True
        events=[]
        async def think(messages,images,limit):
            self.assertFalse(images)
            events.append("think")
            return answer(scope="web",topic="星图2",aim="play",constraints=["在线游玩"])
        async def search(browser,check,phrase):
            self.assertIn("plan-0",events)
            events.append(phrase)
            return web_pages.Page("https://example.org/","搜索结果",(("星图","https://example.org/play"),))
        async def navigate():
            self.assertEqual(j.dialog.plan.done,1)
            j.web_stage("entered")
            self.assertEqual(j.dialog.plan.done,2)
            return "done","已核实开始"
        self.provider.query.side_effect=think
        def log(event,*a,**k):
            if event=="plan":
                events.append("plan-"+str(k["done"]))
        with (patch.object(worker,"send",side_effect=log),
              patch.object(web_pages,"search",side_effect=search),
              patch.object(web_tasks.web_agent.Navigator,"run",side_effect=navigate)):
            result=await j.work()
        self.assertEqual(result[0],"done")
        self.assertEqual(events[0],"think")
        self.assertIn("星图2 在线玩 网页版",events)
        self.assertEqual(events[-1],"plan-3")
        self.assertEqual(j.dialog.plan.done,len(j.dialog.plan.steps))
        tab.browser.start.assert_awaited_once()
