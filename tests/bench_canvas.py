"""Offline text targeting on a simulated display using the installed OCR engines.

Only locally generated test panels are processed. No input, API or desktop capture.
Needs the Microsoft YaHei font supplied with Windows Simplified Chinese.
"""
import asyncio
import json
import math
import sys
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from freefall.act.mapping import Mapping
from freefall.capture.gate import downscale, encode_jpeg
from freefall.types import DisplayGeometry, Frame
from locator import Locator
import locator
from bench_screen import LocalText


async def run():
    desktop = NS(latest=None)
    job = NS(panel=90, live=True, demo=False, kill=NS(stopped=False),
             progress=lambda *a: None, inside=lambda p: False, dialog=NS())
    finder = Locator(desktop, job)
    finder.native = LocalText()
    results = []
    try:
        for width, height, offset in ((1280, 720, 0), (1920, 1080, -1920), (2560, 1440, 320)):
            for caption, label, xp, yp in (("请点击游戏界面", "游戏界面", .50, .87),
                                           ("只读预览", "只读预览", .72, .35),
                                           ("项目列表", "项目列表", .19, .79)):
                canvas = Image.new("RGB", (width, height), "#F2F5F9")
                d = ImageDraw.Draw(canvas)
                x, y = round(width*xp), round(height*yp)
                size = round(width*.019)
                d.rounded_rectangle((x-5*size, y-size, x+5*size, y+size), 10, fill="#143650")
                d.text((x, y), caption, anchor="mm", fill="white", font=ImageFont.truetype("msyh.ttc", size))
                desktop.latest = canvas
                view = downscale(canvas, 1152)
                frame = Frame(encode_jpeg(view), *view.size, 0,
                              display=DisplayGeometry(1, offset, -170, width, height, 1))
                box = (offset, -170, offset+width, height-170)
                with patch.object(locator.win32gui, "GetForegroundWindow", return_value=89), \
                        patch.object(locator.win32gui, "GetWindowRect", return_value=box), \
                        patch.object(locator, "root_at", return_value=89):
                    then = time.monotonic()
                    hits = await finder.text_candidates(89, label, frame)
                    if len(hits) != 1:
                        results.append(dict(width=width, label=label, hits=len(hits)))
                        continue
                    hit = hits[0]
                    job.pilot = NS(hit=hit, disabled=False)
                    px, py = Mapping.for_frame(frame).to_shot(hit.x, hit.y)
                    cmd = NS(args=dict(x=px, y=py))
                    try:
                        _, verified = await finder.refine(frame, cmd, label)
                        error = math.dist((verified.x, verified.y), (x+offset, y-170))
                        results.append(dict(width=width, label=label, error=round(error, 1),
                                            ok=finder.verify() and error < size*.7,
                                            ms=round((time.monotonic()-then)*1000)))
                    except (locator.Uncertain, locator.Changed) as exc:
                        results.append(dict(width=width, label=label, reason=type(exc).__name__))
    finally:
        await finder.native.close()
    return results


if __name__ == "__main__":
    output = asyncio.run(run())
    print(json.dumps(output, ensure_ascii=False), file=sys.__stdout__)
    sys.exit(0 if all(item.get("ok") for item in output) else 1)
