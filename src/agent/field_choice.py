"""A short-lived choice among rows of the same verified application.

Only the current conversation may use it. The order and identities must be
read again at selection time. No window image or choice is serialized.
"""
from dataclasses import dataclass
import re
import time

from steer import key


@dataclass(frozen=True,repr=False)
class Offer:
    session:tuple
    goal:str
    source:str
    identities:tuple
    expires:float
    options:tuple
    bar:object=None
    area:tuple=()

    def valid(self,flow):
        return bool(self.session and self.session==flow.field_session and not self.session[2]
                    and self.goal==flow.goal and time.monotonic()<self.expires
                    and not flow.effect and not flow.pending_write)

    @property
    def prompt(self):
        n=len(self.identities)
        if n==1:
            msg="只核实到一个匹配项，其他结果还不确定。选这个，还是取消？"
        else:
            msg=f"有 {n} 个同名匹配项。按从上到下的顺序选第几个？也可以说「随便选一个」。"
        return "｜".join([msg,*self.options])


def options(n):
    return {1:("选这个","取消"),2:("上面那个","下面那个"),3:("最上面","中间","最下面")}.get(n,())


def delegated(text):
    s=key(text)
    if len(s)>36:
        return False
    if re.fullmatch(r"(?:那就|那)?(?:请|麻烦)?(?:你(?:来|自己|帮我)?|帮我)(?:选|挑|选择|挑选)(?:一|1)?(?:个|条|项)(?:吧|就行|好了|啊)?",s):
        return True
    return bool(re.fullmatch(
        r"(?:那就|就|那)?(?:请|麻烦)?(?:你)?(?:帮我|直接)?"
        r"(?:(?:随便|任意|随机|自己)(?:挑|选|选择|挑选|点)(?:一|1)?(?:个|条|项)?"
        r"|随便(?:一个)?|任选一个|都可以|都行|哪个都行|你选|你来选|你决定|你自己决定)(?:吧|就行|好了|啊)?",s))


def answer(text,count):
    from flow import choose
    s=re.sub(r"(?:吧|呀|啊)$","",key(text))
    if delegated(text):
        return 0
    if count==1 and re.fullmatch(r"(?:我选|我选择|选|选择|就选|就要|就用|就是|就)这[个项条]",s):
        return 0
    if s in {"第一个","第1个","上面那个","最上面那个"}:
        return 0
    if s in {"最后一个","最下面那个"} or (count==2 and s=="下面那个"):
        return count-1
    labels=options(count) if 2<=count<=3 else tuple(f"第{i+1}个匹配项" for i in range(count))
    return choose(s,labels)


def lost(dialog):
    """A restored question supplies context, never live candidate identities."""
    return bool(dialog.status in {"partial","asked"} and getattr(dialog,"diagnostics",None) and
                dialog.diagnostics[-1].get("cause") in {"duplicate_target","result_changed"})


def decline(text):
    """Only whole replies count. A new instruction may contain these words."""
    return bool(re.fullmatch(
        r"(?:那就|那)?(?:请|你)?(?:暂时|现在|先|都)?"
        r"(?:取消(?:任务|选择|发送)?|算了|停止|都不对|不对|不是这个|"
        r"(?:别|不要|不用|不)(?:再|继续|帮我|替我)?(?:选|选择|挑|发|发送|发出去|操作)(?:了)?|"
        r"我(?:来|自己|自己来)(?:选|挑|选择|挑选|处理|操作)(?:(?:一|1)?[个项条])?)"
        r"(?:吧|啊)?",key(text)))


def respond(flow,dialog,msg):
    """Consume a fresh, explicit reply, never an automatic fallback."""
    offer=flow.field_offer
    flow.field_offer=None
    flow.field_index=None
    flow.field_reply=""
    text=flow.utterance
    from flow import choose
    if not offer and not lost(dialog):
        return False
    count=len(offer.identities) if offer else 0
    if (decline(text)
            or count==1 and choose(re.sub(r"(?:吧|呀|啊)$","",key(text)),offer.options)==1):
        flow.field_reply="cancel"
        flow.field_session=flow.bound_app=None
        flow.mode="clarify"
        flow.rejoining=False
        return True
    index=answer(text,count or 9)
    if index is None and flow.mode not in {"retry","continue"} and not re.fullmatch(
            r"(?:(?:我选|我选择|选|选择|点|就选)?第?[0-9一二三四五六七八九十两]+(?:个|项|条|个匹配项)?"
            r"|(?:我选|我选择|选|选择|就选|就要|就用|就是|就)这[个项条]|中间|最上面|最下面|上面那个|下面那个"
            r"|(?:先|请|你)?(?:别|不要|不准)(?:随便|乱|随机|自己|替我|帮我)(?:选|选择|挑)(?:(?:一|1)?[个项条])?"
            r"|我还没说完|等一下|等等)(?:吧|啊)?",key(text)):
        return False
    if (not offer or not offer.valid(flow) or dialog.status!="asked" or not dialog.live or dialog.restored
            or msg.get("live") is not True or msg.get("point") or msg.get("fresh")):
        flow.field_reply="expired"
        flow.field_session=None
        flow.bound_app=None
        flow.mode="clarify"
        return True
    flow.field_offer=offer
    if index is None:
        flow.mode="clarify"
        flow.field_reply="repeat"
        return True
    flow.field_index=index
    flow.mode="continue"
    flow.rejoining=True
    flow.bound_app=offer.session[:2]
    flow.action=flow.sequence=None
    flow.click_guard=None
    flow.advance="正在复核同名列表和选择"
    return True


def resolve(path,job,source,identities,*,uncertain=False,bar=None,area=()):
    """Return a fresh row index or yield a question to text and voice."""
    import asyncio
    flow=job.dialog.work
    offer=flow.field_offer
    identities=tuple(identities)
    if path.selection:
        previous_source,previous,selected=path.selection
        if source!=previous_source or identities!=previous or not path.action.current(job):
            path.end(job,"result_changed")
        return selected
    if offer:
        index=flow.field_index
        if (not offer.valid(flow) or source!=offer.source or offer.identities!=identities
                or type(index) is not int or not 0<=index<len(identities)
                or not path.action.current(job)):
            path.end(job,"result_changed")
        flow.field_index=flow.field_offer=None
        path.selection=source,identities,index
        job.decisions["choice_applied"]=1
        job.progress(f"已核实原列表，选择第 {index+1} 个匹配项",True)
        return index
    if len(identities)==1 and not uncertain:
        return 0
    if (not identities or len(identities)>9 or len(set(identities))!=len(identities)
            or not flow.field_session or flow.field_session[2] or flow.pending_write or flow.effect
            or job.kill.stopped or job.skips or not path.action.current(job)):
        path.end(job,"duplicate_target")
    offer=Offer(flow.field_session,flow.goal,source,identities,time.monotonic()+120,
                options(len(identities)),bar,area)
    flow.field_offer=offer
    job.decisions["choice_count"]=len(identities)
    job.blocker="duplicate_target"
    job.abort("asked",offer.prompt)
    raise asyncio.CancelledError
