"""Small, frame-local clues for unfamiliar menus, settings and drawn controls."""

import re

_MARKS={"on":"已开","off":"已关","mixed":"部分开启","selected":"已选","unselected":"未选"}
_CONTEXT=re.compile(
    r"左右|右边|左边|右侧|左侧|上方|下方|最[上下左右]|第.{1,3}[行列排]|"
    r"当前(?:游戏|界面)|画面|游戏|开局|难度|设置|开关|保持|切换|选中|按钮|"
    r"每次|提示|依次|相同|一样|对应|指定|按顺序|照着|直到|哪个|颜色|图标|中间|第.{1,3}个|"
    r"turn (?:on|off)|switch|left|right|selected|match(?:ing)?|each time",re.I)
_AFTER=re.compile(r"(?:开始(?:游戏|玩|游玩)?|开局|进入(?:游戏|对局)|玩一局)(?:之?后|[，,。]|然后|再|接着|并)")
_SETUP=re.compile(r"难度|关卡|第.{1,3}关|新手|练习|训练|角色|选项|设置|选地图|调节|调整|"
                  r"(?:调|设|切)(?:到|成|为)|选择?(?:最|简单|普通|容易|困难|速度)")
_TASK=re.compile(r"暂停|继续游戏|切换|点[击按开]|按下|开启|关闭|关掉|"
                 r"告诉我|读出|查看|完成|收集|达到|得分|分数|得.{0,4}分|级别|"
                 r"移动|拖动|拖到|方向键|按键|操作|一轮|回合|直到|依次|再点|"
                 r"点(?:左|右|上|下|中间)|按(?:提示|顺序|照)|玩到|选中")


def depends_on_view(sentence):
    return bool(_CONTEXT.search(sentence or ""))


def needs_setup(sentence):
    return bool(_SETUP.search(sentence))


def play_request(sentence):
    # web_plan may prepend a fixed navigation outline. Its punctuation is
    # not evidence that the user supplied a further task after launch.
    m=re.search(r"。用户(?:原始)?要求为「(.+)」$",sentence)
    return m[1] if m else sentence


def after_entry(sentence):
    """A launch receipt cannot fulfill a further on-screen instruction."""
    sentence=re.sub(r"(?:载入|加载|准备|启动|初始化)完成","",play_request(sentence))
    s=re.sub(r"(?:不(?:用|要|需(?:要)?)|免|无须|无需)(?:再|去)?(?:点[击按]?|注册|登录|下载|安装|充值|付费|花钱)+","",sentence)
    s=re.sub(r"(?:点[击按]|选择|找到)(?:一个|一款|个)?(?:单机|单人|人机|开始游戏|开始|在线玩|网页版|网页|入口|直接能玩|能玩的|可以玩)", "",s)
    if _TASK.search(s) or needs_setup(s):
        return True
    transition=_AFTER.search(s)
    if not transition:
        return False
    tail=s[transition.end():].strip(" 。，,、！!就")
    return bool(tail and not re.fullmatch(r"(?:可以了?|行了?|好了?|行|好|停下|结束|直接玩|开始玩|自己玩|在线玩|即可|别管了)",tail))


def state_of(el):
    value=el.get("state")
    return value if isinstance(value,str) and value in _MARKS else ""


def state_note(text,options):
    """Retain only the user's unique, named settings. Values stay out of history."""
    stated=re.sub(r"\s+","",text)
    labels=[o.label for o in options]
    facts=[]
    for o in options:
        name=re.sub(r"\s+","",o.label)
        if (o.state in _MARKS and o.pid and o.runtime and 2<=len(name)<=20 and
                name in stated and labels.count(o.label)==1 and
                not any(name!=s and name in s and s in stated for s in labels)):
            facts.append(name+_MARKS[o.state])
    return "、".join(facts[:3])


def keep_state(text,label,state):
    """Only protect an explicit setting and an observed discrete state."""
    if not state or state not in _MARKS or not label or not 1<len(label)<=30:
        return False
    clean=re.sub(r"\s+|[「」“”]","",text)
    name=re.escape(re.sub(r"\s+","",label))
    if not name or len(re.findall(name,clean))!=1:
        return False
    end=r"(?=$|[,，。！、;；]|并|然后|接着|再|且|就|之后|同时|保持|但|不)"
    if re.search(r"(?:不要动|别动|别改|不调整|不要修改|不要改动|不要改)"+name+end,clean):
        return True
    if re.search(name+r"(?:保持原样|保持不变|不要动|别动|不变|不用改|不要改|不改)"+end,clean):
        return True
    verbs={"on":r"(?:打开|开启|启用|勾选)","off":r"(?:关闭|关掉|禁用|取消勾选)",
           "selected":r"(?:选中|切换到|切到|选择)"}
    if state not in verbs or re.search(r"(?:先|再|然后|先后).{0,6}(?:打开|关闭).{0,8}(?:打开|关闭)",clean):
        return False
    pattern=r"(?<!取消)"+verbs[state]
    return bool(re.search(pattern+name+end,clean) or re.search(name+pattern+end,clean))


def describe(opt):
    if opt.role=="Glyph":
        return ["图形","%s,%s"%opt.position]
    result=[opt.label,"画面文字" if opt.role=="Caption" else opt.role]
    if opt.state:
        result.append(_MARKS[opt.state])
    if opt.position:
        result.append("%s,%s"%opt.position)
    return result


def grouped_icons(image,rows):
    """Bounded, similarly sized glyphs with no text. Their meanings are unknown.

    Only advertise locations. A separate close-up must identify the requested
    symbol at the same location before any input is considered.
    """
    try:
        import cv2
        import numpy as np
    except ImportError:
        return []
    edges=cv2.Canny(np.asarray(image.convert("L")),55,140)
    contours,_=cv2.findContours(edges,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    found=[]
    for contour in contours[:3500]:
        x,y,w,h=cv2.boundingRect(contour)
        size=min(w,h)
        if (not 22<=size<=128 or max(w,h)>1.38*size or
                cv2.contourArea(contour)<.61*w*h or min(x,y,image.width-x-w,image.height-y-h)<4):
            continue
        cx,cy=x+w//2,y+h//2
        if any(abs(cx-a)<6 and abs(cy-b)<6 for a,b,_ in found):
            continue
        core=edges[y+h//5:y+h-h//5,x+w//5:x+w-w//5]
        if cv2.countNonZero(core)<max(10,size*.45):
            continue
        if any(abs(cx-s["x"]-s["w"]/2)<(w+s["w"])/2 and
               abs(cy-s["y"]-s["h"]/2)<(h+s["h"])/2 for line in rows for s in line):
            continue
        found.append((cx,cy,size))
        if len(found)>36:
            return []
    group=[(x,y) for x,y,size in found if any(
        abs(size-d)<=size*.25 and min(abs(a-x),abs(b-y))<size*.7 and
        size<max(abs(a-x),abs(b-y))<size*7 for a,b,d in found)]
    if not 2<=len(group)<=8:
        return []
    axis=0 if max(x for x,y in group)-min(x for x,y in group)>max(y for x,y in group)-min(y for x,y in group) else 1
    return sorted(group,key=lambda p:p[axis])


def button_like(image,word):
    """Require a contrasting bounded surface around a high-confidence caption.

    This is just a visual hint. Later OCR on the live crop and hit testing must
    independently recover the same caption near the proposed point.
    """
    width,height=image.size
    x,y,w,h=(float(word[k]) for k in ("x","y","w","h"))
    if not (8<=h<=max(32,height*.11) and 8<=w<=width*.45):
        return False
    def sample(x,y):
        if not (0<=x<width and 0<=y<height):
            return None
        return image.getpixel((int(x),int(y)))
    def delta(a,b):
        return max(abs(c-d) for c,d in zip(a,b)) if a and b else 0
    def edges(samples):
        base=samples[0]
        if not base:
            return None
        for i,p in enumerate(samples[1:]):
            if delta(base,p)>26 and i+2<len(samples) and delta(base,samples[i+2])>24:
                return base
        return None
    mid=x+w*.5,y+h*.5
    top=edges([sample(mid[0],y-h*(.12+.18*i)) for i in range(14)])
    bottom=edges([sample(mid[0],y+h*(1.12+.18*i)) for i in range(14)])
    if not top or not bottom or delta(top,bottom)>33:
        return False
    for direction,start in ((-1,x),(1,x+w)):
        edge=edges([sample(start+direction*h*(.21+.3*i),mid[1]) for i in range(24)])
        if not edge or delta(edge,top)>33:
            return False
    return True
