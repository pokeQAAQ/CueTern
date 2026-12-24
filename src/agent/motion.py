"""Parse a complete user scrolling request for both the desktop and the web."""
from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class Motion:
    direction:str
    count:int=1
    small:bool=False
    term:str=""
    activate:bool=False

    def encode(self):
        if self.count==1 and not self.small:
            return self.direction
        return f"{self.direction}:{self.count}:{int(self.small)}"

    @classmethod
    def decode(cls,value):
        direction,*parts=value.split(":")
        if direction not in {"down","up","start","end"}:
            raise ValueError("invalid scroll direction")
        if not parts:
            return cls(direction)
        if len(parts)!=2 or parts[1] not in ("0","1") or not 1<=int(parts[0])<=10:
            raise ValueError("invalid scroll length")
        return cls(direction,int(parts[0]),parts[1]=="1")


_COUNT=dict(zip("一二三四五六七八九十两",(*range(1,11),2)))
_MOVE=r"(?:滚动?|滑动?|翻动?|拉动?|滑一滑|翻一翻|滚一滚)"
_DIR=r"(?:(?:向|往|朝)?([上下])(?:面|方|边)?"+_MOVE+r"|"+_MOVE+r"(?:向|往|朝)?([上下])(?:面|方|边)?)"
_STOP=r"(?:停止|暂停|取消|不(?:要|用|许|想|需要|准)|别(?:再|往|向|滑|动|翻|点)|先别|怎么|如何|能不能|为什么|如果|[?？])"


def parse(text):
    if not isinstance(text,str) or not 1<=len(text)<=135 or re.search(_STOP,text) or re.search(r"[\r\n\t|\\]",text):
        return None
    raw=unicodedata.normalize("NFKC",text).strip(" ,。!、")
    raw=re.sub(r"^(?:(?:请|麻烦|帮我|给我|你|直接|自己|自个儿?|自动|一直|不停地?|再|接着|继续|慢慢地?|现在|先|把|在|将|这个|当前|网页|页面|界面|屏幕|列表|窗口|这里|里面|里|上面)[ ,]*)+","",raw)
    raw=re.sub(r"[吧啊呀啦哦呗]+$","",raw)
    raw=re.sub(r"^((?:向|往|朝)[上下])(?=找|查找|寻找|看看|看一下)",r"\1滚动",raw)
    raw=re.sub(r"^(滑动?|滚动?|翻动?)(?:屏幕|列表|网页|页面)((?:往|向)?[上下])",r"\2\1",raw)
    s=re.sub(r"\s+","",raw)
    end=re.fullmatch(r"(?:(?:往|向)?[上下])?(?:回|跳|去|到|"+_MOVE+r")到?(?:网页|页面|列表)?(?:最)?(底|顶|开头|结尾|末尾|上面|下面|上方|下方)(?:部|端)?",s)
    if end:
        return Motion("start" if end[1] in ("顶","开头","上面","上方") else "end")
    if s in ("翻到下一页","往下翻一页","下一屏","下翻一页","向下","往下","往下看","滑动屏幕","滚动屏幕","滚动页面","滑一下屏幕"):
        return Motion("down")
    if s in ("翻到上一页","上一屏","上翻一页","向上","往上","往上看"):
        return Motion("up")
    hit=re.match("^"+_DIR+r"(?:屏幕|页面|网页|列表)?",raw)
    if not hit:
        return None
    direction="down" if (hit[1] or hit[2])=="下" else "up"
    tail=raw[hit.end():].strip(" ,、")
    length=re.fullmatch(r"(?:(10|[1-9一二三四五六七八九十两])(?:个)?(?:页|屏幕?|次)|一下|看看|看一下|一点点?|点儿?|一些|一小段|一段(?:距离)?|一会儿?|一页)?",tail.replace(" ",""))
    if length:
        n=length[1]
        return Motion(direction,(_COUNT.get(n) or int(n)) if n else 1,
                      tail in {"一点","点","一点点","点儿","一些","一小段"})
    tail=re.sub(r"^(?:直到|直至)?(?:找到|查找|寻找)(?:并且?|然后|再)(?=打开|点开|点击)","",tail)
    target=re.fullmatch(r"(?:直到|直至|一直|然后|再|并|帮我|给我|去|到|,|\s)*"
                        r"(?:找到|看到|看见|查找|找一下|找|寻找|搜索|直到|直至|到|点击|点开|打开)"
                        r"\s*(.{1,58}?)(?:为止)?(?:[, ]*(?:然后|之后|再|并且|并|接着|后|就|给我|帮我)*"
                        r"(点击|点开|打开|点一下|点)(?:它|这个|一下)?)?",tail)
    if target:
        term=target[1].strip(" 「」“”‘’\"")
        if (re.fullmatch(r"[\w\u3400-\u9fff .()+#\-]{1,45}",term)
                and not re.search("然后|顺便|之后|点击|再点|打开|并且|告诉我|直到|找到|看到|输入|密码|验证码",term)):
            return Motion(direction,term=term,activate=bool(target[2] or re.match("^(?:然后|再|并)?(?:点击|点开|打开)",tail)))
    return None
