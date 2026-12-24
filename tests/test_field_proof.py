"""Offline editor receipt tests. The desktop, clipboard and keyboard are never used."""
import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import field_proof as proof


class FieldProof(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.front=self.enterContext(patch.object(proof.win32gui,"GetForegroundWindow",return_value=105))
        self.binding=dict(pid=44,runtime="42.-1.304",token="b"*32)
        self.native=NS(ask=AsyncMock(return_value=[self.binding]))
        self.job=NS(live=True,demo=False,panel=22,kill=NS(stopped=False),locator=NS(native=self.native))

    async def test_exact_original_text_and_no_field_contents_in_receipt(self):
        original="  第２０２６期 “Sample” 😀，ｅ\u0301  \n"
        ticket=await proof.before(self.job,original)
        self.assertEqual((ticket.hwnd,ticket.pid,ticket.runtime),(105,44,"42.-1.304"))
        self.native.ask.assert_awaited_once_with(dict(op="fieldFocus",hwnd=105))
        self.assertNotIn(original.strip(),repr(ticket))
        self.assertNotIn(self.binding["token"],repr(ticket))
        self.native.ask.return_value=[True]
        self.assertIs(await proof.after(self.job,ticket),True)
        self.native.ask.assert_awaited_with(dict(op="sameField",hwnd=105,expected=original,**self.binding))
        ticket.retire()
        self.assertIsNone(await proof.after(self.job,ticket))
        self.assertEqual(ticket._expected,"")
        self.assertEqual(self.native.ask.await_count,2)

    async def test_mismatch_does_not_retype_and_a_later_read_is_possible(self):
        ticket=await proof.before(self.job,"标题")
        self.native.ask.side_effect=[[False],[True]]
        self.assertIs(await proof.after(self.job,ticket),False)
        self.assertEqual(self.native.ask.await_count,2)
        self.assertIs(await proof.after(self.job,ticket),True)
        self.assertEqual([c.args[0]["op"] for c in self.native.ask.await_args_list],
                         ["fieldFocus","sameField","sameField"])

    async def test_dry_run_assistant_window_missing_target_and_invalid_literal(self):
        for value in ("",None,"\0bad","\ud800","x"*(proof.MAX_TYPE_CHARS+1)):
            self.assertIsNone(await proof.before(self.job,value))
        self.job.demo=True
        self.assertIsNone(await proof.before(self.job,"示例"))
        self.job.demo=self.job.live=False
        self.assertIsNone(await proof.before(self.job,"示例"))
        self.job.live=True
        for front in (0,self.job.panel):
            self.front.return_value=front
            self.assertIsNone(await proof.before(self.job,"示例"))
        self.assertIsNone(await proof.after(self.job,None))
        self.native.ask.assert_not_awaited()

    async def test_empty_reply_and_incomplete_or_overbroad_identity_are_unknown(self):
        for data in (None,[],[True],[self.binding,self.binding],[{}],
                     [dict(self.binding,runtime="")],[dict(self.binding,token="")],
                     [dict(self.binding,pid=True)],[dict(self.binding,secure=True)],
                     [dict(self.binding,value="not permitted")]):
            self.native.ask.return_value=data
            self.assertIsNone(await proof.before(self.job,"示例"))

    async def test_unknown_result_cannot_become_a_match_on_a_recycled_control(self):
        for reply in ([],None,[None],[False,True],[1],[0],["true"],[{"text":"example"}],True):
            self.native.ask.return_value=[self.binding]
            ticket=await proof.before(self.job,"示例")
            self.native.ask.return_value=reply
            self.assertIsNone(await proof.after(self.job,ticket))
            self.native.ask.return_value=[True]
            self.assertIsNone(await proof.after(self.job,ticket))

    async def test_foreground_hop_during_either_read_fails_closed(self):
        self.front.side_effect=[105,105,108]
        self.assertIsNone(await proof.before(self.job,"示例"))
        self.front.side_effect=None
        ticket=await proof.before(self.job,"示例")
        self.native.ask.return_value=[True]
        self.front.side_effect=[105,108]
        self.assertIsNone(await proof.after(self.job,ticket))
        self.front.side_effect=None
        self.assertIsNone(await proof.after(self.job,ticket))

    async def test_no_cross_job_expired_or_reconnected_helper(self):
        a=await proof.before(self.job,"示例")
        self.assertIsNone(await proof.after(NS(**vars(self.job)),a))
        b=await proof.before(self.job,"示例")
        with patch.object(proof.time,"monotonic",return_value=b._expires):
            self.assertIsNone(await proof.after(self.job,b))
        c=await proof.before(self.job,"示例")
        new=NS(ask=AsyncMock(return_value=[True]))
        self.job.locator.native=new
        self.assertIsNone(await proof.after(self.job,c))
        self.assertEqual(self.native.ask.await_count,3)
        new.ask.assert_not_awaited()

    async def test_native_errors_are_unknown_cancellation_propagates(self):
        first=await proof.before(self.job,"示例")
        second=await proof.before(self.job,"示例")
        self.native.ask.side_effect=RuntimeError("UIA unavailable")
        self.assertIsNone(await proof.before(self.job,"示例"))
        self.assertIsNone(await proof.after(self.job,first))
        self.native.ask.side_effect=asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await proof.before(self.job,"示例")
        with self.assertRaises(asyncio.CancelledError):
            await proof.after(self.job,second)
        self.assertIsNone(await proof.after(self.job,second))

    async def test_stop_arriving_with_a_positive_reply_cannot_confirm(self):
        ticket=await proof.before(self.job,"示例")
        async def stop(req):
            self.job.kill.stopped=True
            return [True]
        self.native.ask.side_effect=stop
        with self.assertRaises(asyncio.CancelledError):
            await proof.after(self.job,ticket)
        self.assertEqual(ticket._expected,"")
