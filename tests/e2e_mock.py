# -*- coding: utf-8 -*-
"""Сквозной тест бота без сети: подменяем Telegram API и модель.

Запуск:  python tests/e2e_mock.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bot as B  # noqa: E402


class FakeTG:
    def __init__(self):
        self.messages = []   # (chat, text, markup)
        self.docs = []
        self.edits = []
        self.files = {}      # file_id -> (name, bytes)
        self._fid = 0

    def add_file(self, name, data: bytes):
        self._fid += 1
        fid = f"file{self._fid}"
        self.files[fid] = (name, data)
        return fid

    def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML", disable_preview=True):
        self.messages.append((chat_id, text, reply_markup))
        return {"message_id": len(self.messages)}

    def edit_message(self, chat_id, message_id, text, reply_markup=None, parse_mode="HTML"):
        self.edits.append((chat_id, message_id, text))
        return True

    def send_document(self, chat_id, document, caption=None):
        self.docs.append((chat_id, document, caption))
        return {"message_id": 1, "document": {"file_id": "DOCFID"}}

    def send_photo(self, chat_id, photo, caption=None):
        self.docs.append((chat_id, photo, caption))
        return {"message_id": 1}

    def answer_callback(self, cid, text=None):
        return True

    def get_file(self, file_id):
        return {"file_path": "fake/" + file_id}

    def download(self, file_path, dest):
        fid = file_path.split("/")[-1]
        name, data = self.files[fid]
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(data)

    def call(self, method, params=None, timeout=40):
        return {}

    def get_updates(self, offset, timeout=25):
        return []


class FakeTG2(FakeTG):
    pass


def fake_model(messages, want_json=True, cfg=None):
    user = messages[-1]["content"]
    score = 4.0
    return json.dumps({
        "score": score,
        "summary": "Сквозной проект: этап выполнен, связность частично доказана.",
        "justification": "Модель содержит требуемые артефакты; наблюдается соответствие A-блока и границ процесса.",
        "checks": [{"criterion": "AS IS и TO BE", "status": "да", "comment": "оба представления есть"}],
        "strengths": ["модель в Archi"], "gaps": ["нет UML"], "advice": "добавить UML-диаграмму"
    }, ensure_ascii=False)


def run():
    tmp = tempfile.mkdtemp(prefix="archi_e2e_")
    db_path = os.path.join(tmp, "test.db")
    B.UPLOAD_DIR = os.path.join(tmp, "uploads")
    B.LECTURE_DIR = os.path.join(tmp, "lectures")
    os.makedirs(B.UPLOAD_DIR, exist_ok=True)
    os.makedirs(B.LECTURE_DIR, exist_ok=True)
    store = B.Store(db_path)
    B.STORE = store
    B.chat_complete = fake_model
    B.web_search_web = lambda q, limit=4: []
    tg = FakeTG()
    cfg = B.CFG
    bot = B.Bot(tg, store, cfg)

    STUDENT = 1001
    TEACHER = 2002
    # --- регистрация студента
    store.ex("INSERT OR IGNORE INTO roster(full_name, grp, phone, code) VALUES(?,?,?,?)",
             ("Иванов Иван Иванович", "ИТ01(1)", "9001112233", "123456"))
    bot.handle({"message": {"from": {"id": STUDENT}, "chat": {"id": STUDENT}, "text": "/start"}})
    bot.handle({"callback_query": {"id": "cb1", "from": {"id": STUDENT}, "message": {"chat": {"id": STUDENT}, "message_id": 1},
                                   "data": "reg:s"}})
    bot.handle({"message": {"from": {"id": STUDENT}, "chat": {"id": STUDENT}, "text": "+7 900 111-22-33"}})
    u = store.user(STUDENT)
    assert u["role"] == "student" and u["grp"] == "ИТ01(1)", u
    print("ok: вход студента по телефону ->", u["full_name"], u["grp"])
    # вход по коду (второй студент)
    STUDENT2 = 1002
    store.ex("INSERT OR IGNORE INTO roster(full_name, grp, phone, code) VALUES(?,?,?,?)",
             ("Петрова Анна Сергеевна", "ИТ01(2)", "", "778899"))
    bot.handle({"message": {"from": {"id": STUDENT2}, "chat": {"id": STUDENT2}, "text": "/start"}})
    bot.handle({"callback_query": {"id": "cb1b", "from": {"id": STUDENT2}, "message": {"chat": {"id": STUDENT2}, "message_id": 1},
                                   "data": "reg:s"}})
    bot.handle({"message": {"from": {"id": STUDENT2}, "chat": {"id": STUDENT2}, "text": "778899"}})
    u2 = store.user(STUDENT2)
    assert u2["role"] == "student" and u2["full_name"] == "Петрова Анна Сергеевна", u2
    print("ok: вход студента по коду ->", u2["full_name"], u2["grp"])

    # --- преподаватель
    store.ensure_user(TEACHER, "teacher")
    store.set_user(TEACHER, role="teacher")
    t = store.user(TEACHER)
    assert bot.is_teacher(t)
    print("ok: преподаватель создан")

    # --- выбор задания и загрузка файла
    bot.handle({"callback_query": {"id": "cb2", "from": {"id": STUDENT}, "message": {"chat": {"id": STUDENT}, "message_id": 2},
                                   "data": "up:6"}})
    drawio = ('<mxfile><diagram name="AS IS"><mxGraphModel><root>'
              '<mxCell value="Оказывать услуги"/>'
              '<mxCell value="A33 Глубокая переработка"/>'
              '<mxCell value="BusinessService Учет заявок"/>'
              '</root></mxGraphModel></diagram></mxfile>')
    fid = tg.add_file("model.archimate", drawio.encode("utf-8"))
    bot.handle({"message": {"from": {"id": STUDENT}, "chat": {"id": STUDENT},
                            "document": {"file_id": fid, "file_name": "model.archimate", "file_size": 200}}})
    bot.handle({"callback_query": {"id": "cb3", "from": {"id": STUDENT}, "message": {"chat": {"id": STUDENT}, "message_id": 3},
                                   "data": "done"}})
    subs = store.subs_of(STUDENT)
    assert len(subs) == 1 and subs[0]["status"] == "pending", subs
    sid = subs[0]["id"]
    wfiles = json.loads(store.sub(sid)["files"])
    assert wfiles and all("works" in f["path"] and os.path.exists(f["path"]) for f in wfiles), wfiles
    assert any("06 —" in f["path"] for f in wfiles), wfiles
    print("ok: файлы разложены в works/<ФИО>/06 — Архитектура в Archi (ArchiMate)/")
    bot.process_submission(sid)
    sub = store.sub(sid)
    assert sub["status"] == "graded_auto" and sub["auto_score"] == 4.0, sub["status"]
    print("ok: автооценка 4.0; уведомления преподавателю:", sum(1 for m in tg.messages if m[0] == TEACHER))

    # --- предварительная версия (черновик): студент получает оценку, преподаватель — нет
    tm_before = len([m for m in tg.messages if m[0] == TEACHER])
    bot.handle({"callback_query": {"id": "cb3p", "from": {"id": STUDENT2}, "message": {"chat": {"id": STUDENT2}, "message_id": 31},
                                   "data": "pre:3"}})
    assert store.user(STUDENT2)["state"] == "uploading"
    fidp = tg.add_file("draft.bpmn", b'<bpmn:definitions><bpmn:process name="Process"/></bpmn:definitions>')
    bot.handle({"message": {"from": {"id": STUDENT2}, "chat": {"id": STUDENT2},
                            "document": {"file_id": fidp, "file_name": "draft.bpmn", "file_size": 100}}})
    bot.handle({"callback_query": {"id": "cb3q", "from": {"id": STUDENT2}, "message": {"chat": {"id": STUDENT2}, "message_id": 32},
                                   "data": "done"}})
    pre_rows = store.q("SELECT * FROM submissions WHERE user_id=? AND kind='prelim'", (STUDENT2,))
    assert pre_rows and pre_rows[0]["status"] == "prelim_pending", pre_rows
    bot.process_submission(pre_rows[0]["id"])
    pre = store.sub(pre_rows[0]["id"])
    assert pre["status"] == "prelim_done" and pre["auto_score"] == 4.0, pre["status"]
    assert len(store.subs_of(STUDENT2)) == 0, "черновик не должен попадать в итоговые сдачи"
    assert len([m for m in tg.messages if m[0] == TEACHER]) == tm_before, "преподавателю черновик не уходит"
    assert any("Предварительная проверка" in m[1] for m in tg.messages if m[0] == STUDENT2), "студенту не пришёл разбор"
    pf = json.loads(pre["files"])
    assert any("черновики" in f["path"] and os.path.exists(f["path"]) for f in pf), pf
    print("ok: предварительная версия — оценка студенту, преподаватель не уведомлён, файл в works/черновики")

    # --- преподаватель: принять и отправить
    n_before = len([m for m in tg.messages if m[0] == STUDENT])
    bot.handle({"callback_query": {"id": "cb4", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 4},
                                   "data": f"t:ok:{sid}"}})
    stu_msgs = [m for m in tg.messages if m[0] == STUDENT][n_before:]
    assert stu_msgs and "4 / 5" in stu_msgs[-1][1], stu_msgs[-1][1][:200]
    assert store.sub(sid)["status"] == "final"
    print("ok: оценка отправлена студенту:", stu_msgs[-1][1].split("\n")[0])

    # --- преподаватель: корректировка с обоснованием
    bot.handle({"callback_query": {"id": "cb5", "from": {"id": STUDENT}, "message": {"chat": {"id": STUDENT}, "message_id": 5},
                                   "data": "up:7"}})
    fid2 = tg.add_file("motivation.archimate", b'<archimate:model name="TO BE"><element name="Stakeholder"/></archimate:model>')
    bot.handle({"message": {"from": {"id": STUDENT}, "chat": {"id": STUDENT},
                            "document": {"file_id": fid2, "file_name": "motivation.archimate", "file_size": 100}}})
    bot.handle({"callback_query": {"id": "cb6", "from": {"id": STUDENT}, "message": {"chat": {"id": STUDENT}, "message_id": 6},
                                   "data": "done"}})
    subs = store.subs_of(STUDENT, 7)
    sid2 = subs[0]["id"]
    bot.process_submission(sid2)
    bot.handle({"callback_query": {"id": "cb7", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 7},
                                   "data": f"t:corr:{sid2}"}})
    bot.handle({"callback_query": {"id": "cb8", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 8},
                                   "data": f"cs:{sid2}:3.5"}})
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER},
                            "text": "Мотивационный слой не связан с TO BE, добавьте Work Package."}})
    sub2 = store.sub(sid2)
    assert sub2["status"] == "graded_teacher" and sub2["final_score"] == 3.5, sub2["status"]
    les = store.lessons(task=7)
    assert les and "Work Package" in les[0]["note"], les
    print("ok: корректировка 4.0 -> 3.5, урок сохранён")

    # --- отправить скорректированную
    bot.handle({"callback_query": {"id": "cb9", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 9},
                                   "data": f"t:send:{sid2}"}})
    assert store.sub(sid2)["status"] == "final"
    print("ok: скорректированная оценка отправлена")

    # --- сводный отчёт
    bot.send_report(None, 7, force=True)
    rep = [m for m in tg.messages if m[0] == TEACHER and "Сводный отчёт" in m[1]]
    assert rep, "нет отчёта"
    print("ok: сводный отчёт:", rep[-1][1].split("\n")[0])

    # --- объявление
    bot.handle({"callback_query": {"id": "cb10", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 10},
                                   "data": "t:ann"}})
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER}, "text": "Дедлайн задания 8 — 11.01.2027"}})
    assert any("Дедлайн задания 8" in m[1] for m in tg.messages if m[0] == STUDENT)
    print("ok: объявление доставлено студенту")

    # --- лекции: публикация
    store.ex("INSERT OR IGNORE INTO lectures(id, ord, title, file, published) VALUES(?,?,?,?,?)",
             (99, 9, "Тестовая лекция", "", 0))
    bot.handle({"callback_query": {"id": "cb11", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 11},
                                   "data": "t:lec:99"}})
    assert store.lecture(99)["published"] == 0
    fid3 = tg.add_file("lecture9.pdf", b"%PDF-1.4 test")
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER},
                            "document": {"file_id": fid3, "file_name": "lecture9.pdf", "file_size": 20}}})
    assert store.lecture(99)["published"] == 1, store.lecture(99)
    assert any("Новая лекция" in m[1] for m in tg.messages if m[0] == STUDENT)
    print("ok: лекция опубликована и разослана")

    # --- голос: транскрибация подменена
    orig_tr = B.transcribe_ogg
    B.transcribe_ogg = lambda p: "Голосовое обоснование преподавателя"
    bot.handle({"callback_query": {"id": "cb12", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 12},
                                   "data": f"t:corr:{sid2}"}})
    bot.handle({"callback_query": {"id": "cb13", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 13},
                                   "data": f"cs:{sid2}:4.0"}})
    fid4 = tg.add_file("voice.ogg", b"OggS fake")
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER}, "voice": {"file_id": fid4}}})
    B.transcribe_ogg = orig_tr
    assert "Голосовое обоснование" in (store.sub(sid2)["teacher_comment"] or "")
    print("ok: голосовая корректировка распознана")

    # --- ростер: загрузка CSV преподавателем
    bot.handle({"callback_query": {"id": "cb14", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 14},
                                   "data": "t:roster_up"}})
    csv_data = "ФИО;Группа;Код\nСидоров Олег Петрович;СПБ24-1Б-ИТ01(1);778811\n".encode("utf-8-sig")
    fid_r = tg.add_file("roster.csv", csv_data)
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER},
                            "document": {"file_id": fid_r, "file_name": "roster.csv", "file_size": 100}}})
    row = store.one("SELECT * FROM roster WHERE full_name=?", ("Сидоров Олег Петрович",))
    assert row and row["code"] == "778811" and not row["phone"] and row["grp"] == "ИТ01(1)", dict(row)
    assert store.user(TEACHER)["state"] == ""
    print("ok: загрузка ростера CSV с колонкой «Код» (4 студента в тестовой базе)")

    # --- ростер текстом (вставка из Excel, TSV)
    bot.handle({"callback_query": {"id": "cb14b", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 141}, "data": "t:roster_up"}})
    assert store.user(TEACHER)["state"] == "roster_file"
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER},
                            "text": "ФИО\tГруппа\nВетров Илья Сергеевич\tИТ01(1)\nЛунёва Дарья Олеговна\tИТ01(2)"}})
    vr = store.one("SELECT * FROM roster WHERE full_name=?", ("Ветров Илья Сергеевич",))
    assert vr and vr["grp"] == "ИТ01(1)" and len(vr["code"]) == 6, dict(vr or {})
    assert store.user(TEACHER)["state"] == ""
    print("ok: ростер вставлен текстом (TSV из Excel) — разобран, код присвоен")

    # --- демо: реальный пример из базы
    bot.handle({"callback_query": {"id": "cb15", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 15},
                                   "data": "t:demo:s4"}})
    demo_subs = store.q("SELECT * FROM submissions WHERE demo=1")
    assert demo_subs, "демо-сдача не создана"
    dsid = demo_subs[-1]["id"]
    bot.process_submission(dsid)
    assert store.sub(dsid)["status"] == "graded_auto", store.sub(dsid)["status"]
    assert any("Демо-пример" in m[1] for m in tg.messages if m[0] == TEACHER)
    print("ok: демо-пример оценён, уведомление с 🎬 пришло")
    n_before = len([m for m in tg.messages if m[0] == TEACHER])
    bot.handle({"callback_query": {"id": "cb16", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 16},
                                   "data": f"t:ok:{dsid}"}})
    new_msgs = [m[1] for m in tg.messages[n_before:] if m[0] == TEACHER]
    assert any("Так это видит студент" in x for x in new_msgs), new_msgs
    assert any("Демо-сводка" in x for x in new_msgs), new_msgs
    print("ok: демо — показана сторона студента и демо-сводка")

    # --- тест петли: корректировка демо → урок → переоценка с уроком
    bot.handle({"callback_query": {"id": "cb17", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 17},
                                   "data": f"t:corr:{dsid}"}})
    bot.handle({"callback_query": {"id": "cb18", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 18},
                                   "data": f"cs:{dsid}:5"}})
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER},
                            "text": "Не снижать за отсутствие прошлых заданий — оценивать саму модель."}})
    assert any("Не снижать" in (l["note"] or "") for l in store.lessons()), "урок не сохранён"
    n_before = len([m for m in tg.messages if m[0] == TEACHER])
    bot.handle({"callback_query": {"id": "cb19", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 19},
                                   "data": f"t:regrade:{dsid}"}})
    import time as _t
    _t.sleep(1.2)
    msgs = [m[1] for m in tg.messages[n_before:] if m[0] == TEACHER]
    assert any("Переоценка с учётом уроков" in x for x in msgs), msgs
    assert any("Уроки в контексте" in x for x in msgs), msgs
    print("ok: переоценка с уроком — показано «было → стало» и применённый урок")

    # --- тест на своей модели: выбор задания → файл → автооценка
    bot.handle({"callback_query": {"id": "cb20", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 20},
                                   "data": "tt:6"}})
    assert store.user(TEACHER)["state"] == "test_file:6"
    fid_t = tg.add_file("my_model.archimate", b'<archimate:model name="AS IS"><element name="BusinessService: Test"/></archimate:model>')
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER},
                            "document": {"file_id": fid_t, "file_name": "my_model.archimate", "file_size": 80}}})
    assert store.user(TEACHER)["state"] == ""
    tsub = store.q("SELECT * FROM submissions WHERE demo=1 AND task=6 ORDER BY id DESC")[0]
    bot.process_submission(tsub["id"])
    assert store.sub(tsub["id"])["status"] == "graded_auto", store.sub(tsub["id"])["status"]
    assert any("Демо-пример" in m[1] for m in tg.messages if m[0] == TEACHER and "my_model" in m[1])
    print("ok: тест на своей модели — загрузка, автооценка, карточка преподавателю")

    # --- новый курс (изолированная DATA_DIR) + наследование контекста прошлых лет
    import shutil, tempfile as _tf
    tmp_course = _tf.mkdtemp(prefix="archi_course_")
    shutil.copy2(os.path.join(B.DATA_DIR, "course.json"), os.path.join(tmp_course, "course.json"))
    old_data_dir = B.DATA_DIR
    old_store = B.STORE
    B.DATA_DIR = tmp_course
    try:
        t3 = 3003
        B.set_current_course("2026-2027")
        s_old = B.open_course("2026-2027")
        s_old.ensure_user(t3, "t3")
        s_old.set_user(t3, role="teacher")
        s_old.add_lesson(2, -1.0, "Урок прошлых лет: требовать контекстную диаграмму")
        ref_path = os.path.join(tmp_course, "ref.png")
        open(ref_path, "wb").write(b"png")
        s_old.add_ref(2, "ref.png", ref_path, "образец прошлых лет")
        bot3 = B.Bot(tg, s_old, B.CFG)
        bot3.handle({"message": {"from": {"id": t3}, "chat": {"id": t3}, "text": "/newcourse"}})
        assert s_old.user(t3)["state"] == "newcourse_name"
        bot3.handle({"message": {"from": {"id": t3}, "chat": {"id": t3}, "text": "2027-2028"}})
        last_dlg = [m for m in tg.messages if m[0] == t3][-1]
        assert "Перенести его в новую базу" in last_dlg[1], "нет вопроса о наследовании"
        assert "nc:inherit" in str(last_dlg[2]), "нет кнопки «Наследовать контекст»"
        bot3.handle({"callback_query": {"id": "cb3n", "from": {"id": t3}, "message": {"chat": {"id": t3}, "message_id": 300},
                                       "data": "nc:inherit"}})
        assert os.path.exists(os.path.join(tmp_course, "courses", "2027-2028", "course.db"))
        assert json.load(open(os.path.join(tmp_course, "current.json"), encoding="utf-8"))["course"] == "2027-2028"
        assert "2027-2028" in bot3.db.path
        assert len(bot3.db.lectures(True)) == 0, "в новом курсе лекции должны быть скрыты"
        assert bot3.db.user(t3)["role"] == "teacher"
        assert len(bot3.db.lessons(task=2)) == 1 and len(bot3.db.refs(2)) == 1, "контекст не унаследован"
        print("ok: новый курс — новая база, контекст прошлых лет (уроки+образцы) унаследован, лекции скрыты")
        # таблица студентов в новый курс (xlsx)
        xlsx_path = os.path.join(tmp_course, "_r.xlsx")
        B.make_xlsx(xlsx_path, [["ФИО", "Группа", "Код"],
                                ["Новиков Илья Олегович", "ИТ01(1)", "555666"]])
        fid_x = tg.add_file("_r.xlsx", open(xlsx_path, "rb").read())
        bot3.handle({"message": {"from": {"id": t3}, "chat": {"id": t3},
                                 "document": {"file_id": fid_x, "file_name": "_r.xlsx", "file_size": 10}}})
        r3 = bot3.db.one("SELECT * FROM roster WHERE full_name=?", ("Новиков Илья Олегович",))
        assert r3 and r3["code"] == "555666" and r3["grp"] == "ИТ01(1)", dict(r3 or {})
        print("ok: xlsx-таблица в новый курс загружена (код из таблицы)")
        # меню «Контекст прошлых лет» у преподавателя
        n_m = len(tg.messages)
        bot3.handle({"callback_query": {"id": "cb3m", "from": {"id": t3}, "message": {"chat": {"id": t3}, "message_id": 301},
                                       "data": "t:ctxmenu"}})
        ctx_txt = "\n".join(m[1] for m in tg.messages[n_m:] if m[0] == t3)
        assert "Контекст прошлых лет" in ctx_txt and "Наследование при создании" in ctx_txt, ctx_txt[:200]
        print("ok: меню «🧬 Контекст прошлых лет» и переключатель наследования")
        s3 = bot3.db
        s3.db.close()
    finally:
        B.DATA_DIR = old_data_dir
        B.STORE = old_store
    print("ok: сценарий нового курса проверен")

    # --- файлы работы в чате + уведомления при смене роли
    store.set_user(TEACHER, role="student")
    store.add_teacher_id(TEACHER)
    bot.handle({"callback_query": {"id": "cb21", "from": {"id": STUDENT2}, "message": {"chat": {"id": STUDENT2}, "message_id": 21}, "data": "up:1"}})
    fid_f = tg.add_file("work1.drawio", b'<mxfile><diagram name="p"><mxGraphModel><root><mxCell value="Test"/></root></mxGraphModel></diagram></mxfile>')
    bot.handle({"message": {"from": {"id": STUDENT2}, "chat": {"id": STUDENT2},
                            "document": {"file_id": fid_f, "file_name": "work1.drawio", "file_size": 90}}})
    bot.handle({"callback_query": {"id": "cb22", "from": {"id": STUDENT2}, "message": {"chat": {"id": STUDENT2}, "message_id": 22}, "data": "done"}})
    s_ids = store.subs_of(STUDENT2, 1)
    assert s_ids, "нет сдачи"
    sid_w = s_ids[-1]["id"]
    n_before = len(tg.messages)
    bot.process_submission(sid_w)
    assert any(m[0] == TEACHER and "Новая работа" in m[1] for m in tg.messages[n_before:]), "уведомление не пришло при смене роли"
    print("ok: уведомление дошло преподавателю, даже когда он в роли студента (реестр teacher_ids)")

    store.set_user(TEACHER, role="teacher")
    n_docs, n_msgs = len(tg.docs), len(tg.messages)
    bot.handle({"callback_query": {"id": "cb23", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 23}, "data": f"t:open:{sid_w}"}})
    assert any("Работа #" in m[1] for m in tg.messages[n_msgs:]), "карточка не показана"
    assert len(tg.docs) > n_docs, "файлы не отправлены"
    print("ok: «Работы» → карточка работы + файлы-вложения в чат")

    # --- образец (визуальный материал) в контекст
    bot.handle({"callback_query": {"id": "cb24", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 24}, "data": "rfadd:2"}})
    assert store.user(TEACHER)["state"] == "ref_file:2"
    fid_img = tg.add_file("sample.png", b"\x89PNG\r\n\x1a\n")
    bot.handle({"message": {"from": {"id": TEACHER}, "chat": {"id": TEACHER},
                            "document": {"file_id": fid_img, "file_name": "sample.png", "file_size": 10},
                            "caption": "Эталон: пул и дорожки"}})
    refs = store.refs(2)
    assert refs and refs[-1]["caption"] == "Эталон: пул и дорожки", refs
    msgs_p = B.build_grade_messages(bot.tasks[2], ["x"], "text", "нет", [], "rubric", refs=[dict(r) for r in refs])
    assert "ОБРАЗЦЫ-ЭТАЛОНЫ" in msgs_p[1]["content"] and "пул и дорожки" in msgs_p[1]["content"]
    print("ok: образец добавлен в контекст и попал в промпт")

    # --- консультант
    bot.handle({"callback_query": {"id": "cb25", "from": {"id": STUDENT2}, "message": {"chat": {"id": STUDENT2}, "message_id": 25}, "data": "m:consult"}})
    n_s = len(tg.messages)
    bot.handle({"message": {"from": {"id": STUDENT2}, "chat": {"id": STUDENT2}, "text": "что такое TO BE"}})
    assert any("Консультант" in m[1] for m in tg.messages[n_s:] if m[0] == STUDENT2)
    bot.handle({"callback_query": {"id": "cb26", "from": {"id": STUDENT2}, "message": {"chat": {"id": STUDENT2}, "message_id": 26}, "data": "m:menu"}})
    assert store.user(STUDENT2)["state"] == ""
    print("ok: консультант отвечает, выход в меню")

    # --- консультант: картинка уходит только если модель выбрала её из кандидатов
    bot.handle({"callback_query": {"id": "cb25b", "from": {"id": STUDENT2}, "message": {"chat": {"id": STUDENT2}, "message_id": 251}, "data": "m:consult"}})
    orig_cc = B.chat_complete
    d0 = len(tg.docs)
    B.chat_complete = lambda messages, want_json=True, cfg=None: "1. TO BE — целевое состояние процесса.\n2. Отличия от AS IS.\nВЫБОР_ИЛЛЮСТРАЦИЙ: 1"
    bot.handle({"message": {"from": {"id": STUDENT2}, "chat": {"id": STUDENT2}, "text": "что такое TO BE"}})
    if B.kb_images():
        assert len(tg.docs) > d0, "иллюстрация не отправлена, хотя модель выбрала п.1"
    assert "ВЫБОР_ИЛЛЮСТРАЦИЙ" not in [m[1] for m in tg.messages if m[0] == STUDENT2][-1], "служебная строка попала в ответ"
    d1 = len(tg.docs)
    B.chat_complete = lambda messages, want_json=True, cfg=None: "1. TO BE — целевое состояние процесса.\nВЫБОР_ИЛЛЮСТРАЦИЙ: нет"
    bot.handle({"message": {"from": {"id": STUDENT2}, "chat": {"id": STUDENT2}, "text": "что такое TO BE"}})
    assert len(tg.docs) == d1, "фото ушло, хотя модель сказала «нет»"
    B.chat_complete = orig_cc
    print("ok: консультант — иллюстрация только по выбору модели, служебная строка скрыта")

    # --- статистика консультанта у преподавателя
    n_t = len(tg.messages)
    bot.handle({"callback_query": {"id": "cb25c", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 252},
                                   "data": "t:consult_stats"}})
    stat_txt = "\n".join(m[1] for m in tg.messages[n_t:] if m[0] == TEACHER)
    assert "Статистика консультанта" in stat_txt, "нет сообщения статистики"
    assert "Петрова" in stat_txt, "нет строки студента в статистике"
    cnt_rows = store.q("SELECT user_id, COUNT(*) c FROM consult_log GROUP BY user_id")
    assert cnt_rows and sum(r["c"] for r in cnt_rows) >= 3, cnt_rows
    print("ok: статистика консультанта — число запросов по каждому студенту")

    # --- сброс контекста
    bot.handle({"callback_query": {"id": "cb27", "from": {"id": TEACHER}, "message": {"chat": {"id": TEACHER}, "message_id": 27}, "data": "reset:yes"}})
    assert not store.q("SELECT * FROM submissions") and not store.lessons(task=6), "сброс не сработал"
    print("ok: /reset очищает сдачи, уроки, образцы и скрывает лекции")

    store.db.close()
    print("\nE2E MOCK OK — все сценарии прошли")


if __name__ == "__main__":
    run()
