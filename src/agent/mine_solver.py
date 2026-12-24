"""Decide a single next reveal from *visible* beginner Minesweeper clues.

No board generation, page source, game state, score submission or model call.
The browser must re-read the board after every click, including a flood fill.
"""
from collections import Counter
from dataclasses import dataclass
from math import comb

WIDTH=9
SIZE=WIDTH*WIDTH
MINES=10
COVERED=-1
NEAR=tuple(frozenset(j for j in range(SIZE) if i!=j
                     and abs(i%WIDTH-j%WIDTH)<=1 and abs(i//WIDTH-j//WIDTH)<=1)
           for i in range(SIZE))


@dataclass(frozen=True)
class Move:
    cell: int
    guess: bool=False


def _prefer(cell,hidden):
    # In a tie an edge is more likely to open up; then prefer useful clues.
    return len(NEAR[cell]),-len(NEAR[cell]&hidden),cell


def _choose(available,hidden):
    return Move(min(available,key=lambda i:_prefer(i,hidden)))


def choose(board):
    if len(board)!=SIZE or any(not isinstance(v,int) or not COVERED<=v<=8 for v in board):
        raise ValueError("unrecognized cell")
    hidden={i for i,v in enumerate(board) if v==COVERED}
    if len(hidden)==SIZE:
        return Move(SIZE//2)
    if len(hidden)<MINES:
        raise ValueError("unexpected mine count")
    if len(hidden)==MINES:
        return None
    # Group overlapping number clues. Reduce proved mines and subset
    # differences first, so common moves don't need enumeration.
    rules={}
    def add(cells,count):
        if count<0 or count>len(cells) or rules.get(cells,count)!=count:
            raise ValueError("contradictory clues")
        if cells:
            rules[cells]=count
    for i,v in enumerate(board):
        if v>=0:
            add(NEAR[i]&hidden,v)
    known=set()
    for _ in range(SIZE):
        safe=set()
        mines=set()
        for cells,count in rules.items():
            if count==0:
                safe.update(cells)
            if count==len(cells):
                mines.update(cells)
        if safe&mines or len(mines|known)>MINES:
            raise ValueError("inconsistent clues")
        if safe:
            return _choose(safe,hidden)
        if mines:
            known.update(mines)
            if len(known)==MINES:
                return _choose(hidden-known,hidden)
            prev,rules=rules,{}
            for cells,count in prev.items():
                add(cells-mines,count-len(cells&mines))
            continue
        before=list(rules.items())
        for a,na in before:
            for b,nb in before:
                if a<b:
                    add(b-a,nb-na)
        if len(before)==len(rules):
            break
    remaining=hidden-known
    count=MINES-len(known)
    try:
        odds=_enumerate(rules,remaining,count)
    except OverflowError:
        # Bounded effort for unusually large frontiers. Never represent a
        # heuristic as proof. Only an explicit play task may take this guess.
        odds={c:max((n/len(s) for s,n in rules.items() if c in s),
                    default=count/len(remaining)) for c in remaining}
    cell=min(remaining,key=lambda c:(odds[c],_prefer(c,hidden)))
    return Move(cell,odds[cell]>0)


def _enumerate(rules,remaining,count):
    """Count clue-compatible layouts, weighting the still disconnected cells."""
    membership={c:[(group,n) for group,n in rules.items() if c in group] for c in remaining}
    order=sorted((c for c in remaining if membership[c]),key=lambda c:(-len(membership[c]),c))
    free=remaining-set(order)
    ways=0
    mines=Counter()
    chosen=set()
    visits=0

    def visit(pos):
        nonlocal ways,visits
        visits+=1
        if visits>24000:
            raise OverflowError
        need=count-len(chosen)
        if need<0 or need>len(remaining)-pos:
            return
        if pos==len(order):
            weight=comb(len(free),need)
            ways+=weight
            for cell in chosen:
                mines[cell]+=weight
            if need and free:
                mines[None]+=comb(len(free)-1,need-1)
            return
        cell=order[pos]
        for hit in (False,True):
            if hit:
                chosen.add(cell)
            if all(len(group&chosen)<=n<=len(group&chosen)+rest
                   for group,n,rest in checks[pos]):
                visit(pos+1)
            chosen.discard(cell)

    checks=[[(group,n,len(group.intersection(order[pos+1:]))) for group,n in membership[cell]]
            for pos,cell in enumerate(order)]
    visit(0)
    if not ways:
        raise ValueError("no board matches visible clues")
    return {cell:mines[None if cell in free else cell] for cell in remaining}
