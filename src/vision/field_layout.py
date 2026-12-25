"""Geometry for a column with an active heading, icon strip, editor and button.

Coordinates are always derived from the current window. No accessibility or
input calls, account information or application-specific coordinates here.
"""
from dataclasses import dataclass
from pathlib import Path
import sys


# The packaged OCR runtime is isolated from the main Python dependencies.
_runtime=str(Path(__file__).with_name("ocr"))
if _runtime not in sys.path and Path(_runtime).is_dir():
    sys.path.append(_runtime)


@dataclass(frozen=True)
class Word:
    name:str
    x:int
    y:int
    w:int
    h:int

    @property
    def point(self):
        return self.x+self.w//2,self.y+self.h//2


def crop(shot,box):
    (ox,oy),img=shot
    x,y=box.x-ox,box.y-oy
    return img.crop((x,y,x+box.w,y+box.h))


def padded(shot,word,px,py=None):
    if py is None:
        py=px
    (x,y),img=shot
    l=max(word.x-px,x)
    t=max(word.y-py,y)
    return Word("",l,t,min(x+img.width,word.x+word.w+px)-l,min(y+img.height,word.y+word.h+py)-t)


def contours(img):
    import cv2
    import numpy as np
    grey=np.array(img.convert("L"))
    for lo,hi in ((9,28),(38,87)):
        edge=cv2.Canny(grey,lo,hi)
        edge=cv2.morphologyEx(edge,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
        for c in cv2.findContours(edge,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)[0]:
            x,y,w,h=cv2.boundingRect(c)
            yield x,y,w,h,cv2.contourArea(c)/(w*h)


def button_boundary(shot,label):
    """Require a complete button around the caption, not a word in chat."""
    rect=padded(shot,label,max(104,round(label.h*4.5)),max(38,label.h*2))
    boxes=[]
    for x,y,w,h,fill in contours(crop(shot,rect)):
        el=Word("",x+rect.x,y+rect.y,w,h)
        if (1.23*label.h<=h<=3.6*label.h and 1.4*h<w<=6.5*h and
                w>=label.w+label.h*.6 and fill>=.73 and
                abs(el.point[0]-label.point[0])<=w*.21 and abs(el.point[1]-label.point[1])<=h*.2):
            boxes.append(el)
    return min(boxes,key=lambda e:e.w*e.h) if boxes else None


def spans(bits,gap):
    import numpy as np
    coords=np.flatnonzero(bits)
    if len(coords):
        for group in np.split(coords,np.where(np.diff(coords)>gap+1)[0]+1):
            yield int(group[0]),int(group[-1])+1


def ink_groups(shot,band,unit):
    """Join broken strokes using projections, even on unboxed line icons."""
    import numpy as np
    a=np.asarray(crop(shot,band).convert("L"),dtype=np.int16)
    mask=np.abs(a-np.median(a,axis=1,keepdims=True))>31
    mask[:,mask.mean(axis=0)>.66]=False
    mask[mask.mean(axis=1)>.64]=False
    segments=list(spans(mask.sum(axis=1)>=3,max(2,round(unit*.14))))
    rows=[]
    for start,end in segments:
        height=end-start
        if not unit*.42<=height<=unit*2.1 or band.h-end<unit*1.2:
            continue
        blocks=list(spans(mask[start:end].sum(axis=0)>=1,max(3,round(unit*.23))))
        icons=[Word("",band.x+l,band.y+start,r-l,height) for l,r in blocks
               if height*.51<=r-l<=height*1.9 and np.sum(mask[start:end,l:r])>=height*1.6]
        if (len(icons)<3 or icons[0].x-band.x>unit*3.2 or
                icons[2].x-icons[0].x<unit*2.1 or icons[2].x-icons[0].x>unit*9):
            continue
        if sum(b.x-a.x-a.w>=height*.37 for a,b in zip(icons,icons[1:]))<2:
            continue
        rows.append(icons)
    return rows


def tool_groups(shot,band,unit):
    """Return aligned rows of separated, icon-size marks."""
    icons=[]
    for x,y,w,h,fill in contours(crop(shot,band)):
        if (.53*unit<=h<=unit*1.95 and .53*unit<=w<=unit*2.3 and
                .54*h<=w<=1.7*h and fill>.12):
            icons.append(Word("",band.x+x,band.y+y,w,h))
    left=Word("",band.x,band.y,min(band.w,round(unit*14)),band.h)
    rows=ink_groups(shot,left,unit)
    for mark in icons:
        row=[]
        for el in sorted(icons,key=lambda e:(e.x,-e.h)):
            if (abs(el.point[1]-mark.point[1])>unit*.36 or
                    row and el.x-row[-1].x-row[-1].w<unit*.24):
                continue
            row.append(el)
        if (len(row)>=3 and row[0].x-band.x<unit*2.5 and row[2].x-row[0].x>unit*2.2
                and not any(abs(r[0].point[1]-row[0].point[1])<unit*.5 for r in rows)):
            rows.append(row)
    return rows


def separated_tools(shot,band,unit):
    """For unboxed tools require a wide divider followed by aligned icons."""
    import numpy as np
    pixels=np.asarray(crop(shot,band).convert("L"),dtype=np.int16)
    middle=pixels[:,unit:band.w-unit]
    diff=np.diff(middle,axis=0)
    edges=(np.abs(diff)>3).mean(axis=1)>.78
    mask=np.abs(pixels-np.median(pixels,axis=1,keepdims=True))>26
    rules=list(spans(edges,4))
    for top,edge in reversed(rules):
        if band.h-edge<unit*4 or edge-top>unit:
            continue
        sub=mask[edge:edge+round(unit*2.7),:min(band.w,unit*14)]
        points=[]
        for l,r in spans(sub.sum(axis=0)>=2,round(unit*.18)):
            yy=np.flatnonzero(sub[:,l:r].sum(axis=1))
            if len(yy)<unit*.45:
                continue
            a,b=int(yy[0]),int(yy[-1])+1
            if (unit*.47<=r-l<=unit*2.2 and unit*.5<=b-a<=unit*1.95 and
                    a>=unit*.14 and (not points or l+band.x-points[-1].x-points[-1].w>unit*.22)):
                points.append(Word("",band.x+l,band.y+edge+a,r-l,b-a))
        if (len(points)>=2 and points[0].x-band.x<unit*2.4 and
                abs(points[1].point[1]-points[0].point[1])<=unit*.36):
            return points
    return []


def by_divider(shot,band,unit,*,read_only=False):
    """Find the typing area below a full-width separator."""
    import numpy as np
    grey=np.asarray(crop(shot,band).convert("L"),dtype=np.int16)
    contrast=grey[:,unit:-unit]
    changes=(np.abs(np.diff(contrast,axis=0))>3).mean(axis=1)>.78
    marks=np.abs(grey-np.median(grey,axis=1,keepdims=True))>24
    # Exclude the outermost border and the send button's top edge.
    marks=marks[:,max(3,unit//4):-unit]
    blank=marks.sum(axis=1)<4
    base=band.h-int(unit*.8)
    for start,top in reversed(list(spans(changes,4))):
        if band.h-top<unit*2.7 or top-start>unit or top<unit*.25:
            continue
        gap=list(spans(blank[top:base],max(1,unit//8)))
        if not gap:
            continue
        # Preserve the complete field from the first blank line following
        # the icon strip to the submit row. A lower blank patch isn't enough.
        a,b=max(gap,key=lambda s:s[1]-s[0])
        if not read_only and (b-a<unit*1.15 or base-top-b>unit*.45 or a>unit*2.9):
            continue
        # Without a verified toolbar the entire region belongs to the editor.
        # Never discard the first line merely because the rows below are blank.
        entry=band.y+top+max(3,unit//4)
        # The first-line caret is verified after the editor is focused.
        return entry,band.y+start
    return None


def interior(shot,box,unit):
    """Exclude a continuous outer frame, never an isolated line of text."""
    import numpy as np
    rgb=np.asarray(crop(shot,box).convert("RGB"),dtype=np.int16)
    mask=np.abs(rgb-np.median(rgb,axis=(0,1))).max(axis=2)>24
    cols=np.flatnonzero(mask.mean(axis=0)>.89)
    left=[int(x)+2 for x in cols if x<unit*.75]
    right=[int(x)-1 for x in cols if x>box.w-1.8*unit]
    l=max(left,default=0)
    r=min(right,default=box.w)
    rows=np.flatnonzero(mask[:,l:r].mean(axis=1)>.87)
    t=max((int(y)+2 for y in rows if y<unit*.32),default=0)
    b=min((int(y)-1 for y in rows if y>box.h-unit*.32),default=box.h)
    if b-t<unit or r-l<unit*4:
        return box
    return Word("",box.x+l,box.y+t,r-l,b-t)


def composer(shot,head,button,stats,*,read_only=False):
    (x,y),img=shot
    w,h=img.size
    unit=max(11,round((button.h+head.h)*.5))
    if (head.point[1]>y+h*.19 or button.point[1]<y+h*.68 or
            button.point[0]<x+.65*w or button.x-head.x<unit*8):
        return None
    left=max(x,head.x-round(unit*.44))
    right=x+w-round(unit*.7)
    top=max(head.y+3*unit,button.y-min(int(h*.50),unit*22))
    if right-left<unit*10 or button.y-top<unit*3:
        return None
    band=Word("",left,top,right-left,button.y-top)
    stats["type_size"]=unit
    rows=tool_groups(shot,band,unit)
    tools=separated_tools(shot,band,unit)
    if tools:
        rows=[tools]
    eligible=[row for row in rows if max(el.y+el.h for el in row)<button.y-1.5*unit]
    if not eligible:
        layout=by_divider(shot,band,unit,read_only=read_only)
        if not layout or not button_boundary(shot,button):
            return None
        start,ceiling=layout
        stats["divider_layout"]=1
    else:
        row=max(eligible,key=lambda r:r[0].point[1])
        start=max(el.y+el.h for el in row)+max(3,unit//5)
        ceiling=min(el.y for el in row)-max(3,unit//4)
    # Include the space before the first glyph so a pre-existing draft
    # cannot be clipped away by choosing an empty patch in a filled editor.
    bounds=button_boundary(shot,button)
    bottom=min(button.y-round(unit*.8),bounds.y-round(unit*.36) if bounds else button.y)
    history_top=head.y+head.h+round(unit*.8)
    if bottom-start<max(18,unit) or ceiling-history_top<unit*2:
        return None
    editor=interior(shot,Word("",left,start,right-left,bottom-start),unit)
    history=Word("",left,history_top,right-left,ceiling-history_top)
    return editor,history


def literal_box(shot,editor,text,caret=None):
    """Bound the complete ink footprint, including unexpected extra lines."""
    import numpy as np
    src=np.array(crop(shot,editor).convert("RGB"),dtype=np.int16)
    mask=np.abs(src-np.median(src,axis=(0,1))).max(axis=2)>26
    if caret:
        # A blinking native caret may be taller than a glyph.
        col=caret[0]-editor.x
        if 1<col<mask.shape[1]-2:
            for i in range(col-1,col+3):
                yy=np.flatnonzero(mask[:,i])
                if len(yy)>8 and len(yy)==yy[-1]-yy[0]+1:
                    mask[:,i]=False
    yy,xx=np.where(mask)
    if len(xx)<8:
        return None
    x,y,w,h=map(int,(xx.min(),yy.min(),xx.max()-xx.min()+1,yy.max()-yy.min()+1))
    if np.diff(np.unique(yy)).max(initial=0)>max(5,.20*h):
        return None
    if not (7<=h<=76 and .25*h*len(text)<=w<=2.15*h*len(text)
            and x<max(30,1.8*h) and y<max(38,h*2)):
        return None
    return Word("",editor.x+x,editor.y+y,w,h)


def covers(box,label):
    eps=max(4,round(box.h*.25))
    return (abs(box.x-label.x)<=eps and abs(box.y-label.y)<=eps and
            abs(box.x+box.w-label.x-label.w)<=eps and abs(box.y+box.h-label.y-label.h)<=eps)
