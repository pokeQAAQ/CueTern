"""Picture-only synthetic client. No real accounts, network or desktop input."""
import asyncio
from itertools import product
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch,AsyncMock
from PIL import Image,ImageDraw,ImageFont
import field_pixels as fs
import field_layout as layout
from field_layout import Word
import locator
import phone
import test_pipeline as harness
from test_targeting import WIN,field
import worker as w


class Geometry(unittest.TestCase):
    def test_retaining_one_fresh_frame_is_not_progress(self):
        gate=w.field_path.FieldFrames()
        still=Image.new("RGB",(480,320),"white")
        self.assertEqual(gate.check(still,0)[:2],(True,True))
        self.assertEqual(gate.check(still,.25)[:2],(False,False))
        gate.request(.40)
        self.assertEqual(gate.check(still,.35)[:2],(False,False))
        self.assertEqual(gate.check(still,.50)[:2],(True,False))
        self.assertEqual(gate.check(still,.75)[:2],(False,False))

    def test_ocr_centers_use_original_line_after_deskew(self):
        rows=[[dict(label="春",x=38,y=70,w=28,h=28,lx=38,ly=56,rx=66,ry=57),
               dict(label="日",x=68,y=71,w=22,h=28,lx=68,ly=57,rx=90,ry=58)]]
        hit=next(fs.words(rows,(312,11),2))
        self.assertEqual((hit.name,hit.point),("春日",(344,39)))

    def test_only_recent_interrupted_body_can_require_readback(self):
        text="打开云舟台给春日小组发个晚安"
        stamp=int(time.time())-65
        last=dict(phase="body",editor_blank=1,title_read=1,pending=1,issue_count=2)
        s=dict(working_goal=text,requests=[text],status="error",live=True,timestamp=stamp,
               unverified_input=True,diagnostics=[last])
        check=w.field_action.check_interrupted
        self.assertEqual(check(s,text),stamp)
        for change in (dict(status="stopped"),dict(effect="issued"),dict(effect="observed"),
                       dict(live=False),dict(timestamp=stamp-1500),dict(diagnostics=[])):
            self.assertFalse(check(dict(s,**change),text))
        self.assertFalse(check(s,text+"好"))
    def test_caret_diff_filters_typing_animations_and_paint(self):
        empty=Image.new("RGB",(320,110),"white")
        lit=empty.copy()
        ImageDraw.Draw(lit).rectangle((12,8,13,30),fill="black")
        self.assertEqual(fs.blink(empty,lit),(12,19))
        self.assertEqual(fs.blink(lit,empty),(12,19))
        self.assertTrue(fs.clean_box(lit))
        ImageDraw.Draw(lit).rectangle((54,10,62,28),fill="black")
        self.assertFalse(fs.blink(empty,lit))
        self.assertFalse(fs.clean_box(lit))

    def test_one_listing_not_search_echo_or_message_history(self):
        target="故乡小组"
        echo=Word(target,31,31,93,22)
        first=Word(target,99,163,93,22)
        second=Word(target,99,241,93,22)
        rows=[echo,Word("联系人",26,102,80,19),first,Word("聊天记录",26,285,75,19),
              Word(target,99,320,93,22)]
        marks=[Word("",23,y,52,52) for y in (145,223,308)]
        pane=Word("",0,0,360,560)
        hits=fs.result_rows(target,rows,pane,marks)
        self.assertEqual(hits,[first])
        self.assertFalse(fs.competing(rows,[echo,first],hits,marks))
        rows.append(second)
        self.assertTrue(fs.competing(rows,[echo,first,second],hits,marks))
        self.assertEqual(len(fs.result_rows(target,rows,pane,marks)),2)
        self.assertFalse(fs.result_rows(target+"乙",rows,pane,marks))

    def test_projection_requires_empty_editor_and_a_real_button(self):
        for ink,bg in (("#202123","white"),("#eeeeee","#171717")):
            img=Image.new("RGB",(1200,700),bg)
            draw=ImageDraw.Draw(img)
            for x in (341,392,433,488):
                draw.ellipse((x,453,x+22,475),outline=ink,width=2)
            draw.rounded_rectangle((1055,624,1170,664),6,outline=ink,width=2)
            header=Word("名称",341,33,50,25)
            send=Word("发送",1092,635,42,20)
            data={}
            shot=((0,0),img)
            editor,history=layout.composer(shot,header,send,data)
            self.assertLess(history.y+history.h,editor.y)
            self.assertTrue(fs.clean_box(fs.crop(shot,editor)))
            self.assertTrue(layout.button_boundary(shot,send))
            self.assertFalse(layout.button_boundary(shot,header))
            draw.rectangle((355,511,395,531),fill=ink)
            self.assertFalse(fs.clean_box(fs.crop(shot,editor)))
            self.assertTrue(layout.literal_box(shot,editor,"晚安"))
            self.assertEqual(layout.literal_box(shot,editor,"晚安",False),
                             layout.literal_box(shot,editor,"晚安",None))
            draw.rectangle((422,552,499,572),fill=ink)
            self.assertFalse(layout.literal_box(shot,editor,"晚安"))

    def test_no_editor_from_just_a_title_and_submit_word(self):
        shot=((0,0),Image.new("RGB",(1200,700),"white"))
        self.assertIsNone(layout.composer(shot,Word("名称",341,33,50,25),Word("发送",1092,635,42,20),{}))

    def test_placeholder_requires_leading_caret_and_clear_run(self):
        img=Image.new("RGB",(230,40),"white")
        rect=Word("",0,0,230,40)
        hint=[Word("搜索",32,9,43,22)]
        self.assertTrue(fs.placeholder(rect,img,(31,20),hint))
        self.assertFalse(fs.placeholder(rect,img,(120,20),hint))
        self.assertFalse(fs.placeholder(rect,img,(31,20),[]))
        ImageDraw.Draw(img).rectangle((85,10,124,30),"black")
        self.assertFalse(fs.placeholder(rect,img,(31,20),hint))


class NameColumns(unittest.IsolatedAsyncioTestCase):
    """Only pixels from generated columns reach the local OCR helper."""
    @unittest.skipUnless((Path(os.environ["WINDIR"])/"Fonts"/"msyh.ttc").is_file(),"Chinese font unavailable")
    async def test_short_names_and_suffixes_in_two_themes(self):
        native=locator.Native()
        self.addAsyncCleanup(native.close)
        for scale,dark,target,duplicate in product(
                (.8,1,1.25,1.5),(False,True),("小秋","晨星","春日小组","星河读书群"),(False,True)):
            with self.subTest(scale=scale,dark=dark,target=target,duplicate=duplicate):
                def px(a):
                    return round(a*scale)
                fg,bg=("#f1f3f7","#212326") if dark else ("#151515","#f9f9f9")
                img=Image.new("RGB",(px(340),px(270)),bg)
                d=ImageDraw.Draw(img)
                font=ImageFont.truetype(str(Path(os.environ["WINDIR"])/"Fonts"/"msyh.ttc"),px(21))
                d.text((px(30),px(18)),"联系人",font=font,anchor="lt",fill=fg)
                for k,ink in enumerate(("#256adc","#459752")):
                    y=56+91*k
                    d.rounded_rectangle((px(43),px(y),px(92),px(y+49)),radius=px(7),fill=ink)
                    name=target if duplicate or k else target+"长"
                    d.text((px(109),px(y+12)),name,font=font,anchor="lt",fill=fg)
                pane=Word("",0,0,*img.size)
                rows,marks,unknown=await fs.review_rows(native,((0,0),img),pane,target,lambda:True,{})
                hits=fs.result_rows(target,rows,pane,marks)
                self.assertEqual(len(hits),2 if duplicate else 1)
                self.assertGreater(hits[-1].y,px(140))
                self.assertFalse(unknown or fs.unresolved(rows,fs.exact(rows,target),hits,marks))


class PaintedApp(unittest.IsolatedAsyncioTestCase):
    ui=harness.Pipeline.ui

    async def asyncSetUp(self):
        self.font=None
        self.readers=locator.Native.ask,locator.local_read,fs.small_text,fs.scan
        await harness.Pipeline.asyncSetUp(self)
        self.mentioned.return_value="云舟台"
        self.enterContext(patch.object(w.app_windows,"ensure",new=AsyncMock(return_value=WIN)))
        self.enterContext(patch.object(w.app_windows,"matches",return_value=True))
        self.enterContext(patch("field_action.root_at",return_value=WIN))
        self.enterContext(patch.object(fs.win32process,"GetWindowThreadProcessId",return_value=(1,84)))
        self.enterContext(patch.object(w,"make_backend",return_value=harness.NS(
            name="painted",grab=lambda *a:self.paint())))
        async def empty(native,r):
            native.available=True
            return []
        self.enterContext(patch.object(locator.Native,"ask",new=empty))
        self.enterContext(patch.object(fs,"focus",side_effect=self.focus))
        self.enterContext(patch.object(fs,"scan",side_effect=self.read))
        self.enterContext(patch.object(fs,"small_text",side_effect=self.read))
        self.presses=[]
        self.query=""
        self.other=[]
        self.active=False
        self.editor=False
        self.draft=""
        self.pressed=0
        self.delivered=False
        self.drop=False
        self.dupe=False
        self.second_icon=False
        self.echoes=False
        self.icon="#256adc"
        self.target="春日小组"
        self.typed=False
        self.mismatch=False
        self.old=False
        self.no_caret=False
        self.recognize=False
        self.popup=False
        self.foreign=False
        self.ring=False
        self.after_move=False
        self.failed=False
        self.blinking=False
        self.enterContext(patch.object(fs,"focus_window",return_value=WIN))
        self.writes=[]
        self.editor_clicks=0
        # A suggestion window owned by the synthetic client obscures the
        # lower-left of the field. Its center is never a click target.
        overlay=WIN+1000
        rect=w.win32gui.GetWindowRect.side_effect
        self.enterContext(patch.object(w.win32gui,"GetWindowRect",side_effect=lambda hwnd:
            (344,537,490,606) if hwnd==overlay else rect(hwnd)))
        self.enterContext(patch.object(w.win32gui,"IsWindowVisible",return_value=True))
        self.enterContext(patch.object(w.win32gui,"GetAncestor",side_effect=lambda *args:
            0 if self.foreign else WIN))
        self.enterContext(patch.object(w.win32gui,"GetWindow",side_effect=lambda *args:
            0 if self.foreign else WIN))
        self.enterContext(patch.object(w.win32gui,"GetCursorPos",return_value=(1114,647)))
        self.enterContext(patch.object(locator,"root_at",side_effect=lambda p:
            overlay if self.popup and self.draft and 344<=p[0]<490 and 537<=p[1]<606 else WIN))
        self.request="打开云舟台给春日小组发个晚安"
        post=self.dry.post
        def input_event(e):
            if e.kind=="mouse_down":
                self.presses.append((e.x,e.y))
                if e.y<82 and e.x<300:
                    pass
                elif e.y<(280 if self.second_icon else 210) and e.x<290 and self.query==self.target:
                    self.active=True
                elif e.x>=326 and 480<e.y<619 and self.active:
                    self.editor_clicks+=1
                    if self.draft:
                        self.popup=False
                    self.editor=True
                elif e.x>=1050 and 622<e.y<668 and (self.editor or self.recognize) and self.draft=="晚安":
                    self.pressed+=1
                    if not self.drop:
                        self.draft=""
                        self.delivered=True
                else:
                    self.other.append(e.kind)
            elif e.kind=="unicode":
                if self.editor:
                    self.draft+=e.text
                    self.writes.append(e.text)
                elif len(self.presses)==1:
                    self.query+=e.text
                else:
                    self.other.append(e.kind)
            elif self.delivered and e.kind in {"mouse_move","move"} and e.y<430:
                self.ring=False
                self.after_move=True
            elif e.kind not in {"mouse_move","move","mouse_up"}:
                self.other.append(e.kind)
            post(e)
        self.dry.post=input_event

    def focus(self,hwnd,box):
        if self.no_caret:
            return False,False
        if self.blinking and self.editor:
            return True,None
        return True,(box.x+19,box.y+16)

    def paint(self):
        img=Image.new("RGB",(1200,700),"#f9f9f9")
        d=ImageDraw.Draw(img)
        d.rounded_rectangle((25,23,280,63),6,fill="#dddddd",outline="#c6c6c6")
        if not self.presses or self.query:
            d.rectangle((61,33,110,53),fill="#999999")
        if self.query and not self.active:
            d.rectangle((49,122,98,171),fill=self.icon)
            d.rectangle((115,134,188,154),fill="#444444")
            if self.second_icon:
                d.rectangle((49,213,98,262),fill="#345fed")
                d.rectangle((115,225,188,245),fill="#444444")
        if self.active:
            d.rectangle((341,33,425,55),fill="#202123")
            for x in (341,392,433,488):
                d.ellipse((x,453,x+22,475),outline="black",width=2)
        d.rounded_rectangle((1055,624,1170,664),6,outline="#222222",width=2)
        if self.draft or self.old:
            d.rectangle((351,501,392,521),fill="#202123")
        elif self.blinking and self.editor and not self.delivered and int(time.monotonic()*4)%2:
            d.rectangle((346,490,347,510),fill="#202123")
        if self.draft and self.popup:
            d.rectangle((344,537,489,605),fill="#999999")
        if self.delivered:
            d.rounded_rectangle((971,344,1060,396),8,fill="#95ec69")
            d.rectangle((995,360,1036,380),fill="#202123")
            if self.failed:
                d.ellipse((944,360,964,380),fill="#ff3344")
            if self.ring:
                d.ellipse((1064,597,1164,697),fill="#fc9933")
        if self.font:
            self.draw_labels(img)
        return img

    def draw_labels(self,img):
        d=ImageDraw.Draw(img)
        def label(x,y,value,bg="#f9f9f9",width=100):
            d.rectangle((x-3,y-5,x+width,y+25),fill=bg)
            d.text((x,y),value,font=self.font,anchor="lt",fill="#151515")
        if not self.presses or self.query:
            label(60,33,self.query or "搜索","#dddddd")
        if self.query and not self.active:
            label(36,84,"联系人")
            label(115,134,self.target)
            if self.second_icon:
                label(115,225,self.target)
        if self.active:
            label(341,33,self.target)
        label(1092,635,"发送",width=52)
        if self.draft:
            label(351,501,self.draft)
        if self.delivered:
            label(995,360,"晚安","#95ec69",50)

    def real_ocr(self):
        """Only 'ocr' calls reach Locate. All input stays in this process."""
        if not (Path(os.environ["WINDIR"])/"Fonts"/"msyh.ttc").is_file():
            self.skipTest("Chinese font unavailable")
        self.font=ImageFont.truetype(str(Path(os.environ["WINDIR"])/"Fonts"/"msyh.ttc"),21)
        self.samples=0
        ask,read,small,scan=self.readers
        async def sandbox(native,r):
            if r["op"]=="ocr":
                self.samples+=1
                return await ask(native,r)
            native.available=True
            return []
        self.enterContext(patch.object(locator.Native,"ask",new=sandbox))
        self.enterContext(patch.object(locator,"local_read",new=read))
        self.enterContext(patch.object(fs,"small_text",new=small))
        self.enterContext(patch.object(fs,"scan",new=scan))

    async def test_visible_pixels_to_worker_with_real_ocr(self):
        self.real_ocr()
        self.blinking=self.popup=self.ring=True
        j=await self.run_case()
        self.assertGreater(self.samples,0)
        self.assertEqual((j.dialog.status,j.dialog.work.effect,self.pressed,self.draft),
                         ("done","observed",1,""),(j.decisions,self.records[-3:]))
        self.assertEqual("".join(self.writes),"晚安")
        for name in ("query_read","title_read","body_read","history_match","draft_cleared"):
            self.assertEqual(j.decisions[name],1)

    async def test_same_name_spoken_reply_with_real_ocr(self):
        self.real_ocr()
        self.second_icon=True
        j=await self.answer("第二个")
        self.assertGreater(self.samples,0)
        self.assertEqual((j.dialog.status,self.pressed,self.query),("done",1,"春日小组"),
                         (j.blocker,j.decisions,self.presses))
        self.assertGreater(self.presses[1][1],210)
        self.assertEqual("".join(self.writes),"晚安")
        for flag in ("choice_applied","query_check","body_read","history_match","draft_cleared"):
            self.assertEqual(j.decisions[flag],1)

    async def test_two_character_names_and_typed_reply_with_real_ocr(self):
        # At this scale a whole-column OCR pass may combine the first icon
        # and name into a single unreadable glyph. Check both physical rows.
        self.real_ocr()
        self.typed=self.second_icon=True
        self.target="小秋"
        self.request="在云舟台给小秋发一个晚安"
        j=await self.run_case()
        self.assertEqual((j.dialog.status,len(j.options),j.decisions.get("result_hits")),("asked",2,2),j.decisions)
        self.assertFalse(self.pressed or self.writes or j.spoken)
        j=await self.run_case("随便选一个",j.dialog)
        self.assertEqual((j.dialog.status,self.query,self.pressed),("done",self.target,1),j.decisions)
        self.assertLess(self.presses[1][1],200)
        self.assertEqual(j.decisions.get("choice_applied"),1)
        self.assertEqual("".join(self.writes),"晚安")

    async def test_cropped_name_must_be_complete_and_beside_its_own_icon(self):
        self.second_icon=True
        self.query=self.target
        pane=Word("",8,70,330,480)
        shot=((0,0),self.paint())
        marks=fs.profile_marks(shot,pane)
        rows=[Word(self.target,115,225,74,21)]
        other=Word("春日小组长",115,134,96,21)
        match=Word(self.target,115,134,74,21)
        cases=[([match],1,0),([other],0,0),([],0,1),(rows,0,1),([Word(self.target,267,134,74,21)],0,1)]
        for local,n,unknown in cases:
            with self.subTest(local=local),patch.object(fs,"small_text",new=AsyncMock(return_value=local)):
                extra,calls,unread=await fs.read_unmatched(None,shot,pane,self.target,rows,marks,lambda:True)
                self.assertEqual((len(extra),calls,unread),(n,1,unknown))

    async def read(self,native,shot,box,hint,**kw):
        if hint=="搜索":
            return [Word("搜索",60,33,44,21)] if box.x<40 and box.y<65 else []
        if hint==self.target:
            if self.active:
                return [Word("另一个人" if self.mismatch else hint,341,33,85,23)]
            if not self.query:
                return []
            if box.y<70 and box.x<300 and box.h<100:
                return [Word(self.query,61,33,84,21)]
            row=Word(hint,115,134,74,21)
            if self.echoes:
                return [Word(hint,45,70,74,18),Word("联系人（1）",36,96,89,18),row,
                        Word("搜一搜",35,205,69,20),Word(hint,115,205,74,21),
                        Word("聊天记录",36,252,88,19),Word(hint,115,302,74,21)]
            return [Word("联系人",36,80,71,19),row]+(
                [Word(hint,115,225,74,21)] if self.dupe or self.second_icon else [])
        if hint=="发送":
            return [Word("发送",1092,635,42,20)]
        if hint=="晚安" and self.draft and box.x<400:
            return [Word(hint,351,501,42,21)]
        if hint=="晚安" and self.delivered:
            return [Word(hint,995,360,42,21)]
        return []

    async def run_case(self,text=None,dialog=None):
        if self.typed:
            dialog=dialog or w.Conversation()
            msg=dict(id=len(dialog.requests)+1,call=0,live=True,spoken=False,text=text or self.request)
            dialog.submit(msg)
            j=w.Job(msg,dialog,harness.NS(panel=999,fixture=False,store=None))
        else:
            j=harness.make_job(text or self.request,dialog)
        j.bridge=None
        if self.recognize:
            j.dialog.draft_origin=int(time.time())-90
        j.task=asyncio.create_task(j.work())
        await asyncio.wait_for(j.finish(),65 if self.font else 40)
        self.assertFalse({"confirm","dismiss"}.intersection(key for key,_ in self.records))
        self.assertFalse(self.provider.calls or self.other)
        return j

    async def test_full_local_flow_once(self):
        j=await self.run_case()
        self.assertEqual((j.dialog.status,j.dialog.work.effect,self.pressed,self.draft),
                         ("done","observed",1,""),(self.presses,j.decisions,self.records[-4:]))

    async def test_one_turn_letter_obscured_by_popup_and_send_feedback(self):
        self.popup=self.ring=True
        j=await self.run_case()
        self.assertEqual((j.dialog.status,j.dialog.work.effect,self.pressed,self.draft),
                         ("done","observed",1,""),(self.presses,j.decisions,self.records[-5:]))
        self.assertEqual(("".join(self.writes),self.editor_clicks,self.after_move),("晚安",2,True))
        self.assertIsNone(j.dialog.work.pending_write)
        for key in ("linked_popup","draft_reused","history_match","draft_cleared"):
            self.assertEqual(j.decisions.get(key),1)
        v=j.field_path.visual
        self.assertTrue(all(e is None for e in (v.ticket,v.title_pixels,v.initial_history,v.clean,v.draft)))

    async def test_non_native_caret_keeps_single_insert(self):
        self.blinking=self.popup=self.ring=True
        j=await self.run_case()
        self.assertEqual((j.dialog.status,j.dialog.work.effect,self.pressed,j.decisions.get("blink")),
                         ("done","observed",1,1),(j.decisions,self.records[-4:]))
        self.assertEqual("".join(self.writes),"晚安")

    async def test_unrelated_window_never_clicked_to_recover(self):
        self.popup=self.foreign=True
        j=await self.run_case()
        self.assertEqual((self.pressed,self.draft,self.editor_clicks),(0,"晚安",1))
        self.assertTrue(j.dialog.work.pending_write)
        self.assertFalse(j.dialog.work.effect)

    async def test_failure_marker_does_not_count_as_success(self):
        self.failed=True
        j=await self.run_case()
        self.assertEqual((j.dialog.status,j.dialog.work.effect,self.pressed),("partial","issued",1))

    async def test_changed_heading_never_types(self):
        self.mismatch=True
        j=await self.run_case()
        self.assertEqual((j.blocker,self.pressed,self.draft),("target_header",0,""))

    async def test_ambiguous_peer_never_types_body(self):
        self.dupe=True
        j=await self.run_case()
        self.assertEqual((j.blocker,self.pressed,self.draft),("duplicate_target",0,""))

    async def test_echo_suggestion_and_history_do_not_require_selection(self):
        self.echoes=True
        j=await self.run_case()
        self.assertEqual((j.dialog.status,self.pressed),("done",1),(j.blocker,j.decisions))
        self.assertEqual([j.decisions[n] for n in ("exact_rows","result_hits","ignored_rows")],[4,1,3])

    async def answer(self,text):
        j=await self.run_case()
        self.assertEqual((j.dialog.status,self.pressed,self.draft,len(self.presses)),("asked",0,"",1))
        reply=phone.interpret(w.speech_names(text),options=j.options,answering=True)
        self.assertEqual(reply["action"],"submit",reply)
        return await self.run_case(reply["text"],j.dialog)

    async def test_spoken_delegation_rechecks_only_verified_row(self):
        self.dupe=True
        j=await self.answer("随便选一个")
        self.assertEqual((j.dialog.status,self.pressed,self.query),("done",1,"春日小组"),
                         (self.presses,j.decisions,j.blocker))
        self.assertEqual(j.decisions["choice_applied"],1)
        self.assertEqual("".join(self.writes),"晚安")

    async def test_spoken_ordinal_uses_second_physical_row(self):
        self.second_icon=True
        j=await self.answer("第二个")
        self.assertEqual((j.dialog.status,self.pressed),("done",1),(self.presses,j.decisions,j.blocker))
        self.assertLess(210,self.presses[1][1])

    async def test_replaced_avatar_invalidates_offer_without_another_click(self):
        self.second_icon=True
        j=await self.run_case()
        self.assertEqual(j.dialog.status,"asked")
        self.icon="#267e43"
        j=await self.run_case("第一个",j.dialog)
        self.assertEqual((j.blocker,self.pressed,len(self.presses)),("result_changed",0,1),j.decisions)

    def hybrid(self,mode):
        edit=dict(field(25,23,name="搜索",aid="SearchBox"),w=255,h=40,pid=84,runtime="1.9",searchRole=True)
        row=dict(field(38,121,role="ListItem",name="春日小组",aid="row"),w=216,h=48,pid=84,runtime="1.7")
        async def partial(native,r):
            native.available=True
            current=dict(edit,runtime="1.11") if mode=="rebound" and self.presses else edit
            controls=[current]
            if mode=="composer" and self.query and not self.active:
                controls.append(row)
            op=r["op"]
            if op=="find":
                return [el for el in controls if (el["role"]=="Edit" if r["edit"] else el["name"] in r["names"])]
            if op=="point":
                return [el for el in controls if locator._at_point(el,(r["x"],r["y"]))]
            if op=="focus" and self.presses and not self.active:
                if mode=="changed":
                    return [dict(edit,runtime="1.10",secure=True)]
                return [] if mode=="focus" else [current]
            if op=="fieldFocus" and mode in {"results","composer"} and not self.active:
                return [dict(runtime="1.9",pid=84,token="a"*32)]
            if op=="sameField" and not self.active:
                return [r["expected"]==self.query]
            return []
        self.enterContext(patch.object(locator.Native,"ask",new=partial))

    async def check_hybrid(self,mode,stage):
        self.hybrid(mode)
        j=await self.run_case()
        self.assertEqual((j.dialog.status,self.pressed,self.query),("done",1,"春日小组"),
                         (j.decisions,j.blocker,self.presses,self.records[-2:]))
        self.assertEqual(j.decisions["visual_handoff"],stage)
        self.assertEqual("".join(self.writes),"晚安")
        self.assertEqual(sum(x<300 and y<82 for x,y in self.presses),1)
        self.assertEqual(j.decisions["missing_labels"],0)

    async def test_native_search_but_no_exposed_focus(self):
        await self.check_hybrid("focus",1)

    async def test_native_search_without_value_provider(self):
        await self.check_hybrid("value",1)

    async def test_focused_search_child_replaced_in_place(self):
        await self.check_hybrid("rebound",1)

    async def test_native_search_then_painted_results(self):
        await self.check_hybrid("results",2)

    async def test_native_result_then_painted_composer(self):
        await self.check_hybrid("composer",3)

    async def test_changed_row_before_posting_is_located_again_only_once(self):
        probe=locator.Locator.refine
        count=0
        async def invalidate(instance,frame,cmd,label):
            nonlocal count
            if label=="春日小组":
                count+=1
                if count==1:
                    raise locator.Changed("重绘")
            return await probe(instance,frame,cmd,label)
        self.enterContext(patch.object(locator.Locator,"refine",new=invalidate))
        self.hybrid("composer")
        j=await self.run_case()
        self.assertEqual((j.dialog.status,j.decisions.get("unposted_refresh"),count),("done",1,2),
                         (j.blocker,j.decisions,self.presses))
        self.assertEqual((self.pressed,self.query,"".join(self.writes)),(1,"春日小组","晚安"))
        self.assertEqual(len(self.presses),4)

    async def test_changed_focus_cannot_use_native_search_location(self):
        self.hybrid("changed")
        j=await self.run_case()
        self.assertEqual((j.blocker,self.pressed,self.query),("field_changed",0,""))

    async def test_cancel_option_is_not_a_row(self):
        self.dupe=True
        j=await self.answer("第二个")
        self.assertEqual((j.dialog.status,self.pressed,len(self.presses)),("stopped",0,1))

    async def test_interruption_rechecks_exact_existing_body_without_typing(self):
        self.draft="晚安"
        self.recognize=True
        j=await self.run_case()
        self.assertEqual((j.dialog.status,j.dialog.work.effect,self.pressed,self.editor),
                         ("done","observed",1,False),(j.decisions,self.records[-3:]))
        self.assertEqual(j.decisions["issue_count"],1)
        self.assertEqual(j.decisions["draft_reused"],1)

    async def test_existing_draft_never_overwritten(self):
        self.old=True
        j=await self.run_case()
        self.assertEqual((j.blocker,self.pressed,self.draft),("draft_present",0,""))

    async def test_unverified_input_caret(self):
        self.no_caret=True
        j=await self.run_case()
        self.assertEqual((j.blocker,self.pressed,self.query),("field_changed",0,""))

    async def test_button_without_new_content_is_unverified(self):
        self.drop=True
        j=await self.run_case()
        self.assertEqual((j.dialog.status,j.dialog.work.effect,self.pressed),("partial","issued",1))
