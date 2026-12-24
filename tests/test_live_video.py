"""The acceptance recorder never attaches to a normal window or keeps a loss."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock,Mock,patch

import live_video


class Recording(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder=Path(folder.name)
        self.log=Mock()
        with patch.object(live_video.shutil,"which",side_effect=lambda x:x):
            self.cast=live_video.Cast(self.folder,self.log)
        self.b=NS(pipe=None,target="test",session="test",headless=True,silent=True,incognito="test",navigation=0)

    async def test_live_windows_and_existing_navigation_are_refused(self):
        self.b.pipe=object()
        for k,v in (("headless",False),("silent",False),("incognito",""),("navigation",1)):
            with patch.object(self.b,k,v),self.assertRaises(ValueError):
                await self.cast.open(self.b)

    async def test_failure_drops_only_pending_video(self):
        c=self.cast
        other=self.folder/"unrelated"
        other.write_text("keep",encoding="utf8")
        c.path.touch()
        c.browser=self.b
        c.proc=NS(returncode=None,kill=Mock(),wait=AsyncMock(return_value=1))
        self.assertFalse(await c.close(False))
        c.proc.kill.assert_called_once()
        self.assertEqual([other],list(self.folder.iterdir()))
        self.assertFalse(self.log.call_args.kwargs["kept"])

    async def test_verified_win_still_requires_valid_recording(self):
        c=self.cast
        c.path.touch()
        c.browser=self.b
        c.start=live_video.time.monotonic()
        c.proc=NS(returncode=0,stdin=Mock(),wait=AsyncMock(return_value=0))
        c.pump=asyncio.create_task(c.encode())
        with patch.object(c,"verify",return_value=False):
            self.assertFalse(await c.close(True))
        self.assertFalse(c.path.exists())
        self.assertFalse(c.final.exists())

    def test_verify_count_duration_and_order_of_search_game_and_result(self):
        c=self.cast
        c.count=240
        c.last=9.97
        c.times=[("result_link",2,7),("start",4,26),("result",9,60)]
        c.received=80
        row=dict(codec_name="h264",width=1360,height=840,nb_frames="240",duration="10")
        def probe(**kw):
            return patch.object(live_video.subprocess,"check_output",
                                return_value=json.dumps(dict(streams=[dict(row,**kw)])))
        with probe():
            self.assertTrue(c.verify())
        with probe(duration="1"):
            self.assertFalse(c.verify())
        with probe(nb_frames="20"):
            self.assertFalse(c.verify())
        c.times.pop(1)
        with probe():
            self.assertFalse(c.verify())
