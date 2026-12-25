
# -*- coding: utf-8 -*-
"""Отмечает, какие картинки слайдов — смысловые (схемы, таблицы, графики), а не иконки/фото/ассоциации."""
import json, os, sys, collections
from PIL import Image

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(BASE, "data", "kb_images")

def _flat(p):
    im0 = Image.open(p)
    if im0.mode in ("RGBA", "LA", "P"):
        im0 = im0.convert("RGBA")
        bg = Image.new("RGBA", im0.size, (255, 255, 255, 255))
        im0 = Image.alpha_composite(bg, im0)
    return im0.convert("RGB")

def metrics(p):
    im = _flat(p)
    w, h = im.size
    im2 = im.resize((400, max(1, int(h * 400 / w)))) if w > 400 else im
    px = list(im2.getdata())
    n = len(px) or 1
    white = sum(1 for r, g, b in px if r > 230 and g > 230 and b > 230) / n
    colorful = sum(1 for r, g, b in px if max(r, g, b) - min(r, g, b) > 40) / n
    im3 = im.resize((200, max(1, int(h * 200 / w)))) if w > 200 else im
    cnt = collections.Counter((r // 8 * 8, g // 8 * 8, b // 8 * 8) for r, g, b in im3.getdata())
    dom = cnt.most_common(1)[0][1] / max(1, len(im3.getdata()))
    return w, h, white, colorful, dom

def main():
    idx = json.load(open(os.path.join(KB, "index.json"), encoding="utf-8"))
    flags = {}
    for it in idx:
        for rel in it.get("images", []):
            if rel in flags:
                continue
            p = os.path.join(KB, rel)
            try:
                w, h, white, colorful, dom = metrics(p)
                aspect = w / max(1, h)
                size_ok = w >= 240 and h >= 150 and w * h >= 45000 and 0.15 <= aspect <= 6.5
                content = (white >= 0.30 and colorful <= 0.75) or (dom >= 0.45 and colorful <= 0.75)
                flags[rel] = {"ok": bool(size_ok and content), "w": w, "h": h,
                              "white": round(white, 2), "colorful": round(colorful, 2), "dom": round(dom, 2)}
            except Exception as e:
                flags[rel] = {"ok": False, "err": str(e)[:80]}
    json.dump(flags, open(os.path.join(KB, "substantive.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = sum(1 for v in flags.values() if v.get("ok"))
    print("images:", len(flags), "| substantive:", ok, "| excluded:", len(flags) - ok)

if __name__ == "__main__":
    main()
