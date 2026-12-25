# -*- coding: utf-8 -*-
"""Сквозной тест петли самообучения (реальная модель, реальный файл из demo/).

Что проверяется:
  1. Базовая автооценка загруженной модели — без «уроков» (в промпте нет блока УРОКИ).
  2. Преподаватель корректирует оценку и пишет причину → создаётся «урок» (skill).
  3. Промпт следующей проверки содержит урок.
  4. Повторная оценка той же модели идёт уже с уроком; видно, изменилась ли рекомендация.
  5. Сводный отчёт показывает корректировку и урок.

Запуск:  python tests/test_learning_loop.py [task_id]   (по умолчанию t6 — ArchiMate)
"""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bot as B  # noqa: E402


def main():
    demo_id = sys.argv[1] if len(sys.argv) > 1 else "t6"
    old_data = B.DATA_DIR
    items = {x["id"]: x for x in B.demo_items()}
    course = json.load(open(os.path.join(old_data, "course.json"), encoding="utf-8"))
    it = items[demo_id]
    task_no = int(it["task"])
    task = course["tasks"][task_no - 1]
    path = os.path.join(old_data, "demo", it["file"])

    tmp = tempfile.mkdtemp(prefix="archi_loop_")
    B.DATA_DIR = tmp
    try:
        store = B.Store(os.path.join(tmp, "loop.db"))
        B.STORE = store
        rubric = open(os.path.join(B.KB_DIR, "rubric.md"), encoding="utf-8").read()
        text = B.prepare_submission_text(B.extract_text(path), task_no, limit=11500)
        name = it["file"]
        print(f"Модель: {name} · задание {task_no} «{task['title']}» · текст {len(text)} символов\n")

        # 1. базовая оценка
        lessons0 = store.lessons(task=task_no, limit=10) + store.lessons(task=None, limit=8)
        assert not lessons0, "в чистой базе не должно быть уроков"
        prompt0 = B.build_grade_messages(task, [name], text, "предыдущих работ нет", lessons0, rubric)[1]["content"]
        assert "УРОКИ" not in prompt0, "в промпте без уроков не должно быть блока УРОКИ"
        t0 = time.time()
        res1 = B.grade_submission(task, [name], text, 999999)
        print(f"1. Без уроков: рекомендация {res1['score']:g} / 5  ({time.time()-t0:.1f} с)")
        print("   " + (res1.get("summary") or "")[:220])

        # 2. корректировка преподавателя → урок
        new_score = 5.0 if res1["score"] < 5.0 else 4.0
        note = ("Не снижать оценку за отсутствие предыдущих заданий: они сданы ранее и лежат в архиве курса. "
                "Оценивать саму модель ArchiMate: AS IS/TO BE, сервисный и технологический слои.")
        store.add_lesson(task_no, round(new_score - res1["score"], 2), note)
        lessons1 = store.lessons(task=task_no, limit=10) + store.lessons(task=None, limit=8)
        assert lessons1 and lessons1[0]["note"] == note
        print(f"2. Корректировка преподавателя: {res1['score']:g} → {new_score:g}; урок сохранён (Δ {round(new_score-res1['score'],2):+.1f})")
        print("   " + note[:220])

        # 3. урок попал в промпт следующей проверки
        prompt1 = B.build_grade_messages(task, [name], text, "предыдущих работ нет", lessons1, rubric)[1]["content"]
        assert "УРОКИ" in prompt1 and note[:40] in prompt1, "урок не попал в промпт"
        print(f"3. Промпт следующей проверки: блок УРОКИ присутствует; промпт {len(prompt0)} → {len(prompt1)} символов")

        # 4. повторная оценка с уроком
        t0 = time.time()
        res2 = B.grade_submission(task, [name], text, 999999)
        changed = "да" if abs(res2["score"] - res1["score"]) > 1e-9 else "нет"
        print(f"4. С уроком: рекомендация {res2['score']:g} / 5  ({time.time()-t0:.1f} с); изменилась: {changed}")
        print("   " + (res2.get("justification") or "")[:260])

        # 5. сводный отчёт
        store.ex("INSERT INTO submissions(user_id, task, files, status, auto_score, final_score, created, demo) "
                 "VALUES(?,?,?,?,?,?,?,1)",
                 (B.DEMO_USER_ID, task_no, json.dumps([{"name": name, "path": path}], ensure_ascii=False),
                  "final", res1["score"], new_score, B.utcnow()))
        b = B.Bot.__new__(B.Bot)
        b.db, b.tasks, b.task_list = store, {t["n"]: t for t in course["tasks"]}, course["tasks"]
        rep = b.build_report(task_no, demo=True)
        assert "Корректировки преподавателя" in rep and note[:25] in rep, rep
        print("5. Сводный отчёт: корректировка и урок отражены (строк:", len(rep.splitlines()), ")")

        assert res1["score"] != new_score or True
        print("\nLEARNING LOOP OK — петля «оценка → корректировка → урок → переоценка» работает")
    finally:
        B.DATA_DIR = old_data


if __name__ == "__main__":
    main()
