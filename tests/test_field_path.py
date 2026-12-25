"""In-memory accessible window. No real application, keyboard, account or network."""
import asyncio
import json
import time
import unittest
from dataclasses import replace
from unittest.mock import patch,AsyncMock
from PIL import Image
import locator
import field_choice
import phone
import test_pipeline as harness
from test_targeting import WIN,field
import worker as w


class AnswerRouting(unittest.TestCase):
    def test_spoken_and_typed_delegation_have_the_same_scope(self):
        for count in (1,2,3,4,9):
            for text in ("随便选一个","你来选","你选一个吧","你帮我选一个","你决定","都行","任选一个"):
                answer=phone.interpret(w.speech_names(text),options=field_choice.options(count),answering=True)
                self.assertEqual(answer["action"],"submit",text)
                self.assertEqual(field_choice.answer(answer["text"],count),0,text)
                self.assertEqual(field_choice.answer(text,count),0,text)
            for text in ("不是这个","我自己选一个","不用你选","别随便选一个","继续","取消",
                         "你来选然后发给其他人","随便选一个文件","随便选一个，不要发"):
                self.assertIsNone(field_choice.answer(text,count),text)
        for text in ("我选这个","选这个吧","选择这个","就这个","就选这个"):
            self.assertEqual(field_choice.answer(text,1),0)
            self.assertIsNone(field_choice.answer(text,2))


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
        self.permitted=""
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
        elif runtime==(self.permitted if self.same_name else self.row["runtime"]) and self.query==self.row["name"]:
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
        self.assertEqual((j.dialog.status,j.blocker),("asked","duplicate_target"))
        self.assertEqual(self.query,self.row["name"])
        self.assertFalse(self.sends or self.draft or self.other or self.provider.calls)

    async def offer(self):
        self.same_name=True
        j=await self.run_job(self.request,bridge=self)
        self.assertEqual(j.dialog.status,"asked")
        self.assertEqual(len(j.options),2)
        self.assertFalse(self.provider.calls or self.sends or self.other or self.draft)
        return j.dialog

    async def test_any_one_rejoins_same_application(self):
        d=await self.offer()
        self.permitted=self.row["runtime"]
        j=await self.run_job("随便选一个",dialog=d,bridge=self)
        self.assertEqual((j.dialog.status,j.dialog.work.goal,self.sends),
                         ("done",self.request,1),(j.blocker,j.decisions,self.records[-3:]))
        self.assertEqual(self.visits,["1.9","1.7","1.5"])
        self.assertEqual(self.query,"春日小组")
        self.assertFalse(self.other or self.provider.calls)

    async def test_ordinal_rejoins_second_row(self):
        d=await self.offer()
        self.permitted="1.8"
        j=await self.run_job("我选第2项",dialog=d,bridge=self)
        self.assertEqual((j.dialog.status,self.sends),("done",1),(j.blocker,j.decisions))
        self.assertEqual(self.visits,["1.9","1.8","1.5"])
        self.assertFalse(self.other or self.provider.calls)

    async def test_selection_rejected_if_rows_changed(self):
        d=await self.offer()
        self.row["runtime"]="1.33"
        j=await self.run_job("选第一个",dialog=d,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker),("partial","result_changed"))
        self.assertFalse(self.other or self.provider.calls or self.sends or self.draft)

    async def test_selection_requires_the_exact_query_even_with_stale_rows(self):
        d=await self.offer()
        controls=self.controls()
        self.controls=lambda:controls
        self.query="另一小组"
        j=await self.run_job("随便选一个",dialog=d,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker),("partial","result_changed"))
        self.assertFalse(self.other or self.provider.calls or self.sends or self.draft)

    async def test_restarted_dialog_never_reconstructs_old_choices(self):
        d=await self.offer()
        snapshot=d.snapshot()
        self.assertNotIn("1.7",json.dumps(snapshot))
        restored=w.Conversation.from_snapshot(snapshot)
        self.assertIsNone(restored.work.field_offer)
        j=await self.run_job("随便选一个",dialog=restored,bridge=self)
        self.assertEqual((j.dialog.status,j.blocker),("partial","result_changed"))
        self.assertFalse(self.other or self.provider.calls or self.sends or self.draft)

    async def test_expiry_is_checked_locally_and_does_not_restart(self):
        d=await self.offer()
        d.work.field_offer=replace(d.work.field_offer,expires=time.monotonic()-1)
        for answer in ("随便挑一个吧","继续"):
            j=await self.run_job(answer,dialog=d,bridge=self)
            self.assertEqual((j.dialog.status,j.blocker),("partial","result_changed"))
            self.assertIsNone(d.work.field_offer)
        self.assertFalse(self.other or self.provider.calls or self.sends or self.draft)

    async def test_unsupported_ordinal_does_not_invent_a_new_task(self):
        d=await self.offer()
        j=await self.run_job("我选第3项",dialog=d,bridge=self)
        self.assertEqual((j.dialog.status,len(j.options)),("asked",2))
        self.assertEqual(d.work.goal,self.request)
        self.permitted="1.8"
        j=await self.run_job("下面那个",dialog=d,bridge=self)
        self.assertEqual((j.dialog.status,self.sends),("done",1))
        self.assertFalse(self.other or self.provider.calls)

    async def test_declining_or_delaying_a_choice_never_enters_the_planner(self):
        for text,status in (("暂时不要发","stopped"),("我自己选一个","stopped"),("先不选","stopped"),
                            ("别随便选一个","asked"),("我还没说完","asked")):
            d=await self.offer()
            before=list(self.visits)
            j=await self.run_job(text,dialog=d,bridge=self)
            self.assertEqual((j.dialog.status,self.visits),(status,before),text)
            self.assertEqual(bool(d.work.field_offer),status=="asked")
            self.assertFalse(self.other or self.provider.calls or self.sends or self.draft)

    async def test_new_goal_does_not_share_the_previous_choice_prompt(self):
        d=await self.offer()
        d.submit(dict(live=True,text="打开旅行笔记"))
        self.assertIsNone(d.work.field_offer)
        self.assertEqual(d.prompt(),"打开旅行笔记")
        self.assertEqual(d.requests,["打开旅行笔记"])
        self.assertFalse(d.replies or d.plan.steps)

    async def test_switched_window_does_not_reopen_or_send(self):
        d=await self.offer()
        with patch.object(w.win32gui,"GetForegroundWindow",return_value=WIN+100):
            j=await self.run_job("第一个",dialog=d,bridge=self)
        self.assertEqual(j.dialog.status,"partial")
        self.assertIsNone(d.work.field_offer)
        self.assertFalse(self.other or self.provider.calls or self.sends or self.draft)
        self.ensure.assert_called_once()

    async def test_continue_does_not_choose_and_cancel_clears(self):
        d=await self.offer()
        j=await self.run_job("继续",dialog=d,bridge=self)
        self.assertEqual(j.dialog.status,"asked")
        j=await self.run_job("取消",dialog=d,bridge=self)
        self.assertEqual(j.dialog.status,"stopped")
        self.assertIsNone(d.work.field_offer)
        self.assertFalse(self.other or self.provider.calls or self.sends or self.draft)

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
