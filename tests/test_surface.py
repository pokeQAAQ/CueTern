"""General panel actions and page hand-off. No external input or network."""
import unittest
import sys
from io import BytesIO
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch

from PIL import Image,ImageDraw
import goal
import guidance as g
import locator
import pilot
import phone
import surface
import web_agent
import web_plan
import web_tasks
from web_session import PageChanged
from test_play_route import DIRECT, PUBLIC, QUERY, TITLE, Session, row, solo_pages


class Surface(unittest.IsolatedAsyncioTestCase):
    def test_spoken_and_typed_rank_refer_to_visible_controls(self):
        row=[NS(x=324,y=68),NS(x=42,y=65),NS(x=177,y=61)]
        for words in ("点第二个详情","点中间那个详情","点击第2个「详情」按钮"):
            spoken=phone.interpret(words)
            self.assertEqual(spoken["action"],"submit")
            p=pilot.parse(spoken["text"])
            self.assertEqual(p.value,"详情")
            self.assertIs(pilot.ordinal_hit(row,p.ordinal),row[2])
        self.assertEqual(pilot.parse("点击「第二个选项」").ordinal,0)
        self.assertEqual(pilot.parse("点击第三关").value,"第三关")
        self.assertIsNone(pilot.ordinal_hit(row[:2],-1))
        self.assertIsNone(pilot.ordinal_hit(row,4))
        self.assertIsNone(pilot.ordinal_hit(row+[NS(x=41,y=165)],2))
        column=[NS(x=p.y,y=p.x) for p in row]
        self.assertEqual(pilot.ordinal_hit(column,3).y,324)
        self.assertEqual(phone.interpret("暂停游戏")["action"],"submit")
        self.assertEqual(phone.interpret("暂停")["action"],"pause")

    def test_preserve_only_the_setting_the_user_named(self):
        for text,state in (("打开行号，去预览","on"),("行号保持原样","on"),
                           ("不要改动行号","off"),("把行号关掉","off"),("选中行号","selected")):
            self.assertTrue(surface.keep_state(text,"行号",state))
            self.assertFalse(surface.keep_state(text,"其他",state))
        for text,state in (("取消勾选行号","on"),("打开行号","off"),("先打开行号再关闭","off"),
                           ("把行号关掉","on"),("点击行号","on"),("打开行号","")):
            self.assertFalse(surface.keep_state(text,"行号",state))

    def test_last_observed_settings_exclude_unrelated_or_ambiguous_items(self):
        item=g.Option("行号","CheckBox",(50,65),7,9,"r1",state="on")
        controls=[item,replace(item,label="自动换行",runtime="r2",state="off"),
                  replace(item,label="折叠",runtime="r3"),replace(item,label="缩进",runtime=None)]
        request="打开行号，自动换行保持原样，再核对缩进"
        self.assertEqual(surface.state_note(request,controls),"行号已开、自动换行已关")
        self.assertEqual(surface.state_note(request,controls+[replace(item,runtime="r4")]),"自动换行已关")

    def test_navigation_and_followup_have_different_completion_conditions(self):
        for s in ("搜索秋风2，打开单人网页直接玩","找一款在线玩，开始游戏就行",
                  "选择可以直接在线玩的浏览器单人入口，进入并开始游玩",
                  "加载完成开始玩吧","搜索云图，开始玩，不用下载"):
            self.assertFalse(surface.after_entry(s),s)
        for s in ("开局后暂停","开始游玩后读出积分","进入游戏，切到普通难度",
                  "开始后走到出口","选择练习模式再开始游戏"):
            self.assertTrue(surface.after_entry(s),s)
        no_tail=web_plan.build("搜索流萤岛2，开始游玩",None,None)
        with_tail=web_plan.build("搜索流萤岛2，开始游玩后暂停",None,None)
        self.assertFalse(surface.after_entry(no_tail.route.steps[-1].value))
        self.assertTrue(surface.after_entry(with_tail.route.steps[-1].value))
        self.assertGreater(len(with_tail.route.labels()),len(no_tail.route.labels()))

    async def test_check_requested_settings_before_start(self):
        s=Session(QUERY,((DIRECT,PUBLIC),),{PUBLIC:solo_pages()},goal="选择轻松难度后开始游戏")
        self.assertIsNone(await s.run())
        self.assertEqual(s.presses,["单人模式"])
        self.assertIn("轻松难度",s.nav.tail)
        self.assertNotIn("playing",s.stages)

    async def test_launch_not_complete_until_the_followup(self):
        s=Session(QUERY,((DIRECT,PUBLIC),),{PUBLIC:solo_pages()},goal="开始游玩后暂停，读出积分")
        self.assertIsNone(await s.run())
        self.assertEqual(s.presses,["单人模式","开始游戏"])
        self.assertIn("暂停，读出积分",s.nav.tail)
        self.assertIn("playing",s.stages)
        current=solo_pages()[-1]
        result=web_agent._outcome(s.nav.goal,False,True,current,s.nav.t,dict(action="finish",quote="第 1 回合"))
        self.assertIsNone(result)

    async def test_unfamiliar_menu_requires_evidence_of_a_solo_page(self):
        scene=row(PUBLIC,TITLE,"单人练习",buttons=("缓慢","普通","迅速"))
        t=web_agent.Trail(advances=2,solo_host=scene.host)
        self.assertTrue(web_agent.solo_surface(scene,t,QUERY))
        for other in (replace(scene,private=True),replace(scene,title="其他游戏"),
                      replace(scene,lines=("请先登录",)),replace(scene,url="https://other.example.org/"),
                      replace(scene,lines=("多人游戏",)),row(PUBLIC,TITLE,"设置",buttons=("购买",))):
            self.assertFalse(web_agent.solo_surface(other,t,QUERY))
        t.solo_host=""
        self.assertFalse(web_agent.solo_surface(scene,t,QUERY))

    async def test_tab_change_between_focus_and_handoff_rejects_old_input(self):
        b=NS(frame=AsyncMock(side_effect=[dict(loaderId="doc",url=PUBLIC),dict(loaderId="changed",url=PUBLIC)]),
             target="t",window=lambda:5,call=AsyncMock(),name="Edge")
        c=NS(document="doc",target="t",page=NS(url=PUBLIC))
        job=NS(web_window=0,web_tail="")
        with patch.object(web_tasks.win32gui,"GetForegroundWindow",return_value=5),self.assertRaises(PageChanged):
            await web_tasks.WebTasks._handoff(NS(browser=b),job,c,lambda:None,"暂停")
        self.assertEqual(job.web_window,0)
        self.assertEqual(job.web_tail,"")

    def test_same_slot_new_label_requires_both_local_proof_and_changed_pixels(self):
        def frame(n):
            out=BytesIO()
            im=Image.new("RGB",(1080,720),"#131920")
            ImageDraw.Draw(im).rectangle((496+31*n,330,518+31*n,384),fill="white")
            im.save(out,format="JPEG")
            return NS(jpeg=out.getvalue())
        def hit(s):
            return locator.Hit(540,360,s,"控件",element=dict(
                name=s,pid=5,runtime="1."+s,enabled=True))
        guard=locator.RepeatGuard()
        for i,label in enumerate(("梅花","松树","竹子")):
            self.assertFalse(guard.stuck(540,360,label,frame(i),5,hit(label)))
            guard.acknowledge()
        # An already consumed target, changed aliases, and changed pixels alone
        # do not enable another click in the same slot.
        self.assertTrue(guard.stuck(540,360,"梅花",frame(0),5,hit("梅花")))
        self.assertTrue(guard.stuck(540,360,"水仙",frame(2),5,hit("水仙")))
        self.assertTrue(guard.stuck(540,360,"松树",frame(3),5))
        self.assertTrue(guard.stuck(540,360,"付款",frame(3),5,hit("付款")))

    def test_detect_bounded_strokes_without_accepting_separators(self):
        for ends,expected in (((0,159),False),((60,100),True),((60,159),False)):
            im=Image.new("RGB",(160,160),"navy")
            pen=ImageDraw.Draw(im)
            for x in (65,85):
                pen.rectangle((x,ends[0],x+10,ends[1]),fill="white")
            for image in (im,im.transpose(Image.Transpose.TRANSPOSE)):
                self.assertEqual(locator._feature(image,80,80),expected)
                self.assertFalse(locator._feature(image,32,32))

    def test_icon_proposal_needs_an_explicit_task_and_matching_crop(self):
        self.assertEqual(g.icon_target("在当前界面点击下一段图标，读出编号"),"下一段图标")
        for s in ("别点停止图标","点击删除图标","点击登录图标","查看暂停图标","点小图标再点大图标"):
            self.assertFalse(g.icon_target(s))
        opt=g.Option("下一段图标","Glyph",(330,610),7,None,None,position=(33,61),screen=(300,460))
        self.assertNotIn("下一段",surface.describe(opt))
        hit=locator.Hit(301,459,opt.label,"局部复核")
        with patch.object(g.win32gui,"GetForegroundWindow",return_value=7):
            self.assertTrue(g.matches(opt,hit,7))
            for changes in ({"x":325},{"label":"上一段图标"},{"method":"本机文字"},{"element":{"name":"其他"}}):
                self.assertFalse(g.matches(opt,replace(hit,**changes),7))
            self.assertFalse(g.matches(opt,hit,6))

    def test_grouped_targets_require_contrast_and_exclude_captioned_controls(self):
        image=Image.new("RGB",(500,220),"white")
        pen=ImageDraw.Draw(image)
        for x in (80,200,320,440):
            pen.rounded_rectangle((x-36,60,x+36,132),radius=8,fill="navy")
            if x!=440:
                pen.polygon([(x-10,85),(x-10,107),(x+10,96)],fill="white")
        with patch.object(sys,"path",sys.path+[str(locator.NATIVE.with_name("ocr"))]):
            rows=[[dict(x=304,y=88,w=32,h=16)]]
            points=surface.grouped_icons(image,rows)
            self.assertEqual(len(points),2)
            for (x,y),wanted in zip(points,(80,200)):
                self.assertLessEqual(max(abs(x-wanted),abs(y-96)),2)
            rows.append([dict(x=184,y=88,w=32,h=16)])
            self.assertFalse(surface.grouped_icons(image,rows))

    def test_visual_hint_needs_bounded_area_and_second_local_read(self):
        img=Image.new("RGB",(360,210),"#f9f9fa")
        word=dict(x=155,y=92,w=50,h=24)
        self.assertFalse(surface.button_like(img,word))
        ImageDraw.Draw(img).rectangle((90,68,270,142),fill="#305288")
        self.assertTrue(surface.button_like(img,word))
        opt=g.Option("开始练习","Caption",(500,500),7,None,None,screen=(180,105))
        hit=NS(element=None,label="开始练习",method="本机文字",x=181,y=109)
        with patch.object(g.win32gui,"GetForegroundWindow",return_value=7):
            self.assertTrue(g.matches(opt,hit,7))
            for changes in ({"x":250},{"method":"局部复核"},{"label":"开始试用"},{"element":{"secure":True}}):
                self.assertFalse(g.matches(opt,NS(**{**vars(hit),**changes}),7))

    def test_state_and_runtime_must_not_change_while_a_choice_is_pending(self):
        el=dict(name="字幕",enabled=True,role="CheckBox",secure=False,pid=2,runtime="1",
                state="off",x=20,y=30,w=74,h=30)
        opt=g.Option("字幕","CheckBox",(57,45),7,2,"1",state="off",screen=(57,45))
        self.assertFalse(locator._same_control(el,dict(el,state="on")))
        with patch.object(g.win32gui,"GetForegroundWindow",return_value=7):
            hit=locator.native_match([el],opt.screen,"字幕")
            self.assertTrue(g.matches(opt,hit,7))
            for change in (dict(state="on"),dict(runtime="2"),dict(x=48)):
                hit=locator.native_match([{**el,**change}],opt.screen,"字幕")
                self.assertFalse(g.matches(opt,hit,7))
        self.assertEqual(surface.state_of({"state":"arbitrary customer text"}),"")
        self.assertNotIn("arbitrary",str(surface.describe(opt)))

    def test_only_an_exact_single_caption_and_position_resolve(self):
        left=g.Option("详情","Button",(220,620),3,6,"R1")
        right=replace(left,point=(810,616),runtime="R2")
        choices={11:left,12:right}
        self.assertEqual(g.caption_pick("详情\nclick 815 611",choices),"pick 12")
        self.assertEqual(g.caption_pick("目标｜详情\npick 11",choices),"pick 11")
        self.assertEqual(g.caption_pick("详情\nclick 512 611",choices),"wait 120\n")
        self.assertEqual(g.caption_pick("详情\npick 99",choices),"wait 120\n")
        self.assertEqual(g.caption_pick("详情\nclick 220 619",{11:left,12:left}),"wait 120\n")
        for raw in ('详情\nclick 210 615\npress return','删除\npick 11','其他\nclick 210 615'):
            self.assertEqual(g.caption_pick(raw,choices),raw)

    def test_generated_restrictions_cannot_replace_a_requested_change(self):
        self.assertFalse(goal.plausible("停止，不执行任何更改","打开行号，自动换行保持原样"))
        self.assertTrue(goal.plausible("仅限查询","只查看当前设置"))
