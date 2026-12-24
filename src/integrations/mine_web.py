"""Adapter for the local-only beginner grid at Nifkit.

Reads exactly the level, on-screen result and accessible labels. It has no
access to hidden game state. Only unobstructed, covered, unflagged target buttons
can receive pointer input; a stale move is never re-sent.
"""
import asyncio
from dataclasses import dataclass
import re
import time

from web_session import WebError,PageChanged
import mine_solver as solver

SITE="https://nifkit.com/zh/minesweeper/"

_GRID=r"""(() => {
 const grid=document.querySelector('[role=grid]');
 if(location.href!=='https://nifkit.com/zh/minesweeper/' || !grid ||
    document.visibilityState!=='visible' || !grid.getClientRects().length) return null;
 const level=grid.getAttribute('aria-label')||'';
 const cells=[...grid.querySelectorAll('button[role=gridcell]')];
 if(cells.length!==81 || !/9\s*乘\s*9，10\s*颗地雷/.test(level)) return null;
 let bounds=grid.getBoundingClientRect();
 if(bounds.top<80 || bounds.bottom>innerHeight || bounds.left<0 || bounds.right>innerWidth)
    grid.scrollIntoView({behavior:'instant',block:'center',inline:'center'});
 const caption=document.body.innerText.split('插旗模式已关闭')[1];
 if(caption===undefined) return null;
 const status=caption.trimStart().split(/\n/)[0].slice(0,60);
 const field=cells.map(node=>{
   const r=node.getBoundingClientRect(), x=r.x+r.width/2, y=r.y+r.height/2;
   const label=(node.getAttribute('aria-label')||'').slice(0,35);
   const top=document.elementFromPoint(x,y);
   const hit=!node.disabled && r.width>=12 && r.height>=12 && top && node.contains(top);
   return [label,hit?x:null,hit?y:null];
 });
 return {field,status};
})()"""

@dataclass(frozen=True)
class Position:
    board: tuple
    points: tuple
    status: str

    @property
    def opened(self):
        return sum(v>=0 for v in self.board)

    @property
    def lost(self):
        return "踩到地雷" in self.status

    @property
    def won(self):
        return (self.opened==solver.SIZE-solver.MINES and not self.lost and
                bool(re.search(r"完成[!！]|胜利|赢了",self.status)))


def decode(view):
    if not view or len(view.get("field",[]))!=solver.SIZE:
        raise ValueError("board not ready")
    status=view["status"]
    lost="踩到地雷" in status
    board=[]
    points=[]
    for i,(label,x,y) in enumerate(view["field"]):
        expected=f"第 {i//9+1} 行，第 {i%9+1} 列："
        if not label.startswith(expected):
            raise ValueError("unverified coordinate")
        value=label[len(expected):]
        if value=="空":
            number=0
        elif value in {"未翻开","地雷","已插旗","已标记"}:
            number=solver.COVERED
            if value!="未翻开":
                x=y=None
        elif re.fullmatch("[1-8]",value):
            number=int(value)
        else:
            raise ValueError("unknown visible label")
        board.append(number)
        points.append((x,y) if x is not None and y is not None else None)
    return Position(tuple(board),tuple(points),status if lost or board.count(solver.COVERED)==solver.MINES else "")


async def observe(browser,check,*,before=None,seconds=3):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        check()
        try:
            state=decode(await browser.read(_GRID))
            if before is None or state.status or state.board!=before.board:
                return state
        except ValueError:
            pass
        await asyncio.sleep(.1)
    raise WebError("没有读到更新后的棋盘，保留当前局面。")


async def open_grid(browser,check):
    check()
    await browser.navigate(SITE)
    return await observe(browser,check,seconds=10)


async def play(browser,check,state,*,win,progress,first_only=False):
    """Never guess from a stale board or claim a win just for issuing a click."""
    deadline=time.monotonic()+115
    for game in range(1,6 if win else 2):
        if game>1:
            progress(game,0,False)
            state=await open_grid(browser,check)
        if state.won:
            return "done","已核实扫雷胜利，71 个安全格全部翻开。"
        for turn in range(solver.SIZE):
            check()
            if state.lost or time.monotonic()>deadline:
                break
            try:
                move=solver.choose(state.board)
            except ValueError:
                raise WebError("棋盘数字不一致，未按旧位置继续落子。") from None
            if not move:
                break
            # Allow the previous paint to settle, then locate the same cell in
            # a new snapshot. A user click or resize cannot recycle old pixels.
            await asyncio.sleep(.17)
            fresh=await observe(browser,check)
            if fresh.board!=state.board or fresh.status!=state.status:
                raise PageChanged("棋盘已发生其他变化，保留你现在的局面。")
            point=fresh.points[move.cell]
            if fresh.board[move.cell]!=solver.COVERED or not point:
                raise WebError("目标格子被遮挡，已保留当前棋盘。")
            await browser.click(*point,check)
            state=await observe(browser,check,before=fresh)
            if state.won:
                return "done",f"第 {game} 局扫雷获胜，71 个安全格全部翻开。"
            if state.lost:
                break
            if state.opened<=fresh.opened:
                raise PageChanged("棋盘已变，已作废上一步的位置。")
            if turn==0 or turn%5==0 or move.guess:
                progress(game,state.opened,move.guess)
            if first_only:
                return "done",f"扫雷已开局，已翻开 {state.opened} 格。"
        if not state.lost:
            return "partial",f"已翻开 {state.opened} 格，暂未核实胜利。"
        if not win:
            return "done",f"这一局踩到了地雷，翻开了 {state.opened} 个安全格。"
        if time.monotonic()>deadline:
            break
    return "partial",f"已玩 {game} 局，最后一局踩到了地雷，未获胜。"
