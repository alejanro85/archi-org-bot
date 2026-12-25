# -*- coding: utf-8 -*-
"""Строит индекс «слайд → изображения» из презентаций курса для консультанта.

Результат: data/kb_images/index.json + файлы data/kb_images/<lecture>/<img>
"""
import json
import os
import re
import shutil
import sys
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_IMG = os.path.join(BASE, "data", "kb_images")
IMG_EXT = (".png", ".jpg", ".jpeg")
MIN_SIZE = 15000


def load_lectures():
    course = json.load(open(os.path.join(BASE, "data", "course.json"), encoding="utf-8"))
    out = []
    for L in course["lectures"]:
        if not L["file"].lower().endswith(".pptx"):
            continue
        key = f"lecture{L['ord']}" + ("a" if L.get("sub") else "")
        out.append((key, L["ord"], L["title"], L["file"]))
    return out


def main():
    src_dir = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("LECTURES_SRC", "")
    if os.path.isdir(KB_IMG):
        shutil.rmtree(KB_IMG)
    os.makedirs(KB_IMG, exist_ok=True)
    index = []
    total = 0
    for key, ordn, title, fname in load_lectures():
        path = os.path.join(src_dir, fname)
        if not os.path.exists(path):
            print("skip (нет файла):", fname)
            continue
        with zipfile.ZipFile(path) as z:
            slides = sorted([n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)],
                            key=lambda s: int(re.search(r"(\d+)", s).group(1)))
            for sn in slides:
                num = int(re.search(r"(\d+)", sn).group(1))
                xml = z.read(sn).decode("utf-8", "ignore")
                text = " ".join(re.findall(r"<a:t>(.*?)</a:t>", xml, re.S))
                text = re.sub(r"\s+", " ", text).strip()
                rids = set(re.findall(r'r:embed="([^"]+)"', xml))
                rels_name = f"ppt/slides/_rels/slide{num}.xml.rels"
                if rels_name not in z.namelist():
                    continue
                rels = z.read(rels_name).decode("utf-8", "ignore")
                imgs = []
                for rid in rids:
                    m = re.search(rf'Id="{re.escape(rid)}"[^>]*Target="\.\./media/([^"]+)"', rels)
                    if not m:
                        continue
                    media = "ppt/media/" + m.group(1)
                    if media not in z.namelist() or not m.group(1).lower().endswith(IMG_EXT):
                        continue
                    if z.getinfo(media).file_size < MIN_SIZE:
                        continue
                    dest_dir = os.path.join(KB_IMG, key)
                    os.makedirs(dest_dir, exist_ok=True)
                    dest = os.path.join(dest_dir, f"slide{num:02d}_{m.group(1)}")
                    if not os.path.exists(dest):
                        with open(dest, "wb") as fh:
                            fh.write(z.read(media))
                        total += os.path.getsize(dest)
                    imgs.append(os.path.relpath(dest, KB_IMG).replace("\\", "/"))
                if imgs:
                    index.append({"lecture": key, "ord": ordn, "title": title, "slide": num,
                                  "text": text[:700], "images": imgs})
    with open(os.path.join(KB_IMG, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
    print("слайдов с картинками:", len(index), "| файлов:", sum(len(x["images"]) for x in index), "|", total // 1048576, "МБ")


if __name__ == "__main__":
    main()
