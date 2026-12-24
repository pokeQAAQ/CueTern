"""Offline pages exercising candidate ranking, recovery and game-state receipts."""
import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
import unittest
from urllib.parse import urlencode

import web_agent as agent
import web_intent
import web_pages as pages
import web_view as ui


TITLE="流萤岛2"
QUERY=TITLE+" 在线玩 网页版"
GOAL="选择可以直接在线玩的浏览器单人入口，进入并开始游玩"
CLIENT="https://client.example.org/play"
PUBLIC="https://example.org/play"
DIRECT="流萤岛 2 单人网页版"


def listing(query):
    return "https://search.example.org/results?"+urlencode({"q":query})


def row(url,title,*lines,buttons=(),canvas=False,private=False):
    return ui.View(url,url,title,lines,tuple(ui.Control(i+1,s,"","button")
                   for i,s in enumerate(buttons)),(),canvas,private)


def solo_pages(title=TITLE):
    return [row(PUBLIC,title,"选择模式",buttons=("多人游戏","单人模式")),
            row(PUBLIC,title,"单人模式",buttons=("开始游戏",)),
            row(PUBLIC,title,"第 1 回合",buttons=("暂停游戏",),canvas=True)]


class Session:
    """A private in-memory browser. Every possible navigation is enumerated."""
    def __init__(self,query,links,sites,goal=GOAL,provider=None):
        self.navigation=0
        self.gets=[]
        self.presses=[]
        self.stages=[]
        self.messages=[]
        self.sites=sites
        self.listings={listing(query):links}
        self.document=listing(query)
        self.index=0
        self.job=NS(web_stage=self.stages.append,web_model=lambda:provider,
                    progress=lambda line,*a:self.messages.append(line))
        cursor=NS(page=self.page(),document=self.document,query=query,kind="search",trail=None)
        self.nav=agent.Navigator(self.job,self,cursor,lambda:None,web_intent.Step("plan",goal))

    def page(self):
        url=self.document
        if url in self.listings:
            return pages.Page(url,"搜索结果",self.listings[url])
        return pages.Page(url,self.sites[url][self.index].title,())

    async def ready(self,*args,**kw):
        return self.page()

    async def observe(self,*args):
        if self.document in self.listings:
            return row(self.document,"搜索结果","某条摘要提到需要登录。")
        return self.sites[self.document][self.index]

    async def navigate(self,url):
        if url not in self.sites and url not in self.listings:
            raise AssertionError("Unexpected URL "+url)
        self.gets.append(url)
        self.document=url
        self.index=0
        self.navigation+=1

    async def frame(self):
        return {"loaderId":self.document,"url":self.document}

    async def read(self,script,*,argument):
        assert argument["url"]==self.document
        operation=argument["op"]
        if operation in {"locate","verify"}:
            label,href=next(item for item in self.listings[self.document] if item[1]==argument["href"])
            return vars(ui.Control(1,label,href,"link"))
        assert operation=="press"
        item=next(c for c in (await self.observe()).controls if c.id==argument["id"])
        self.presses.append(item.label)
        self.index+=1
        return vars(item)

    async def run(self):
        with (patch.object(pages,"ready",side_effect=self.ready),
              patch.object(pages,"matches",side_effect=lambda p,q: p.url==listing(q) and bool(p.links)),
              patch.object(ui,"observe",side_effect=self.observe),
              patch.object(asyncio,"sleep",new=AsyncMock())):
            return await self.nav.run()


class PlayRoute(unittest.IsolatedAsyncioTestCase):
    def test_title_boundaries_apply_across_names_and_identifiers(self):
        for subject,accepted,rejected in (
            ("流萤岛2","《流萤岛 ２》单人网页版",("流萤岛20","流萤岛2.1","流萤岛 2X","流萤岛")),
            ("Sky Loom 4","sky loom４ browser",("Sky Loom 40","Sky Loom 4-2","NightSky Loom4")),
            ("蓝湾","蓝湾在线玩",("蓝湾 V2","蓝湾２","海湾")),
            ("Q8-301","型号 Q8-301 详情",("Q8-301X","Q8-301.2","XQ8-301","Q8-3019","X-Q8-301","Q8-301-B")),
            ("飞舟二","飞舟二 单人网页版",("飞舟二十","飞舟二十一")),
            ("18","第18号",("A18","118","1.18","18.2")),
        ):
            self.assertTrue(agent.title_match(subject,accepted),(subject,accepted))
            for label in rejected:
                self.assertFalse(agent.title_match(subject,label),(subject,label))
        self.assertFalse(agent.named_game("在线玩 网页版","其他标题 在线玩 网页版"))

    async def test_empty_results_cannot_supply_a_destination_or_fallback(self):
        model=NS(query=AsyncMock(side_effect=AssertionError("no choices")))
        browser=Session(QUERY,(),{},provider=model)
        state,reply=await browser.run()
        self.assertEqual(state,"partial")
        self.assertIn("搜索结果",reply)
        self.assertFalse(browser.gets or browser.presses or browser.stages)
        model.query.assert_not_awaited()

    async def test_title_expansion_is_bound_to_the_planned_original_query(self):
        query="云图2 在线玩 网页版"
        title="云海图鉴2"
        links=(("云海图鉴20 网页版",CLIENT),(title+" 单人网页版",PUBLIC))
        browser=Session(query,links,{PUBLIC:solo_pages(title)})
        job=browser.job
        job.strategy=NS(scope="web",topic="云图2",alias=title)
        initial=browser.nav
        browser.nav=agent.Navigator(job,browser,initial.c,lambda:None,initial.step)
        result=await browser.run()
        self.assertEqual(result[0],"done")
        self.assertEqual(browser.gets,[PUBLIC])
        self.assertEqual(browser.stages,["entered","playing"])
        self.assertFalse(agent.on_target(row(PUBLIC,"云海图鉴3",title),query,title))
        self.assertFalse(agent.on_target(row(PUBLIC,"云图20",title),query,title))
        initial.c.query="光影2 在线玩 网页版"
        other=agent.Navigator(job,browser,initial.c,lambda:None,initial.step)
        self.assertFalse(other.t.alias)

    async def test_unrelated_results_allow_a_shorter_query_not_a_guessed_site(self):
        query="绿洲2 在线玩 网页版"
        unrelated=(("词典释义","https://dictionary.example.org/"),)
        browser=Session(query,unrelated,{PUBLIC:solo_pages("绿洲2")})
        second=listing("绿洲2 浏览器 单机")
        third=listing("绿洲2 网页版")
        browser.listings[second]=unrelated
        browser.listings[third]=(("绿洲2 单人网页版",PUBLIC),)
        result=await browser.run()
        self.assertEqual(result[0],"done")
        self.assertEqual(browser.gets,[second,third,PUBLIC])

    async def test_fabricated_entry_cannot_be_activated(self):
        browser=Session(QUERY,((DIRECT,PUBLIC),),{})
        view=await browser.observe()
        missing=ui.Control(9,DIRECT,CLIENT,"link")
        for source in ("visible","result","unknown"):
            with self.assertRaises(ui.Stale):
                await browser.nav.apply(view,agent.Choice(missing,source))
        self.assertFalse(browser.gets or browser.presses or browser.stages)

    async def test_conflicting_landing_version_overrides_related_items(self):
        wrong=row(CLIENT,TITLE+"0 单人网页版","相关游戏 "+TITLE,buttons=("单人模式",))
        browser=Session(QUERY,((DIRECT,CLIENT),(DIRECT,PUBLIC)),{CLIENT:[wrong],PUBLIC:solo_pages()})
        state,reply=await browser.run()
        self.assertEqual(state,"done",reply)
        self.assertEqual(browser.gets,[CLIENT,listing(QUERY),PUBLIC])
        self.assertEqual(browser.presses,["单人模式","开始游戏"])
        self.assertEqual(browser.stages,["entered","playing"])

    async def test_load_wait_depends_on_visible_content_on_any_host(self):
        title="云梯峰 6"
        browser=Session(title+" 在线玩 网页版",((title+" 单人网页版",PUBLIC),),{PUBLIC:solo_pages(title)})
        seen=[]
        observe=browser.observe
        async def loading(*args):
            if browser.document==PUBLIC and not seen:
                seen.append(True)
                return row(PUBLIC,title,"正在加载资源 52%")
            return await observe(*args)
        browser.observe=loading
        state,reply=await browser.run()
        self.assertEqual(state,"done",reply)
        self.assertEqual(browser.gets,[PUBLIC])
        self.assertEqual(browser.messages.count("等待网页内容呈现"),1)
        self.assertEqual(browser.stages,["entered","playing"])

    async def test_reading_keeps_the_plan_and_reports_only_entered(self):
        result=row(PUBLIC,"型号 Q8-301","交付编号 B-809")
        query=AsyncMock(side_effect=['{"action":"open","id":1}',
            '{"action":"answer","quote":"交付编号 B-809","text":"编号 B-809"}'])
        browser=Session("样品索引",(("型号 Q8-301",PUBLIC),),{PUBLIC:[result]},
                        goal="查阅资料，告诉我交付编号",provider=NS(query=query))
        browser.job.strategy=NS(conditions=["只读"],suggestions=["核对型号"],check="确认编号")
        state,reply=await browser.run()
        self.assertEqual((state,reply),("done","编号 B-809"))
        self.assertEqual(browser.stages,["entered"])
        payload=json.loads(query.await_args.args[0][-1].content)
        self.assertEqual(payload["原话中的约束"],["只读"])
        self.assertEqual(payload["子目标参考，仍以原话为准"],["核对型号"])
        self.assertEqual(payload["需要核实的结果"],"确认编号")

    def test_all_candidates_must_be_safe_relevant_and_versioned(self):
        rejected=[
            (TITLE+"0 单机网页版","https://other.example.org/"),
            (TITLE+" 全平台免安装网页版","https://unrelated.example.org/"),
            (TITLE+" 付费网页版","https://premium.example.org/"),
            (TITLE+" 在线玩","https://pan.example.org/file"),
            (TITLE+" 在线玩 网盘","https://public.example.org/file"),
            (TITLE+" 在线玩","https://example.org/%64ownload/file"),
            (TITLE+" 网页版","https://example.org/%E7%A0%B4%E8%A7%A3"),
            (TITLE+" 网页版","https://example.org/online-pvp"),
            (TITLE+" 联机对战网页版","https://example.org/versus"),
            (TITLE+" 推广 在线玩","https://example.org/ad1"),
            (TITLE+" 在线玩","https://example.org/res.iso"),
            (TITLE+" 免登录在线玩","https://example.org/guest"),
            (TITLE+" 资源包 网页版","https://example.org/data"),
            ("其他游戏 单人网页","https://elsewhere.example.org/")]
        page=pages.Page(listing(QUERY),"搜索",tuple(rejected+[(DIRECT,PUBLIC)]))
        choices=agent._choices(page,row(page.url,page.title),agent.Trail(),QUERY,True)
        self.assertEqual([(c.source,c.control.href) for c in choices],[("result",PUBLIC)])
        self.assertEqual(agent.game_name("流萤岛 在线玩 网页版"),"流萤岛")
        self.assertEqual(agent.game_name("流萤岛2 攻略 网页版"),"流萤岛2 攻略")
        self.assertEqual(agent._choices(page,row(page.url,page.title),agent.Trail(),"流萤岛2 攻略 网页版",True),[])

    async def test_asset_wall_returns_to_results_and_finds_other_public_entrance(self):
        async def decide(msgs,*_):
            payload=json.loads(msgs[-1].content)
            options=payload["入口"]
            if len(options)==2:
                self.assertIn("流萤岛 2 浏览器版",options[1])
                return '{"action":"open","id":2}'
            return '{"action":"blocked"}'
        browser=Session(QUERY,((DIRECT,PUBLIC),("流萤岛 2 浏览器版",CLIENT)),
                        {CLIENT:[row(CLIENT,"网页客户端","Locate original game assets",private=True)],
                         PUBLIC:solo_pages()},provider=NS(query=decide))
        state,reply=await browser.run()
        self.assertEqual(state,"done",reply)
        self.assertEqual(browser.gets,[CLIENT,listing(QUERY),PUBLIC])
        self.assertEqual(browser.presses,["单人模式","开始游戏"])
        self.assertEqual(browser.stages,["entered","playing"])
        self.assertIn("第 1 回合",reply)
        self.assertNotIn("获胜",reply)

    async def test_private_pay_install_and_challenge_screens_do_not_get_input(self):
        query="纸舟竞速 在线玩 网页版"
        walls=("请先登录","需要安装客户端","请开通会员","完成人机验证","点击开始即代表同意《用户协议》")
        urls=["https://games.example.org/"+str(i) for i in range(len(walls))]
        sites={url:[row(url,"纸舟竞速",wall,buttons=("开始游戏",))] for url,wall in zip(urls,walls)}
        sites[PUBLIC]=solo_pages("纸舟竞速")
        browser=Session(query,tuple(("纸舟竞速 单人网页版",u) for u in urls+[PUBLIC]),sites)
        state,reply=await browser.run()
        self.assertEqual(state,"done",reply)
        self.assertEqual(browser.gets,[u for url in urls for u in (url,listing(query))]+[PUBLIC])
        self.assertEqual(browser.presses,["单人模式","开始游戏"])
        self.assertEqual(browser.stages,["entered","playing"])

    async def test_refinement_preserves_unspecified_version_and_win_needs_verification(self):
        query="浮光列车 在线玩 网页版"
        other="https://example.org/trial"
        blocked=row(other,"浮光列车单人网页","请先登录")
        goal="在浏览器单人模式开始游玩，核实是否获胜"
        browser=Session(query,(("浮光列车 单人网页",other),),{other:[blocked],PUBLIC:solo_pages("浮光列车")},goal)
        refined=listing("浮光列车 浏览器 单机")
        browser.listings[refined]=(("浮光列车 网页版",PUBLIC),)
        self.assertIsNone(await browser.run())  # Only a verified game may continue visually.
        self.assertEqual(browser.gets,[other,refined,PUBLIC])
        self.assertEqual(browser.stages,["entered","playing"])
        self.assertNotIn(CLIENT,browser.gets)
        self.assertFalse(any("胜利" in line or "获胜" in line for line in browser.messages))

    def test_screenshot_or_start_caption_is_not_active_game_evidence(self):
        trail=agent.Trail(advances=1,solo_host="example.org")
        for view in (row(PUBLIC,TITLE,"游戏中可以暂停",canvas=True),
                     row(PUBLIC,TITLE,"游戏中",canvas=True),
                     row(PUBLIC,TITLE,"游戏中",canvas=False),
                     row(PUBLIC,TITLE,"第 1 回合",canvas=True,private=True),
                     row(PUBLIC,TITLE,"请先登录","第 1 回合",canvas=True),
                     row(PUBLIC,TITLE,"开始游戏",canvas=True),
                     row(PUBLIC,TITLE,"第 1 回合",buttons=("开始游戏",),canvas=True),
                     row(PUBLIC,TITLE,"多人匹配","游戏中",canvas=True),
                     row("https://other.example.org/",TITLE,"游戏中",canvas=True)):
            self.assertFalse(agent.active_game(view,trail))
        view=row(PUBLIC,TITLE,"第 1 回合",canvas=True)
        trail.last_action="开始游戏"
        self.assertEqual(agent.active_game(view,trail),"第 1 回合")
        self.assertIsNone(agent._outcome("玩到获胜",False,True,view,trail,
                                         {"action":"finish","quote":"第 1 回合"}))

    async def test_interrupt_during_recovery_does_not_reopen_or_press(self):
        walls="https://games.example.org/first"
        browser=Session(QUERY,((DIRECT,walls),(DIRECT,PUBLIC)),
                        {walls:[row(walls,TITLE,"登录后才能游玩")],PUBLIC:solo_pages()})
        def cancel_on_back():
            if any("换一个入口" in msg for msg in browser.messages):
                raise asyncio.CancelledError
        browser.nav.check=cancel_on_back
        with self.assertRaises(asyncio.CancelledError):
            await browser.run()
        self.assertEqual(browser.gets,[walls])
        self.assertFalse(browser.presses or browser.stages)
        browser.nav.check=lambda:None
        state,reply=await browser.run()
        self.assertEqual(state,"done",reply)
        self.assertEqual(browser.gets,[walls,listing(QUERY),PUBLIC])
        self.assertEqual(browser.stages,["entered","playing"])

    async def test_interrupted_start_is_observed_not_replayed(self):
        query="纸舟竞速 在线玩 网页版"
        site=[row(PUBLIC,"纸舟竞速","选模式",buttons=("单人模式",)),
              row(PUBLIC,"纸舟竞速","游戏进行中",buttons=("暂停游戏",),canvas=True)]
        session=Session(query,(("纸舟竞速 浏览器版",PUBLIC),),{PUBLIC:site})
        def interrupted():
            if session.presses:
                raise asyncio.CancelledError
        session.nav.check=interrupted
        with self.assertRaises(asyncio.CancelledError):
            await session.run()
        self.assertEqual(session.presses,["单人模式"])
        self.assertEqual(session.stages,["entered"])
        session.nav.check=lambda:None
        result=await session.run()
        self.assertEqual(result[0],"done")
        self.assertEqual(session.presses,["单人模式"])
        self.assertEqual(session.stages,["entered","playing"])

    async def test_never_press_generic_play_in_a_multiplayer_lobby(self):
        lobby="https://other.example.org/home"
        scene=row(lobby,TITLE,"请选择多人对战或组队",buttons=("开始游戏",),canvas=True)
        browser=Session(QUERY,((DIRECT,lobby),(DIRECT,PUBLIC)),{lobby:[scene],PUBLIC:solo_pages()})
        result=await browser.run()
        self.assertEqual(result[0],"done")
        self.assertEqual(browser.gets,[lobby,listing(QUERY),PUBLIC])
        self.assertEqual(browser.presses,["单人模式","开始游戏"])
        self.assertEqual(browser.stages,["entered","playing"])

    async def test_stale_first_result_is_skipped_before_navigation(self):
        stale="https://other.example.org/first"
        session=Session(QUERY,((DIRECT,stale),(DIRECT,PUBLIC)),{PUBLIC:solo_pages()})
        real_locate=ui.locate
        async def updated(*args,href):
            if href==stale:
                return ui.Control(9,DIRECT+" 下载",href,"link")
            return await real_locate(*args,href=href)
        with patch.object(ui,"locate",side_effect=updated):
            result=await session.run()
        self.assertEqual(result[0],"done")
        self.assertEqual(session.gets,[PUBLIC])

    def test_learning_about_gameplay_is_not_a_start_request(self):
        session=Session(QUERY,(),{},goal="阅读资料，告诉我如何开始游玩")
        self.assertFalse(session.nav.play)
