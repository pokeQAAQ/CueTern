"""Per-decision Flash thinking. Network tools live on a separate text-only channel."""
from dataclasses import dataclass, field
import re
from urllib.parse import urlsplit

from freefall.providers._http import sse_json
from freefall.providers.base import ProviderError, StreamTiming


@dataclass(frozen=True)
class Level:
    effort:str
    tokens:int
    seconds:int


# max_tokens includes thinking. Tight action-only limits would truncate the answer.
PLAN=Level("high",2048,45)
CHOOSE=Level("high",1024,30)
STEP=Level("low",1152,32)
REVIEW=Level("high",2304,50)
RESEARCH=Level("high",3200,90)


def supported(provider):
    return (getattr(provider,"vendor","")=="deepseek" and
            getattr(provider,"model","")=="deepseek-flash" and
            getattr(provider,"base_url","").rstrip("/")=="https://api.deepseek.com")


def host(url):
    try:
        ref=urlsplit(url)
        name=ref.hostname or ""
        if (ref.scheme=="https" and not ref.username and not ref.password and
                re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,61}\.)+[a-z]{2,20}",name) and len(name)<=90):
            return name
    except (ValueError,TypeError,AttributeError):
        pass
    return ""


@dataclass
class Result:
    timing:StreamTiming=field(default_factory=StreamTiming)
    reasoning:int=0
    searches:int=0
    fetches:int=0
    sources:list=field(default_factory=list)
    excerpts:list=field(default_factory=list)

    def received(self,call):
        if not isinstance(call,dict) or call.get("status")!="completed":
            return
        for row in (call.get("sources") or [])[:10]:
            if not isinstance(row,dict):
                continue
            name=host(row.get("url",""))
            snippet=row.get("snippet")
            if not name or not isinstance(snippet,str):
                continue
            snippet=" ".join(snippet.split())[:420]
            if (12<=len(snippet) and (name,snippet) not in self.excerpts and
                    len(self.excerpts)<10 and sum(n==name for n,_ in self.excerpts)<3):
                self.excerpts.append((name,snippet))

    def usage(self,usage):
        self.timing.input_tokens=usage.get("prompt_tokens")
        self.timing.output_tokens=usage.get("completion_tokens")
        self.reasoning=int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        tools=usage.get("server_tool_use") or {}
        self.searches=int(tools.get("tool_search") or 0)
        self.fetches=int(tools.get("tool_fetch") or 0)

    def citations(self,items):
        # A URL in generated prose is not evidence. Retain only cited host names.
        for item in items or ():
            if not isinstance(item,dict) or item.get("type")!="url_citation":
                continue
            link=item.get("url_citation")
            if isinstance(link,dict) and (name:=host(link.get("url",""))):
                if name not in self.sources and len(self.sources)<4:
                    self.sources.append(name)


async def run(provider,job,level,messages,images,result,*,reference=None):
    """Return only a completed final answer. Never replay chain-of-thought or tool data."""
    if not supported(provider):
        raise ValueError("Unsupported planning endpoint")
    if level is RESEARCH:
        from research import Reference
        if images or messages or not isinstance(reference,Reference) or not reference.valid(job):
            raise ValueError("Search accepts only an independent public question")
        messages=reference.messages()
    elif reference is not None:
        raise ValueError("Tools are not available to action requests")
    data=provider.payload(messages,images,level.tokens)
    data.pop("temperature",None)
    data.pop("tools",None)
    data.update(thinking={"type":"enabled"},reasoning_effort=level.effort)
    if level is RESEARCH:
        data["tools"]=[{"type":"deepseek_web_search"}]
        data["safety_check"]={"level":"high"}
    timing=result.timing
    parts=[]
    end=None
    count=0
    async for ev in sse_json(provider.base_url.rstrip("/")+"/chat/completions",
                             headers=provider.headers(),payload=data,timing=timing,
                             base_url=provider.base_url,model_spec=provider.name):
        if job.kill.stopped or job.reason:
            import asyncio
            raise asyncio.CancelledError
        if ev.get("usage"):
            result.usage(ev["usage"])
        if "error" in ev:
            raise ProviderError("Flash could not finish the current decision")
        for choice in ev.get("choices") or ():
            delta=choice.get("delta") or {}
            if level is RESEARCH:
                tool=choice.get("server_tool_event") or {}
                if tool.get("type")=="call_started":
                    count+=1
                    if count<=4:
                        job.progress("正在联网查阅资料" if count==1 else "正在比对不同来源")
                elif tool.get("type")=="call_completed":
                    result.received(tool.get("call"))
                result.citations(delta.get("annotations"))
            if text:=delta.get("content"):
                timing.mark_token()
                parts.append(text)
            if reason:=choice.get("finish_reason"):
                end=reason
    timing.mark_done()
    timing.truncated=end=="length"
    if end not in ("stop","length","content_filter"):
        raise ProviderError("Incomplete Flash response")
    if end!="stop" or (level is RESEARCH and not (result.searches and (result.sources or result.excerpts))):
        return ""
    return "".join(parts)
