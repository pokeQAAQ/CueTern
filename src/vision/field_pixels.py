"""Local OCR, layout labels and the visible input caret. Never inject input."""
import asyncio
import ctypes
from ctypes import wintypes as wt
import math
import re
import unicodedata

import win32gui
import win32process

import field_layout
from field_layout import Word,crop
import locator
from freefall.act.mapping import Mapping


def compact(text):
    return re.sub(r"\s+","",unicodedata.normalize("NFC",text or ""))


def words(lines,origin=(0,0),scale=1):
    """Join only adjacent glyphs. Keep boundaries around complete labels."""
    for row in lines:
        for start,a in enumerate(row):
            if start and a["x"]-row[start-1]["x"]-row[start-1]["w"]<a["h"]*.36:
                continue
            raw=""
            top,bottom=math.inf,-math.inf
            for k in range(start,min(len(row),start+60)):
                b=row[k]
                if k>start and b["x"]-row[k-1]["x"]-row[k-1]["w"]>b["h"]*.95:
                    break
                raw+=b["label"]
                # A final full stop is much shorter than its neighbours.
                # Use the ink envelope of all glyphs to keep the first line.
                mid=b["y"]+b["h"]*.5
                y=(b.get("ly",mid)+b.get("ry",mid))*.5
                top=min(top,y-b["h"]*.5)
                bottom=max(bottom,y+b["h"]*.5)
                if k+1<len(row) and row[k+1]["x"]-b["x"]-b["w"]<b["h"]*.36:
                    continue
                # Windows OCR groups words in a deskewed image. Its original
                # line endpoints are needed to map a hit back to live pixels.
                left=a.get("lx",a["x"])
                right=b.get("rx",b["x"]+b["w"])
                width=round((right-left)/scale)
                height=round((bottom-top)/scale)
                if width>0 and height>0:
                    yield Word(raw.strip(),origin[0]+round((left+right)/(2*scale))-width//2,
                               origin[1]+round((top+bottom)/(2*scale))-height//2,width,height)


def unique(rows):
    results=[]
    for el in rows:
        if not any(math.dist(e.point,el.point)<max(10,el.h*.72) for e in results):
            results.append(el)
    return results


def same(text,target):
    if re.fullmatch(r"[\u3400-\u9fff]+",target):
        return compact(text)==target
    return text==target


def snapshot(job,frame):
    a=job.field_action
    image=job.locator.screen.latest
    if not frame or image is None or not a.current(job):
        return None
    mapping=Mapping.for_frame(frame)
    ox,oy=round(mapping.origin_x),round(mapping.origin_y)
    left,top,right,bottom=win32gui.GetWindowRect(a.hwnd)
    x,y=max(ox,left),max(oy,top)
    r,b=min(ox+image.width,right),min(oy+image.height,bottom)
    if r-x<320 or b-y<220 or r-x<.93*(right-left) or b-y<.92*(bottom-top):
        return None
    return (x,y),image.crop((x-ox,y-oy,r-ox,b-oy))


def unobstructed(job,el):
    p=el.point
    return not job.inside(p) and locator.root_at(p)==job.app_window


def exact(rows,target):
    return unique([e for e in rows if same(e.name,target)])


def classify(rows,area,a):
    x,y,w,h=area
    search=unique([e for e in rows if e.point[1]<=y+h*.24 and is_search(e.name)])
    send=unique([e for e in rows if e.point[1]>=y+h*.6 and
                 re.fullmatch(r"(?:发送|send)(?:[（(]s[）)])?",compact(e.name),re.I)])
    auth=any(re.fullmatch(r"(?:登录|登陆|进入微信|请登录|扫码登录|正在登录|正在进入|切换账号|"
                          r"请在手机上确认|密码登录|二维码登录|验证身份|log\s*in|sign\s*in)",compact(e.name),re.I)
             and x+.16*w<e.point[0]<x+.84*w for e in rows)
    return search,send,exact(rows,a.item),exact(rows,a.body),auth


def is_search(label):
    # OCR can join a magnifying glass to the placeholder.
    return re.fullmatch(r"[QO0o◎○◯⌕🔍]?((?:搜索|查找)(?:联系人)?|search|find)(?:[（(]Ctrl\+F[）)])?",
                        compact(label),re.I)


def bars(img,origin):
    """Find long, shallow, filled fields by their edges across themes and DPI."""
    import numpy as np
    import cv2
    w,h=img.size
    band=np.array(img.convert("L"))[:int(h*.27)]
    found=[]
    for lo,hi in ((8,22),(25,70)):
        edges=cv2.Canny(band,lo,hi)
        edges=cv2.morphologyEx(edges,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
        contours,_=cv2.findContours(edges,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x,y,b,t=cv2.boundingRect(contour)
            if (not 16<=t<=min(95,h*.13) or not max(80,3.2*t)<=b<=w*.78
                    or cv2.contourArea(contour)<b*t*.70):
                continue
            interior=band[y+3:y+t-3,x+4:x+b-4]
            bg=np.median(interior)
            quiet=np.abs(interior-bg)<10
            if quiet.mean()<.65 or not (quiet[:,-b//3:].mean()>.90 or quiet[:,b//3:2*b//3].mean()>.94):
                continue
            found.append(Word("",origin[0]+x,origin[1]+y,b,t))
    return unique(sorted(found,key=lambda x:-x.w*x.h))[:6]


def inside(box,e,slack=0):
    x,y=e.point
    return (box.x-slack<=x<box.x+box.w+slack and box.y-slack<=y<box.y+box.h+slack)


def boost(img):
    from PIL import ImageOps
    return ImageOps.autocontrast(img.convert("L"),cutoff=.15).resize((img.width*3,img.height*3)).convert("RGB")


async def small_text(native,shot,box,hint):
    place=(box.x,box.y)
    src=boost(crop(shot,box))
    results=list(words(await native.read(src,hint),place,3))
    if not any(same(r.name,hint) or (hint=="搜索" and is_search(r.name)) for r in results):
        results+=list(words(await asyncio.to_thread(locator.local_read,src),place,3))
    return results


async def scan(native,shot,box,hint,*,color=False):
    """Magnify a column in overlapping strips within Windows OCR's size limit."""
    import numpy as np
    from PIL import Image,ImageOps
    raw=crop(shot,box).convert("RGB")
    if color:
        # Highlighted search results can have very low luminance contrast.
        a=np.array(raw,dtype=np.int16)
        bg=np.median(a,axis=(0,1))
        strength=np.abs(a-bg).max(axis=2)
        raw=Image.fromarray(np.clip(255-strength*2,0,255).astype("uint8"))
    else:
        raw=ImageOps.autocontrast(raw.convert("L"),cutoff=.1)
    scale=min(2.5,1160/raw.width)
    height=int(min(794,720000/(scale*raw.width))/scale)
    offset=0
    seen=[]
    while offset<raw.height:
        end=min(raw.height,offset+height)
        src=raw.crop((0,offset,raw.width,end)).resize((round(raw.width*scale),round((end-offset)*scale)))
        seen.extend(words(await native.read(src,hint),(box.x,box.y+offset),scale))
        if end>=raw.height:
            break
        offset=end-56
    return seen


async def read_literal(native,shot,region,span,body):
    """One exact label must cover the entire ink extent.

    The first reader can recognize the words but return a loose text box.
    In that case try a contrast crop before rejecting the observation.
    """
    hits=exact(await small_text(native,shot,region,body),body)
    if not hits or (len(hits)==1 and not field_layout.covers(span,hits[0])):
        hits=exact(await scan(native,shot,region,body,color=True),body)
    if len(hits)==1 and field_layout.covers(span,hits[0]):
        return hits[0]
    return None


def profile_marks(shot,box):
    """Square icons aligned with a result row. Do not match web suggestions."""
    import cv2
    import numpy as np
    img=np.array(crop(shot,box).convert("RGB"),dtype=np.int16)
    contrast=np.abs(img-np.median(img,axis=(0,1))).max(axis=2)
    shapes=[]
    for limit in (28,55):
        mask=(contrast>limit).astype(np.uint8)
        mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
        for contour in cv2.findContours(mask,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)[0]:
            x,y,w,h=cv2.boundingRect(contour)
            if (x<=box.w*.32 and 20<=h<=min(108,box.w*.36) and .75*h<=w<=1.33*h
                    and cv2.contourArea(contour)>.52*w*h):
                shapes.append(Word("",box.x+x,box.y+y,w,h))
    marks=unique(shapes)
    # A square glyph inside the name column can have a closed contour.
    # When it already sits beside a larger icon it is not a second avatar.
    return [m for m in marks if not any(o.h>=m.h*1.5 and beside(m,o) for o in marks)]


def beside(el,mark):
    return (-2<=el.x-mark.x-mark.w<mark.w*1.6 and abs(el.point[1]-mark.point[1])<mark.h*.61
            and mark.h>=1.16*el.h)


_SUGGESTION=re.compile(r"搜一搜|网页|网络搜索|搜索结果|搜索聊天记录|查找聊天记录|小程序|搜索|搜更多|"
                      r"查找|搜全网|searchtheweb|findmessages|searchfor|^search$",re.I)
_SECTION=re.compile(r"^(?:联系人|好友|我的好友|聊天|群聊|最近使用|常用联系人|功能|通讯录|"
                    r"contacts?|people|chats?|friends?|groups?|recent)$",re.I)
_SECONDARY=re.compile(r"^(?:聊天记录|聊天文件|历史记录|搜索建议|网络|更多搜索|小程序|服务|"
                      r"公众号|消息记录|搜一搜|收藏|网页|网页搜索|messages?|history|web|files?)$",re.I)


def section(el,rows):
    tags=[]
    for e in rows:
        if e.point[1]>=el.y or e.x>=el.x+el.h:
            continue
        caption=compact(e.name).strip("·•:：>›")
        caption=re.sub(r"[（(]?\d{1,4}[)）]?$","",caption)
        if _SECTION.fullmatch(caption):
            tags.append((e.point[1],1))
        elif _SECONDARY.fullmatch(caption):
            tags.append((e.point[1],-1))
    return max(tags,default=(0,0))[1]


def suggestion(el,rows):
    return section(el,rows)<0 or any(e!=el and abs(e.point[1]-el.point[1])<el.h*.8 and
               e.x<=el.x+el.w and _SUGGESTION.search(compact(e.name)) for e in rows)


def avatar(el,icons):
    marks=[s for s in icons if beside(el,s)]
    if marks:
        return min(marks,key=lambda m:(abs(el.point[1]-m.point[1]),-m.w*m.h))


def result_rows(target,rows,box,icons):
    """Several OCR passes may read the same name from one physical row."""
    grouped={}
    for el in exact(rows,target):
        if not inside(box,el) or suggestion(el,rows):
            continue
        mark=avatar(el,icons)
        if not mark:
            continue
        prior=grouped.get(mark)
        if not prior or abs(el.point[1]-mark.point[1])<abs(prior.point[1]-mark.point[1]):
            grouped[mark]=el
    return sorted(grouped.values(),key=lambda e:(e.y,e.x))


def complete_name(shot,pane,el,mark):
    """Reject a label ending inside the name, even if OCR dropped the suffix."""
    if not mark:
        return True
    import numpy as np
    left=max(mark.x+mark.w+1,el.x-el.h)
    right=min(pane.x+pane.w,el.x+el.w+el.h)
    top=max(pane.y,el.y)
    bottom=min(pane.y+pane.h,el.y+el.h)
    if right<el.x+el.w+2 or bottom-top<5 or left>=right:
        return False
    band=Word("",left,top,pane.x+pane.w-left,bottom-top)
    rgb=np.array(crop(shot,band).convert("RGB"),dtype=np.int16)
    # Estimate the background over the full column, including the blank
    # area to the right of a bold name. Only inspect adjacent strokes.
    bg=np.median(rgb,axis=(0,1))
    rgb=rgb[:,:right-left]
    ink=np.abs(rgb-bg).max(axis=2)>28
    # Sparse strokes at the edge can belong to the matched glyph. Look for
    # an adjacent run extending materially past its outer edge on either side.
    for side in (ink[:,:max(0,el.x-left)][:,::-1],ink[:,el.x+el.w-left:]):
        yy,xx=np.where(side)
        if (len(xx)>=max(6,el.h*.5) and xx.min()<=el.h*.38 and xx.max()>=max(4,el.h*.40)
                and yy.max()-yy.min()>=el.h*.40):
            return False
    return True


async def read_unmatched(native,shot,pane,target,rows,marks,active):
    """A column OCR pass can merge an avatar with a short adjacent name.

    Read only the text beside unaccounted icons. Keep the whole available
    name column, so a prefix cannot become an exact match by cropping.
    """
    seen={avatar(hit,marks) for hit in result_rows(target,rows,pane,marks)}
    extra=[]
    checks=unknown=0
    for mark in sorted(marks,key=lambda m:m.y):
        if mark in seen:
            continue
        left=mark.x+mark.w+2
        band=Word("",left,mark.y,pane.x+pane.w-left-1,mark.h)
        if (band.w<32 or suggestion(band,rows)
                or clean_box(crop(shot,band))):
            continue
        if checks>=9:
            unknown+=1
            continue
        if not active():
            break
        checks+=1
        labels=await small_text(native,shot,band,target)
        readable=[el for el in labels if inside(band,el) and beside(el,mark)
                  and el.x>=band.x and el.x+el.w<band.x+band.w-1
                  and re.search(r"[\u3400-\u9fffA-Za-z0-9]",el.name)]
        matches=[el for el in exact(readable,target) if not suggestion(el,rows+labels)
                 and complete_name(shot,pane,el,mark)]
        if matches:
            extra.extend(matches)
        elif not readable:
            unknown+=1
    return extra,checks,unknown


async def review_rows(native,shot,pane,target,active,stats):
    """Cross-check the column with independent evidence from each icon row."""
    rows=await scan(native,shot,pane,target,color=True)
    marks=profile_marks(shot,pane)
    if len(exact(rows,target))>1 or not result_rows(target,rows,pane,marks):
        rows+=await scan(native,shot,pane,target)
    if len(exact(rows,target))>1 or not result_rows(target,rows,pane,marks):
        raw=await asyncio.to_thread(locator.local_read,crop(shot,pane))
        rows+=list(words(raw,(pane.x,pane.y)))
    labels=[el for el in rows if not same(el.name,target) or complete_name(shot,pane,el,avatar(el,marks))]
    extra,checks,unknown=await read_unmatched(native,shot,pane,target,labels,marks,active)
    stats.update(row_crops=checks,recovered_rows=len(extra),unread_rows=unknown,short_labels=len(rows)-len(labels))
    return labels+extra,marks,unknown


def unresolved(rows,possible,hits,marks):
    """Keep genuine lookalikes. Ignore only explained echoes and secondary rows."""
    if not hits:
        return possible
    first=hits[0]
    primary=section(first,rows)==1
    anchors={avatar(hit,marks) for hit in hits}
    rest=[]
    for el in possible:
        if el in hits or suggestion(el,rows):
            continue
        mark=avatar(el,marks)
        if mark and mark in anchors:
            continue
        if not mark and el.point[1]<first.y and section(el,rows)==0:
            # Suggestions and the search echo may precede a labelled group.
            if primary or (el.x+el.w/2<first.x and el.y+el.h<first.y-first.h):
                continue
        if any(abs(el.point[1]-h.point[1])<=max(h.h,el.h)*.60 and
               min(h.x+h.w,el.x+el.w)-max(el.x,h.x)>=min(h.w,el.w)*.64 for h in hits):
            continue
        rest.append(el)
    return rest


def competing(rows,ambiguous,hits,marks):
    return len(hits)>1 or bool(unresolved(rows,ambiguous,hits,marks))


def row_key(shot,mark):
    """An in-memory fingerprint of the avatar and its visible list position."""
    import hashlib
    thumb=crop(shot,mark).convert("RGB").resize((16,16))
    return mark.point,hashlib.sha256(thumb.tobytes()).digest()


class _ThreadInfo(ctypes.Structure):
    _fields_=[("size",wt.DWORD),("flags",wt.DWORD),("active",wt.HWND),("focus",wt.HWND),
              ("capture",wt.HWND),("menu",wt.HWND),("move",wt.HWND),("caret",wt.HWND),("bounds",wt.RECT)]


def focus(hwnd,box):
    """Check ownership, then look for a native edit caret within this field."""
    info=_ThreadInfo()
    info.size=ctypes.sizeof(info)
    if (not ctypes.windll.user32.GetGUIThreadInfo(0,ctypes.byref(info)) or info.active!=hwnd
            or not info.focus or win32gui.GetAncestor(info.focus,2)!=hwnd or info.menu or info.move):
        return False,False
    if info.caret and win32gui.GetAncestor(info.caret,2)==hwnd:
        b=info.bounds
        x,y=win32gui.ClientToScreen(info.caret,(b.left,(b.top+b.bottom)//2))
        if box.x<=x<box.x+box.w and box.y<=y<box.y+box.h:
            return True,(x,y)
    return True,None


def blink(a,b):
    """A thin insertion point must blink in-place. A redraw is not a caret."""
    import numpy as np
    if a.size!=b.size:
        return False
    changed=np.abs(np.asarray(a.convert("L"),dtype=np.int16)-np.asarray(b.convert("L"),dtype=np.int16))>42
    yy,xx=np.where(changed)
    if len(xx)<8:
        return False
    w,h=int(xx.max()-xx.min()+1),int(yy.max()-yy.min()+1)
    if (w<=4 and 9<=h<=65 and h>=w*4 and len(np.unique(yy))>=.86*h
            and xx.min()<=a.width*.42 and yy.min()<=a.height*.67):
        return int(xx.min()),int((yy.min()+yy.max())//2)
    return False


def focus_window():
    info=_ThreadInfo()
    info.size=ctypes.sizeof(info)
    return info.focus if ctypes.windll.user32.GetGUIThreadInfo(0,ctypes.byref(info)) else None


def clean_box(img):
    """Ignore a narrow caret but never a glyph, attachment, or selection."""
    import numpy as np
    if img.width<28 or img.height<10:
        return False
    pixels=np.array(img.convert("RGB"),dtype=np.int16)
    bg=np.median(pixels,axis=(0,1))
    y,x=np.where(np.abs(pixels-bg).max(axis=2)>24)
    if len(x)==0:
        return True
    return bool(x.max()-x.min()<=2 and 8<=y.max()-y.min()<=64 and x.min()<img.width*.33)


def body_box(box,lookup):
    if not lookup:
        return box
    # Exclude the left-hand glass and the clear icon, not the text.
    pad=min(5,max(2,round(box.h*.12)))
    left=min(round(box.h*.78),box.w//5)
    return Word("",box.x+left,box.y+pad,box.w-left-min(box.h,box.w//5),box.h-pad*2)


def placeholder(box,image,caret,labels):
    """A native insertion point at the beginning of a labelled, empty field."""
    if not caret or not labels:
        return False
    x,y=caret
    if x-box.x>min(box.w*.29,box.h*1.42):
        return False
    import numpy as np
    pixels=np.array(image.convert("L"),dtype=np.int16)
    for el in labels:
        if not is_search(el.name) or not inside(box,el):
            continue
        if not el.x-.42*box.h<=x<=el.x+box.h or abs(y-el.point[1])>.33*box.h:
            continue
        tail=el.x+el.w-box.x+round(box.h*.17)
        band=pixels[round(box.h*.21):round(box.h*.79),tail:box.w-round(box.h*.28)]
        if not band.size or band.shape[1]<box.h:
            continue
        # The active field can shrink as a cancel/clear tool appears. Verify
        # the text run immediately following the label, excluding that tool.
        delta=np.abs(band-np.median(band[:,:box.h]))
        ink=np.flatnonzero(np.max(delta,axis=0)>22)
        free=int(ink[0]) if ink.size else band.shape[1]
        columns=np.count_nonzero(delta>22,axis=0)
        starts=np.flatnonzero(columns[round(box.h*.12):]>=2)
        run=int(starts[0]+round(box.h*.12)) if starts.size else len(columns)
        # A placeholder at the leading native caret, separated by at least
        # a whole field height from a distinct trailing control.
        if free>=max(box.h,el.h*1.5) or (
                np.count_nonzero(columns[:round(box.h*.12)])<=2 and run>=max(box.h,band.shape[1]*.62)):
            return True
    return False


def entry_strip(box,caret):
    x,y=caret
    pad=max(3,round(box.h*.16))
    return Word("",x-2,box.y+pad,box.x+box.w-x+2-pad,box.h-2*pad)


def ink_extent(img):
    import numpy as np
    a=np.array(img.convert("L"),dtype=np.int16)
    yy,xx=np.where(np.abs(a-np.median(a))>24)
    if not len(xx):
        return 0,0
    return int(xx.max()-xx.min()+1),int(yy.max()-yy.min()+1)


def occlusion(image,job,box):
    """Return only the two obstructions we can resolve without selecting a suggestion."""
    import numpy as np
    import cv2
    a=np.asarray(image.convert("RGB"),dtype=np.int16)
    mask=(np.abs(a-np.median(a,axis=(0,1))).max(axis=2)>24).astype(np.uint8)
    _,_,sizes,_=cv2.connectedComponentsWithStats(mask)
    solid=[r for r in sizes[1:] if r[4]>=4]
    if not solid:
        return ""
    x,y,w,h,size=map(int,max(solid,key=lambda e:e[4]))
    center=box.x+x+w//2,box.y+y+h//2
    if job.inside(center):
        return ""
    overlay=locator.root_at(center)
    unit=job.decisions.get("type_size",20)
    if (.69<size/(w*h)<.84 and .9*h<=w<=1.12*h
            and math.dist(center,win32gui.GetCursorPos())<unit):
        return "pointer"
    if not overlay or overlay in (job.app_window,job.panel):
        return ""
    try:
        left,top,right,bottom=win32gui.GetWindowRect(overlay)
        linked=(win32gui.GetAncestor(overlay,3)==job.app_window or
                win32gui.GetWindow(overlay,4)==job.app_window)
        same=(win32process.GetWindowThreadProcessId(overlay)[1]==
              win32process.GetWindowThreadProcessId(job.app_window)[1])
        if (same and linked and win32gui.IsWindowVisible(overlay)
                and top>box.y+10 and left<box.x+box.w*.42 and right-left<box.w*.56
                and left<=center[0]<right and top<=center[1]<bottom):
            return "popup"
    except (OSError,win32gui.error):
        pass
    return ""
