"""Task-local branching after a verified navigation. No foreground input."""
import asyncio
import io
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock,patch

from PIL import Image
import desktop_trail as trail


class Branches(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.front=self.enterContext(patch.object(trail.win32gui,"GetForegroundWindow",return_value=901))
        self.t=trail.Trail()
        data=io.BytesIO()
        Image.new("RGB",(400,200),"white").save(data,format="JPEG")
        self.frame=NS(jpeg=data.getvalue())
        self.native=NS(read=AsyncMock(return_value=[[dict(label="控制台／基础设置")],
                            [dict(label="面板标签")],[dict(label="首页")],[dict(label="密钥管理")]]),
                       ask=AsyncMock(return_value=[dict(name="基础设置",enabled=True,secure=False)]))
        self.job=NS(request="找到最近的日志，告诉我记录号",kill=NS(stopped=False),locator=NS(native=self.native))

    async def test_departure_is_not_a_second_target(self):
        await self.t.changed(self.job,901,"返回首页",self.frame)
        self.assertTrue(self.t.avoid("基础设置"))
        self.assertFalse(self.t.avoid("高级设置"))
        self.assertIn("基础设置",self.t.hint())
        self.assertNotRegex(self.t.hint(),"面板标签|密钥|控制台")
        self.assertFalse(self.t.avoid("首页"))
        self.assertFalse(self.t.avoid("密钥管理"))
        self.assertEqual(self.native.read.await_args.args[0].size,(400,78))
        await self.t.changed(self.job,901,"高级设置")
        self.assertFalse(self.t.avoid("基础设置"))
        self.assertNotIn("基础设置",self.t.hint())

    async def test_window_and_timeout_expire_the_hint(self):
        await self.t.changed(self.job,901,"上一级",self.frame)
        self.front.return_value=902
        self.assertFalse(self.t.avoid("基础设置"))
        self.front.return_value=901
        self.assertFalse(self.t.avoid("基础设置"))
        await self.t.changed(self.job,901,"back",self.frame)
        self.t.until-=31
        self.assertFalse(self.t.avoid("基础设置"))

    async def test_no_image_or_ocr_needed_when_the_entry_was_observed(self):
        await self.t.changed(self.job,901,"历史统计")
        await self.t.changed(self.job,901,"返回列表")
        self.assertTrue(self.t.avoid("历史统计"))
        self.native.read.assert_not_awaited()
        self.assertNotIn("历史统计",self.t.hint())

    async def test_explicit_reentry_and_new_user_input_win(self):
        self.job.request="先返回首页，再打开基础设置"
        await self.t.changed(self.job,901,"返回首页",self.frame)
        self.assertFalse(self.t.avoid("基础设置"))
        self.native.read.side_effect=asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.t.changed(self.job,901,"返回首页",self.frame)
        self.assertFalse(self.t.hint())

    async def test_does_not_interpret_an_ordinary_label_as_return(self):
        for word in ("返回值","下一页","取消","提交","重置","backspace","返回登录"):
            self.assertFalse(trail.returning(word))
        await self.t.changed(self.job,901,"返回值",self.frame)
        self.native.read.assert_not_awaited()
        self.assertNotIn("刚从",self.t.hint())

    async def test_top_heading_is_not_the_same_as_a_second_button(self):
        await self.t.changed(self.job,901,"项目记录")
        hit=NS(label="项目记录",method="本机文字",element=None)
        self.assertTrue(self.t.breadcrumb(hit,42,800))
        self.assertFalse(self.t.breadcrumb(hit,459,800))
        hit.element=dict(role="Button",enabled=True)
        self.assertFalse(self.t.breadcrumb(hit,42,800))
        hit.element=None
        self.job.request="连续点击项目记录两次"
        await self.t.changed(self.job,901,"项目记录")
        self.assertFalse(self.t.breadcrumb(hit,42,800))
