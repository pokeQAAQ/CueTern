"""In-memory accessible window. No real application, keyboard, account or network."""
import asyncio
import json
import time
import unittest
from unittest.mock import patch,AsyncMock
from PIL import Image
import locator
import test_pipeline as harness
from test_targeting import WIN,field
import worker as w


class FieldPath(unittest.IsolatedAsyncioTestCase):
    run_job=harness.Pipeline.run_job

    async def asyncSetUp(self):
        await harness.Pipeline.asyncSetUp(self)
        self.mentioned.return_value="云舟台"
        self.enterContext(patch("field_action.root_at",return_value=WIN))
        self.ensure=self.enterContext(patch.object(w.app_windows,"ensure",new=AsyncMock(return_value=WIN)))
        self.enterContext(patch.object(w.app_windows,"matches",return_value=True))
        self.provider.outline=json.dumps(dict(scope="desktop",topic="",app="云舟台",aim="other",
            steps=["查找指定对象","核实标题","填写并核实"],constraints=[]))
        self.provider.scripts=['note "云舟台搜索框｜搜索"\nclick 135 64\n']*6
        self.enterContext(patch.object(w,"make_backend",return_value=harness.NS(
            name="generated",grab=lambda *a:Image.new("RGB",(1200,700),self.color()))))
        self.search=dict(field(36,26,name="搜索",aid="SearchBox"),w=240,pid=84,runtime="1.9",searchRole=True)
        self.row=dict(field(36,102,role="ListItem",name="春日小组",aid="row"),w=230,pid=84,runtime="1.7")
        self.compose=dict(field(416,460,name="输入消息",aid="msgEdit"),w=506,h=96,pid=84,runtime="1.5")
        self.button=dict(field(852,574,role="Button",name="发送",aid="sendButton"),w=90,pid=84,runtime="1.6")
        self.focus=None
        self.query=""
        self.draft=""
        self.active=False
        self.visits=[]
        self.other=[]
        self.same_name=False
        self.stale=False
        self.account_changed=False
        self.dupe=False
        self.sends=0
        self.pressed=False
        self.request="打开云舟台给春日小组发一个晚安"
        post=self.dry.post
        def input_event(event):
            if event.kind=="unicode":
                if self.focus is self.search:
                    self.query+=event.text
                elif self.focus is self.compose:
                    self.draft+=event.text
                else:
                    self.other.append("wrong input")
            elif event.kind=="mouse_down":
                self.pressed=True
                if not self.active or self.draft!="晚安" or self.focus is not self.compose:
                    self.other.append("unexpected click")
                else:
                    self.sends+=1
            elif event.kind not in {"mouse_move","move","mouse_up"}:
                self.other.append(event.kind)
            post(event)
        self.dry.post=input_event

    def color(self):
        p=len(self.visits)+bool(self.query)+bool(self.draft)+self.sends
        return "#abcdee" if p%2==0 else "#dfdfce"

    def controls(self):
        items=[self.search]
        if self.active:
            items+=[self.compose,self.button]
        elif self.query==self.row["name"]:
            items.append(self.row)
            if self.same_name:
                items.append(dict(self.row,y=180,runtime="1.8"))
        return items

    async def ui(self,r):
        op=r["op"]
        if op=="find":
            if r.get("proof"):
                if not self.active:
                    return []
                name="其他对象" if self.account_changed else self.row["name"]
                header=dict(field(470,24,role="Text",name=name,aid=""),w=100,proof=True,pid=84)
                rows=[header]
                if self.sends or self.dupe:
                    rows.append(dict(header,name="晚安",y=300))
                return rows
            return [a for a in self.controls() if (a["role"]=="Edit" if r["edit"] else a["name"] in r["names"])]
        if op=="point":
            return [b for b in self.controls() if locator._at_point(b,(r["x"],r["y"]))]
        if op=="focus":
            return [self.focus] if self.focus else []
        if op=="fieldFocus" and self.focus:
            return [dict(runtime=self.focus["runtime"],pid=84,token="b"*32)]
        if op=="sameField" and self.focus:
            if self.stale and self.draft:
                self.account_changed=True
            return [r["expected"]==(self.query if self.focus is self.search else self.draft)]
        return []

    async def dispatch(self,job,cmd):
        hit=job.locator.checked[2]
        runtime=(hit.element or {}).get("runtime","")
        assert job.locator.verify()
        self.visits.append(runtime)
        if runtime==self.search["runtime"]:
            self.focus=self.search
        elif runtime==self.row["runtime"] and not self.same_name and self.query==self.row["name"]:
            self.active=True
            self.focus=None
        elif runtime==self.compose["runtime"] and self.active:
            self.focus=self.compose
        else:
            self.other.append("unverified action")
            job.abort("error","Unexpected target")
            raise asyncio.CancelledError
        return dict(state="acted",verified=True,method="focus" if hit.role=="Edit" else "select")

    async def test_lookup_to_receipt_without_guessing_a_location(self):
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual(j.dialog.status,"done",self.records[-6:])
        self.assertEqual(self.visits,["1.9","1.7","1.5"])
        self.assertEqual((self.query,self.draft,self.sends),("春日小组","晚安",1))
        self.assertEqual(j.dialog.work.effect,"observed")
        self.assertFalse(self.other)
        self.assertFalse(self.provider.calls or self.provider.goals)
        last=j.dialog.diagnostics[-1]
        self.assertEqual((last["phase"],last["done"],last["steps"]),("observed",4,4))
        self.assertEqual((last["calls"],last["local_steps"]),(0,6))
        for word in ("晚安","春日小组","云舟台"):
            self.assertNotIn(word,str(last))

    async def test_unlabeled_fields_need_independent_identity_and_layout(self):
        self.search.update(name="",aid="")
        self.compose.update(name="",aid="")
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,self.sends),("done",1),self.records[-3:])
        self.assertFalse(self.provider.calls or self.other)

    async def test_plain_search_caption_needs_an_independently_bound_editor(self):
        import field_proof
        self.search.update(searchRole=False,aid="")
        self.assertFalse(field_proof.search_editor(self.search))
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,self.sends),("done",1),self.records[-4:])
        self.assertFalse(self.provider.calls or self.other)

    async def test_blank_editor_without_nearby_button_is_not_a_recipient(self):
        self.active=True
        self.compose.update(name="",aid="")
        self.button.update(y=90)
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker),("partial","editor_unreadable"))
        self.assertFalse(self.provider.calls or self.visits or self.draft or self.sends)

    async def test_qualified_search_id_and_history_within_a_list(self):
        self.search.update(aid="sidebar.Search_Edit",searchRole=False)
        ask=self.ui
        async def history(r):
            rows=await ask(r)
            if r.get("proof") and len(rows)>1:
                rows[-1].update(history=True,role="ListItem",proof=False)
            return rows
        with patch.object(locator.Native,"ask",side_effect=history):
            j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,self.sends),("done",1))
        self.assertFalse(self.provider.calls or self.other)

    async def test_no_button_after_typing_keeps_draft_and_does_not_fallback(self):
        self.active=True
        self.button.update(enabled=False)
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker,self.draft),("partial","submit_unavailable","晚安"))
        self.assertFalse(self.provider.calls or self.other or self.sends)

    async def test_followup_after_real_open_path(self):
        first=await self.run_job("打开云舟台",bridge=self)
        self.assertEqual(first.dialog.status,"done")
        self.mentioned.return_value=""
        j=await self.run_job("给春日小组发一个晚安",first.dialog,bridge=self)
        self.assertEqual((j.dialog.status,self.sends),("done",1))
        self.assertFalse(self.provider.calls or self.provider.goals or self.other)
        self.ensure.assert_awaited_once()

    async def test_spoken_clause_break_never_becomes_part_of_search(self):
        j=await self.run_job("打开云舟台，然后给春日小组发一句「晚安」。",bridge=self)
        self.assertEqual((j.dialog.status,self.query,self.sends),("done","春日小组",1))
        self.assertFalse(self.provider.calls or self.provider.goals or self.other)

    async def test_use_matching_open_conversation_with_no_search(self):
        self.active=True
        self.compose.update(h=192)
        self.button.update(y=656)
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,self.visits,self.sends),("done",["1.5"],1))
        self.assertFalse(self.query or self.other)

    async def test_spoken_followup_uses_verified_window_only(self):
        d=w.Conversation()
        d.foreground_app=("云舟台",WIN,time.monotonic())
        self.mentioned.return_value=""
        j=await self.run_job("给春日小组发一个晚安",d,bridge=self)
        self.assertEqual((j.dialog.status,self.query,self.sends),("done","春日小组",1))
        self.assertFalse(self.provider.calls or self.other)
        self.ensure.assert_not_called()

    async def test_expired_and_unrelated_windows_cannot_receive_lookup(self):
        for hwnd,stamp in ((WIN,time.monotonic()-500),(WIN+1,time.monotonic())):
            d=w.Conversation()
            d.foreground_app=("云舟台",hwnd,stamp)
            self.mentioned.return_value=""
            j=await self.run_job("给春日小组发一个晚安",d,bridge=self)
            self.assertEqual(j.dialog.status,"asked")
            self.assertFalse(self.visits or self.query or self.other or self.sends)
        self.ensure.assert_not_called()

    async def test_duplicate_results_do_not_choose_a_person_by_position(self):
        self.same_name=True
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker),("partial","duplicate_target"))
        self.assertEqual(self.query,self.row["name"])
        self.assertFalse(self.sends or self.draft or self.other or self.provider.calls)

    async def test_existing_query_resumes_and_never_retypes(self):
        self.focus=self.search
        self.query=self.row["name"]
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,self.sends),("done",1))
        self.assertEqual(self.query,self.row["name"])
        self.assertFalse(self.other)

    async def test_nonempty_unrelated_query_is_preserved(self):
        self.query="别的查询"
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker,self.query),("partial","query_occupied","别的查询"))
        self.assertFalse(self.other or self.sends)

    async def test_unrelated_draft_kept(self):
        self.active=True
        self.draft="旧草稿"
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker,self.draft),("partial","draft_present","旧草稿"))
        self.assertFalse(self.other or self.sends or self.provider.calls)

    async def test_title_changed_after_typing(self):
        self.active=True
        self.stale=True
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker),("partial","target_header"))
        self.assertFalse(self.sends or self.other or self.provider.calls)

    async def test_already_present_body_not_repeated(self):
        self.active=True
        self.dupe=True
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker),("partial","existing_body"))
        self.assertFalse(self.draft or self.sends or self.other)
