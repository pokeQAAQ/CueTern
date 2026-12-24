"""Synthetic pixels and mocked UIA only. No capture, input, OCR engine or network."""
import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image, ImageDraw

from freefall.capture.gate import downscale, encode_jpeg
from freefall.types import DisplayGeometry, Frame
import locator


def frame(image,limit=1280,origin=(0,0)):
    reduced=downscale(image,limit)
    display=DisplayGeometry(1,*origin,*image.size,1)
    return Frame(encode_jpeg(reduced),*reduced.size,1,display=display)


def control(**overrides):
    return dict(dict(role="Button",name="New Project",aid="New",pid=22,runtime="22.5",
                     enabled=True,secure=False,x=284,y=159,w=72,h=42),**overrides)


class VisualSurfaces(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.front=self.enterContext(patch.object(locator.win32gui,"GetForegroundWindow",return_value=101))
        self.root=self.enterContext(patch.object(locator,"root_at",return_value=101))
        self.enterContext(patch.object(locator,"local_read",return_value=[]))
        self.image=Image.new("RGB",(640,360),"white")
        self.image.paste("black",(312,172,328,188))
        self.frame=frame(self.image)
        self.screen=NS(latest=self.image.copy())
        self.cmd=NS(args=dict(x=320,y=180))
        self.query=AsyncMock(side_effect=AssertionError("unexpected vision fallback"))
        self.job=NS(live=True,demo=False,inside=lambda _:False,panel=999,progress=Mock(),
                    dialog=NS(work=None,meter=NS(profile="eco")),brain=NS(provider=NS(query=self.query)))
        self.loc=locator.Locator(self.screen,self.job)
        self.items=[control()]
        self.loc.native.ask=AsyncMock(side_effect=self.probe)
        self.loc.native.read=AsyncMock(return_value=[])

    async def probe(self,request):
        if request["op"]=="find":
            names={name.casefold() for name in request["names"]}
            return [item for item in self.items if item["name"].casefold() in names]
        self.assertEqual(request["op"],"point")
        return [e for e in self.items if e["x"]<=request["x"]<e["x"]+e["w"]
                and e["y"]<=request["y"]<e["y"]+e["h"]]

    def canvas(self,label="Preview",dy=0):
        self.items=[]
        self.loc.native.read.return_value=[[dict(label=label,x=192,y=138+dy,w=80,h=16)]]

    async def test_name_query_keeps_spaces_and_does_not_pick_an_alias_collision(self):
        self.cmd.args["x"]=160
        label="点击 New Project 按钮"
        xy,hit=await self.loc.refine(self.frame,self.cmd,label)
        self.assertEqual((xy,hit.method),((320,180),"窗口控件"))
        self.assertTrue(await self.loc.recheck())
        self.items.append(control(x=465,name="NewProject",runtime="22.6"))
        with self.assertRaises(locator.Uncertain):
            await self.loc.refine(self.frame,self.cmd,label)
        self.assertFalse(self.loc.verify())
        self.query.assert_not_awaited()

    async def test_motion_outside_stable_control_does_not_consume_a_zoom(self):
        self.screen.latest.paste("black",(88,34,552,50))
        self.screen.latest.paste("black",(264,146,376,156))
        _,hit=await self.loc.refine(self.frame,self.cmd,"New Project")
        self.assertEqual(hit.method,"控件")
        self.screen.latest.paste("white",(264,146,376,156))
        self.assertTrue(await self.loc.recheck())
        self.query.assert_not_awaited()
        self.loc.native.read.assert_not_awaited()

    async def test_motion_never_excuses_unverified_or_sensitive_targets(self):
        self.screen.latest.paste("black",(88,34,552,50))
        self.items=[control(name="付款")]
        with self.assertRaises(locator.Changed):
            await self.loc.refine(self.frame,self.cmd,"付款")
        self.canvas()
        with self.assertRaises(locator.Changed):
            await self.loc.refine(self.frame,self.cmd,"Preview")

    async def test_dynamic_canvas_needs_a_second_matching_local_read(self):
        self.screen.latest.paste("black",(88,34,552,50))
        self.canvas()
        self.job.pilot=NS(disabled=False,hit=locator.Hit(320,180,"Preview","本机文字"))
        await self.loc.refine(self.frame,self.cmd,"Preview")
        self.assertTrue(await self.loc.recheck())
        self.canvas(dy=28)
        with self.assertRaises(locator.Protected):
            await self.loc.refine(self.frame,self.cmd,"Preview")
        self.query.assert_not_awaited()

    async def test_rounded_posted_coordinate_must_still_hit_the_same_window(self):
        self.screen.latest=Image.new("RGB",(1280,720),"white")
        self.items=[control(x=604,y=339)]
        await self.loc.refine(frame(self.screen.latest,640),self.cmd,"New Project")
        self.root.side_effect=lambda point:102 if point==(641,361) else 101
        self.assertFalse(self.loc.verify())

    async def test_missing_glyph_before_and_after_localization(self):
        self.screen.latest.paste("white",(312,172,328,188))
        with self.assertRaises(locator.Changed):
            await self.loc.refine(self.frame,self.cmd,"New Project")
        self.screen.latest=self.image.copy()
        await self.loc.refine(self.frame,self.cmd,"New Project")
        self.screen.latest.paste("white",(312,172,328,188))
        self.assertFalse(self.loc.verify())
        self.assertFalse(await self.loc.recheck())

    async def test_same_pixels_different_control_fails_before_posting(self):
        await self.loc.refine(self.frame,self.cmd,"New Project")
        for update in (dict(runtime="22.7"),dict(pid=28),dict(aid="Other"),dict(name="NewProject"),
                       dict(enabled=False),dict(secure=True),dict(role="ListItem"),dict(x=300)):
            with self.subTest(update=update):
                self.items=[control(**update)]
                self.assertFalse(await self.loc.recheck())
        self.items=[]
        self.assertFalse(await self.loc.recheck())

    async def test_legacy_provider_keeps_its_evidence_and_cancellation_propagates(self):
        self.items=[{k:v for k,v in control().items() if k not in ("runtime","pid")}]
        await self.loc.refine(self.frame,self.cmd,"New Project")
        self.assertTrue(await self.loc.recheck())
        self.loc.native.ask.side_effect=asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.loc.recheck()

    async def test_cancelled_probe_discards_the_old_response_pipe(self):
        helper=locator.Native()
        helper.p=NS(returncode=None,stdin=NS(write=Mock(),drain=AsyncMock()),
                    stdout=NS(readline=AsyncMock(side_effect=asyncio.CancelledError)))
        helper.close=AsyncMock()
        with self.assertRaises(asyncio.CancelledError):
            await helper.ask(dict(op="point",x=22,y=56))
        helper.close.assert_awaited_once()
        self.assertFalse(helper.available)

    async def test_ocr_click_bound_to_original_window_even_if_pixels_match(self):
        self.canvas()
        _,hit=await self.loc.refine(self.frame,self.cmd,"Preview")
        self.assertEqual((hit.method,self.loc.bound),("本机文字",101))
        self.assertTrue(await self.loc.recheck())
        self.front.return_value=102
        self.assertFalse(self.loc.verify())
        self.front.return_value=101
        self.root.return_value=104
        self.assertFalse(await self.loc.recheck())
        with self.assertRaises(locator.Changed):
            await self.loc.refine(self.frame,self.cmd,"Preview")

    async def test_uia_conflict_cannot_be_bypassed_by_ocr(self):
        self.canvas()
        self.items=[control()]
        with self.assertRaises(locator.Protected):
            await self.loc.refine(self.frame,self.cmd,"Preview")
        self.items=[]
        await self.loc.refine(self.frame,self.cmd,"Preview")
        for update in (dict(secure=True),dict(enabled=False),dict(name="Delete"),
                       dict(name="Preview"),dict(name="",aid="SendButton")):
            self.items=[control(**update)]
            self.assertFalse(await self.loc.recheck())

    async def test_caption_and_icon_must_both_remain_visible(self):
        self.canvas("Preview",60)
        self.screen.latest.paste("black",(302,236,338,244))
        original=frame(self.screen.latest)
        _,hit=await self.loc.refine(original,self.cmd,"Preview 图标")
        self.assertEqual((hit.method,hit.caption),("图标文字",(320,240)))
        self.assertTrue(await self.loc.recheck())
        self.screen.latest.paste("white",(302,236,338,244))
        self.assertFalse(self.loc.verify())
        self.screen.latest.paste("white",(312,172,328,188))
        with self.assertRaises(locator.Uncertain):
            await self.loc.refine(frame(self.screen.latest),self.cmd,"Preview 图标")

    async def test_zoom_cannot_turn_empty_space_into_a_control(self):
        self.canvas()
        self.loc.native.read.return_value=[]
        self.job.dialog.meter.profile="balanced"
        self.query.side_effect=None
        self.query.return_value="500 500"
        self.screen.latest.paste("white",(312,172,328,188))
        with self.assertRaises(locator.Uncertain):
            await self.loc.refine(frame(self.screen.latest),self.cmd,"无文字放大图标")
        self.assertFalse(self.loc.verify())
        self.screen.latest=self.image.copy()
        await self.loc.refine(self.frame,self.cmd,"无文字放大图标")
        self.assertTrue(await self.loc.recheck())
        self.loc.native.available=False
        self.assertFalse(await self.loc.recheck())

    async def test_fractional_scale_and_negative_display_origin(self):
        for width,height,limit in ((1536,864,1280),(2560,1440,960),(3840,2160,1280)):
            with self.subTest(size=(width,height)):
                await asyncio.sleep(0)
                cx,cy=width//2,height//2
                self.items=[control(x=cx-36-width,y=cy-21+100)]
                img=Image.new("RGB",(width,height),"white")
                draw=ImageDraw.Draw(img)
                draw.ellipse((cx-9,cy-9,cx+9,cy+9),outline="#1471d7",width=4)
                draw.line((cx-5,cy,cx+5,cy),fill="black",width=2)
                shot=frame(img,limit,(-width,100))
                self.screen.latest=img.copy()
                cmd=NS(args=dict(x=shot.width//2,y=shot.height//2))
                _,hit=await self.loc.refine(shot,cmd,"New Project")
                self.assertEqual((hit.x,hit.y),(cx-width,cy+100))
                self.assertTrue(await self.loc.recheck())
                self.screen.latest.paste("white",(cx-10,cy-10,cx+11,cy+11))
                with self.assertRaises(locator.Changed):
                    await self.loc.refine(shot,cmd,"New Project")

    async def test_fine_icon_loss_at_quarter_resolution(self):
        # A 2-pixel stroke occupies only half a pixel on the model's grid.
        image=Image.new("RGB",(3840,2160),(232,237,239))
        x,y=962,1411
        draw=ImageDraw.Draw(image)
        draw.line((x-7,y,x+7,y),width=2,fill="black")
        draw.line((x,y-7,x,y+7),width=2,fill="black")
        shot=frame(image,960)
        self.screen.latest=image
        self.items=[control(x=x-36,y=y-21)]
        cmd=NS(args=dict(x=x//4,y=y//4))
        await self.loc.refine(shot,cmd,"New Project")
        image.paste((232,237,239),(x-8,y-8,x+8,y+8))
        with self.assertRaises(locator.Changed):
            await self.loc.refine(shot,cmd,"New Project")
