"""Synthetic read-only receipts, in-memory windows and temporary credentials only."""
import asyncio
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch,AsyncMock,Mock

from PIL import Image,ImageDraw,ImageFont

from dialog import Conversation,Checkpoint,diagnostic
import field_pixels as fs
import field_receipt as receipt
import field_layout as layout
import locator


class Receipts(unittest.IsolatedAsyncioTestCase):
    def test_recent_effect_only_and_explicit_app(self):
        text="打开云舟台给春日小组发个晚安"
        row=dict(working_goal=text,live=True,timestamp=int(time.time()),effect="issued")
        self.assertEqual(receipt.candidate(row,"云舟台"),("春日小组","晚安"))
        for bad in (dict(live=False),dict(effect=""),dict(unverified_input=True),
                    dict(timestamp=row["timestamp"]-3700),dict(timestamp=row["timestamp"]+3),
                    dict(effect_time=row["timestamp"]-3700),
                    dict(working_goal="打开云舟台给春日小组发个文件")):
            self.assertIsNone(receipt.candidate(dict(row,**bad),"云舟台"))
        self.assertIsNone(receipt.candidate(row,"云舟"))
        self.assertIsNone(receipt.candidate(dict(row,effect_app="星舟台"),"云舟台"))
        self.assertFalse(receipt.ASK.fullmatch("查看云舟台上次发送结果并再发一条"))
        self.assertEqual(receipt.ASK.fullmatch("请核对云舟台刚才的发送结果")[1],"云舟台")

    def test_receipt_does_not_replace_goal_timestamp_or_effect(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Checkpoint(Path(tmp)/"receipt.dpapi")
            d=Conversation()
            d.submit(dict(text="打开云舟台给春日小组发个晚安",live=True))
            d.work.effect="issued"
            d.work.effect_app="云舟台"
            d.complete("partial","已触发一次")
            db.write(d)
            before=db.read()
            raw=dict(status="done",body="晚安",target="春日小组",screenshot="PII",history_match=1)
            db.receipt(before,raw)
            after=db.read()
            self.assertEqual(after.pop("receipt"),dict(status="done",history_match=1))
            self.assertEqual(after,before)
            self.assertEqual(Conversation.from_snapshot(before).work.effect_app,"云舟台")
            d.submit(dict(text="打开记事本",live=True))
            db.write(d)
            db.receipt(before,raw)
            self.assertNotIn("receipt",db.read())
            self.assertEqual(diagnostic(dict(raw,history_match="晚安")),dict(status="done"))

    async def test_review_can_be_interrupted_and_does_not_write_a_result(self):
        started=asyncio.Event()
        store=Mock()
        events=[]
        async def inspect(*args):
            started.set()
            await asyncio.Event().wait()
        with patch.object(receipt,"inspect_visible",new=inspect):
            task=asyncio.create_task(receipt.review("云舟台",8,store,0,
                lambda event,uid,**data:events.append((event,uid,data))))
            await asyncio.wait_for(started.wait(),1)
            task.cancel()
            await asyncio.wait_for(task,1)
        self.assertEqual(events[-1][0:2],("end",8))
        self.assertEqual(events[-1][2]["status"],"stopped")
        store.receipt.assert_not_called()

    async def test_no_candidate_no_window_search(self):
        with patch.object(receipt.app_windows,"windows",side_effect=AssertionError("no desktop read")):
            self.assertEqual((await receipt.inspect_visible("云舟台",{},0,{}))[0],"partial")

    async def test_duplicate_visible_clients_never_choose_one(self):
        record=dict(working_goal="打开云舟台给春日小组发个晚安",live=True,
                    timestamp=int(time.time()),effect="issued")
        fake=((0,0),Image.new("RGB",(920,500),"white"))
        with patch.object(receipt.app_windows,"windows",return_value=[23,24]), \
                patch.object(receipt,"sample",return_value=fake):
            status,_=await receipt.inspect_visible("云舟台",record,0,{})
        self.assertEqual(status,"partial")
        with patch.object(receipt.app_windows,"windows",return_value=[24]), \
                patch.object(receipt,"sample",return_value=fake):
            status,_=await receipt.inspect_visible("云舟台",record,0,{},expected_hwnd=23)
        self.assertEqual(status,"partial")

    def scene(self,txt,pt=22,dark=False):
        font=ImageFont.truetype(str(Path(os.environ["WINDIR"])/"Fonts"/"msyh.ttc"),pt)
        ink="#eeeeee" if dark else "#121212"
        bg="#232323" if dark else "#f6f6f6"
        img=Image.new("RGB",(820,340),bg)
        draw=ImageDraw.Draw(img)
        bw=round(font.getlength(txt)+pt*1.95)
        h=round(pt*2.16)
        x=820-round(pt*4.3)-bw
        y=145
        draw.rounded_rectangle((x,y,x+bw,y+h),round(.26*pt),fill="#68b854" if dark else "#95ec69")
        draw.text((x+bw//2,y+h//2),txt,font=font,anchor="mm",fill="#121212")
        draw.text((21,274),txt,font=font,fill=ink)
        return ((0,0),img),layout.Word("",0,0,820,247),layout.Word("",0,260,795,79)

    @unittest.skipUnless((Path(os.environ["WINDIR"])/"Fonts"/"msyh.ttc").is_file(),"Chinese font unavailable")
    async def test_local_ocr_real_pixels_no_desktop(self):
        native=locator.Native()
        try:
            for pt in (16,20,24,30):
                for dark in (False,True):
                    for text in ("你好","晚安","明天见","你好。","你好！","收到","OK"):
                        with self.subTest(pt=pt,dark=dark,text=text):
                            shot,history,editor=self.scene(text,pt,dark)
                            bubble=await receipt.read_bubble(native,shot,history,text,{},lambda e:True)
                            self.assertIsNotNone(bubble)
                            span=layout.literal_box(shot,editor,text)
                            self.assertIsNotNone(span)
                            region=layout.padded(shot,span,max(6,round(span.h*.44)))
                            label=await fs.read_literal(native,shot,region,span,text)
                            self.assertIsNotNone(label)
        finally:
            await native.close()

    async def test_wrong_bubble_side_failure_and_partial_text(self):
        img=Image.new("RGB",(680,260),"white")
        drawing=ImageDraw.Draw(img)
        history=layout.Word("",0,0,*img.size)
        drawing.rounded_rectangle((32,28,130,77),6,fill="#95ec69")
        shot=((0,0),img)
        self.assertFalse(receipt.outgoing(shot,history))
        drawing.rounded_rectangle((502,158,601,211),6,fill="#95ec69")
        drawing.rectangle((530,172,571,192),fill="black")
        line=layout.Word("晚安",530,172,42,21)
        first=shot[0],img.copy()
        with patch.object(fs,"small_text",new=AsyncMock(return_value=[line])), \
                patch.object(fs,"scan",new=AsyncMock(return_value=[line])):
            async def read():
                return await receipt.read_bubble(None,shot,history,"晚安",{},lambda el:True)
            match=await read()
            self.assertIsNotNone(match)
            drawing.rectangle((577,172,585,192),fill="black")
            self.assertIsNone(await read())
            self.assertFalse(receipt.stable(first,shot,history,match))
            drawing.rectangle((577,172,585,192),fill="#95ec69")
            drawing.ellipse((478,174,494,190),fill="#ff3333")
            self.assertIsNone(await read())
            self.assertFalse(receipt.stable(first,shot,history,match))
