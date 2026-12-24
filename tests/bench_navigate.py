"""Opt-in, isolated Edge benchmark: a virtual list, route recovery and read-back.

By default only a deterministic planner sees the generated content. --online
sends the artificial public-style text and numbered labels to the configured
model. No desktop capture, external website or physical input is used.
"""
import argparse
import asyncio
from contextlib import contextmanager,ExitStack
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import random
import secrets
import tempfile
import threading
import time
from types import SimpleNamespace as NS
from unittest.mock import patch
from urllib.parse import urlsplit

import win32gui
import worker
from dialog import Conversation
import web_intent
import web_tasks
import web_session
import web_pages
import web_view
import web_agent


@contextmanager
def directory(seed,deep=False):
    rng=random.Random(seed)
    code=f"Q{rng.randint(10,99)}-{rng.randint(1000,9999)}"
    group=rng.choice(["雁栖组","南岬组","鹿鸣组","河西组","青云组","鹭岛组"])
    tabs=["设备状态","交付归档","操作手册","值班记录"]
    rng.shuffle(tabs)
    row=rng.randint(108,128) if deep else rng.randint(15,32)
    prefix="/"+secrets.token_hex(9)
    trail=[]
    # Only a handful of rows exist at one time. Neither a document-wide string
    # lookup nor scrolling the window instead of this list will reveal the row.
    template="""<!doctype html><meta charset=utf-8><title>项目中心</title>
<style>body{font:18px "Microsoft YaHei";margin:30px} button,a{font:17px "Microsoft YaHei";padding:8px;margin:10px}
#rows{height:335px;width:80%;overflow-y:auto;border:1px solid #aaa} #pad{position:relative;height:2800px}
.entry{position:absolute;left:20px;height:46px;line-height:46px}</style>
<h1>项目中心</h1><nav>__TABS__</nav><main>请按业务类别查看资料。</main>
<input type=password hidden value="never-read-the-field"><span hidden>编号为 ZZ-0000</span>
<script>
const main=document.querySelector('main');
function openList(){
 main.innerHTML='<h2>已归档报告</h2><div id="rows" role="list"><div id="pad"></div></div>';
 const rows=document.getElementById('rows'),pad=document.getElementById('pad');
 function paint(){
  const top=Math.floor(rows.scrollTop/56);
  pad.replaceChildren();
  for(let i=top;i<Math.min(50,top+8);i++){
   let a=document.createElement('a');a.className="entry";
   a.style.top=(i*56)+'px';a.href="__PREFIX__/item/"+i;
   a.innerText=(i===__ROW__?"__GROUP__":"资料组 "+(i+1))+" · 最终报告";pad.append(a);
  }
 }
 rows.addEventListener("scroll",()=>setTimeout(paint,45));paint();
}
</script>"""
    menu="".join('<button role="tab" onclick="'+("openList()" if t=="交付归档" else "main.textContent='此处只有其他资料'")+'">'+t+'</button>' for t in tabs)
    html=template.replace("__TABS__",menu).replace("__PREFIX__",prefix).replace("__ROW__",str(row)).replace("__GROUP__",group)
    if deep:
        html=html.replace("height:2800px","height:8400px").replace("Math.min(50,","Math.min(150,")
    def body(path):
        if path=="/index":
            return html
        if path=="/item/"+str(row):
            return f"""<!doctype html><meta charset=utf-8><title>{group} · 最终报告</title>
            <main><h2>{group} · 已归档</h2><p>预览站点可能需要切换线路。</p>
            <a href="{prefix}/broken">只读预览</a>
            <a href="{prefix}/preview">备用只读预览</a>
            <button>立即付款</button><button disabled>进入编辑</button></main>"""
        if path=="/broken":
            return "<title>404 Not Found</title><h1>404 Not Found</h1>"
        if path=="/preview":
            return f"""<meta charset=utf-8><title>只读预览</title>
            <main><h1>{group} · 最终报告</h1><p>交付编号 {code}</p><p>状态 已归档</p></main>"""
        return "<title>其他资料</title><main>这不是目标组。</main>"
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path=urlsplit(self.path).path
            if not path.startswith(prefix+"/"):
                self.send_error(404)
                return
            path=path[len(prefix):]
            trail.append(path)
            data=body(path).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self,*args):
            pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        yield NS(base="http://127.0.0.1:"+str(server.server_port)+prefix,group=group,
                 code=code,row=row,trail=trail)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


class Offline:
    def __init__(self,test):
        self.test=test

    async def query(self,msgs,images,max_tokens):
        s=json.loads(msgs[-1].content)
        assert not images and "never-read-the-field" not in msgs[-1].content and self.test.base not in msgs[-1].content
        if s["标题"]=="只读预览":
            quote=next(t for t in s["当前正文"] if "交付编号" in t)
            return json.dumps(dict(action="answer",text=quote,quote=quote))
        for name in [self.test.group,"只读预览","交付归档"]:
            for row in s["入口"]:
                if name in row and not (name=="交付归档" and "已归档报告" in s["当前正文"]):
                    return json.dumps(dict(action="open",id=int(row.split()[0])))
        return json.dumps(dict(action="find",term=self.test.group))


async def run(test,online,interrupt,plain=False,inflight=False):
    browser=web_tasks.WebTasks(Path(tempfile.gettempdir())/"CueTern-virtual-list",headless=True)
    b=browser.browser
    options=NS(fixture=False,panel=win32gui.GetDesktopWindow(),web=browser)
    progress=[]
    dialog=Conversation()
    def record(kind,id=0,**data):
        if kind=="progress":
            progress.append(data["text"])
    def stop(*args,**kwargs):
        raise AssertionError("No desktop access is allowed in this benchmark")
    # Only the self-hosted random prefix is accepted in the test process.
    def local(url):
        return url.startswith(test.base+"/") and "?" not in url and "#" not in url
    with ExitStack() as scope:
        for module in (web_session,web_pages,web_view):
            scope.enter_context(patch.object(module,"public_url",local))
        scope.enter_context(patch.object(worker,"send",record))
        scope.enter_context(patch.object(worker.launch,"wait_for_target",stop))
        for name in ("make_backend","GuardedInput","launch_prefix"):
            scope.enter_context(patch.object(worker,name,stop))
        if not online:
            scope.enter_context(patch.object(worker.Job,"web_model",return_value=Offline(test)))
            scope.enter_context(patch.object(worker,"credential",stop))
        try:
            await b.start()
            await b.navigate(test.base+"/index")
            page=await web_pages.ready(b,lambda:None)
            browser.cursor=web_tasks.Cursor(dialog.work,web_intent.Route(()),kind="page",target=b.target,
                    document=b.document,page=page,stamp=time.monotonic())
            goal="阅读交付归档里「"+test.group+"」的最终报告，告诉我只读预览中显示的交付编号"
            if plain:
                goal=goal.replace("「","的").replace("」","")
            dispatched=asyncio.Event()
            if inflight:
                navigate=b.navigate
                async def pause_after_post(url):
                    reply=await navigate(url)
                    if url==test.base+"/preview" and not dispatched.is_set():
                        dispatched.set()
                        await asyncio.sleep(4)
                    return reply
                scope.enter_context(patch.object(b,"navigate",pause_after_post))
                interrupt=True
            started=time.monotonic()
            for index,msg in enumerate([goal,"继续啊"] if interrupt else [goal]):
                req=dict(id=index+1,text=msg,live=True,spoken=True,call=41)
                dialog.submit(req)
                job=worker.Job(req,dialog,options)
                job.task=asyncio.create_task(job.work())
                if interrupt and index==0:
                    while not job.task.done() and not (dispatched.is_set() if inflight else
                                                        any("正在向下" in line for line in progress)):
                        await asyncio.sleep(.02)
                    if not job.task.done():
                        job.abort("paused","模拟用户插话")
                await job.finish()
                if index==0 and interrupt:
                    assert dialog.status=="paused",dialog.status
            moves=sum("正在向下" in line for line in progress)
            result=dict(status=dialog.status,seconds=round(time.monotonic()-started,2),row=test.row+1,
                        expected=test.code,reply=dialog.reply,requests=index+1,scrolls=moves,
                        paths=test.trail,usage=dialog.meter.report())
            if not (dialog.status=="done" and test.code in dialog.reply and moves>=2 and
                    test.trail.count("/index")==1 and test.trail.count("/preview")==1 and
                    (online or "/broken" in test.trail) and not any(p.startswith("/item/") and
                    p!="/item/"+str(test.row) for p in test.trail)):
                raise AssertionError((result,progress[-16:]))
            return result
        finally:
            await browser.close()
            await worker.aclose_all()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--online",action="store_true")
    stage=parser.add_mutually_exclusive_group()
    stage.add_argument("--interrupt",action="store_true")
    stage.add_argument("--inflight",action="store_true")
    parser.add_argument("--plain",action="store_true")
    parser.add_argument("--deep",action="store_true")
    parser.add_argument("--seed",type=int)
    args=parser.parse_args()
    with directory(args.seed,args.deep) as test:
        print(json.dumps(asyncio.run(run(test,args.online,args.interrupt,args.plain,args.inflight)),
                         ensure_ascii=False),file=worker.OUT)
