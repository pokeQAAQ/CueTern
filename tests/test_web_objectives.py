"""Public research goals through the real planner and navigator, using only in-memory pages."""
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import intent_plan
import web_pages
import web_tasks
import web_view


TOPIC="城市博物馆"
COMPARE="搜索城市博物馆，分别打开前两条结果，比较开放时间和票价"
OFFICIAL="搜索城市博物馆，查阅官网后告诉我开放时间"
RESULTS="https://search.example.org/results"
EAST="https://east.example.org/visit"
WEST="https://west.example.org/hours"
LINKS=(("城市博物馆东馆参观指南",EAST),("城市博物馆西馆参观指南",WEST))
EVIDENCE={EAST:"东馆开放时间 09:00 至 16:00，票价 20 元。",
          WEST:"西馆开放时间 10:00 至 17:00，票价 10 元。"}
COMPARISON=EVIDENCE[EAST]+EVIDENCE[WEST]+"东馆开放更早，西馆票价更低。"


class Library:
    """Two independent public documents. Visiting a row is not proof of reading it."""
    target="tab"
    headless=alive=True

    def __init__(self,topic=TOPIC,links=LINKS,evidence=EVIDENCE):
        self.topic=topic
        self.links=links
        self.evidence=evidence
        self.document=RESULTS
        self.navigation=0
        self.queries=[]
        self.visits=[]

    async def start(self,*args):
        pass

    def window(self):
        return 0

    async def frame(self):
        return dict(loaderId=self.document,url=self.document)

    async def search(self,browser,check,term):
        check()
        self.queries.append(term)
        self.document=RESULTS
        return await self.ready(browser,check)

    async def ready(self,browser,check,**kwargs):
        check()
        if self.document==RESULTS:
            return web_pages.Page(RESULTS,self.topic,self.links)
        title=next(name for name,url in self.links if url==self.document)
        return web_pages.Page(self.document,title,())

    async def navigate(self,url):
        if url!=RESULTS and url not in self.evidence:
            raise AssertionError("Unexpected destination "+url)
        self.visits.append(url)
        self.navigation+=1
        self.document=url

    async def read(self,script,*,argument):
        op=argument["op"]
        if op=="view":
            page=await self.ready(self,lambda:None)
            lines=(self.topic,"公共资料") if page.links else (self.evidence[page.url],"本页为公开记录。")
            return dict(url=page.url,title=page.title,lines=lines,actions=[],roots=[],
                        canvas=False,privateField=False)
        if op not in ("locate","verify") or self.document!=RESULTS or argument["url"]!=RESULTS:
            raise AssertionError("Unexpected page action "+op)
        for index,(label,url) in enumerate(self.links,1):
            if argument["href"]==url:
                return vars(web_view.Control(index,label,url,"link"))
        return {"missing":True}


class WebObjectives(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,request,choose,*,model=True):
        library=Library()
        with patch.object(web_tasks,"Browser",return_value=library):
            web=web_tasks.WebTasks("unused",headless=True)
        plan=NS(steps=[],done=0,notes=[])
        flow=NS(mode="new",utterance=request,goal=request,action=None,sequence=None,
                revise_window=None,recovery=NS(progressed=lambda:None))
        job=NS(web=web,request=request,live=True,point=None,demo=False,by_call=True,panel=1,
               reason=None,kill=NS(stopped=False),publish=lambda:None,progress=lambda *a:None,
               dialog=NS(work=flow,plan=plan,long=False,after_stop=False,restored=False))
        outline=dict(scope="web",topic=TOPIC,aim="compare" if request==COMPARE else "read",
                     constraints=[],steps=["查阅相关页面","核对资料"])
        planner=NS(query=AsyncMock(return_value=json.dumps(outline,ensure_ascii=False)))
        async def respond(*args,**kwargs):
            return json.dumps(choose(library),ensure_ascii=False)
        job.web_model=lambda:planner if model else None
        with (patch.object(web_tasks.win32gui,"IsWindow",return_value=True),
              patch.object(web_tasks.win32gui,"GetForegroundWindow",return_value=2),
              patch.object(web_tasks,"browser_at",return_value=""),
              patch("app_windows.mentioned",return_value=""),
              patch.object(web_pages,"search",new=library.search),
              patch.object(web_pages,"ready",new=library.ready)):
            job.strategy=await intent_plan.understand(job)
            job.web_model=lambda:NS(query=respond) if model else None
            result=await web.execute(job)
        return library,plan,result

    async def test_spoken_objectives_are_never_sent_as_search_terms(self):
        for request in ("搜索城市博物馆按评分排序取前三家","搜索城市博物馆提取开放时间"):
            for model in (True,False):
                with self.subTest(request=request,model=model):
                    library,plan,result=await self.exercise(request,lambda _:dict(action="blocked"),model=model)
                    if model:
                        self.assertTrue(library.queries)
                    self.assertTrue(all(term==TOPIC for term in library.queries),library.queries)
                    if result:
                        self.assertNotEqual(result[0],"done",result)
                        self.assertLess(plan.done,len(plan.steps))

    async def test_same_words_can_be_a_literal_or_a_how_to_query(self):
        for request,term in (("搜索「城市博物馆按评分排序取前三家」","城市博物馆按评分排序取前三家"),
                             ("搜索如何按评分排序取前三家","如何按评分排序取前三家")):
            with self.subTest(request=request):
                library,plan,result=await self.exercise(request,lambda _:dict(action="blocked"))
                self.assertEqual(library.queries,[term])
                self.assertEqual(result[0],"done",result)
                self.assertFalse(library.visits)

    async def test_single_source_extraction_still_finishes(self):
        def extract(library):
            if library.document==RESULTS:
                return dict(action="open",id=1)
            return dict(action="answer",quote=EVIDENCE[EAST],text="东馆开放时间 09:00 至 16:00。")
        library,plan,result=await self.exercise("搜索城市博物馆提取开放时间",extract)
        self.assertEqual(library.queries,[TOPIC])
        self.assertEqual(library.visits,[EAST])
        self.assertEqual(result[0],"done",result)
        self.assertIn("09:00",result[1])
        self.assertEqual(plan.done,len(plan.steps))

    async def test_search_title_is_not_evidence_of_reading_the_requested_documents(self):
        def premature(library):
            if library.document==RESULTS:
                claim="周一到周五全天开放。" if request==OFFICIAL else "东馆开放更早，西馆票价更低。"
                return dict(action="answer",quote=TOPIC,text=claim)
            return dict(action="blocked")
        for request in (COMPARE,OFFICIAL):
            with self.subTest(request=request):
                library,plan,result=await self.exercise(request,premature)
                self.assertEqual(library.queries,[TOPIC])
                self.assertNotEqual(result[0],"done",result)
                self.assertLess(plan.done,len(plan.steps))

    async def test_two_quotes_from_one_document_do_not_prove_a_two_page_comparison(self):
        def one_source(library):
            if library.document==RESULTS and not library.visits:
                return dict(action="open",id=1)
            if library.document==EAST:
                if not remembered:
                    remembered.append(EAST)
                    return dict(action="remember",quote="东馆开放时间 09:00 至 16:00")
                return dict(action="answer",quote="票价 20 元",text="东馆 09:00 开放，票价 20 元，比西馆便宜。")
            return dict(action="blocked")
        remembered=[]
        library,plan,result=await self.exercise(COMPARE,one_source)
        self.assertIn(EAST,library.visits)
        self.assertNotEqual(result[0],"done",result)
        self.assertLess(plan.done,len(plan.steps))

    async def test_two_distinct_docs_with_the_last_quoted_in_answer_are_sufficient(self):
        for first in (1,2):
            with self.subTest(first=first):
                remembered=[]
                def compare(library):
                    if library.document==RESULTS:
                        return dict(action="open",id=first if not library.visits else 1)
                    if not remembered:
                        remembered.append(library.document)
                        return dict(action="remember",quote=EVIDENCE[library.document])
                    if library.document in remembered:
                        return dict(action="back")
                    return dict(action="answer",quote=EVIDENCE[library.document],text=COMPARISON)
                library,plan,result=await self.exercise(COMPARE,compare)
                self.assertEqual(library.queries,[TOPIC])
                self.assertEqual(set(library.visits)-{RESULTS},{EAST,WEST})
                self.assertEqual(result[0],"done",result)
                self.assertIn("东馆开放更早",result[1])
                self.assertEqual(plan.done,len(plan.steps))
