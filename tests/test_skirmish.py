"""No network, live game, browser, credentials or human input in these tests."""
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,Mock

import battlefield
import skirmish
import tactics
from web_session import WebError,PageChanged

REQUEST="联网搜索红警2网页版，选择单人遭遇战，自己打赢一局"
POLICY=dict(base=["power","mine","barracks","factory"],miners=4,tanks=12,troops=6,
            wave=6,mode="rush",focus="production")


def unit(ident,name,x=32,y=39,kind=7):
    return dict(id=ident,name=name,x=x,y=y,type=kind,army=kind==7,idle=True,hp=100,range=3)


def tick(n,size=0):
    rules={"Y":{"type":2,"yard":True},"MTNK":{"type":7,"gun":True},
           "GAWEAP":{"type":2,"factory":3},"CMIN":{"harvester":True,"type":7}}
    return dict(tick=n,us=[unit(20,"Y",kind=2),unit(21,"GAWEAP",35,40,2)]+
                   [unit(i+60,"MTNK",35,42) for i in range(size)],
                rules=rules,seen=[],credits=2400,clock=40,power={},queues=[],pools={})


def commander():
    c=tactics.Commander()
    c.directive=tactics.parse(json.dumps(POLICY))
    return c


class Scope(unittest.TestCase):
    def test_direct_and_single_player(self):
        for s in [REQUEST,"让他能成功自己玩赢一把红警","帮我打赢一盘红警 2","你来玩一把红警2，获得胜利",
                  "上网搜红警2，开一局单机打赢电脑","在浏览器里搜索红警2，开始玩，赢一局",
                  "红警2，挑战简单电脑并获胜","帮我玩一局红警二并取得胜利"]:
            self.assertTrue(skirmish.subject(s),s)
        for s in ["搜索红警2怎么玩赢","不要玩红警2","打开红警2开始游玩","搜索一下能打赢红警2的攻略",
                  "帮我打赢红警3","赢一把红警1","登录红警2玩赢一把","玩赢红警2联机对战",
                  "玩赢一把红警2然后下载客户端","打赢红警2然后发给别人","本地打赢红警2","看一下红警2",
                  '请搜索"打赢红警2"',"玩赢一局红警2中等电脑","打赢一局红警和红警2"]:
            self.assertEqual(skirmish.subject(s),"",s)

    def test_enforce_scope_and_no_replay(self):
        title=skirmish.subject(REQUEST)
        plan=skirmish.outline(REQUEST,title,None,None)
        self.assertEqual(plan.route.steps[0].value,"红警2 在线玩 网页版")
        d=NS(work=NS(mode="new"),after_stop=True,restored=False)
        job=NS(request=REQUEST,live=True,demo=False,point=None,dialog=d,strategy=plan)
        self.assertTrue(skirmish.requested(job))
        d.work.mode="continue"
        self.assertFalse(skirmish.requested(job))
        d.after_stop=False
        self.assertTrue(skirmish.requested(job))
        d.restored=True
        self.assertFalse(skirmish.requested(job))
        d.restored=False
        job.request="仅搜索红警2"
        self.assertFalse(skirmish.requested(job))

    def test_strict_portal(self):
        self.assertEqual(skirmish.host("https://game.ra2web.com/"),"game.ra2web.com")
        for s in ("http://game.ra2web.com/","https://game.ra2web.com/download","https://user@game.ra2web.com",
                  "https://game.ra2web.com/?redirect=away","https://game.ra2web.com:90/","https://game.ra2web.com/#match"):
            self.assertEqual(skirmish.host(s),"")


class Planning(unittest.TestCase):
    def test_policy_is_data(self):
        self.assertTrue(tactics.parse(json.dumps(POLICY)))
        for bad in (dict(mode="run()"),dict(extra="move"),dict(base=["power"]*6),
                    dict(miners=1),dict(troops=True),dict(wave=20),dict(tanks=4),dict(focus=[])):
            self.assertIsNone(tactics.parse(json.dumps({**POLICY,**bad})))
        self.assertIsNone(tactics.parse('{"wave":6,'+json.dumps(POLICY)[1:]))

    def test_new_vehicles_join_only_as_groups(self):
        c=commander()
        c.update(tick(20,5))
        self.assertFalse(list(c.combat()))
        c.update(tick(40,6))
        wave=list(c.combat())
        self.assertEqual(len(wave[0]["ids"]),6)
        self.assertEqual(wave[0]["kind"],"push")
        self.assertIn(c.viewpoint(),c.front)
        self.assertIsNone(c.viewpoint())
        c.update(tick(100,7))
        self.assertFalse(any(66 in q["ids"] for q in c.combat()))
        c.update(tick(140,0))
        self.assertFalse(list(c.combat()))
        self.assertFalse(c.launched)
        self.assertEqual(c.losses,7)
        c.update(tick(240,3))
        self.assertFalse(list(c.combat()))
        self.assertEqual(c.waves,1)

    def test_only_clear_real_backlog_and_then_recheck(self):
        c=commander()
        for n in (1,100,125,160):
            state=tick(n,3)
            state["queues"]=[dict(type=3,status=3,items=[dict(name="MTNK")])]
            state["us"].append(unit(7,"CMIN",35,42))
            c.update(state)
            orders=list(c.clear_factory())
            if n==125:
                self.assertEqual(orders[0]["kind"],"move")
                self.assertEqual(orders[0]["ids"],[60,61,62])
            else:
                self.assertFalse(orders)
        c.update(tick(400,4))
        self.assertFalse(list(c.clear_factory()))
        self.assertFalse(c.clearances)

    def test_repeated_losses_restore_wave_size_even_during_a_push(self):
        c=commander()
        c.directive=tactics.parse(json.dumps(dict(POLICY,mode="push",wave=8)))
        c.front={60,61}
        c.launched=True
        c.waves=1
        c.losses=11
        for n,count in ((10,2),(2200,6),(2260,10)):
            state=tick(n,count)
            state["seen"]=[unit(1,"GAWEAP",88,59,2)]
            c.update(state)
            orders=list(c.combat())
            if count==6:
                self.assertTrue(c.attrition)
                self.assertEqual(c.waves,1)
                self.assertFalse(any(63 in q["ids"] for q in orders))
        self.assertEqual(c.waves,2)
        self.assertEqual(len(c.front),10)

    def test_tanks_keep_focus_on_threatening_structures(self):
        c=commander()
        state=tick(20,6)
        state["rules"]["tower"]={"type":2}
        tower=unit(9,"tower",35,45,2)
        tower["army"]=True
        state["seen"]=[unit(1,"GAWEAP",80,90,2),tower]
        c.update(state)
        self.assertEqual(c.target()["id"],9)
        tower["army"]=False
        self.assertEqual(c.target()["id"],1)

    def test_last_policy_cannot_leave_a_recovered_army_stuck(self):
        c=commander()
        c.decisions=12
        c.directive=tactics.parse(json.dumps(dict(POLICY,mode="guard")))
        danger=tick(20,6)
        danger["seen"]=[unit(2,"MTNK")]
        c.update(danger)
        self.assertEqual(list(c.combat())[0]["target"],2)
        c.update(tick(130,6))
        self.assertFalse(list(c.combat()))
        c.update(tick(410,6))
        self.assertEqual(list(c.combat())[0]["kind"],"push")
        self.assertTrue(c.launched)
        self.assertFalse(c.milestone())

    def test_production_obeys_legal_choices_and_economy(self):
        c=commander()
        state=tick(350)
        state["queues"]=[dict(type=3,status=0,size=0)]
        state["pools"]={"3":["CMIN","MTNK"]}
        c.update(state)
        self.assertEqual(list(c.production())[0]["name"],"CMIN")
        state.update(tick=440,us=state["us"]+[unit(i,"CMIN") for i in range(4)])
        c.update(state)
        self.assertEqual(list(c.production())[0]["name"],"MTNK")
        state.update(tick=600,pools={"3":["unrecognized"]})
        c.update(state)
        self.assertFalse(list(c.production()))


class Field(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.frame=dict(url="https://game.ra2web.com/",loaderId="doc")
        self.b=NS(target="t",frame=AsyncMock(return_value=self.frame),call=AsyncMock())
        self.s=NS(browser=self.b,check=Mock(),mark=AsyncMock(),nonce="doc")
        self.f=battlefield.Field(self.s)
        self.f.ctx="context"

    def reply(self,**row):
        self.b.call.return_value={"result":{"value":row}}

    async def start(self):
        self.reply(phase="inGame",version="1",map="test",team="A",tick=21,id="0",ai=True)
        await self.f.invoke()
        self.assertTrue(self.f.live)

    async def test_victory_requires_verified_live_match(self):
        self.reply(phase="lobby",id="other",result="victory")
        await self.f.invoke()
        self.assertFalse(self.f.result)
        self.assertFalse(await self.f.apply([{"kind":"deploy"}]))
        await self.start()
        self.reply(phase="lobby",id="0",result="victory")
        await self.f.invoke()
        self.assertEqual(self.f.result,"victory")
        self.assertFalse(await self.f.apply([{"kind":"deploy"}]))

    async def test_stop_on_reloaded_document_or_changed_target(self):
        await self.start()
        self.b.call.reset_mock()
        for change in (dict(loaderId="new"),dict(url="https://game.ra2web.com.evil.test/")):
            with self.subTest(change=change):
                self.b.frame.return_value={**self.frame,**change}
                with self.assertRaises(PageChanged):
                    await self.f.apply([{"kind":"attack","target":1}])
        self.b.frame.return_value=self.frame
        self.b.target="user"
        with self.assertRaises(PageChanged):
            await self.f.invoke()
        self.b.call.assert_not_awaited()

    async def test_no_cross_match_orders_or_rewound_battle(self):
        await self.start()
        for extra in (dict(tick=20),dict(id="second"),dict(invalid=True),dict(ai=False),
                      dict(id="second",result="victory")):
            self.reply(**{**dict(phase="inGame",id="0",tick=30,ai=True),**extra})
            with self.assertRaises(WebError):
                await self.f.invoke()

    async def test_status_is_not_a_win(self):
        await self.start()
        self.reply(phase="inGame",id="0",tick=35,ai=True,won=True)
        await self.f.invoke()
        self.assertFalse(self.f.result)
        self.reply(phase="lobby",id=None,result="defeat")
        await self.f.invoke()
        self.assertEqual(self.f.result,"defeat")
