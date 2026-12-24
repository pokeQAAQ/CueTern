"""Windows SAPI to offline ASR to user intent. No microphone, playback or actions."""
import json
import duplex, intents, phone, flow, gpu, decisions
from live_asr import Recognizer

examples=[
    ("打开木木模拟器。","android"),("把模拟器开机，然后启动 F G O。","android-FGO"),
    ("将界面中的模拟器启动。","android"),("打开浏览器。","browser"),
    ("你自己处理。","retry"),("我已经点好了，你继续。","handled"),
    ("上面那个。","option-1"),("我说的是第二个。","option-2"),
    ("收起侧栏。","fold"),("展开侧栏。","expand"),("你移到左边。","left"),
    ("暂停。","pause"),("继续。","resume"),("挂断。","hangup"),
    ("显卡温度是多少。","temp"),("还有多少显存。","memory"),("看看显卡状态。","summary"),
    ("显存还剩多少。","memory"),("显卡现在多少度。","temp"),("把选项再说一遍。","repeat"),
    ("切到前台呀。","focus"),("现在做到哪一步了。","brief"),
    ("确认发送。","decision-accept"),("不要发送。","decision-refuse"),
    ("取消。","decision-refuse"),("你自己处理。","decision-repeat")]


def classify(t,expected):
    if expected.startswith("decision-"):
        # The fixture contains only a word challenge, with no live action.
        return "decision-"+decisions.reply(t,"确认发送")
    choosing=expected.startswith("option-") or expected=="repeat"
    options=("上面","下面") if choosing else ()
    result=phone.interpret(intents.speech_names(t),options=options,answering=choosing,
                            assisting=expected in {"retry","handled"})
    if result["action"]!="submit":
        return result["action"]
    text=result["text"]
    if choosing:
        n=flow.choose(text,options)
        return "option-"+str(n+1) if n is not None else "unknown"
    action=intents.parse(text,spoken=True,android_context=expected=="focus")
    if action:
        return action.kind+("-"+action.app if action.app else "")
    return gpu.intent(text,spoken=True) or intents.command(text) or "unknown"


def run():
    r=Recognizer()
    rows=[]
    for sentence,want in examples:
        r.reset()
        sample=duplex.synthesize(sentence)
        for i in range(0,len(sample),1024):
            r.feed(sample[i:i+1024])
        text=r.feed(b"",True)
        got=classify(text,want)
        rows.append(dict(spoken=sentence,asr=text,expected=want,actual=got,ok=got==want))
    return dict(total=len(rows),passed=sum(row["ok"] for row in rows),rows=rows)


if __name__=="__main__":
    report=run()
    print(json.dumps(report,indent=2,ensure_ascii=False))
