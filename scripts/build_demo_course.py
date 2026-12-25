# -*- coding: utf-8 -*-
"""Создаёт учебную демо-базу курса (12 вымышленных студентов) для репозитория и презентации.

Выход: data/demo_course/course.db
Запуск: python scripts/build_demo_course.py
"""
import csv
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
import bot as B  # noqa: E402

OUT = os.path.join(BASE, "data", "demo_course")
DB = os.path.join(OUT, "course.db")
KIT = os.path.join(BASE, "demo_kit")

TASKS_TITLES = {}

TEACHER_ID = 10001
USERS = {
    20001: ("Дёмин Алексей Петрович", "ИТ01(1)"),
    20002: ("Верещагин Павел Ильич", "ИТ01(2)"),
    20003: ("Зайцева Полина Игоревна", "ИТ01(1)"),
    20004: ("Соколов Дмитрий Олегович", "ИТ01(1)"),
    20005: ("Тихонов Артём Сергеевич", "ИТ01(1)"),
    20006: ("Тарасов Илья Владимирович", "ИТ01(2)"),
}


def g(score, summary, just, gaps=None, prev=None, advice=""):
    d = {"score": score, "summary": summary, "justification": just,
         "checks": [{"criterion": "Обязательные артефакты", "status": "да", "comment": "присутствуют"}],
         "strengths": ["работа по заданию"], "gaps": gaps or [], "advice": advice or "Продолжайте."}
    if prev:
        d["previous_review"] = prev
    return json.dumps(d, ensure_ascii=False)


def main():
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(DB):
        os.remove(DB)
    store = B.Store(DB)

    # --- ростер (12 вымышленных студентов), коды генерируются
    existing = set()
    with open(os.path.join(KIT, "01_Студенты_тест.csv"), encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh, delimiter=";"))[1:]
    for r in rows:
        if not r or not r[0].strip():
            continue
        store.ex("INSERT OR IGNORE INTO roster(full_name, grp, code) VALUES(?,?,?)",
                 (r[0].strip(), (r[1].strip() if len(r) > 1 else ""), B.gen_code(existing)))

    # --- лекции (10, опубликованы первые три)
    course = json.load(open(os.path.join(BASE, "data", "course.json"), encoding="utf-8"))
    for i, L in enumerate(course["lectures"], 1):
        store.ex("INSERT OR REPLACE INTO lectures(id, ord, title, file, published, sub) VALUES(?,?,?,?,?,?)",
                 (i, L.get("ord", i), L["title"], os.path.basename(L["file"]),
                  1 if i <= 3 else 0, 1 if L.get("sub") else 0))

    # --- пользователи: преподаватель и 6 студентов (tg-идентификаторы условные)
    store.ex("INSERT OR IGNORE INTO users(id, username, full_name, grp, role, state, created) VALUES(?,?,?,?,?,?,?)",
             (TEACHER_ID, "teacher_demo", "Преподаватель (демо)", "", "teacher", "", B.utcnow()))
    for uid, (name, grp) in USERS.items():
        store.ex("INSERT OR IGNORE INTO users(id, username, full_name, grp, role, state, created) VALUES(?,?,?,?,?,?,?)",
                 (uid, f"demo_{uid}", name, grp, "student", "", B.utcnow()))

    def add(uid, task, files, status, auto, final=None, comment="", auto_json="", prev=None):
        sub_uid = uid
        store.ex("INSERT INTO submissions(user_id, task, files, text, status, auto_score, auto_json, final_score, "
                 "teacher_comment, created, graded_at, sent_at, demo, kind) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,'final')",
                 (sub_uid, task, json.dumps([{"name": os.path.basename(p), "path": p, "size": 0} for p in files],
                                            ensure_ascii=False),
                  "", status, auto, auto_json or g(auto, "Работа по заданию", "Работа соответствует заданию."),
                  final, comment, B.utcnow(), B.utcnow(), B.utcnow()))

    v = "demo_kit/07_Работа_Верещагин/"
    add(20002, 1, [v + "Верещагин_задание1_классификация_БП.drawio"], "final", 4.5, 4.5,
        "Принято. Классификация полная.",
        g(4.5, "Классификация БП: управляющие / основные / вспомогательные", "Все три группы выделены, основные процессы выстроены в цепочку."))
    add(20002, 2, [v + "Верещагин_задание2_IDEF0.drawio"], "graded_teacher", 3.5, 2.0,
        "Признаки ИИ-генерации: огромные текстовые полотна, HTML-вёрстка, шаблонные формулировки, "
        "нет привязки к предприятию — объём не считать проработкой; такие работы оценивать не выше 2.",
        g(3.5, "IDEF0: формально полный набор диаграмм", "A-0 и A0 присутствуют; заметна шаблонность формулировок."))
    add(20002, 4, [v + "Верещагин_задание4_стратегическая_карта.drawio"], "graded_auto", 4.0,
        auto_json=g(4.0, "Стратегическая карта и ССП", "4 перспективы с целями и метриками; много «идеальных» формулировок."))

    z = "demo_kit/08_Работа_Зайцева/"
    add(20003, 2, [z + "Зайцева_задание2_IDEF0.drawio"], "final", 3.0, 3.0,
        "На A0 не продублированы стрелки с A-0: «Медицинские материалы», «Лицензии и стандарты», "
        "«Стоматологическая установка». Устранить.",
        g(3.0, "IDEF0: A-0 и A0, ошибка декомпозиции", "На A0 отсутствуют три граничные стрелки с A-0.",
          gaps=["потеряны граничные стрелки"], prev={"addressed": "н/д", "comment": "Предыдущих проверенных этапов нет"}))
    add(20003, 2, [z + "Зайцева_задание2_IDEF0_вариант_2.drawio"], "final", 3.0, 3.0,
        "Замечание не устранено: три указанные стрелки по-прежнему отсутствуют на A0.",
        g(3.0, "Повтор без исправлений", "Граничные стрелки не добавлены.",
          prev={"addressed": "нет", "comment": "Замечание не устранено: три указанные стрелки по-прежнему отсутствуют на A0."}))
    add(20003, 2, [z + "Зайцева_задание2_IDEF0_вариант_3.drawio",
                   z + "Зайцева_задание2_контекстная_диаграмма_A-0_A0.png"], "final", 5.0, 5.0,
        "Замечание устранено: стрелки добавлены, связность A-0 и A0 доказана.",
        g(5.0, "Исправленная версия", "Добавлены отсутствовавшие на A0 стрелки: «Медицинские материалы», "
          "«Лицензии и стандарты», «Стоматологическая установка».",
          prev={"addressed": "да", "comment": "Добавлены отсутствовавшие на A0 стрелки."}))

    add(20004, 2, ["demo_kit/05_Работа_Соколов/Соколов_задание2_IDEF0.drawio"], "final", 2.5, 2.0,
        "Типовой нейрослоп: блоки «Процесс 1/2/3», нет цели и точки зрения, ICOM не доказан.",
        g(2.5, "IDEF0: шаблонная модель", "Блоки «Процесс 1–3», нет целей и точки зрения."))
    add(20006, 2, ["demo_kit/13_Работа_Тарасов/Тарасов_задание2_IDEF0_A-0.drawio",
                   "demo_kit/13_Работа_Тарасов/Тарасов_задание2_IDEF0_A0_декомпозиция.drawio"], "final", 2.5, 2.5,
        "Диаграммы аккуратные, но декомпозиция A0 не связана с A-0: нет внешних стрелок и граничной преемственности.",
        g(2.5, "Визуально аккуратно, связь A0↔A-0 отсутствует", "На A0 нет внешних входов/выходов."))

    t = "demo_kit/03_Работы_Тихонов/"
    add(20005, 1, [t + "Тихонов_задание1_классификация_БП.drawio"], "final", 5.0, 5.0, "Принято.",
        g(5.0, "Классификация БП", "Полная и логичная классификация."))
    add(20005, 2, [t + "Тихонов_задание2_IDEF0.drawio"], "final", 4.5, 4.5, "Принято.",
        g(4.5, "IDEF0", "A-0 и A0 согласованы, стрелки продублированы."))
    add(20005, 4, [t + "Тихонов_задание4_стратегическая_карта.drawio"], "final", 5.0, 5.0, "Принято.",
        g(5.0, "Стратегическая карта", "4 перспективы, измеримые цели."))
    add(20005, 5, [t + "Тихонов_задание5_отчет_об_обследовании.docx"], "final", 4.5, 4.5, "Принято.",
        g(4.5, "Отчёт об обследовании", "AS IS / TO BE и план улучшений."))
    add(20005, 6, [t + "Тихонов_задание6_ArchiMate.archimate"], "final", 5.0, 5.0, "Принято.",
        g(5.0, "ArchiMate AS IS / TO BE", "Сервисный и технологический слои проработаны."))

    # --- уроки (следствие корректировок преподавателя)
    store.ex("INSERT INTO lessons(task, delta, note, created, demo) VALUES(?,?,?,?,0)",
             (2, -1.5, "Потеря граничных стрелок между A-0 и A0 — снижать, если стрелки не продублированы.", B.utcnow()))
    store.ex("INSERT INTO lessons(task, delta, note, created, demo) VALUES(?,?,?,?,0)",
             (2, -1.5, "Признаки ИИ-генерации: огромные полотна текста, HTML-вёрстка, шаблонные формулировки без привязки к предприятию — не выше 2.", B.utcnow()))
    store.ex("INSERT INTO lessons(task, delta, note, created, demo) VALUES(?,?,?,?,0)",
             (4, -2.0, "ИИ-генерация в стратегической карте: много «идеальных» целей без данных предприятия — снижать до 2–2,5.", B.utcnow()))
    store.ex("INSERT INTO lessons(task, delta, note, created, demo) VALUES(?,?,?,?,0)",
             (2, -1.0, "Визуально аккуратные диаграммы без внешних стрелок — связность не доказана.", B.utcnow()))

    # --- образец-эталон
    store.ex("INSERT INTO refs(task, name, path, caption, created) VALUES(?,?,?,?,?)",
             (2, "образец_BPMN_скриншот.png", "demo_kit/12_Образец_для_контекста/образец_BPMN_скриншот.png",
              "Эталон BPMN: пул — процесс, дорожки ролей, внешний пул клиента", B.utcnow()))

    # --- статистика консультанта
    for uid, q in [(20001, "чем IDEF0 отличается от BPMN?"), (20001, "что такое точка зрения модели в IDEF0?"),
                   (20002, "какие перспективы в ССП?")]:
        store.ex("INSERT INTO consult_log(user_id, question, created) VALUES(?,?,?)", (uid, q, B.utcnow()))

    store.kv_set("reported:2", "1")
    store.db.close()
    print("demo db:", DB, os.path.getsize(DB) // 1024, "КБ")


if __name__ == "__main__":
    main()
