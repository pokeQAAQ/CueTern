"""Local regressions for long lists, same-document pagination and stale reads."""
import asyncio
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import web_agent as agent
import web_intent
import web_pages as pages
import web_view as ui


def listing(*lines,controls=(),position=0):
    return ui.View("https://example.org/list","doc","项目列表",tuple(lines),tuple(controls),
                   ((2,position,300,100),))


def setup_page(view,goal="阅读归档，告诉我编号",provider=None):
    page=pages.Page(view.url,view.title,())
    cursor=NS(query="",page=page,document=view.document,kind="page",trail=None)
    job=NS(progress=Mock(),web_model=lambda:provider)
    browser=NS(document=view.document,navigation=0,
               frame=AsyncMock(return_value={"loaderId":view.document,"url":view.url}))
    return agent.Navigator(job,browser,cursor,lambda:None,web_intent.Step("plan",goal))


class PageRecovery(unittest.IsolatedAsyncioTestCase):
    async def test_slow_site_search_waits_without_resubmitting(self):
        page=pages.Page("https://example.org/manual","文档",())
        result=pages.Page(page.url+"/search.html?q=pathlib","搜索",())
        b=NS(document="home",navigate=AsyncMock(),frame=AsyncMock(),read=AsyncMock())
        b.read.side_effect=[[(page.url+"/search.html","q")]]+[""]*35+["results"]
        b.frame.side_effect=lambda:{"url":page.url if b.document=="home" else result.url,
                                    "loaderId":b.document}
        async def arrive(*args,**kwargs):
            b.document="search"
            return result
        with (patch.object(pages,"ready",side_effect=arrive),patch.object(asyncio,"sleep",new=AsyncMock())):
            self.assertEqual(await pages.site_search(b,lambda:None,page,"pathlib"),(result,"results"))
        b.navigate.assert_awaited_once_with(result.url)
        self.assertEqual(b.read.await_count,37)

    async def test_pending_site_results_support_empty_cancel_and_changed_query(self):
        base="https://example.org/search?q="
        def frame(query="pathlib"):
            return dict(url=base+query,loaderId="doc")
        b=NS(document="doc",frame=AsyncMock(return_value=frame()),read=AsyncMock(return_value="empty"))
        self.assertEqual(await pages.wait_for_results(b,lambda:None,"pathlib"),"empty")
        for states in ([frame(),frame("math")],[frame("math")]):
            b.frame.side_effect=states
            with self.assertRaises(ui.PageChanged):
                await pages.wait_for_results(b,lambda:None,"pathlib")
        b.frame.side_effect=None
        b.read.side_effect=asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await pages.wait_for_results(b,lambda:None,"pathlib")
        b.read.side_effect=None
        b.read.return_value=""
        with self.assertRaises(ui.WebError):
            await pages.wait_for_results(b,lambda:None,"pathlib",seconds=0)

    async def test_answer_is_checked_again_when_screen_changes_while_thinking(self):
        current=listing("编号 X4-8384")
        updated=listing("编号 X4-8385")
        async def plan(msgs,*args):
            nonlocal current
            quote=json.loads(msgs[-1].content)["当前正文"][0]
            current=updated
            return json.dumps({"action":"answer","quote":quote,"text":quote})

        nav=setup_page(current,provider=NS(query=plan))
        with patch.object(ui,"observe",side_effect=lambda *a:current):
            state,reply=await nav.run()
        self.assertEqual((state,reply),("done","编号 X4-8385"))
        self.assertEqual(nav.t.calls,2)

    async def test_same_node_must_not_skip_a_page_during_planning(self):
        button=ui.Control(35,"下一页","","button")
        current=listing("第 1 页",controls=(button,))
        async def plan(msgs,*args):
            nonlocal current
            if "第 1 页" in msgs[-1].content:
                current=listing("第 2 页","编号 X4-8385",controls=(button,))
                return '{"action":"open","id":1}'
            return '{"action":"answer","quote":"编号 X4-8385","text":"编号 X4-8385"}'

        nav=setup_page(current,provider=NS(query=plan))
        with (patch.object(ui,"observe",side_effect=lambda *a:current),
              patch.object(ui,"activate") as send,patch.object(asyncio,"sleep",new=AsyncMock())):
            state,reply=await nav.run()
        self.assertEqual((state,reply),("done","编号 X4-8385"))
        send.assert_not_awaited()

    async def test_scroll_end_continues_while_verified_list_is_growing(self):
        view=listing("列表")
        limit=200
        async def jump(*a,**kw):
            nonlocal limit
            limit+=100
            return True,(2,limit,limit,100)
        def load(*a):
            return ui.View(view.url,view.document,view.title,view.lines,(),((2,limit,min(900,limit+100),100),))
        with (patch.object(ui,"observe",side_effect=load),patch.object(ui,"slide",side_effect=jump),
              patch.object(asyncio,"sleep",new=AsyncMock())):
            self.assertEqual(await ui.scroll(None,lambda:None,view.url,"end"),"已到页尾。")
            self.assertEqual(limit,900)

    async def test_endless_feed_never_claims_to_have_reached_the_end(self):
        view=listing("列表")
        moves=0
        async def more(*a,**kw):
            nonlocal moves
            moves+=1
            return True,(2,moves*100,(moves+1)*100,100)
        with patch.object(ui,"slide",side_effect=more), self.assertRaises(ui.WebError):
            await ui.scroll(None,lambda:None,view.url,"end")
        self.assertLessEqual(moves,40)

    async def test_same_next_button_advances_only_after_visible_new_page(self):
        button=ui.Control(35,"下一页","","button")
        one=listing("第 1 页，共 3 页","目录",controls=(button,))
        two=listing("第 2 页，共 3 页","报告",controls=(button,))
        three=listing("第 3 页，共 3 页","编号 Q33-7824")
        views=[one,two,three]
        current=0

        async def press(*args,**kwargs):
            nonlocal current
            current+=1

        async def plan(msgs,*args):
            state=json.loads(msgs[-1].content)
            if current==2:
                return '{"action":"answer","quote":"编号 Q33-7824","text":"编号 Q33-7824"}'
            self.assertTrue(any("下一页" in entry for entry in state["入口"]))
            return '{"action":"open","id":1}'

        nav=setup_page(one,provider=NS(query=plan))
        with (patch.object(ui,"observe",side_effect=lambda *a:views[current]),
              patch.object(ui,"activate",side_effect=press) as send,
              patch.object(asyncio,"sleep",new=AsyncMock())):
            state,reply=await nav.run()
        self.assertEqual((state,reply),("done","编号 Q33-7824"))
        self.assertEqual(send.await_count,2)
        # Returning to the same page, re-rendering, or updating the scroll
        # position alone must not make the same action available again.
        revisited=listing(*one.lines,controls=(ui.Control(98,"下一页","","button"),),position=80)
        self.assertFalse(agent._choices(nav.c.page,revisited,nav.t,"",False))

    async def test_scrolling_to_reveal_a_button_does_not_prove_it_acted(self):
        button=ui.Control(7,"查看详情","","button")
        before=listing("首页")
        visible=listing("查看详情",controls=(button,),position=285)
        nav=setup_page(before)
        nav.step=web_intent.Step("activate","查看详情")
        observed=before

        async def reveal(*a,**kw):
            nonlocal observed
            observed=visible
            return button

        with (patch.object(ui,"observe",side_effect=lambda *a:observed),
              patch.object(ui,"seek",side_effect=reveal),
              patch.object(ui,"activate") as send,
              patch.object(asyncio,"sleep",new=AsyncMock())):
            state,reply=await nav.run()
        self.assertEqual(state,"partial",reply)
        self.assertEqual(nav.t.advances,0)
        send.assert_awaited_once()

    async def test_named_item_survives_prompt_budget(self):
        controls=[ui.Control(i,"团队 "+str(i),"https://example.org/"+str(i),"link") for i in range(1,40)]
        controls.append(ui.Control(40,"春雨组","https://example.org/team","link"))
        view=listing("编号 X4-8384",controls=controls)
        request=AsyncMock(return_value='{"action":"answer","text":"编号 X4-8384","quote":"编号 X4-8384"}')
        nav=setup_page(view,"查看「春雨组」的编号",NS(query=request))
        with patch.object(ui,"observe",return_value=view):
            self.assertEqual((await nav.run())[0],"done")
        prompt=json.loads(request.await_args.args[0][-1].content)
        self.assertEqual(prompt["入口"],["1 春雨组"])

    async def test_unsuccessful_implicit_scan_restores_start(self):
        current=90
        async def slide(*a,root,direction=None,offset=None,**kw):
            nonlocal current
            direction=direction or a[3]
            start=current
            current=offset if direction=="restore" else min(300,max(0,current+(75 if direction=="down" else -75)))
            return current!=start,(root,current,300,100)
        view=listing("索引",position=current)
        nav=setup_page(view,"查看「春雨组」的编号")
        with (patch.object(ui,"observe",side_effect=lambda *a:listing("索引",position=current)),
              patch.object(ui,"request",return_value={"found":False}),
              patch.object(ui,"slide",side_effect=slide) as move,
              patch.object(asyncio,"sleep",new=AsyncMock())):
            self.assertTrue(await nav.focus(view))
        self.assertGreater(move.await_count,2)
        self.assertEqual(current,90)

    def test_partial_quote_cannot_turn_a_truncated_identifier_into_evidence(self):
        view=listing("交付编号 Q33-7824")
        for quote in ("交付编号 Q33-78","33-7824","7824"):
            self.assertFalse(agent.proof(view,quote),quote)
        self.assertTrue(agent.proof(view,"Q33-7824"))
