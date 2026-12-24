"""Offline regression checks: isolated images, no keyboard posts and no network."""
import asyncio
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
import tempfile
import time
import unittest
from unittest.mock import patch
import sys
import math
import struct
from PIL import Image
from freefall.act.mapping import Mapping
from freefall.capture.gate import encode_jpeg
from freefall.commands import grid_to_px
from freefall.providers.base import StreamTiming
from freefall.safety import KillSwitch
from freefall.types import DisplayGeometry,Frame,Message
from dialog import Checkpoint,Conversation
from economy import Meter,Planner
from locator import (Uncertain,RepeatGuard,ocr_match,native_match,substantially_changed,
                     map_crop,Locator,local_read)
from speech import Listen,collect,dictate

with redirect_stdout(sys.stdout):
    from bench_screen import run,Wizard


def screen(gray=208):
    return Frame(encode_jpeg(Image.new("RGB",(320,240),(gray,)*3)),320,240,0)


class Continuity(unittest.TestCase):
    def test_encrypted_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"mock.dpapi"
            db=Checkpoint(path)
            d=Conversation()
            d.submit(dict(text="准备报告，然后打开草稿",live=True))
            d.plan.update("计划｜选择报告｜打开草稿")
            d.plan.update("完成｜1｜看到列表")
            d.complete("asked","哪个版本？｜甲｜乙")
            d.meter.count(StreamTiming(input_tokens=800, output_tokens=12),False)
            db.write(d)
            self.assertNotIn("准备报告".encode(),path.read_bytes())
            snapshot=db.read()
            b=Conversation.from_snapshot(snapshot)
            self.assertTrue(b.restored)
            self.assertEqual(b.meter.used,812)
            self.assertEqual(b.plan.done,1)
            b.submit(dict(text="乙",live=True))
            for word in ["准备报告","版本","乙","重启"]:
                self.assertIn(word,b.prompt())
            with patch("dialog.time.time",return_value=time.time()+8*86400):
                self.assertIsNone(db.read())
                self.assertFalse(path.exists())

    def test_no_preview_actions_as_facts(self):
        d=Conversation()
        d.submit(dict(text="先检查目标"))
        d.remember(SimpleNamespace(confirmed=['click 80 20 (ok, simulated)','type "testword" (ok, simulated)']))
        d.plan.update("计划｜预演｜结果")
        self.assertNotIn("testword",str(d.snapshot()))
        d.complete("done","演示标记")
        d.submit(dict(text="",live=True))
        self.assertNotIn("演示标记",d.prompt())
        self.assertNotIn("simulated",d.prompt())
        self.assertFalse(d.plan.steps)
        self.assertIn("先检查目标",d.prompt())

    def test_updates_preserve_latest_and_goal(self):
        d=Conversation()
        d.submit(dict(text="先看目录，然后读取蓝色封面"))
        self.assertTrue(d.long)
        for i in range(26):
            d.submit(dict(text="调整"+str(i)))
        self.assertIn("先看目录",d.prompt())
        self.assertIn("调整25",d.prompt())
        self.assertNotIn("调整10",d.prompt())
        self.assertLessEqual(len(d.requests),12)

    def test_pending_steps(self):
        d=Conversation()
        self.assertTrue(d.plan.update("计划｜打开｜导出｜检查"))
        self.assertFalse(d.plan.update("完成｜3"))
        d.plan.update("完成｜1｜已打开")
        d.plan.update("调整计划｜打开｜只读预览")
        self.assertEqual(d.plan.done,1)
        d.plan.update("调整计划｜换目录｜查看")
        self.assertEqual(d.plan.done,0)

    def test_screen_changes_do_not_count_as_loops(self):
        guard=RepeatGuard()
        for i in range(10):
            self.assertFalse(guard.stuck(100,50,"下一步",screen(i*16)))
        self.assertFalse(guard.stuck(102,50,"下一步",screen(144)))
        self.assertTrue(guard.stuck(101,51,"下一步",screen(144)))

    def test_near_labels_must_not_match(self):
        words=[[dict(label="不",x=0,y=1,w=22,h=23),dict(label="保",x=22,y=1,w=22,h=23),
                dict(label="存",x=44,y=1,w=22,h=23)]]
        self.assertIsNone(ocr_match(words,"保存",(0,0),(36,12)))
        self.assertEqual(ocr_match(words,"不保存",(0,0),(36,12)).x,33)
        self.assertRaises(Uncertain,ocr_match,words+words,"不保存",(0,0),(36,12))

    def test_desktop_icon_under_caption(self):
        words=[[dict(label="FGO",x=115,y=144,w=54,h=19)]]
        h=ocr_match(words,"FGO 图标",(0,0),(142,94))
        self.assertEqual((h.x,h.y),(142,94))
        self.assertIsNone(ocr_match(words,"FGO 2",(0,0),(142,94)))

    def test_uia_clips_and_secure_fields(self):
        el=dict(x=40,y=60,w=110,h=40,enabled=True,secure=False,role="Button",name="只读预览")
        h=native_match([el],(60,70),"只读预览")
        self.assertEqual((h.x,h.y),(95,80))
        self.assertIsNone(native_match([el],(38,70),"只读预览"))
        self.assertIsNone(native_match([el],(60,70),"预览"))
        self.assertRaises(Uncertain,native_match,[dict(el,secure=True)],(56,70),"只读预览")

    def test_multi_dpi_and_screen_origins(self):
        for width,height in [(1280,720),(1920,1080),(2560,1440),(3840,2160),(1080,1920),(3440,1440)]:
            for origin in [(-width,305),(0,-height),(0,0)]:
                for cap in (960,1280,1600):
                    scale=min(1,cap/max(width,height))
                    w,h=round(width*scale),round(height*scale)
                    m=Mapping(w,h,*origin,width,height)
                    for u,v in [(0,0),(620,300),(500,500),(999,999),(150,1)]:
                        xy=grid_to_px(u,w),grid_to_px(v,h)
                        self.assertEqual(m.to_shot(*m.to_global(*xy)),xy)

    def test_crop_disagreement_is_rejected(self):
        crop=Image.new("RGB",(400,200),"white")
        self.assertRaises(Uncertain,map_crop,"NONE",crop,(10,20),(210,120),"help")
        self.assertRaises(Uncertain,map_crop,"995 995",crop,(10,20),(210,120),"help")
        h=map_crop("500 500",crop,(10,20),(240,140),"help")
        self.assertEqual((h.x,h.y),(210,120))
        self.assertTrue(substantially_changed(crop,Image.new("RGB",crop.size,"black")))
        self.assertFalse(substantially_changed(crop,crop))

    def test_stale_target(self):
        owner=SimpleNamespace(inside=lambda pos:False)
        view=SimpleNamespace(latest=Image.new("RGB",(800,450),"white"))
        locator=Locator(view,owner)
        box=(20,30,90,80)
        locator.checked=(box,view.latest.crop(box),SimpleNamespace(x=60,y=55))
        self.assertTrue(locator.verify())
        view.latest.paste((10,20,30),box)
        self.assertFalse(locator.verify())

    def test_counts_and_restores_only_measured_usage(self):
        m=Meter()
        m.configure("eco")
        m.count(StreamTiming(input_tokens=10160,output_tokens=100),True)
        m.count(None,False)
        self.assertEqual(m.used,10260)
        self.assertEqual(m.inputs,10160)
        self.assertEqual(m.unknown,1)
        self.assertEqual(m.zooms,1)
        m.configure("fine")
        self.assertNotIn("limit",m.report())
        self.assertNotIn("offset",m.report())
        self.assertEqual(Meter(m.report()).used,m.used)

    def test_resume_legacy_meter(self):
        d=Conversation()
        d.submit(dict(text="打开浏览器",profile="fine"))
        legacy=d.snapshot()
        legacy.update(status="limit")
        legacy["usage"].update(limit=72000,offset=24000,inputs=72800)
        restored=Conversation.from_snapshot(legacy)
        self.assertEqual(restored.status,"paused")
        self.assertEqual(restored.meter.used,72800)
        self.assertNotIn("limit",restored.meter.report())


class AsyncQA(unittest.IsolatedAsyncioTestCase):
    async def test_real_ocr_fallback(self):
        sim=Wizard();sim.page=9;sim.make()
        crop=sim.latest.crop((1132,485,1596,777))
        lines=await asyncio.to_thread(local_read,crop)
        h=ocr_match(lines,"下一步 10",(1132,485),(1364,630))
        self.assertIsNotNone(h)
        self.assertLess(math.dist((h.x,h.y),(1380,671)),12)

    async def test_twenty_steps(self):
        result=await run(long=True)
        self.assertEqual(result["status"],"done")
        self.assertEqual(len(result["hits"]),20)
        self.assertEqual(result["misses"],[])
        self.assertEqual(result["plan"]["done"],4)

    async def test_screen_choice(self):
        result=await run()
        self.assertEqual(result["status"],"done")
        self.assertEqual(len(result["hits"]),3)
        self.assertIn("G7-4209",result["events"][-1])
        self.assertEqual(result["misses"],[])

    async def test_no_asr_on_short_noise(self):
        async def fake():
            for i in range(20):
                yield (b"\x00\x40" if i==5 else b"\x00\x00")*640,16000
        events=[]
        class Forbidden:
            async def transcribe(self,*args):
                self.fail("silence sent")
        await dictate(lambda kind,i,**kw:events.append(kw),3,asyncio.Event(),source=fake(),stt=Forbidden())
        self.assertEqual(events[-1]["stage"],"error")
        self.assertIn("未上传",events[-1]["text"])

    async def test_voice_end_after_silence(self):
        async def fake():
            for i in range(80):
                yield (b"\x00\x20" if i<12 else b"\0\0")*640,16000
        data=await collect(fake(),asyncio.Event(),lambda *a:None)
        self.assertGreater(len(data),10000)

    async def test_budget_and_late_question(self):
        class Provider:
            name="offline"
            coordinate_space="norm1000"
            async def stream(self,messages,**kwargs):
                self.timing=StreamTiming(input_tokens=11998,output_tokens=30)
                yield 'click 100 300\nsay "应该选哪一个？｜A｜B"\n'
        d=Conversation()
        d.submit(dict(text="选一个",profile="eco"))
        aborted=[]
        job=SimpleNamespace(dialog=d,usage=lambda:None,demo=False,abort=lambda *a:aborted.append(a))
        p=Planner(Provider(),job)
        reply="".join([v async for v in p.stream([Message("system","test"),Message("user","test")])])
        self.assertNotIn("click",reply)
        self.assertIn("哪一个",reply)
        self.assertEqual(d.meter.used,12028)
        for profile in ("eco","auto","fine"):
            d.meter.configure(profile)
            for _ in range(4):
                await p.query([],[],42,zoom=True)
        self.assertFalse(aborted)
        self.assertEqual(d.meter.calls,13)
        self.assertEqual(d.meter.used,12028*13)
