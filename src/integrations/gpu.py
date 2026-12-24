"""On-demand, read-only GeForce information. Never change a driver setting."""
import ctypes as c
import os
from pathlib import Path
import re
from steer import key


class Memory(c.Structure):
    _fields_=[(n,c.c_ulonglong) for n in ("total","free","used")]


class Load(c.Structure):
    _fields_=[(n,c.c_uint) for n in ("gpu","memory")]


def intent(text,*,spoken=False):
    s=key(text)
    if len(s)>48:
        return ""
    s=re.sub(r"^(?:你|麻烦|请|现在|目前|当前|给我|帮我|查一下|查查|查看|查|看一下|看下|看看|告诉我|显示|读一下|报一下|这台电脑|电脑|我的|这台|咱们|的)*","",s)
    # Homophones are only useful for complete, read-only spoken questions.
    # Do not rewrite dictation or terms inside a search query.
    if spoken and re.fullmatch(r"(?:(?:还剩|还有|有|剩余|剩下)多少(?:险存|现存|显寸)|(?:险存|现存|显寸)(?:还剩|还有|有|剩|剩下|用了)多少)(?:啊|呢)?",s):
        return "memory"
    if not re.fullmatch(r"(?:(?:英伟达|nvidia)?(?:显卡|gpu|图形处理器|显存)|还有多少显存|剩余显存|还剩多少显存|有多少显存|是什么显卡|用的什么显卡)(?:现在|目前|当前|还有|还剩|剩余|有多少|怎么样|怎么样了|多少|剩多少|用了多少|还剩多少|多少度|温度|占用|状态|负载|占用率|使用情况|显存|型号|是|的|空闲|可用|和|及|几度|多高|多大|利用率|使用率|多少兆|如何|呢|啊|呀|情况|是什么|什么型号|还有多少|还有多少可用|有多热|有多高|有多大)*",s):
        return ""
    if "显存" in s and not re.search("温度|负载|显卡占用|gpu占用",s):
        return "memory"
    if re.search("几度|温度|多热|多少度",s) and not re.search("使用|占用|显存|负载",s):
        return "temp"
    return "summary"


def snapshot():
    path=Path(os.environ["SystemRoot"])/"System32"/"nvml.dll"
    nv=c.WinDLL(str(path),winmode=0x800)
    def call(name,types,*args):
        f=getattr(nv,name)
        f.argtypes=list(types)
        f.restype=c.c_int
        if f(*args)!=0:
            raise OSError(name)
    call("nvmlInit_v2",[])
    try:
        h=c.c_void_p()
        call("nvmlDeviceGetHandleByIndex_v2",[c.c_uint,c.POINTER(c.c_void_p)],0,c.byref(h))
        name=c.create_string_buffer(128)
        call("nvmlDeviceGetName",[c.c_void_p,c.c_char_p,c.c_uint],h,name,len(name))
        mem=Memory()
        call("nvmlDeviceGetMemoryInfo",[c.c_void_p,c.POINTER(Memory)],h,c.byref(mem))
        temp=c.c_uint()
        load=Load()
        call("nvmlDeviceGetTemperature",[c.c_void_p,c.c_uint,c.POINTER(c.c_uint)],h,0,c.byref(temp))
        call("nvmlDeviceGetUtilizationRates",[c.c_void_p,c.POINTER(Load)],h,c.byref(load))
        return dict(card=name.value.decode("utf8","replace"),temp=temp.value,load=load.gpu,
                    free=round(mem.free/2**30,2),total=round(mem.total/2**30,2),used=round(mem.used/2**30,2))
    finally:
        call("nvmlShutdown",[])


def report(kind):
    try:
        d=snapshot()
    except (OSError,AttributeError,KeyError):
        return "unverified","未能读取本机 NVIDIA 显卡状态。没有改动任何设置。"
    memory="显存可用 {free:g} GB，共 {total:g} GB。".format(**d)
    temp="显卡温度 {temp} °C。".format(**d)
    return "done",memory if kind=="memory" else temp if kind=="temp" else (
        "{card}\n使用率 {load}% · 温度 {temp} °C\n".format(**d)+memory)
