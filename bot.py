#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ArchiOrg_bot — Telegram-бот информационной поддержки курса «Архитектура организации».

Возможности
-----------
Студент:  /start → регистрация (ФИО, группа) → задания (кнопка выбора) → загрузка файлов →
          автооценка → итоговая оценка от преподавателя → лекции по порядку → уведомления.
Преподаватель: уведомление о новой работе с рекомендованной оценкой и обоснованием,
          кнопки «Принять и отправить» / «Скорректировать» (текст или голос) / «Отправить студенту»,
          публикация объявлений, загрузка и публикация лекций, сводный отчёт по автоулучшению.
Самоулучшение: корректировки преподавателя сохраняются как «уроки» и подмешиваются в контекст
          оценивания следующих работ (плюс сводный отчёт после каждого проверенного задания).

Только стандартная библиотека Python 3.9+.
Запуск:  python bot.py          | Проверка: python bot.py --check | Самотесты: python bot.py --selftest
"""
from __future__ import annotations

import base64
import difflib
import mimetypes
import uuid
from collections import Counter
import html
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zipfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
KB_DIR = os.path.join(DATA_DIR, "kb")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
LECTURE_DIR = os.path.join(DATA_DIR, "lectures")
DB_PATH = os.path.join(DATA_DIR, "course.db")
TG_LIMIT = 3900

ROLE_TEACHER = ("teacher", "owner")


# --------------------------------------------------------------------------- #
# Конфигурация
# --------------------------------------------------------------------------- #
def load_env_file(path: str) -> dict:
    data = {}
    if not os.path.exists(path):
        return data
    with open(path, "r", encoding="utf-8-sig") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            data[k] = v
    return data


ENV = load_env_file(os.path.join(BASE_DIR, ".env"))


def env(name: str, default: str = "") -> str:
    return os.environ.get(name) or ENV.get(name, default)


class Config:
    def __init__(self):
        self.bot_token = env("BOT_TOKEN")
        self.owner_id = int(env("OWNER_ID", "0") or 0)
        self.teacher_code = env("TEACHER_CODE", "archi-2026")
        self.model_base_url = env("MODEL_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
        self.model_name = env("MODEL_NAME", "deepseek-flash")
        self.model_api_key = env("MODEL_API_KEY")
        if not self.model_api_key:
            f = env("MODEL_API_KEY_FILE")
            n = env("MODEL_API_KEY_NAME", "MODEL_API_KEY")
            if f:
                self.model_api_key = load_env_file(f).get(n, "")
        self.model_params = {}
        raw = env("MODEL_PARAMS", "")
        if raw:
            try:
                self.model_params = json.loads(raw)
            except Exception:
                self.model_params = {}
        self.temperature = float(env("TEMPERATURE", "0.2") or 0.2)
        self.max_tokens = int(env("MAX_TOKENS", "2200") or 2200)
        self.stt_python = env("STT_PYTHON", r"C:\Program Files\Python310\python.exe")
        self.stt_model = env("STT_MODEL", "base")
        self.max_upload_mb = int(env("MAX_UPLOAD_MB", "20") or 20)


CFG = Config()


# --------------------------------------------------------------------------- #
# Telegram API
# --------------------------------------------------------------------------- #
class TelegramError(Exception):
    def __init__(self, code, description):
        super().__init__(f"{code}: {description}")
        self.code = code
        self.description = description


class Telegram:
    def __init__(self, token: str):
        self.token = token

    def call(self, method: str, params: dict | None = None, timeout: int = 40, retries: int = 3) -> dict:
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        data = json.dumps(params or {}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        last = None
        for attempt in range(max(1, retries)):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    res = json.loads(r.read().decode("utf-8"))
                if not res.get("ok"):
                    raise TelegramError(res.get("error_code", 400), res.get("description", ""))
                return res.get("result", {})
            except TelegramError as e:
                if e.code == 429:
                    time.sleep(3)
                    last = e
                    continue
                raise
            except Exception as e:  # сеть
                last = e
                if attempt + 1 < max(1, retries):
                    time.sleep(1.2)
        raise TelegramError(0, str(last))

    def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML", disable_preview=True):
        params = {"chat_id": chat_id, "text": text[:4096], "parse_mode": parse_mode,
                  "disable_web_page_preview": disable_preview}
        if reply_markup:
            params["reply_markup"] = reply_markup
        return self.call("sendMessage", params)

    def edit_message(self, chat_id, message_id, text, reply_markup=None, parse_mode="HTML"):
        params = {"chat_id": chat_id, "message_id": message_id, "text": text[:4096], "parse_mode": parse_mode}
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        try:
            return self.call("editMessageText", params)
        except TelegramError:
            return None

    def _post_multipart(self, method, fields, file_field, path):
        boundary = "----archi" + uuid.uuid4().hex
        parts = []
        for k, v in fields.items():
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
        fname = os.path.basename(path)
        ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{fname}\"\r\n"
                f"Content-Type: {ctype}\r\n\r\n").encode("utf-8")
        with open(path, "rb") as fh:
            body = b"".join(parts) + head + fh.read() + f"\r\n--{boundary}--\r\n".encode("utf-8")
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        req = urllib.request.Request(url, data=body,
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=180) as r:
            res = json.loads(r.read().decode("utf-8"))
        if not res.get("ok"):
            raise TelegramError(res.get("error_code", 400), res.get("description", ""))
        return res.get("result", {})

    def send_document(self, chat_id, document, caption=None):
        if isinstance(document, str) and os.path.exists(document):
            fields = {"chat_id": chat_id}
            if caption:
                fields["caption"] = caption[:1024]
                fields["parse_mode"] = "HTML"
            return self._post_multipart("sendDocument", fields, "document", document)
        params = {"chat_id": chat_id, "document": document}
        if caption:
            params["caption"] = caption[:1024]
            params["parse_mode"] = "HTML"
        return self.call("sendDocument", params, timeout=120)

    def answer_callback(self, callback_id, text=None):
        try:
            p = {"callback_query_id": callback_id}
            if text:
                p["text"] = text[:200]
            self.call("answerCallbackQuery", p)
        except Exception:
            pass

    def send_photo(self, chat_id, photo, caption=None):
        if isinstance(photo, str) and os.path.exists(photo):
            fields = {"chat_id": chat_id}
            if caption:
                fields["caption"] = caption[:1024]
                fields["parse_mode"] = "HTML"
            return self._post_multipart("sendPhoto", fields, "photo", photo)
        params = {"chat_id": chat_id, "photo": photo}
        if caption:
            params["caption"] = caption[:1024]
            params["parse_mode"] = "HTML"
        return self.call("sendPhoto", params, timeout=120)

    def get_file(self, file_id):
        return self.call("getFile", {"file_id": file_id})

    def download(self, file_path: str, dest: str):
        url = f"https://api.telegram.org/file/bot{self.token}/{file_path}"
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)

    def get_updates(self, offset, timeout=10):
        return self.call("getUpdates", {"offset": offset, "timeout": timeout,
                                        "allowed_updates": ["message", "callback_query"]},
                         timeout=timeout + 8, retries=1)


def esc(x) -> str:
    return html.escape(str(x or ""), quote=False)


def md_to_html(text: str) -> str:
    """Лёгкая конвертация markdown-вывода модели в HTML для Telegram (после esc)."""
    t = esc(text or "")
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"(?m)^#{1,3}\s*(.+)$", r"<b>\1</b>", t)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    return t


def split_text(text: str, limit: int = TG_LIMIT) -> list:
    out, buf = [], ""
    for line in text.split("\n"):
        if len(buf) + len(line) + 1 > limit:
            out.append(buf.rstrip())
            buf = ""
        buf += line + "\n"
    if buf.strip():
        out.append(buf.rstrip())
    return out or [""]


# --------------------------------------------------------------------------- #
# Хранилище (SQLite)
# --------------------------------------------------------------------------- #
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, username TEXT, full_name TEXT, grp TEXT, org TEXT,
    role TEXT DEFAULT 'none', state TEXT DEFAULT '', created TEXT, phone TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, task INTEGER,
    files TEXT DEFAULT '[]', text TEXT DEFAULT '', status TEXT DEFAULT 'draft',
    auto_score REAL, auto_json TEXT DEFAULT '', final_score REAL, teacher_comment TEXT DEFAULT '',
    created TEXT, graded_at TEXT, sent_at TEXT, demo INTEGER DEFAULT 0,
    kind TEXT DEFAULT 'final'
);
CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task INTEGER, delta REAL, note TEXT, created TEXT, demo INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lectures (
    id INTEGER PRIMARY KEY, ord INTEGER, title TEXT, file TEXT, file_id TEXT,
    published INTEGER DEFAULT 0, published_at TEXT, sub INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, created TEXT
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS roster (
    id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT UNIQUE, grp TEXT, org TEXT,
    phone TEXT DEFAULT '', code TEXT DEFAULT '', tg_id INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT, task INTEGER, score TEXT, comment TEXT
);
CREATE TABLE IF NOT EXISTS refs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task INTEGER, name TEXT, path TEXT, caption TEXT, created TEXT
);
CREATE TABLE IF NOT EXISTS consult_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, question TEXT DEFAULT '', created TEXT
);
"""


def utcnow() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Store:
    def __init__(self, path: str):
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.executescript(SCHEMA)
            self.db.commit()
            self._migrate()

    def _migrate(self):
        def cols(table):
            with self.lock:
                return {r[1] for r in self.db.execute(f"PRAGMA table_info({table})").fetchall()}
        if "phone" not in cols("users"):
            with self.lock:
                self.db.execute("ALTER TABLE users ADD COLUMN phone TEXT DEFAULT ''")
        if "kind" not in cols("submissions"):
            try:
                self.db.execute("ALTER TABLE submissions ADD COLUMN kind TEXT DEFAULT 'final'")
            except Exception as e:
                print("[migrate] kind:", e, flush=True)
        if "demo" not in cols("submissions"):
            with self.lock:
                self.db.execute("ALTER TABLE submissions ADD COLUMN demo INTEGER DEFAULT 0")
        if "demo" not in cols("lessons"):
            with self.lock:
                self.db.execute("ALTER TABLE lessons ADD COLUMN demo INTEGER DEFAULT 0")
        rc = cols("roster")
        for c, ddl in [("phone", "TEXT DEFAULT ''"), ("code", "TEXT DEFAULT ''"), ("tg_id", "INTEGER DEFAULT 0")]:
            if c not in rc:
                with self.lock:
                    self.db.execute(f"ALTER TABLE roster ADD COLUMN {c} {ddl}")
        with self.lock:
            self.db.commit()

    def q(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        r = self.q(sql, args)
        return dict(r[0]) if r else None

    def ex(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.lastrowid

    # --- users
    def user(self, uid):
        return self.one("SELECT * FROM users WHERE id=?", (uid,))

    def ensure_user(self, uid, username=""):
        u = self.user(uid)
        if u:
            return u
        self.ex("INSERT INTO users(id, username, role, state, created) VALUES(?,?,?,?,?)",
                (uid, username or "", "none", "", utcnow()))
        return self.user(uid)

    def set_user(self, uid, **kw):
        if not kw:
            return
        cols = ", ".join(f"{k}=?" for k in kw)
        self.ex(f"UPDATE users SET {cols} WHERE id=?", (*kw.values(), uid))

    def teachers(self):
        return self.q("SELECT * FROM users WHERE role IN ('teacher','owner')")

    def students(self):
        return self.q("SELECT * FROM users WHERE role='student' AND id<>900001")

    # --- submissions
    def draft(self, uid, task, kind=None):
        r = self.one("SELECT * FROM submissions WHERE user_id=? AND task=? AND status='draft' ORDER BY id DESC", (uid, task))
        if r:
            if kind and (r["kind"] or "final") != kind:
                self.ex("UPDATE submissions SET kind=? WHERE id=?", (kind, r["id"]))
                r = self.one("SELECT * FROM submissions WHERE id=?", (r["id"],))
            return r
        sid = self.ex("INSERT INTO submissions(user_id, task, created, kind) VALUES(?,?,?,?)",
                      (uid, task, utcnow(), kind or "final"))
        return self.one("SELECT * FROM submissions WHERE id=?", (sid,))

    def sub(self, sid):
        return self.one("SELECT * FROM submissions WHERE id=?", (sid,))

    def set_sub(self, sid, **kw):
        cols = ", ".join(f"{k}=?" for k in kw)
        self.ex(f"UPDATE submissions SET {cols} WHERE id=?", (*kw.values(), sid))

    def subs_of(self, uid, task=None):
        if task:
            return self.q("SELECT * FROM submissions WHERE user_id=? AND task=? AND status!='draft' AND COALESCE(kind,'final')='final' ORDER BY id", (uid, task))
        return self.q("SELECT * FROM submissions WHERE user_id=? AND status!='draft' AND COALESCE(kind,'final')='final' ORDER BY task, id", (uid,))

    def last_sub(self, uid, task):
        return self.one("SELECT * FROM submissions WHERE user_id=? AND task=? AND status!='draft' AND COALESCE(kind,'final')='final' ORDER BY id DESC", (uid, task))

    # --- lessons
    def add_lesson(self, task, delta, note, demo=0):
        self.ex("INSERT INTO lessons(task, delta, note, created, demo) VALUES(?,?,?,?,?)",
                (task, delta, note, utcnow(), 1 if demo else 0))

    def lessons(self, task=None, limit=12, demo=0):
        if task:
            return self.q("SELECT * FROM lessons WHERE task=? AND demo=? ORDER BY id DESC LIMIT ?", (task, demo, limit))
        return self.q("SELECT * FROM lessons WHERE demo=? ORDER BY id DESC LIMIT ?", (demo, limit))

    # --- lectures
    def lecture(self, idx):
        return self.one("SELECT * FROM lectures WHERE id=?", (idx,))

    def lectures(self, only_published=False):
        if only_published:
            return self.q("SELECT * FROM lectures WHERE published=1 ORDER BY ord, sub")
        return self.q("SELECT * FROM lectures ORDER BY ord, sub")

    # --- kv
    def kv(self, key, default=None):
        r = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return r["value"] if r else default

    def kv_set(self, key, value):
        self.ex("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)))

    def add_ref(self, task, name, path, caption=""):
        return self.ex("INSERT INTO refs(task, name, path, caption, created) VALUES(?,?,?,?,?)",
                       (task, name, path, caption, utcnow()))

    def refs(self, task=None):
        if task:
            return self.q("SELECT * FROM refs WHERE task=? ORDER BY id", (task,))
        return self.q("SELECT * FROM refs ORDER BY task, id")

    def ref(self, rid):
        return self.one("SELECT * FROM refs WHERE id=?", (rid,))

    def teacher_ids(self):
        try:
            return json.loads(self.kv("teacher_ids") or "[]")
        except Exception:
            return []

    def add_teacher_id(self, uid):
        ids = self.teacher_ids()
        if uid not in ids:
            ids.append(uid)
            self.kv_set("teacher_ids", json.dumps(ids))

    def roster(self):
        return self.q("SELECT * FROM roster ORDER BY full_name")

    def roster_by_phone(self, phone10):
        return self.one("SELECT * FROM roster WHERE phone=? AND phone!=''", (phone10,))

    def roster_by_code(self, code):
        return self.one("SELECT * FROM roster WHERE UPPER(code)=UPPER(?) AND code!=''", ((code or "").strip(),))

    def roster_upsert(self, item, code=""):
        row = self.one("SELECT * FROM roster WHERE lower(full_name)=lower(?)", (item["full_name"],))
        if row:
            self.ex("UPDATE roster SET grp=?, phone=?, org=?, code=? WHERE id=?",
                    (item.get("grp") or row["grp"], item.get("phone") or row["phone"],
                     item.get("org") or row["org"] or "", code or row["code"], row["id"]))
            return "updated", row["id"]
        rid = self.ex("INSERT INTO roster(full_name, grp, org, phone, code) VALUES(?,?,?,?,?)",
                      (item["full_name"], item.get("grp") or "", item.get("org") or "",
                       item.get("phone") or "", code or ""))
        return "created", rid

    def history(self, full_name):
        return self.q("SELECT * FROM history WHERE full_name=? ORDER BY task", (full_name,))


STORE: Store | None = None


# --------------------------------------------------------------------------- #
# Извлечение текста из файлов
# --------------------------------------------------------------------------- #
TEXT_EXT = {".drawio", ".archimate", ".xml", ".bpmn", ".docx", ".pptx", ".xlsx", ".pdf", ".txt", ".md", ".csv", ".json"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(urllib.parse.unquote(s or ""))).strip()


def _drawio_text(path):
    raw = open(path, "rb").read()
    if raw[:2] == b"PK":
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.endswith(".xml")]
            raw = z.read(names[0]) if names else b""
            raw = raw.decode("utf-8", "ignore")
    else:
        raw = raw.decode("utf-8", "ignore")
    import zlib
    pages = []
    for m in re.finditer(r"<diagram([^>]*)>(.*?)</diagram>", raw, re.S):
        nm = re.search(r'name="([^"]*)"', m.group(1))
        body = m.group(2).strip()
        try:
            if body and not body.startswith("<"):
                if body.startswith("H4sI"):
                    body = zlib.decompress(base64.b64decode(body), 16 + zlib.MAX_WBITS).decode("utf-8", "ignore")
                else:
                    body = base64.b64decode(body).decode("utf-8", "ignore")
            body = urllib.parse.unquote(body)
        except Exception:
            pass
        labels = [_clean(v.group(1)) for v in re.finditer(r'value="(.*?)"', body, re.S)]
        pages.append(f"[Лист: {html.unescape(nm.group(1)) if nm else ''}] " + "; ".join(l for l in labels if l))
    if not pages:
        pages = [_clean(x) for x in re.findall(r'value="(.*?)"', raw, re.S)]
    return "\n".join(pages)


def _zip_xml_text(path, member_re, tag):
    out = []
    try:
        with zipfile.ZipFile(path) as z:
            names = sorted([n for n in z.namelist() if re.match(member_re, n)])
            for n in names:
                x = z.read(n).decode("utf-8", "ignore")
                out += re.findall(rf"<{tag}[^>]*>(.*?)</{tag}>", x, re.S)
    except Exception:
        pass
    return _clean(" ".join(out))


def _pdf_text(path):
    exe = env("PDFTOTEXT", "")
    if not exe or not os.path.exists(exe):
        cand = shutil.which("pdftotext")
        if cand:
            exe = cand
    if not exe:
        return ""
    tmp = path + ".txt"
    try:
        subprocess.run([exe, "-layout", "-enc", "UTF-8", path, tmp], capture_output=True, timeout=120)
        if os.path.exists(tmp):
            t = open(tmp, encoding="utf-8", errors="ignore").read()
            os.remove(tmp)
            return re.sub(r"\s+", " ", t)
    except Exception:
        pass
    return ""


def _typed_xml_text(raw: str) -> str:
    """ArchiMate/BPMN: элементы с типами — «BusinessService: Учёт заявок», плюс сводка по типам."""
    out, counts = [], Counter()
    for m in re.finditer(r'<element\s+([^>]*?)/?>', raw):
        a = m.group(1)
        t = re.search(r'xsi:type="(?:archimate:)?([\w]+)"', a)
        n = re.search(r'name="([^"]*)"', a)
        if t and n and n.group(1).strip():
            out.append(f"{t.group(1)}: {_clean(n.group(1))}")
            counts[t.group(1)] += 1
    if not out:
        for m in re.finditer(r'<([\w:]+)\b([^>]*?)name="([^"]+)"', raw):
            tag = m.group(1).split(":")[-1]
            out.append(f"{tag}: {_clean(m.group(3))}")
            counts[tag] += 1
    head = []
    if counts:
        head.append("ТИПЫ ЭЛЕМЕНТОВ: " + ", ".join(f"{k}={v}" for k, v in counts.most_common(16)))
    rels = len(re.findall(r'Relationship', raw))
    if rels:
        head.append(f"СВЯЗЕЙ (Relationship): {rels}")
    views = re.findall(r'<view[^>]*name="([^"]+)"', raw)
    if views:
        head.append("ПРЕДСТАВЛЕНИЯ: " + "; ".join(_clean(v) for v in views[:8]))
    return "\n".join(head) + "\n" + "\n".join(out[:800])


TASK_KEYS = {
    1: ["классиф", "основн", "вспомогат", "владел", "характеристик"],
    2: ["idef", "a-0", "a0", "контекст", "декомпоз", "дуг", "icm", "icom"],
    3: ["bpmn", "epc", "cff", "нотаци", "пул", "дорожк", "событ"],
    4: ["стратег", "ссп", "bsc", "kpi", "перспектив", "метрик", "цел"],
    5: ["as is", "to be", "as-is", "to-be", "обслед", "улучш", "оптимиз"],
    6: ["archi", "archimate", "as is", "to be", "service", "сервис"],
    7: ["мотивац", "stakeholder", "driver", "work package", "deliverable", "plateau", "переход"],
    8: ["отчет", "отчёт", "итог", "вывод"],
}


def prepare_submission_text(text: str, task_no: int, limit: int = 11500) -> str:
    """Если файл большой (много листов drawio), отбирает листы, релевантные заданию."""
    if len(text) <= limit:
        return text
    parts = re.split(r"(?=\[Лист: )", text)
    if len(parts) < 2:
        return text[:limit]
    keys = TASK_KEYS.get(task_no, [])

    def score(p):
        head = p[:260].lower()
        low = p.lower()
        return sum(3 for k in keys if k in head) + sum(1 for k in keys if k in low)

    toc = []
    for p in parts:
        m = re.match(r"\[Лист: ([^\]]*)\]", p)
        if m:
            toc.append(m.group(1))
    head = "СТРУКТУРА ФАЙЛА (листы): " + "; ".join(toc)[:600] + "\n\n"
    ranked = sorted(range(len(parts)), key=lambda i: -score(parts[i]))
    chosen, total = [], len(head)
    for i in ranked:
        p = parts[i]
        if score(p) == 0 and chosen:
            continue
        if total + len(p) + 2 > limit:
            p = p[: max(500, limit - total - 2)]
        chosen.append(p)
        total += len(p) + 2
        if total >= limit:
            break
    return head + "\n".join(chosen)


def extract_text(path: str, depth: int = 0) -> str:
    """Извлечь читаемый текст из файла любого изученного формата."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".drawio":
            return _drawio_text(path)
        if ext == ".docx":
            return _zip_xml_text(path, r"word/document\.xml", "w:t")
        if ext == ".pptx":
            return _zip_xml_text(path, r"ppt/slides/slide\d+\.xml", "a:t")
        if ext == ".xlsx":
            return _zip_xml_text(path, r"xl/sharedStrings\.xml", "t")
        if ext == ".pdf":
            return _pdf_text(path)
        if ext in (".archimate", ".xml", ".bpmn", ".txt", ".md", ".csv", ".json"):
            raw = open(path, encoding="utf-8", errors="ignore").read()
            if ext in (".archimate", ".xml", ".bpmn"):
                return _typed_xml_text(raw)
            return re.sub(r"<[^>]+>", " ", raw)
        if ext == ".zip" and depth < 2:
            parts = []
            with zipfile.ZipFile(path) as z:
                for n in z.namelist()[:30]:
                    if os.path.splitext(n)[1].lower() in TEXT_EXT:
                        tmp = os.path.join(UPLOAD_DIR, "_unz_" + os.path.basename(n))
                        with open(tmp, "wb") as f:
                            f.write(z.read(n))
                        parts.append(extract_text(tmp, depth + 1))
                        try:
                            os.remove(tmp)
                        except OSError:
                            pass
            return "\n".join(p for p in parts if p)
    except Exception as e:
        return f"[ошибка чтения {os.path.basename(path)}: {e}]"
    return ""


# --------------------------------------------------------------------------- #
# База знаний и оценка
# --------------------------------------------------------------------------- #
def load_kb_chunks() -> list:
    chunks = []
    if not os.path.isdir(KB_DIR):
        return chunks
    for fn in sorted(os.listdir(KB_DIR)):
        if not fn.endswith(".md"):
            continue
        txt = open(os.path.join(KB_DIR, fn), encoding="utf-8", errors="ignore").read()
        title = txt.split("\n", 1)[0].strip("# ").strip()
        # split into blocks by double newline, merge to ~900 chars
        buf = ""
        for part in re.split(r"\n\s*\n", txt):
            part = part.strip()
            if not part:
                continue
            if len(buf) + len(part) < 900:
                buf += "\n" + part
            else:
                if buf:
                    chunks.append((fn, title, buf.strip()))
                buf = part
        if buf:
            chunks.append((fn, title, buf.strip()))
    return chunks


_KB_CACHE = None


def kb_chunks():
    global _KB_CACHE
    if _KB_CACHE is None:
        _KB_CACHE = load_kb_chunks()
    return _KB_CACHE


def _words(s):
    return {w[:5] for w in re.findall(r"[а-яa-z]{4,}", (s or "").lower())}


def retrieve(query: str, k=3):
    qw = _words(query)
    scored = []
    for fn, title, text in kb_chunks():
        tw = _words(title + " " + text)
        if not tw:
            continue
        score = len(qw & tw) / (len(qw) ** 0.5 + 1)
        if score > 0:
            scored.append((score, fn, title, text))
    scored.sort(key=lambda x: -x[0])
    return scored[:k]


def web_search_web(query: str, limit: int = 4) -> list:
    """Поиск пояснений в интернете через DeepSeek Search API (POST /v1/tools/search)."""
    if not CFG.model_api_key:
        return []
    q = re.sub(r"\s+", " ", (query or "").strip())[:120]
    if not q:
        return []
    try:
        body = {"model": CFG.model_name, "query": q}
        req = urllib.request.Request(
            CFG.model_base_url.rstrip("/") + "/tools/search",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {CFG.model_api_key}"})
        with urllib.request.urlopen(req, timeout=45) as r:
            data = json.loads(r.read().decode("utf-8"))
        out = []
        for x in (data.get("results") or [])[:limit]:
            out.append({"title": x.get("title") or "", "url": x.get("url") or "",
                        "summary": (x.get("summary") or "")[:600]})
        return out
    except Exception as e:
        print("[web_search]", e, flush=True)
        return []


_IMG_INDEX = None


_SUBST = None


def kb_images_substantive() -> dict:
    """Флаги «смысловая ли картинка» (схема/таблица/график, а не иконка/фото/ассоциация)."""
    global _SUBST
    if _SUBST is None:
        try:
            _SUBST = json.load(open(os.path.join(DATA_DIR, "kb_images", "substantive.json"), encoding="utf-8"))
        except Exception:
            _SUBST = {}
    return _SUBST


def kb_images() -> list:
    global _IMG_INDEX
    if _IMG_INDEX is None:
        p = os.path.join(DATA_DIR, "kb_images", "index.json")
        try:
            _IMG_INDEX = json.load(open(p, encoding="utf-8"))
        except Exception:
            _IMG_INDEX = []
    return _IMG_INDEX


def _tokens3(s: str) -> set:
    return {w[:6] for w in re.findall(r"[а-яa-z0-9]{3,}", (s or "").lower())}


def _slide_caption(text: str) -> str:
    t = re.sub(r"^\s*\d+\s*", "", (text or "").strip())
    t = t.strip(" .;:—-")
    t = re.split(r"(?<=[.!?])\s", t)[0] if t else ""
    return (t[:110] or "Схема по теме")


def image_candidates(question: str, chunks: list, limit: int = 8) -> list:
    """Кандидаты-иллюстрации (слайды), ближайшие к вопросу; окончательный выбор делает модель."""
    idx = kb_images()
    if not idx:
        return []
    keys = []
    for sc, fn, title, text in (chunks or []):
        k = os.path.splitext(fn)[0]
        if k not in keys:
            keys.append(k)
    qw = _tokens3(question)

    def score(item):
        ov = len(qw & _tokens3(item.get("text", "") + " " + item.get("title", "")))
        bonus = 2.0 if (keys and item.get("lecture") == keys[0]) else (1.0 if item.get("lecture") in keys else 0.0)
        if ov == 0 and bonus < 2.0:
            return 0.0
        return 3.0 * ov + bonus

    flags = kb_images_substantive()
    cands = sorted([it for it in idx if it.get("images")], key=score, reverse=True)
    out = []
    for it in cands:
        if len(out) >= limit:
            break
        if score(it) <= 0:
            break
        im = next((x for x in it["images"] if (not flags or flags.get(x, {}).get("ok"))), None)
        if not im:
            continue
        out.append({"image": im, "path": os.path.join(DATA_DIR, "kb_images", im),
                    "caption": _slide_caption(it.get("text", ""))})
    return out


class ModelError(Exception):
    pass


def _post_json(url, payload, headers, timeout=180):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def chat_complete(messages, want_json=True, cfg: Config | None = None) -> str:
    cfg = cfg or CFG
    if not cfg.model_api_key:
        raise ModelError("не задан ключ модели")
    url = cfg.model_base_url + "/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {cfg.model_api_key}"}
    body = {"model": cfg.model_name, "messages": messages,
            "temperature": cfg.temperature, "max_tokens": cfg.max_tokens}
    body.update(cfg.model_params)
    last = None
    for attempt in range(3):
        try:
            res = _post_json(url, body, headers)
            msg = res["choices"][0]["message"]
            content = (msg.get("content") or "").strip()
            if not content:
                content = (msg.get("reasoning_content") or "").strip()
            if not content:
                last = "пустой ответ модели"
                time.sleep(1.5)
                continue
            return content
        except Exception as e:
            last = e
            time.sleep(1.5)
    raise ModelError(str(last))


def parse_grade_json(raw: str) -> dict:
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    obj = None
    try:
        obj = json.loads(raw)
    except Exception:
        i, j = raw.find("{"), raw.rfind("}")
        if i >= 0 and j > i:
            try:
                obj = json.loads(raw[i:j + 1])
            except Exception:
                obj = None
    # модель может вернуть JSON-строку внутри JSON-строки — разворачиваем
    for _ in range(3):
        if isinstance(obj, str) and obj.strip().startswith("{"):
            try:
                obj = json.loads(obj)
            except Exception:
                break
        else:
            break
    if not isinstance(obj, dict):
        m = re.search(r'"score"\s*:\s*([0-5](?:[.,]\d)?)', raw)
        if m:
            return {"score": float(m.group(1).replace(",", ".")), "justification": raw[:1500],
                    "summary": "", "checks": [], "strengths": [], "gaps": [], "advice": ""}
        raise ModelError("модель вернула не JSON")
    score = obj.get("score")
    try:
        score = float(str(score).replace(",", "."))
    except Exception:
        score = None
    if score is None:
        raise ModelError("в ответе нет score")
    score = max(1.0, min(5.0, score))
    obj["score"] = round(score, 1)
    return obj


GRADE_SYSTEM = (
    "Ты — эксперт-ассистент преподавателя дисциплины «Архитектура организации» (СПбПУ). "
    "Оцениваешь этапы сквозного проекта студента: один кейс проходит через все задания, "
    "главный критерий — логическая связанность решения (один объект, сохраняются A-блоки, "
    "границы IDEF0 совпадают с BPMN/AS IS/TO BE/ArchiMate, проблема→решение→эффект). "
    "Отвечай ТОЛЬКО валидным JSON-объектом без пояснений и без markdown."
)

GRADE_TEMPLATE = """ЗАДАНИЕ {n}. {title}

ПОСТАНОВКА ЗАДАНИЯ:
{task_text}

КРИТЕРИИ ОЦЕНКИ ЭТОГО ЭТАПА:
{criteria}

ШКАЛА (5-балльная):
5 — полное соответствие, все обязательные артефакты и связки доказаны;
4 — всё основное есть, 1–2 разрыва связности или неполный артефакт;
3 — существенные разрывы/отсутствует обязательный артефакт/нотация нарушена;
2 — фрагментарно, ключевые артефакты отсутствуют;
1 — работа отсутствует, пустая или не по теме.

МЕТОДИКА КУРСА (фрагмент базы знаний):
{rubric}

МАТЕРИАЛЫ ЛЕКЦИЙ (наиболее релевантные фрагменты):
{kb}

ИСТОРИЯ СТУДЕНТА ПО ПРЕДЫДУЩИМ ЭТАПАМ:
{history}

ПРЕДЫДУЩИЙ ПРОВЕРЕННЫЙ ЭТАП И ЗАМЕЧАНИЯ ПРЕПОДАВАТЕЛЯ (проверь, учтены ли они в этой работе):
{prev_block}

{lessons_block}{refs_block}СДАНО СЕЙЧАС: файлы: {files}
ТЕКСТ РАБОТЫ (извлечён из файлов, может быть сокращён):
\"\"\"
{submission}
\"\"\"

Оцени работу студента. Верни JSON строго такой структуры (КОМПАКТНО, без пересказа работы):
{{
  "score": число от 1 до 5 (можно 0.5 шага, например 4.5),
  "summary": "одна строка — что это за работа и главный вывод",
  "justification": "обоснование оценки на 2–4 предложения, со ссылками на факты из работы и истории",
  "checks": [{{"criterion": "критерий", "status": "да|частично|нет", "comment": "1 короткая фраза"}}],
  "strengths": ["не более 2 пунктов"],
  "gaps": ["не более 3 пунктов"],
  "advice": "что сделать студенту дальше (1 предложение)",
  "previous_review": {{"addressed": "да|частично|нет|н/д", "comment": "что именно исправлено или что осталось из замечаний предыдущего этапа"}}
}}
Ограничения: checks — не более 4 критериев; строки — короткие; общий объём JSON — до 1100 символов.
previous_review.addressed = "да" только если замечания преподавателя с предыдущего этапа реально устранены в текущей работе;
"частично" — устранены частично; "нет" — не устранены; "н/д" — предыдущих замечаний не было.
"""


def _history_text(uid, task_no):
    rows = STORE.subs_of(uid)
    lines = []
    u = STORE.user(uid) or {}
    for h in STORE.history(u.get("full_name") or ""):
        if h["task"] < task_no:
            lines.append(f"з.{h['task']}: оценка {h['score']} — {h['comment'] or ''}".strip(" —"))
    for s in rows:
        if s["task"] >= task_no:
            continue
        sc = s["final_score"] if s["final_score"] is not None else s["auto_score"]
        lines.append(f"з.{s['task']} (сдано через бота): оценка {sc}, комментарий: {(s['teacher_comment'] or '')[:300]}")
        if s["text"]:
            lines.append(f"   фрагмент работы з.{s['task']}: {s['text'][:400]}")
    return "\n".join(lines) or "предыдущих работ нет"


def _prev_stage_block(uid, task_no):
    """Последний проверенный этап этого студента (задание <= текущего) и замечания преподавателя."""
    rows = STORE.q("SELECT * FROM submissions WHERE user_id=? AND task<=? AND status IN ('final','graded_teacher') "
                   "ORDER BY task DESC, id DESC LIMIT 1", (uid, task_no))
    if not rows:
        rows = STORE.q("SELECT * FROM submissions WHERE user_id=? AND task<=? AND status!='draft' AND COALESCE(kind,'final')='final' "
                       "ORDER BY task DESC, id DESC LIMIT 1", (uid, task_no))
    if not rows:
        return "предыдущих проверенных этапов нет"
    s = rows[0]
    res = {}
    try:
        res = json.loads(s["auto_json"] or "{}") or {}
    except Exception:
        pass
    score = s["final_score"] if s["final_score"] is not None else s["auto_score"]
    parts = [f"Задание {s['task']} — оценка {score}"]
    if s["teacher_comment"]:
        parts.append(f"комментарий преподавателя: {s['teacher_comment'][:700]}")
    elif res.get("gaps"):
        parts.append("пробелы (автооценка): " + "; ".join(res.get("gaps") or [])[:500])
    if res.get("gaps") and s["teacher_comment"]:
        parts.append("пробелы (автооценка): " + "; ".join(res.get("gaps") or [])[:400])
    return "\n".join(parts)


def build_grade_messages(task: dict, files: list, submission_text: str, history: str,
                         lessons: list, rubric: str, refs: list | None = None,
                         prev_block: str = "") -> list:
    kb = retrieve(task["title"] + " " + task["criteria"] + " " + task["text"], k=3)
    kb_txt = "\n\n".join(f"[{t[:60]}] {x[:900]}" for _, _, t, x in kb) or "(нет)"
    lessons_block = ""
    if lessons:
        lessons_block = ("УРОКИ ПО ОПЫТУ ПРОШЛЫХ ПРОВЕРОК (учтены преподавателем, применяй их):\n"
                         + "\n".join(f"- {l['note'][:400]}" for l in lessons) + "\n\n")
    refs_block = ""
    if refs:
        refs_block = ("ОБРАЗЦЫ-ЭТАЛОНЫ ПРЕПОДАВАТЕЛЯ (визуальные материалы; ориентируйся на их уровень и оформление):\n"
                      + "\n".join(f"- {r.get('name','')}: {(r.get('caption') or '')[:300]}" for r in refs[:8]) + "\n\n")
    user = GRADE_TEMPLATE.format(
        n=task["n"], title=task["title"], task_text=task["text"], criteria=task["criteria"],
        rubric=rubric[:3500], kb=kb_txt, history=history[:2500], lessons_block=lessons_block,
        prev_block=prev_block or "предыдущих проверенных этапов нет",
        refs_block=refs_block, files=", ".join(files) or "—", submission=submission_text[:12000])
    return [{"role": "system", "content": GRADE_SYSTEM}, {"role": "user", "content": user}]


def grade_submission(task: dict, files: list, submission_text: str, uid: int) -> dict:
    rubric = ""
    rp = os.path.join(KB_DIR, "rubric.md")
    if os.path.exists(rp):
        rubric = open(rp, encoding="utf-8").read()
    hist = _history_text(uid, task["n"])
    lessons = STORE.lessons(task=task["n"], limit=10) + STORE.lessons(task=None, limit=8)
    refs = [dict(r) for r in STORE.refs(task["n"])] if STORE else []
    prev_block = _prev_stage_block(uid, task["n"])
    msgs = build_grade_messages(task, files, submission_text, hist, lessons, rubric, refs=refs,
                                prev_block=prev_block)
    last = None
    for _ in range(2):
        try:
            raw = chat_complete(msgs)
            return parse_grade_json(raw)
        except Exception as e:
            last = e
    raise ModelError(str(last))


# --------------------------------------------------------------------------- #
# Голос → текст (faster-whisper через Python310)
# --------------------------------------------------------------------------- #
def transcribe_ogg(ogg_path: str) -> str:
    wav = ogg_path + ".wav"
    ff = shutil.which("ffmpeg") or env("FFMPEG", "")
    if not ff:
        return ""
    try:
        subprocess.run([ff, "-y", "-i", ogg_path, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav],
                       capture_output=True, timeout=120)
    except Exception:
        return ""
    script = os.path.join(BASE_DIR, "stt.py")
    py = CFG.stt_python
    if not (os.path.exists(py) and os.path.exists(script)):
        return ""
    try:
        r = subprocess.run([py, script, wav, CFG.stt_model], capture_output=True, timeout=600)
        out = r.stdout.decode("utf-8", "ignore").strip().splitlines()
        for line in reversed(out):
            line = line.strip()
            if line.startswith("{"):
                return json.loads(line).get("text", "").strip()
    except Exception:
        return ""
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass
    return ""


# --------------------------------------------------------------------------- #
# Клавиатуры и тексты
# --------------------------------------------------------------------------- #
def kb(rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def student_menu_kb():
    return kb([[("📋 Задания", "m:tasks"), ("📚 Лекции", "m:lectures")],
               [("🤖 Консультант", "m:consult"), ("📊 Мои оценки", "m:grades")],
               [("ℹ️ Помощь", "m:help")]])


def teacher_menu_kb():
    return kb([[("📥 Работы", "t:pending"), ("📚 Лекции", "t:lec")],
               [("📢 Объявление", "t:ann"), ("👥 Студенты", "t:students")],
               [("📈 Сводный отчёт", "t:reports"), ("📋 Ростер и коды", "t:roster")],
               [("🎬 Демо", "t:demo"), ("🧪 Тест оценивания", "t:test")],
               [("🖼 Образцы", "t:refs"), ("📊 Консультант", "t:consult_stats")],
               [("ℹ️ Что умеет бот", "t:about")]])


def upload_kb(prelim=False):
    if prelim:
        return kb([[("📤 Получить предварительную оценку", "done")]])
    return kb([[("✅ Отправить на проверку", "done")]])


def task_list_kb(tasks, statuses):
    rows = []
    for t in tasks:
        mark = statuses.get(t["n"], "—")
        rows.append([(f"{t['n']}. {t['title'][:38]} {mark}", f"task:{t['n']}")])
    return kb(rows)


def teacher_review_kb(sid, extra=None):
    rows = [[("✅ Принять и отправить", f"t:ok:{sid}")],
            [("✏️ Скорректировать", f"t:corr:{sid}"), ("📂 Файлы", f"t:files:{sid}")],
            [("📜 История студента", f"t:hist:{sid}")]]
    if extra:
        rows.append(extra)
    return kb(rows)


def score_kb(sid):
    vals = [5, 4.5, 4, 3.5, 3, 2.5, 2, 1]
    rows = [[(f"{v:g}", f"cs:{sid}:{v}") for v in vals[:4]],
            [(f"{v:g}", f"cs:{sid}:{v}") for v in vals[4:]]]
    return kb(rows)


class Bot:
    def __init__(self, tg: Telegram, store: Store, cfg: Config):
        self.tg, self.db, self.cfg = tg, store, cfg
        course = json.load(open(os.path.join(DATA_DIR, "course.json"), encoding="utf-8"))
        self.tasks = {t["n"]: t for t in course["tasks"]}
        self.task_list = course["tasks"]
        self._admin_cache = {}

    # ------------------------- утилиты -------------------------
    def is_teacher(self, u):
        return u and u["role"] in ROLE_TEACHER

    def teacher_recipients(self):
        ids = {t["id"] for t in self.db.teachers()}
        ids.update(self.db.teacher_ids())
        return sorted(ids)

    def send_teachers(self, text, reply_markup=None):
        chunks = split_text(text)
        for tid in self.teacher_recipients():
            try:
                for i, chunk in enumerate(chunks):
                    self.tg.send_message(tid, chunk, reply_markup=reply_markup if i == len(chunks) - 1 else None)
            except Exception as e:
                print("teacher send err", e, flush=True)

    def send_work_files(self, chat, files):
        for f in files:
            try:
                if os.path.exists(f.get("path", "")):
                    self.tg.send_document(chat, f["path"], caption=f"📎 {esc(f['name'])}")
                else:
                    self.tg.send_message(chat, f"⚠️ Файл не найден на диске: {esc(f['name'])}")
            except Exception as e:
                self.tg.send_message(chat, f"⚠️ Не удалось отправить {esc(f.get('name',''))}: {e}")

    def send_students(self, text, reply_markup=None):
        for s in self.db.students():
            try:
                self.tg.send_message(s["id"], text, reply_markup=reply_markup)
            except Exception as e:
                print("student send err", e, flush=True)

    def safe_send(self, chat, text, reply_markup=None):
        for chunk in split_text(text):
            try:
                self.tg.send_message(chat, chunk, reply_markup=reply_markup if chunk is text else None)
            except Exception as e:
                print("send err", e, flush=True)

    # ------------------------- запуск -------------------------
    def run(self):
        offset = int(self.db.kv("offset") or 0)
        print(f"[bot] started, offset={offset}", flush=True)
        errs = 0
        while True:
            try:
                ups = self.tg.get_updates(offset, timeout=10)
                if errs:
                    print(f"[poll] связь восстановлена после {errs} ошибок", flush=True)
                    errs = 0
                for up in ups:
                    offset = up["update_id"] + 1
                    self.db.kv_set("offset", offset)
                    threading.Thread(target=self.safe_handle, args=(up,), daemon=True).start()
            except KeyboardInterrupt:
                print("[bot] stop", flush=True)
                break
            except Exception as e:
                errs += 1
                if errs <= 3 or errs % 25 == 0:
                    print(f"[poll] #{errs}: {e}", flush=True)
                time.sleep(1.5)

    def safe_handle(self, up):
        try:
            self.handle(up)
        except Exception:
            print("[handle error]", traceback.format_exc(), flush=True)

    def handle(self, up):
        if "message" in up:
            self.on_message(up["message"])
        elif "callback_query" in up:
            self.on_callback(up["callback_query"])

    # ------------------------- входящие -------------------------
    def on_message(self, msg):
        uid = msg["from"]["id"]
        chat = msg["chat"]["id"]
        u = self.db.ensure_user(uid, msg["from"].get("username", ""))
        if self.cfg.owner_id and uid == self.cfg.owner_id and u["role"] != "owner":
            self.db.set_user(uid, role="owner")
            self.db.add_teacher_id(uid)
            u = self.db.user(uid)
        if msg.get("voice"):
            return self.on_voice(msg, u)
        if msg.get("document") or msg.get("photo"):
            return self.on_file(msg, u)
        text = (msg.get("text") or "").strip()
        if not text:
            return
        if text.startswith("/"):
            return self.on_command(msg, u, text)
        return self.on_text(msg, u, text)

    def on_command(self, msg, u, text):
        chat = msg["chat"]["id"]
        parts = text.split()
        cmd = parts[0].split("@")[0].lower()
        if cmd == "/start":
            if u["role"] == "none":
                self.tg.send_message(chat,
                    "👋 <b>ArchiOrg_bot</b> — бот курса «Архитектура организации».\n\n"
                    "Выберите, кто вы:",
                    reply_markup=kb([[("🎓 Я студент", "reg:s")], [("👨‍🏫 Я преподаватель", "reg:t")]]))
            else:
                self.show_menu(chat, u)
        elif cmd == "/id":
            self.tg.send_message(chat, f"Ваш chat id: <code>{chat}</code>\nРоль: <b>{esc(u['role'])}</b>")
        elif cmd == "/menu":
            self.show_menu(chat, u)
        elif cmd == "/role":
            self.tg.send_message(chat, "Переключение роли для тестирования:",
                                 reply_markup=kb([[("🎓 Студент", "role:s"), ("👨‍🏫 Преподаватель", "role:t")]]))
        elif cmd == "/tasks":
            self.tg.send_message(chat, "Выберите задание:", reply_markup=kb([[("📋 Список заданий", "m:tasks")]]))
        elif cmd == "/lectures":
            self.cb_lectures_menu(chat, u)
        elif cmd == "/help":
            self.cb_help(chat, u)
        elif cmd == "/teacher" and self.is_teacher(u):
            self.tg.send_message(chat, "👨‍🏫 <b>Меню преподавателя</b>", reply_markup=teacher_menu_kb())
        elif cmd == "/announce" and self.is_teacher(u):
            self.start_announce(chat, u)
        elif cmd == "/report" and self.is_teacher(u):
            self.show_reports(chat, u)
        elif cmd == "/students" and self.is_teacher(u):
            self.show_students(chat, u)
        elif cmd == "/newcourse" and self.is_teacher(u):
            self.start_newcourse(chat, u)
        elif cmd == "/roster" and self.is_teacher(u):
            self.show_roster(chat, u)
        elif cmd == "/codes" and self.is_teacher(u):
            self.send_codes(chat, u)
        elif cmd == "/demo" and self.is_teacher(u):
            self.show_demo(chat, u)
        elif cmd == "/consultstats" and self.is_teacher(u):
            self.show_consult_stats(chat)
        elif cmd == "/about":
            self.show_about(chat, u)
        elif cmd == "/reset" and self.is_teacher(u):
            self.tg.send_message(chat, "♻️ Сбросить контекст курса? Будут удалены сдачи, уроки, образцы, объявления и скрыты лекции.",
                                 reply_markup=kb([[("♻️ Да, сбросить", "reset:yes")], [("Отмена", "reset:no")]]))
        elif cmd == "/myid":
            self.tg.send_message(chat, f"<code>{u['id']}</code>")
        else:
            self.tg.send_message(chat, "Команда не найдена. /menu — меню, /help — помощь.")

    def show_menu(self, chat, u):
        if self.is_teacher(u):
            self.tg.send_message(chat, "👨‍🏫 <b>Меню преподавателя</b>\nВыберите действие:",
                                 reply_markup=teacher_menu_kb())
        elif u["role"] == "student":
            self.tg.send_message(chat, f"🎓 <b>Главное меню</b>\n{esc(u.get('full_name') or '')}"
                                       + (f" · {esc(u.get('grp') or '')}" if u.get("grp") else ""),
                                 reply_markup=student_menu_kb())
        else:
            self.tg.send_message(chat, "Выберите роль:",
                                 reply_markup=kb([[("🎓 Я студент", "reg:s")], [("👨‍🏫 Я преподаватель", "reg:t")]]))

    # ------------------------- состояния -------------------------
    def on_text(self, msg, u, text):
        chat = msg["chat"]["id"]
        state = u["state"] or ""
        if state == "reg_auth":
            text2 = text.strip()
            match = None
            digits = re.sub(r"\D", "", text2)
            if len(digits) >= 10:
                match = self.db.roster_by_phone(digits[-10:])
            if not match and re.fullmatch(r"[A-Za-zА-Яа-я0-9\-]{4,14}", text2):
                match = self.db.roster_by_code(text2)
            if match:
                self.db.set_user(u["id"], full_name=match["full_name"], grp=match["grp"] or "",
                                 org=match["org"] or "", phone=match["phone"] or "",
                                 role="student", state="")
                return self.tg.send_message(chat,
                    f"✅ Добро пожаловать, <b>{esc(match['full_name'])}</b>!\n"
                    f"Группа: <b>{esc(match['grp'] or '—')}</b>\n\nВыберите действие:",
                    reply_markup=student_menu_kb())
            return self.tg.send_message(chat,
                "❌ Не нашёл такой код в списке курса. Проверьте персональный код доступа "
                "(его выдаёт преподаватель) и введите ещё раз.")
        if state == "newcourse_name":
            name = text.strip()
            if not re.fullmatch(r"[0-9A-Za-zА-Яа-я.\-]{3,24}", name):
                return self.tg.send_message(chat, "Имя курса: 3–24 символа (буквы, цифры, дефис). Например: 2027-2028")
            if os.path.exists(course_db_path(name)):
                return self.tg.send_message(chat, "Такой курс уже существует. Введите другое имя или /menu для отмены.")
            self.db.kv_set("pending_course", name)
            self.db.set_user(u["id"], state="")
            prev = get_current_course()
            cc = course_context_counts(self.db)
            has = bool(cc["lessons"] or cc["refs"])
            default_inh = bool(load_settings().get("inherit_context", True)) and has
            txt = (f"Имя нового курса: <b>{esc(name)}</b>.\n\n"
                   f"В текущем курсе «{esc(prev)}» накоплен контекст оценивания: "
                   f"уроков <b>{cc['lessons']}</b>, образцов <b>{cc['refs']}</b>.\n\n")
            if has:
                txt += ("Перенести его в новую базу? Уроки (исправления преподавателя) и образцы-эталоны "
                        "продолжат работать в оценке новых работ; данные студентов и их работы не переносятся.\n\n"
                        f"<i>По умолчанию (настройка): {'наследовать' if default_inh else 'чистая база'}.</i>")
                rows = [[("🧬 Наследовать контекст" + (" (по умолчанию)" if default_inh else ""), "nc:inherit")],
                        [("🆕 Чистая база" + (" (по умолчанию)" if not default_inh else ""), "nc:clean")]]
            else:
                txt += "Контекста для переноса нет — новая база будет чистой."
                rows = [[("✅ Создать новую базу", "nc:clean")]]
            return self.tg.send_message(chat, txt, reply_markup=kb(rows))
        if state == "reg_code" or state == "role_code":
            if text.strip() == self.cfg.teacher_code:
                self.db.set_user(u["id"], role="teacher", state="")
                self.db.add_teacher_id(u["id"])
                return self.tg.send_message(chat, "✅ Роль: <b>преподаватель</b>.", reply_markup=teacher_menu_kb())
            return self.tg.send_message(chat, "❌ Неверный код. Попробуйте ещё раз или /start.")
        if state == "announce":
            if text.strip():
                self.db.ex("INSERT INTO announcements(text, created) VALUES(?,?)", (text.strip(), utcnow()))
                self.db.set_user(u["id"], state="")
                self.send_students("📢 <b>Объявление</b>\n\n" + esc(text.strip()))
                self.tg.send_message(chat, "✅ Объявление опубликовано всем студентам.")
            return
        if state == "roster_file":
            if len(text.splitlines()) >= 1:
                try:
                    items = parse_roster_rows(parse_roster_text(text))
                except Exception:
                    items = []
                if items:
                    return self.report_roster_loaded(chat, u, roster_load(self.db, items))
            return self.tg.send_message(chat,
                "Пришлите файл .xlsx/.csv (кнопка скрепки 📎 или пересылка из «Избранного») "
                "ИЛИ просто вставьте сюда две колонки из Excel (ФИО и Группа, через табуляцию) — разберу текст.")
        if state == "consult":
            return self.answer_consult(chat, u, text.strip())
        if state.startswith("ref_cap:"):
            return self.finish_ref_caption(chat, u, int(state.split(":")[1]), text)
        if state.startswith("ref_file:"):
            return self.tg.send_message(chat, "Жду образец файлом или фото (можно с подписью).")
        if state.startswith("corr_reason:"):
            sid = int(state.split(":")[1])
            return self.finish_correction(chat, u, sid, text.strip())
        # студент ждёт загрузки файлов, но написал текст
        if state == "uploading":
            return self.tg.send_message(chat, "Жду файлы работы. Пришлите файл документом (PDF, drawio, docx…) или нажмите «Отправить на проверку», если всё загружено.",
                                        reply_markup=upload_kb())
        self.tg.send_message(chat, "Используйте /menu или /help.")

    def on_voice(self, msg, u):
        chat = msg["chat"]["id"]
        state = u["state"] or ""
        if not state.startswith("corr_reason:"):
            return self.tg.send_message(chat, "Голосовые сообщения принимаются только при корректировке оценки.")
        sid = int(state.split(":")[1])
        self.tg.send_message(chat, "🎧 Расшифровываю голосовое сообщение…")
        try:
            fi = self.tg.get_file(msg["voice"]["file_id"])
            dest = os.path.join(UPLOAD_DIR, f"voice_{u['id']}_{int(time.time())}.ogg")
            self.tg.download(fi["file_path"], dest)
            txt = transcribe_ogg(dest)
        except Exception as e:
            txt = ""
            print("voice err", e, flush=True)
        if not txt:
            return self.tg.send_message(chat, "Не удалось распознать голос. Пришлите обоснование текстом.")
        self.tg.send_message(chat, f"🗣 <i>Распознано:</i> {esc(txt)}")
        self.finish_correction(chat, u, sid, txt)

    def on_file(self, msg, u):
        chat = msg["chat"]["id"]
        state = u["state"] or ""
        if self.is_teacher(u) and state == "roster_file":
            return self.handle_roster_file(msg, u)
        if self.is_teacher(u) and state.startswith("test_file:"):
            return self.handle_test_file(msg, u)
        if self.is_teacher(u) and state.startswith("ref_file:"):
            return self.handle_ref_file(msg, u)
        if self.is_teacher(u) and state.startswith("lecture_file:"):
            return self.save_lecture_file(msg, u)
        if state != "uploading":
            return self.tg.send_message(chat, "Сначала выберите задание кнопкой: /tasks → задание → «Загрузить работу».")
        # студент: файл в черновик
        sub = self.db.draft(u["id"], self.current_task(u))
        if not sub:
            return self.tg.send_message(chat, "Сначала выберите задание: /tasks")
        doc = msg.get("document")
        if doc:
            file_id, fname, fsize = doc["file_id"], doc.get("file_name") or "file", doc.get("file_size", 0)
        else:
            ph = sorted(msg["photo"], key=lambda p: p.get("file_size", 0))[-1]
            file_id, fname, fsize = ph["file_id"], f"photo_{int(time.time())}.jpg", ph.get("file_size", 0)
        if fsize and fsize > self.cfg.max_upload_mb * 1024 * 1024:
            return self.tg.send_message(chat, f"Файл больше {self.cfg.max_upload_mb} МБ — пришлите его меньшим размером (сожмите PDF/картинку).")
        try:
            fi = self.tg.get_file(file_id)
            safe_name = re.sub(r'[\\/:*?"<>|]', "_", fname)[:120]
            dest = os.path.join(UPLOAD_DIR, str(u["id"]), f"task_{sub['task']}", safe_name)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            self.tg.download(fi["file_path"], dest)
        except Exception as e:
            return self.tg.send_message(chat, f"Не удалось скачать файл: {e}")
        files = json.loads(sub["files"] or "[]")
        files.append({"name": fname, "path": dest, "size": os.path.getsize(dest) if os.path.exists(dest) else 0})
        self.db.set_sub(sub["id"], files=json.dumps(files, ensure_ascii=False))
        self.tg.send_message(chat, f"✅ Получено: {esc(fname)} ({len(files)} из {len(files)})\n"
                                   f"Пришлите ещё файлы или нажмите «Отправить на проверку».",
                             reply_markup=upload_kb(prelim=((sub["kind"] if "kind" in sub.keys() else "final") or "final") == "prelim"))

    # ------------------------- регистрация и роли -------------------------
    def match_roster(self, name):
        rows = self.db.roster()
        if not rows:
            return None
        names = [r["full_name"] for r in rows]
        low = name.lower()
        for r in rows:
            if r["full_name"].lower() == low:
                return r
        # фамилия + первое слово имени
        parts = low.split()
        cand = []
        for r in rows:
            rp = r["full_name"].lower().split()
            if parts and rp and parts[0][:5] == rp[0][:5]:
                cand.append(r)
        if len(cand) == 1:
            return cand[0]
        if cand and len(parts) > 1:
            for r in cand:
                if parts[1][:4] in r["full_name"].lower():
                    return r
        m = difflib.get_close_matches(name, names, n=1, cutoff=0.75)
        if m:
            return next(r for r in rows if r["full_name"] == m[0])
        return None

    # ------------------------- callbacks -------------------------
    def on_callback(self, cq):
        uid = cq["from"]["id"]
        chat = cq["message"]["chat"]["id"]
        mid = cq["message"]["message_id"]
        data = cq.get("data") or ""
        u = self.db.ensure_user(uid, cq["from"].get("username", ""))
        if self.cfg.owner_id and uid == self.cfg.owner_id and u["role"] != "owner":
            self.db.set_user(uid, role="owner")
            self.db.add_teacher_id(uid)
            u = self.db.user(uid)
        self.tg.answer_callback(cq["id"])
        if data == "reg:s":
            self.db.set_user(uid, state="reg_auth")
            return self.tg.send_message(chat,
                "🔐 <b>Вход студента</b>\n\n"
                "Введите <b>персональный код доступа</b> из таблицы (например, <code>100101</code>).")
        if data == "reg:t" or data == "role:t":
            self.db.set_user(uid, state="reg_code" if data == "reg:t" else "role_code")
            return self.tg.send_message(chat, "Введите код преподавателя:")
        if data == "role:s":
            self.db.set_user(uid, state="reg_auth")
            return self.tg.send_message(chat,
                "🎓 Вход в интерфейс студента. Введите <b>персональный код</b> тестового студента из таблицы.")
        if data.startswith("grp:"):
            grp = "ИТ01(1)" if data.endswith("1") else "ИТ01(2)"
            self.db.set_user(uid, grp=grp, role="student", state="")
            return self.tg.send_message(chat, f"✅ Группа <b>{grp}</b>. Роль: студент.", reply_markup=student_menu_kb())
        if data == "m:menu":
            self.db.set_user(uid, state="")
            return self.show_menu(chat, u)
        if data == "m:tasks":
            self.db.set_user(uid, state="")
            return self.cb_tasks(chat, u)
        if data == "m:lectures":
            self.db.set_user(uid, state="")
            return self.cb_lectures_menu(chat, u)
        if data == "m:grades":
            self.db.set_user(uid, state="")
            return self.cb_grades(chat, u)
        if data == "m:help":
            self.db.set_user(uid, state="")
            return self.cb_help(chat, u)
        if data == "m:consult":
            self.db.set_user(uid, state="consult")
            return self.tg.send_message(chat,
                "🤖 <b>Консультант курса</b>\n\n"
                "Спросите по теме: «чем IDEF0 отличается от BPMN», «что такое точка зрения в IDEF0», "
                "«какие перспективы в ССП», «что такое TO BE».\n\n"
                "Отвечаю по материалам курса; при необходимости добавляю пояснения из интернета в той же логике. "
                "Если к ответу есть подходящая схема — пришлю её.", reply_markup=kb([[("⬅️ Выйти в меню", "m:menu")]]))
        if data == "reset:yes":
            if not self.is_teacher(u):
                return
            reset_context(self.db)
            self.db.set_user(uid, state="")
            return self.tg.send_message(chat, "♻️ Контекст сброшен: сдачи, уроки, образцы и объявления удалены, лекции скрыты.")
        if data == "reset:no":
            self.db.set_user(uid, state="")
            return self.tg.send_message(chat, "Отмена.")
        if data in ("nc:inherit", "nc:clean"):
            if not self.is_teacher(u):
                return
            name = (self.db.kv("pending_course") or "").strip()
            if not name:
                return self.tg.send_message(chat, "Имя нового курса не найдено — начните заново: /newcourse")
            prev = get_current_course()
            self.db.ex("DELETE FROM kv WHERE key='pending_course'")
            self.switch_course(name)
            self.db.set_user(uid, state="roster_file")
            if data == "nc:inherit":
                res = inherit_context_into(self.db, prev)
                if res["lessons"] or res["refs"]:
                    head = (f"✅ Создан новый курс <b>{esc(name)}</b>.\n"
                            f"🧬 Контекст прошлых лет перенесён из «{esc(prev)}»: уроков <b>{res['lessons']}</b>, "
                            f"образцов <b>{res['refs']}</b> — они уже участвуют в оценке.")
                else:
                    head = (f"✅ Создан новый курс <b>{esc(name)}</b>.\n"
                            f"🧬 В курсе «{esc(prev)}» контекста не было — база чистая.")
            else:
                head = (f"✅ Создан новый курс <b>{esc(name)}</b>: база чистая (без контекста прошлых лет), "
                        "все лекции скрыты.")
            return self.tg.send_message(chat, head + "\n\n"
                "Загрузите таблицу студентов (.xlsx/.csv или текстом: ФИО | Группа | Код) — " 
                "или /menu, если загрузите позже.")
        if data.startswith("rf:"):
            if not self.is_teacher(u):
                return
            return self.show_refs_task(chat, u, int(data.split(":")[1]))
        if data.startswith("rfadd:"):
            if not self.is_teacher(u):
                return
            n = int(data.split(":")[1])
            self.db.set_user(uid, state=f"ref_file:{n}")
            return self.tg.send_message(chat,
                f"🖼 Пришлите образец для задания {n}: фото/скриншот эталона или файл. "
                "В подписи к файлу напишите, что именно он показывает.")
        if data.startswith("task:"):
            return self.cb_task_card(chat, u, int(data.split(":")[1]))
        if data.startswith("up:"):
            return self.cb_upload_start(chat, u, int(data.split(":")[1]))
        if data.startswith("pre:"):
            return self.cb_upload_start(chat, u, int(data.split(":")[1]), prelim=True)
        if data == "done":
            return self.cb_done(chat, u)
        # --- teacher
        if data.startswith("t:"):
            if not self.is_teacher(u):
                return self.tg.send_message(chat, "Эта функция доступна только преподавателю.")
            return self.cb_teacher(chat, u, data, mid)
        if data.startswith("cs:"):
            if not self.is_teacher(u):
                return
            _, sid, val = data.split(":")
            self.db.kv_set(f"pend:{sid}", val)
            self.db.set_user(uid, state=f"corr_reason:{sid}")
            return self.tg.send_message(chat, f"Оценка <b>{val}</b>. Пришлите обоснование — текстом или голосовым сообщением.")
        if data.startswith("tt:"):
            if not self.is_teacher(u):
                return
            n = int(data.split(":")[1])
            self.db.set_user(uid, state=f"test_file:{n}")
            return self.tg.send_message(chat, f"🧪 Пришлите файл модели для задания {n} (drawio, .archimate, docx, pdf, png…).")
        if data.startswith("lec:"):
            return self.cb_send_lecture(chat, u, int(data.split(":")[1]))

    def cb_help(self, chat, u):
        if self.is_teacher(u):
            txt = ("👨‍🏫 <b>Преподаватель</b>\n\n"
                   "• <b>Работы</b> — список сданных и ожидающих решения работ.\n"
                   "• <b>Лекции</b> — выбор лекции и её публикация студентам.\n"
                   "• <b>Объявление</b> — рассылка всем студентам.\n"
                   "• <b>Сводный отчёт</b> — что система учла после корректировок (автоулучшение).\n"
                   "• <b>Студенты</b> — кто зарегистрирован.\n"
                   "• <b>Ростер и коды</b> — загрузить таблицу ФИО/группа/телефон, выгрузить коды доступа, создать новый курс (новую базу).\n"
                   "• <b>Демо</b> — прогнать реальный пример из базы 2026 и показать обе стороны (студент/преподаватель).\n"
                   "• <b>📊 Консультант</b> — статистика использования консультанта: число запросов по каждому студенту.\n\n"
                   "При новой работе приходит уведомление с рекомендованной оценкой: «Принять и отправить» — оценка уходит студенту; "
                   "«Скорректировать» — выбрать оценку и написать/наговорить причину; затем «Отправить студенту».\n\n"
                   "Команды: /menu /announce /report /students /role")
        else:
            txt = ("🎓 <b>Студент</b>\n\n"
                   "• <b>Задания</b> — 8 заданий курса; выберите задание и нажмите «Загрузить работу».\n"
                   "• <b>🔍 Предварительная проверка</b> (в карточке задания) — пришлите черновик и сразу получите "
                   "предварительную оценку с замечаниями; в ведомость черновик не идёт и преподаватель его не видит.\n"
                   "• <b>Лекции</b> — лекции по порядку, по мере публикации преподавателем.\n"
                   "• <b>🤖 Консультант</b> — ответы на вопросы по базе лекций курса.\n"
                   "• <b>Мои оценки</b> — оценки и комментарии преподавателя.\n\n"
                   "После загрузки работа оценивается предварительно и уходит преподавателю; итоговая оценка придёт с обоснованием.\n"
                   "Команды: /menu /tasks /lectures /role")
        self.tg.send_message(chat, txt)

    # ------------------------- студент: задания -------------------------
    def statuses(self, uid):
        out = {}
        for s in self.db.subs_of(uid):
            st = s["status"]
            if s["final_score"] is not None:
                mark = f"✅ {s['final_score']:g}"
            elif st == "pending":
                mark = "⏳ на проверке"
            elif st in ("graded_auto", "graded_teacher"):
                mark = "👁 у преподавателя"
            elif st == "need_manual":
                mark = "👁 у преподавателя"
            else:
                mark = "—"
            out[s["task"]] = mark
        for r in self.db.q("SELECT * FROM submissions WHERE user_id=? AND COALESCE(kind,'final')='prelim' "
                           "AND status='prelim_done' ORDER BY id DESC", (uid,)):
            if r["task"] not in out and r["auto_score"] is not None:
                out[r["task"]] = f"🔍 черновик {r['auto_score']:g}"
        return out

    def cb_tasks(self, chat, u):
        st = self.statuses(u["id"])
        lines = ["📋 <b>Задания курса</b>", ""]
        for t in self.task_list:
            lines.append(f"<b>{t['n']}. {esc(t['title'])}</b>\n    до {t['deadline']} · {st.get(t['n'], '— не сдано')}")
        lines.append("")
        lines.append("Нажмите на задание, чтобы прочитать постановку и загрузить работу.")
        self.tg.send_message(chat, "\n".join(lines), reply_markup=task_list_kb(self.task_list, st))

    def cb_task_card(self, chat, u, n):
        t = self.tasks.get(n)
        if not t:
            return
        st = self.statuses(u["id"]).get(n, "— не сдано")
        txt = (f"<b>Задание {n}. {esc(t['title'])}</b>\n"
               f"<i>Срок: до {t['deadline']}</i>\n\n"
               f"{esc(t['text'])}\n\n"
               f"Статус: {st}")
        self.tg.send_message(chat, txt, reply_markup=kb([[("📎 Загрузить работу", f"up:{n}")],
                                                         [("🔍 Предварительная проверка (черновик)", f"pre:{n}")],
                                                         [("← К списку", "m:tasks")]]))

    def current_task(self, u):
        subs = self.db.q("SELECT * FROM submissions WHERE user_id=? AND status='draft' ORDER BY id DESC", (u["id"],))
        return subs[0]["task"] if subs else None

    def works_dir(self, student_name, task_no):
        base = os.path.join(os.path.dirname(self.db.path), "works")
        nm = re.sub(r'[\\/:*?"<>|]', " ", student_name or "без имени").strip()[:100]
        return os.path.join(base, nm, TASK_FOLDER.get(task_no, f"{task_no:02d} — Задание {task_no}"))

    def store_work_files(self, sub, u, task_no, subdir=None, prefix=""):
        """Раскладывает файлы сдачи в works/<ФИО>/<NN — задание>/ (нарастающим итогом)."""
        files = json.loads(sub["files"] or "[]")
        out = []
        dest_dir = self.works_dir(u.get("full_name") or "без имени", task_no)
        if subdir:
            dest_dir = os.path.join(dest_dir, subdir)
        os.makedirs(dest_dir, exist_ok=True)
        for f in files:
            src = f.get("path")
            if src and os.path.exists(src):
                dest = os.path.join(dest_dir, prefix + os.path.basename(src))
                if os.path.abspath(src) != os.path.abspath(dest):
                    shutil.copy2(src, dest)
                out.append({"name": f.get("name") or os.path.basename(dest), "path": dest,
                            "size": os.path.getsize(dest)})
            else:
                out.append(f)
        self.db.set_sub(sub["id"], files=json.dumps(out, ensure_ascii=False))
        return out

    def cb_upload_start(self, chat, u, n, prelim=False):
        if u["role"] == "none":
            return self.tg.send_message(chat, "Сначала зарегистрируйтесь: /start")
        self.db.draft(u["id"], n, "prelim" if prelim else "final")
        self.db.set_user(u["id"], state="uploading")
        if prelim:
            self.tg.send_message(chat,
                f"🔍 <b>Задание {n}: предварительная версия (черновик)</b>\n\n"
                "Пришлите файлы модели (drawio, docx, pdf, png, bpmn, archimate…) — я сразу верну "
                "предварительную оценку и что улучшить.\n"
                "Черновик не считается итоговой сдачей: преподаватель его не видит, в ведомость он не идёт.\n\n"
                "Когда всё прикрепите — «📤 Получить предварительную оценку».",
                reply_markup=upload_kb(prelim=True))
            return
        self.tg.send_message(chat,
            f"📎 <b>Задание {n}</b>: пришлите файлы работы (можно несколько — drawio, docx, pdf, png, bpmn, archimate…).\n"
            "Когда всё загружено — нажмите «Отправить на проверку».", reply_markup=upload_kb())

    def cb_done(self, chat, u):
        task = self.current_task(u)
        if not task:
            return self.tg.send_message(chat, "Нет активной загрузки. Начните с /tasks.")
        sub = self.db.draft(u["id"], task)
        files = json.loads(sub["files"] or "[]")
        if not files:
            return self.tg.send_message(chat, "Вы ещё не прикрепили ни одного файла.")
        pre = ((sub["kind"] if "kind" in sub.keys() else "final") or "final") == "prelim"
        try:
            if pre:
                self.store_work_files(sub, u, task, subdir="черновики", prefix=time.strftime("%Y%m%d-%H%M%S_"))
            else:
                self.store_work_files(sub, u, task)
        except Exception as e:
            print("[works] copy err", e, flush=True)
        self.db.set_sub(sub["id"], status="prelim_pending" if pre else "pending")
        self.db.set_user(u["id"], state="")
        if pre:
            self.tg.send_message(chat, f"🔍 Черновик по заданию {task} принят ({len(files)} файл(ов)). "
                                       "Считаю предварительную оценку — пришлю через полминуты. "
                                       "Это не итоговая сдача: можно доработать и загрузить снова.")
        else:
            self.db.ex("DELETE FROM kv WHERE key=?", (f"reported:{task}",))
            self.tg.send_message(chat, f"✅ Работа по заданию {task} отправлена на проверку ({len(files)} файл(ов)). "
                                       "Предварительная оценка уйдёт преподавателю, итоговая придёт вам с обоснованием.")
        threading.Thread(target=self.process_submission, args=(sub["id"],), daemon=True).start()

    # ------------------------- автооценка -------------------------
    def process_submission(self, sid):
        sub = self.db.sub(sid)
        uid = sub["user_id"]
        task = self.tasks[sub["task"]]
        u = self.db.user(uid)
        pre = ((sub["kind"] if "kind" in sub.keys() else "final") or "final") == "prelim"
        files = json.loads(sub["files"] or "[]")
        texts, unreadable = [], []
        for f in files:
            t = extract_text(f["path"])
            if t and len(t.strip()) > 15:
                texts.append(f"[{f['name']}]\n{t}")
            else:
                unreadable.append(f["name"])
        full = "\n\n".join(texts)
        full = prepare_submission_text(full, task["n"], limit=11500)
        self.db.set_sub(sid, text=full[:80000], graded_at=utcnow())
        if not full.strip():
            self.db.set_sub(sid, status="prelim_done" if pre else "need_manual",
                            auto_json=json.dumps({"score": None, "justification":
                                "Файлы не содержат текстового слоя (только изображения) — автоматическая оценка невозможна, требуется визуальная проверка.",
                                "gaps": unreadable}, ensure_ascii=False))
            if pre:
                return self.send_prelim_result(sid)
            return self.notify_teachers_manual(sid, u, task, files, unreadable)
        try:
            res = grade_submission(task, [f["name"] for f in files], full, uid)
        except Exception as e:
            print("[grade err]", e, flush=True)
            self.db.set_sub(sid, status="prelim_done" if pre else "need_manual",
                            auto_json=json.dumps({"score": None, "justification": f"Автооценка не удалась: {e}"}, ensure_ascii=False))
            if pre:
                return self.send_prelim_result(sid)
            return self.notify_teachers_manual(sid, u, task, files, ["ошибка автооценки"])
        if pre:
            self.db.set_sub(sid, auto_score=res["score"], auto_json=json.dumps(res, ensure_ascii=False), status="prelim_done")
            return self.send_prelim_result(sid)
        self.db.set_sub(sid, auto_score=res["score"], auto_json=json.dumps(res, ensure_ascii=False), status="graded_auto")
        self.notify_teachers_grade(sid, u, task, files, res)

    def send_prelim_result(self, sid):
        """Предварительная оценка черновика — сразу студенту, без преподавателя и ведомости."""
        sub = self.db.sub(sid)
        u = self.db.user(sub["user_id"]) or {}
        task = self.tasks[sub["task"]]
        res = json.loads(sub["auto_json"] or "{}") or {}
        chat = u.get("id")
        if not chat:
            return
        lines = [f"🔍 <b>Предварительная проверка · задание {task['n']} «{esc(task['title'])}»</b>"]
        if res.get("score") is not None:
            lines.append(f"🤖 Предварительная оценка: <b>{res['score']:g} / 5</b>")
        if res.get("summary"):
            lines.append(esc(str(res["summary"])))
        if res.get("justification"):
            lines.append("\n<b>Обоснование:</b> " + esc(str(res["justification"])))
        checks = res.get("checks") or []
        if checks:
            lines.append("\n<b>Проверка по критериям:</b>")
            for c in checks[:4]:
                lines.append(f"   • {esc(str(c.get('criterion', '')))} — <b>{esc(str(c.get('status', '')))}</b>"
                             + (f": {esc(str(c.get('comment', '')))}" if c.get("comment") else ""))
        if res.get("strengths"):
            lines.append("\n<b>Сильные стороны:</b> " + esc("; ".join(map(str, res["strengths"]))))
        if res.get("gaps"):
            lines.append("<b>Что доработать:</b>")
            for g in (res.get("gaps") or [])[:3]:
                lines.append(f"   • {esc(str(g))}")
        if res.get("advice"):
            lines.append("\n<b>Совет:</b> " + esc(str(res["advice"])))
        pr = res.get("previous_review") or {}
        if isinstance(pr, dict) and pr.get("addressed"):
            line = f"\n🧩 <b>Учёт замечаний предыдущего этапа:</b> <b>{esc(str(pr.get('addressed')))}</b>"
            if pr.get("comment"):
                line += f" — {esc(str(pr['comment'])[:300])}"
            lines.append(line)
        lines.append("\n<i>Это черновик: в ведомость не идёт, преподаватель его не видит. "
                     "Доработайте и загрузите итоговую версию.</i>")
        txt = "\n".join(lines)
        markup = kb([[("📎 Загрузить итоговую версию", f"up:{task['n']}")],
                     [("🔍 Проверить ещё черновик", f"pre:{task['n']}"), ("← К заданиям", "m:tasks")]])
        for i, ch in enumerate(split_text(txt)):
            self.tg.send_message(chat, ch, reply_markup=markup if i == 0 else None)

    def _student_line(self, u):
        return f"{esc(u.get('full_name') or 'без имени')}" + (f" ({esc(u.get('grp'))})" if u.get("grp") else "")

    def status_label(self, st):
        return {"graded_auto": "🤖 автооценка", "need_manual": "⚠️ ручная проверка", "graded_teacher": "✏️ исправлено",
                "pending": "⏳ обрабатывается", "final": "✅ отправлено", "draft": "—",
                "prelim_pending": "⏳ черновик", "prelim_done": "🔍 черновик проверен"}.get(st, st)

    def show_work(self, chat, sid):
        sub = self.db.sub(sid)
        if not sub:
            return self.tg.send_message(chat, "Работа не найдена.")
        stu = self.db.user(sub["user_id"]) or {}
        task = self.tasks[sub["task"]]
        files = json.loads(sub["files"] or "[]")
        res = json.loads(sub["auto_json"] or "{}") or {}
        lines = [f"📄 <b>Работа #{sid} · задание {task['n']} «{esc(task['title'])}»</b>",
                 f"Студент: {self._student_line(stu)}",
                 f"Статус: {self.status_label(sub['status'])}",
                 f"Файлы ({len(files)}): {esc(', '.join(f['name'] for f in files))}"]
        if sub["auto_score"] is not None:
            lines.append(f"🤖 Автооценка: <b>{sub['auto_score']:g} / 5</b>")
        if res.get("justification"):
            lines.append(f"<b>Обоснование ИИ:</b> {esc(res['justification'][:700])}")
        pr = res.get("previous_review") or {}
        if isinstance(pr, dict) and pr.get("addressed"):
            lines.append(f"🧩 Замечания прошлого этапа: <b>{esc(str(pr.get('addressed')))}</b>"
                         + (f" — {esc(str(pr.get('comment'))[:300])}" if pr.get("comment") else ""))
        if sub["final_score"] is not None:
            lines.append(f"Итоговая оценка: <b>{sub['final_score']:g} / 5</b>")
        if sub["teacher_comment"]:
            lines.append(f"Комментарий преподавателя: {esc(sub['teacher_comment'][:500])}")
        rows = []
        if sub["status"] == "graded_auto":
            rows.append([("✅ Принять и отправить", f"t:ok:{sid}")])
            rows.append([("✏️ Скорректировать", f"t:corr:{sid}")])
        elif sub["status"] == "graded_teacher":
            rows.append([("📤 Отправить студенту", f"t:send:{sid}")])
            rows.append([("✏️ Скорректировать", f"t:corr:{sid}")])
        elif sub["status"] == "need_manual":
            rows.append([("✏️ Скорректировать", f"t:corr:{sid}")])
        rows.append([("📂 Прислать файлы ещё раз", f"t:files:{sid}"), ("📜 История", f"t:hist:{sid}")])
        if sub.get("demo"):
            rows.append([("🔄 Переоценить с учётом уроков", f"t:regrade:{sid}")])
        self.tg.send_message(chat, "\n".join(lines), reply_markup=kb(rows))
        self.send_work_files(chat, files)

    def notify_teachers_manual(self, sid, u, task, files, unreadable):
        txt = (f"⚠️ <b>Новая работа · задание {task['n']} — нужна ручная проверка</b>\n"
               f"Студент: {self._student_line(u)}\n"
               f"Файлы: {esc(', '.join(f['name'] for f in files))}\n"
               f"Причина: автооценка невозможна ({esc('; '.join(unreadable[:3]))}).\n"
               f"Нажмите «Скорректировать», чтобы выставить оценку вручную.")
        extra = [("🔄 Переоценить с учётом уроков", f"t:regrade:{sid}")] if u.get("id") == DEMO_USER_ID else None
        self.send_teachers(txt, reply_markup=teacher_review_kb(sid, extra=extra))
        for tid in self.teacher_recipients():
            self.send_work_files(tid, files)

    def notify_teachers_grade(self, sid, u, task, files, res):
        j = res
        checks = "\n".join(f"   • {esc(c.get('criterion',''))} — <b>{esc(c.get('status',''))}</b>"
                           + (f": {esc(c.get('comment',''))}" if c.get("comment") else "")
                           for c in (j.get("checks") or [])[:6])
        demo = (u.get("id") == DEMO_USER_ID)
        txt = (f"{'🎬 <b>Демо-пример из базы</b> · ' if demo else ''}📥 <b>Новая работа · задание {task['n']} «{esc(task['title'])}»</b>\n"
               f"Студент: {self._student_line(u)}\n"
               f"Файлы ({len(files)}): {esc(', '.join(f['name'] for f in files))}\n\n"
               f"🤖 Рекомендованная оценка: <b>{j['score']:g} / 5</b>\n"
               f"{esc(j.get('summary',''))}\n\n"
               f"<b>Обоснование:</b> {esc(j.get('justification',''))}\n"
               + (f"\n<b>Проверка по критериям:</b>\n{checks}\n" if checks else "")
               + (f"\n<b>Пробелы:</b> {esc('; '.join(j.get('gaps') or []))}" if j.get("gaps") else ""))
        pr = j.get("previous_review") or {}
        if isinstance(pr, dict) and pr.get("addressed"):
            txt += f"\n\n🧩 <b>Учёт замечаний предыдущего этапа:</b> <b>{esc(str(pr.get('addressed')))}</b>"
            if pr.get("comment"):
                txt += f" — {esc(str(pr['comment'])[:300])}"
        extra = [("🔄 Переоценить с учётом уроков", f"t:regrade:{sid}")] if demo else None
        self.send_teachers(txt, reply_markup=teacher_review_kb(sid, extra=extra))
        for tid in self.teacher_recipients():
            self.send_work_files(tid, files)

    # ------------------------- преподаватель -------------------------
    def cb_teacher(self, chat, u, data, mid):
        parts = data.split(":")
        act = parts[1] if len(parts) > 1 else ""
        if act == "consult_stats":
            return self.show_consult_stats(chat)
        if act == "ctxmenu":
            return self.show_ctx_menu(chat)
        if act == "ctxtoggle":
            st = load_settings()
            st["inherit_context"] = not bool(st.get("inherit_context", True))
            save_settings(st)
            self.tg.send_message(chat, "⚙️ Наследование контекста при создании новой базы: "
                                       f"<b>{'включено' if st['inherit_context'] else 'выключено'}</b>.")
            return self.show_ctx_menu(chat)
        if act == "ctximport":
            idx = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
            srcs = list_context_courses(exclude=get_current_course())
            if idx < 0 or idx >= len(srcs):
                return self.tg.send_message(chat, "Курс не найден — обновите меню.")
            nm = srcs[idx]["name"]
            res = inherit_context_into(self.db, nm)
            return self.tg.send_message(chat,
                f"🧬 Импортировано из «{esc(nm)}»: уроков <b>{res['lessons']}</b>, образцов <b>{res['refs']}</b>.\n"
                "Они уже участвуют в оценке следующих работ этого курса.")
        if act == "pending":
            rows = self.db.q("SELECT * FROM submissions WHERE status!='draft' AND COALESCE(kind,'final')='final' ORDER BY id DESC LIMIT 15")
            if not rows:
                return self.tg.send_message(chat, "Пока нет сданных работ.")
            lines = ["📥 <b>Работы</b> — нажмите на строку, чтобы открыть карточку и получить файлы:", ""]
            btns = []
            for r in rows:
                stu = self.db.user(r["user_id"])
                st = self.status_label(r["status"])
                lines.append(f"#{r['id']} · з.{r['task']} · {self._student_line(stu)} · {st}"
                             + (f" · {r['auto_score']:g}" if r["auto_score"] is not None else ""))
                nm = (stu.get("full_name") or "без имени").split()[0] if stu else "?"
                btns.append([(f"📄 #{r['id']} · з.{r['task']} · {nm}", f"t:open:{r['id']}")])
            self.tg.send_message(chat, "\n".join(lines), reply_markup=kb(btns))
            return
        if act == "open":
            return self.show_work(chat, int(parts[2]))
        if act in ("ok", "corr", "files", "hist", "send"):
            sid = int(parts[2])
            sub = self.db.sub(sid)
            if not sub:
                return self.tg.send_message(chat, "Работа не найдена.")
            stu = self.db.user(sub["user_id"])
            if act == "ok":
                if sub["final_score"] is not None:
                    return self.tg.send_message(chat, "Оценка уже отправлена студенту.")
                if sub["auto_score"] is None:
                    return self.tg.send_message(chat, "Автооценки нет — используйте «Скорректировать».")
                res = json.loads(sub["auto_json"] or "{}")
                self.finalize_and_send(sid, sub["auto_score"], self.compose_teacher_comment(res), res)
                self.tg.edit_message(chat, mid, f"✅ Отправлено студенту: <b>{sub['auto_score']:g} / 5</b> (задание {sub['task']}).")
                return
            if act == "corr":
                return self.tg.send_message(chat, f"Задание {sub['task']}, {self._student_line(stu)}.\nВыберите оценку:",
                                            reply_markup=score_kb(sid))
            if act == "files":
                files = json.loads(sub["files"] or "[]")
                self.send_work_files(chat, files)
                return
            if act == "hist":
                rows = self.db.subs_of(stu["id"])
                hs = self.db.history(stu.get("full_name") or "")
                lines = [f"📜 <b>История: {self._student_line(stu)}</b>", ""]
                for h in hs:
                    lines.append(f"з.{h['task']} — {h['score']} {('· ' + h['comment']) if h['comment'] else ''}")
                for r in rows:
                    sc = r["final_score"] if r["final_score"] is not None else r["auto_score"]
                    lines.append(f"з.{r['task']} (бот) — {sc} {('· ' + (r['teacher_comment'] or '')[:200]) if r['teacher_comment'] else ''}")
                return self.tg.send_message(chat, "\n".join(lines) or "нет данных")
            if act == "send":
                if sub["final_score"] is None:
                    return self.tg.send_message(chat, "Оценка ещё не задана.")
                res = json.loads(sub["auto_json"] or "{}") or {}
                self.finalize_and_send(sid, sub["final_score"], sub["teacher_comment"] or "", res)
                self.tg.edit_message(chat, mid, f"📤 Отправлено студенту: <b>{sub['final_score']:g} / 5</b> (задание {sub['task']}).")
                return
        if act == "newcourse":
            return self.start_newcourse(chat, u)
        if act == "roster":
            return self.show_roster(chat, u)
        if act == "roster_up":
            self.db.set_user(u["id"], state="roster_file")
            return self.tg.send_message(chat, "Пришлите файл таблицы студентов (.xlsx или .csv), колонки ФИО | Группа (Код — необязательно). "
                                                "Если файл не прикрепляется — просто вставьте данные текстом из Excel.")
        if act == "roster_codes":
            return self.send_codes(chat, u)
        if act == "demo":
            if len(parts) > 2:
                return self.run_demo(chat, u, parts[2])
            return self.show_demo(chat, u)
        if act == "regrade":
            return self.regrade_with_lessons(chat, u, int(parts[2]))
        if act == "test":
            return self.start_test(chat, u)
        if act == "about":
            return self.show_about(chat, u)
        if act == "refs":
            return self.show_refs_menu(chat, u)
        if act == "lec":
            if len(parts) > 2:
                return self.cb_teacher_lecture_publish(chat, u, int(parts[2]))
            return self.cb_teacher_lectures(chat, u)
        if act == "ann":
            return self.start_announce(chat, u)
        if act == "students":
            return self.show_students(chat, u)
        if act == "reports":
            return self.show_reports(chat, u)
        if act == "rep":
            return self.send_report(chat, int(parts[2]), force=True)

    def compose_teacher_comment(self, res):
        parts = []
        if res.get("justification"):
            parts.append(res["justification"])
        pr = res.get("previous_review") or {}
        if isinstance(pr, dict) and pr.get("addressed") and str(pr.get("addressed")).lower() not in ("н/д", "да"):
            parts.append(f"Замечания предыдущего этапа: учтены {pr.get('addressed')}"
                         + (f" — {pr.get('comment')}" if pr.get("comment") else ""))
        if res.get("gaps"):
            parts.append("Что доработать: " + "; ".join(res["gaps"]))
        if res.get("advice"):
            parts.append("Совет: " + res["advice"])
        return "\n".join(parts)[:1500]

    def finalize_and_send(self, sid, score, comment, res):
        sub = self.db.sub(sid)
        self.db.set_sub(sid, final_score=score, teacher_comment=comment, status="final", sent_at=utcnow())
        stu = self.db.user(sub["user_id"])
        task = self.tasks[sub["task"]]
        msg = (f"📊 <b>Задание {task['n']} оценено: {score:g} / 5</b>\n\n"
               f"{esc(comment or '')}\n")
        if res and res.get("strengths"):
            msg += "\n<b>Сильные стороны:</b> " + esc("; ".join(res["strengths"]))
        if res and res.get("advice"):
            msg += "\n<b>Совет:</b> " + esc(res["advice"])
        if sub.get("demo") or stu["id"] == DEMO_USER_ID:
            self.send_teachers("👁 <b>Так это видит студент:</b>\n\n" + msg)
            self.send_teachers(self.build_report(sub["task"], demo=True,
                                                 title="🎬 Демо-сводка: что система учла после решения преподавателя"))
            return
        self.tg.send_message(stu["id"], msg)
        self.maybe_task_report(sub["task"])

    def finish_correction(self, chat, u, sid, reason):
        sub = self.db.sub(sid)
        if not sub:
            return
        val = self.db.kv(f"pend:{sid}")
        try:
            val = float(val)
        except Exception:
            val = sub["auto_score"] or 0
        self.db.set_sub(sid, final_score=val, teacher_comment=reason, status="graded_teacher")
        auto = sub["auto_score"]
        delta = round(val - auto, 2) if auto is not None else 0.0
        # урок из любой проверки (включая демо/тест) — общий «скилл» для будущих оценок
        self.db.add_lesson(sub["task"], delta, reason)
        self.db.set_user(u["id"], state="")
        buttons = [[("📤 Отправить студенту", f"t:send:{sid}")]]
        if sub.get("demo"):
            buttons.append([("🔄 Переоценить с учётом урока", f"t:regrade:{sid}")])
        self.tg.send_message(chat,
            f"✅ Оценка <b>{val:g} / 5</b> сохранена для задания {sub['task']}.\n"
            f"Урок для системы: «{esc(reason[:300])}» — будет учтён в следующих проверках.",
            reply_markup=kb(buttons))

    # ------------------------- отчёт автоулучшения -------------------------
    def maybe_task_report(self, task_no):
        subs = self.db.q("SELECT * FROM submissions WHERE task=? AND status!='draft' AND demo=0 AND COALESCE(kind,'final')='final'", (task_no,))
        if not subs:
            return
        if any(s["status"] != "final" for s in subs):
            return
        if self.db.kv(f"reported:{task_no}") == "1":
            return
        self.db.kv_set(f"reported:{task_no}", "1")
        self.send_report(None, task_no, force=True)

    def show_reports(self, chat, u):
        tasks = sorted({r["task"] for r in self.db.q(
            "SELECT DISTINCT task FROM submissions WHERE status!='draft' AND demo=0 AND COALESCE(kind,'final')='final'")})
        if not tasks:
            return self.tg.send_message(chat, "Пока нет проверенных работ.")
        rows = [[(f"Задание {t} — сводный отчёт", f"t:rep:{t}")] for t in tasks]
        self.tg.send_message(chat, "📈 Выберите задание:", reply_markup=kb(rows))

    def build_report(self, task_no, demo=False, title=None):
        cond = "AND demo=1" if demo else "AND demo=0"
        subs = self.db.q(f"SELECT * FROM submissions WHERE task=? AND status!='draft' AND COALESCE(kind,'final')='final' {cond}", (task_no,))
        finals = [s for s in subs if s["status"] == "final"]
        scores = [s["final_score"] for s in finals if s["final_score"] is not None]
        autos = [s["auto_score"] for s in subs if s["auto_score"] is not None]
        lesson_rows = self.db.q("SELECT * FROM lessons WHERE task=? ORDER BY id", (task_no,))
        task = self.tasks.get(task_no, {"title": "?"})
        lines = [title or f"📈 <b>Сводный отчёт по заданию {task_no} «{esc(task['title'])}»</b>", ""]
        lines.append(f"Проверено работ: <b>{len(finals)}</b> из {len(subs)} сданных.")
        if scores:
            lines.append(f"Средний итоговый балл: <b>{sum(scores)/len(scores):.2f}</b>"
                         + (f"; средняя автооценка: {sum(autos)/len(autos):.2f}" if autos else ""))
            dist = {"5": 0, "4–4.5": 0, "3–3.5": 0, "≤2.5": 0}
            for s in scores:
                if s >= 4.75: dist["5"] += 1
                elif s >= 3.75: dist["4–4.5"] += 1
                elif s >= 2.75: dist["3–3.5"] += 1
                else: dist["≤2.5"] += 1
            lines.append("Распределение: " + ", ".join(f"{k} — {v}" for k, v in dist.items()))
        if lesson_rows:
            lines.append("")
            lines.append(f"<b>Корректировки преподавателя и уроки для системы ({len(lesson_rows)}):</b>")
            for l in lesson_rows[-12:]:
                lines.append(f"• Δ {l['delta']:+.1f} — {esc((l['note'] or '')[:300])}")
            lines.append("")
            lines.append("Система учла эти замечания: они добавлены в контекст оценивания следующих работ этого задания "
                         "и будут проверяться пристальнее (в списке «УРОКИ» промпта).")
        else:
            lines.append("")
            lines.append("Корректировок не было — рекомендации ИИ совпали с решением преподавателя; контекст оценивания не изменился.")
        return "\n".join(lines)

    def send_report(self, chat, task_no, force=False):
        text = self.build_report(task_no)
        markup = kb([[("🖼 Добавить образец-эталон", f"rfadd:{task_no}")]])
        if chat:
            chunks = split_text(text)
            for i, ch in enumerate(chunks):
                self.tg.send_message(chat, ch, reply_markup=markup if i == len(chunks) - 1 else None)
        else:
            self.send_teachers(text, reply_markup=markup)

    # ------------------------- новый курс и ростер -------------------------
    def switch_course(self, name):
        old = self.db
        teachers = old.teachers()
        new = open_course(name)
        for t in teachers:
            new.ex("INSERT OR IGNORE INTO users(id, username, full_name, grp, role, state, created) "
                   "VALUES(?,?,?,?,?,?,?)",
                   (t["id"], t["username"], t["full_name"], t["grp"], t["role"], "", utcnow()))
        set_current_course(name)
        self.db = new
        return new

    def start_newcourse(self, chat, u):
        self.db.set_user(u["id"], state="newcourse_name")
        self.tg.send_message(chat,
            f"🗓 Сейчас активен курс <b>{esc(get_current_course())}</b>.\n"
            "Новый курс — это новая пустая база; прошлый курс останется в архиве отдельной базой.\n\n"
            "Введите имя нового курса, например <b>2027-2028</b>:")

    def show_roster(self, chat, u):
        rows = self.db.roster()
        with_phone = len([r for r in rows if r["phone"]])
        with_code = len([r for r in rows if r["code"]])
        logged = len([r for r in self.db.students() if r["full_name"]])
        lines = [f"📋 <b>Ростер курса «{esc(get_current_course())}»</b>", "",
                 f"Студентов в базе: <b>{len(rows)}</b>",
                 f"С кодом доступа: <b>{with_code}</b> · вошли в бота: <b>{logged}</b>", ""]
        if rows:
            lines.append("Вход студента: <b>персональный код</b> из таблицы (личные телефоны не используются).")
        else:
            lines.append("База пустая — загрузите таблицу студентов (.xlsx/.csv: ФИО | Группа | Код).")
        self.tg.send_message(chat, "\n".join(lines),
            reply_markup=kb([[("⬆️ Загрузить таблицу", "t:roster_up")],
                             [("🆔 Коды доступа (CSV)", "t:roster_codes")],
                             [("🗓 Новый курс (новая база)", "t:newcourse")],
                             [("🧬 Контекст прошлых лет", "t:ctxmenu")]]))

    def show_ctx_menu(self, chat):
        st = load_settings()
        on = bool(st.get("inherit_context", True))
        cur = get_current_course()
        cc = course_context_counts(self.db)
        lines = ["🧬 <b>Контекст прошлых лет</b>", "",
                 f"Текущий курс: <b>{esc(cur)}</b> — уроков {cc['lessons']}, образцов {cc['refs']}",
                 f"Наследование при создании новой базы: <b>{'включено' if on else 'выключено'}</b>", ""]
        srcs = list_context_courses(exclude=cur)
        rows = []
        if srcs:
            lines.append("Курсы, из которых можно перенести уроки и образцы:")
            for i, s in enumerate(srcs[:5]):
                lines.append(f"{i + 1}. {esc(s['name'])} — уроков {s['lessons']}, образцов {s['refs']}")
                rows.append([(f"⬇️ Перенести из «{s['name']}»", f"t:ctximport:{i}")])
            lines.append("")
            lines.append("Перенести можно в любой момент — кнопкой ниже.")
        else:
            lines.append("Других курсов с накопленным контекстом нет.")
        rows.append([(f"⚙️ Наследование: {'вкл' if on else 'выкл'} — нажмите, чтобы {'выключить' if on else 'включить'}",
                      "t:ctxtoggle")])
        rows.append([("← Назад", "t:roster")])
        self.tg.send_message(chat, "\n".join(lines), reply_markup=kb(rows))

    def send_codes(self, chat, u):
        if not self.db.roster():
            return self.tg.send_message(chat, "Ростер пуст — сначала загрузите таблицу студентов.")
        path = codes_csv(self.db, get_current_course().replace("/", "_"))
        self.tg.send_document(chat, path, caption=f"🆔 Коды доступа · курс {esc(get_current_course())}")

    def handle_roster_file(self, msg, u):
        chat = msg["chat"]["id"]
        doc = msg.get("document")
        if not doc:
            return self.tg.send_message(chat, "Пришлите таблицу файлом .xlsx или .csv.")
        fname = re.sub(r'[\\/:*?"<>|]', "_", doc.get("file_name") or "roster.xlsx")[:120]
        ext = os.path.splitext(fname)[1].lower()
        if ext not in (".xlsx", ".xlsm", ".csv", ".txt", ".tsv"):
            return self.tg.send_message(chat, "Нужен файл .xlsx или .csv с колонками ФИО | Группа | Код. Шаблон: data/roster_template.xlsx")
        try:
            fi = self.tg.get_file(doc["file_id"])
            dest = os.path.join(UPLOAD_DIR, "roster", fname)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            self.tg.download(fi["file_path"], dest)
        except Exception as e:
            return self.tg.send_message(chat, f"Не удалось скачать файл: {e}")
        try:
            rows = read_table_rows(dest)
            items = parse_roster_rows(rows)
        except Exception as e:
            return self.tg.send_message(chat, f"Не удалось разобрать таблицу: {e}")
        if not items:
            return self.tg.send_message(chat, "В таблице не нашлось строк «ФИО | Группа | Код». Проверьте заголовки и пришлите снова.")
        res = roster_load(self.db, items)
        self.report_roster_loaded(chat, u, res)

    def report_roster_loaded(self, chat, u, res):
        self.db.set_user(u["id"], state="")
        roster = self.db.roster()
        sample = "\n".join(f"• {esc(r['full_name'])} — {esc(r['grp'] or '—')} — код <b>{esc(r['code'])}</b>" for r in roster[:4])
        self.tg.send_message(chat,
            f"✅ Ростер загружен: строк <b>{res['total']}</b>, новых <b>{res['created']}</b>, обновлено <b>{res['updated']}</b>.\n"
            f"Всего в базе: {len(roster)}; с кодом доступа: {len([r for r in roster if r['code']])}.\n\n"
            f"Первые записи:\n{sample}")
        self.send_codes(chat, u)

    # ------------------------- демо-режим -------------------------
    def show_demo(self, chat, u):
        items = demo_items()
        if not items:
            return self.tg.send_message(chat, "Демо-примеры не найдены (data/demo/demo.json).")
        lines = ["🎬 <b>Демо-режим: как работает бот</b>", "",
                 "Возьмём реальные работы из базы этого года и проведём полный цикл:",
                 "студент сдаёт → ИИ оценивает → преподаватель корректирует → студент получает итог.",
                 "", "Выберите пример:"]
        for it in items:
            lines.append(f"• {esc(it['title'])} — {esc(it.get('source', ''))}")
        rows = [[(f"▶️ {it['title'][:44]}", f"t:demo:{it['id']}")] for it in items]
        rows.append([("ℹ️ Что умеет бот", "t:about")])
        self.tg.send_message(chat, "\n".join(lines), reply_markup=kb(rows))

    def run_demo(self, chat, u, demo_id):
        items = {it["id"]: it for it in demo_items()}
        it = items.get(demo_id)
        if not it:
            return self.tg.send_message(chat, "Демо-пример не найден.")
        path = os.path.join(DATA_DIR, "demo", it["file"])
        if not os.path.exists(path):
            return self.tg.send_message(chat, f"Файл демо не найден: {it['file']}")
        ensure_demo_user(self.db)
        task = int(it["task"])
        sid = self.db.ex("INSERT INTO submissions(user_id, task, files, status, created, demo) VALUES(?,?,?,?,?,1)",
                         (DEMO_USER_ID, task,
                          json.dumps([{"name": it["file"], "path": path, "size": os.path.getsize(path)}], ensure_ascii=False),
                          "pending", utcnow()))
        self.tg.send_message(chat,
            f"🎬 <b>Демо:</b> «Демо-студент» сдал задание {task} — {esc(it.get('note', ''))}\n"
            f"Файл: {esc(it['file'])} ({os.path.getsize(path)//1024} КБ).\n"
            "Отправляю на автооценку — карточка с рекомендацией придёт сюда.")
        threading.Thread(target=self.process_submission, args=(sid,), daemon=True).start()

    # ------------------------- тест петли самообучения -------------------------
    def start_test(self, chat, u):
        rows = [[(f"Задание {n}", f"tt:{n}") for n in range(1, 5)],
                [(f"Задание {n}", f"tt:{n}") for n in range(5, 9)]]
        self.tg.send_message(chat,
            "🧪 <b>Тест оценивания на своей модели</b>\n\n"
            "Пришлите файл модели (drawio, .archimate, docx, pdf, png…) — бот оценит его как учебную сдачу "
            "«Демо-студента»; в статистику студентов она не попадёт.\n\n"
            "Порядок теста: 1) выберите задание и пришлите файл → придёт рекомендованная оценка с обоснованием; "
            "2) нажмите «✏️ Скорректировать» и объясните причину (текст или голос) — это станет «уроком»; "
            "3) нажмите «🔄 Переоценить с учётом урока» — увидите, как замечание изменило рекомендацию ИИ.\n\n"
            "Выберите задание:", reply_markup=kb(rows))

    def handle_test_file(self, msg, u):
        chat = msg["chat"]["id"]
        n = int(u["state"].split(":")[1])
        doc = msg.get("document")
        if not doc:
            return self.tg.send_message(chat, "Пришлите файл документом (drawio, .archimate, docx, pdf, png…).")
        fname = re.sub(r'[\\/:*?"<>|]', "_", doc.get("file_name") or "model")[:120]
        try:
            fi = self.tg.get_file(doc["file_id"])
            dest = os.path.join(UPLOAD_DIR, "test", f"task_{n}", fname)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            self.tg.download(fi["file_path"], dest)
        except Exception as e:
            return self.tg.send_message(chat, f"Не удалось скачать файл: {e}")
        self.db.set_user(u["id"], state="")
        ensure_demo_user(self.db)
        sid = self.db.ex("INSERT INTO submissions(user_id, task, files, status, created, demo) VALUES(?,?,?,?,?,1)",
                         (DEMO_USER_ID, n,
                          json.dumps([{"name": fname, "path": dest, "size": os.path.getsize(dest)}], ensure_ascii=False),
                          "pending", utcnow()))
        self.tg.send_message(chat, f"🧪 Модель «{esc(fname)}» принята как тестовая сдача по заданию {n}. Оцениваю…")
        threading.Thread(target=self.process_submission, args=(sid,), daemon=True).start()

    def regrade_with_lessons(self, chat, u, sid):
        sub = self.db.sub(sid)
        if not sub:
            return self.tg.send_message(chat, "Работа не найдена.")
        files = json.loads(sub["files"] or "[]")
        new_sid = self.db.ex("INSERT INTO submissions(user_id, task, files, status, created, demo) VALUES(?,?,?,?,?,1)",
                             (sub["user_id"], sub["task"], json.dumps(files, ensure_ascii=False), "pending", utcnow()))
        self.tg.send_message(chat, "🔄 Переоцениваю ту же модель с учётом уроков преподавателя…")
        threading.Thread(target=self._regrade_worker, args=(sid, new_sid), daemon=True).start()

    def _regrade_worker(self, old_sid, new_sid):
        sub = self.db.sub(new_sid)
        task = self.tasks[sub["task"]]
        files = json.loads(sub["files"] or "[]")
        texts = []
        for f in files:
            t = extract_text(f["path"])
            if t and len(t.strip()) > 15:
                texts.append(f"[{f['name']}]\n{t}")
        full = prepare_submission_text("\n\n".join(texts), task["n"], limit=11500)
        old = self.db.sub(old_sid)
        old_score = old["final_score"] if old["final_score"] is not None else old["auto_score"]
        try:
            res = grade_submission(task, [f["name"] for f in files], full, sub["user_id"])
        except Exception as e:
            self.send_teachers(f"❌ Переоценка не удалась: {e}")
            return
        self.db.set_sub(new_sid, text=full[:80000], auto_score=res["score"],
                        auto_json=json.dumps(res, ensure_ascii=False), status="graded_auto", graded_at=utcnow())
        lessons = self.db.lessons(task=task["n"], limit=10) + self.db.lessons(task=None, limit=8)
        ls = "\n".join(f"• {esc((l['note'] or '')[:220])}" for l in lessons[:6]) or "—"
        msg = (f"🔄 <b>Переоценка с учётом уроков · задание {task['n']}</b>\n"
               f"Было (без уроков): <b>{old_score if old_score is not None else '—'}</b>\n"
               f"Стало (с уроками, {len(lessons)} шт.): <b>{res['score']:g}</b>\n\n"
               f"<b>Новое обоснование:</b> {esc(res.get('justification', ''))}\n\n"
               f"<b>Уроки в контексте:</b>\n{ls}")
        self.send_teachers(msg, reply_markup=teacher_review_kb(new_sid, extra=[("🔄 Переоценить ещё раз", f"t:regrade:{new_sid}")]))

    # ------------------------- консультант и образцы -------------------------
    def answer_consult(self, chat, u, question):
        try:
            self.db.ex("INSERT INTO consult_log(user_id, question, created) VALUES(?,?,?)",
                       ((u or {}).get("id") or chat, (question or "")[:300], utcnow()))
        except Exception as e:
            print("[consult log]", e, flush=True)
        chunks = retrieve(question, k=4)
        ctx = "\n\n".join(f"- {x[:700]}" for _, _, _t, x in chunks) or "(нет)"
        web = web_search_web(question, limit=3)
        web_txt = "\n".join(f"- {w['title']}: {w['summary']}" for w in web if w.get("summary")) or "(нет)"
        cands = image_candidates(question, chunks, limit=8)
        cand_txt = "\n".join(f"{i + 1}. {c['caption']}" for i, c in enumerate(cands)) or "(нет)"
        sys_p = ("Ты — консультант учебного курса «Архитектура организации». Отвечай КОРОТКО: 3–5 пунктов, "
                 "нумерованным списком (1. 2. 3.), подпункты — с отступом «   • ». Без длинных абзацев и вступлений. "
                 "Структура: 1) определение, 2–3) ключевые правила/отличия, 4) пример. "
                 "НЕ упоминай лекции, темы, слайды и не ссылайся на них. Держись терминологии и логики курса. "
                 "Материалы курса — основа; веб-поиск — только дополнение, если не противоречит; сайты не перечисляй.\n"
                 "В КОНЦЕ ответа обязательно строка: «ВЫБОР_ИЛЛЮСТРАЦИЙ: N, M» — номера из списка КАНДИДАТЫ-ИЛЛЮСТРАЦИИ, "
                 "которые прямо и наглядно иллюстрируют именно этот вопрос (не более 2). "
                 "Выбирай ТОЛЬКО содержательные иллюстрации: схемы, диаграммы, таблицы, графики, фрагменты моделей. "
                 "Никогда не выбирай иконки, пиктограммы, логотипы, фотографии, ассоциативные и декоративные картинки. "
                 "Если подходящей смысловой схемы нет или сомневаешься — «ВЫБОР_ИЛЛЮСТРАЦИЙ: нет».")
        usr = (f"ВОПРОС СТУДЕНТА: {question}\n\n"
               f"МАТЕРИАЛЫ КУРСА (основа ответа, не ссылайся на них):\n{ctx}\n\n"
               f"ВЕБ-ПОЯСНЕНИЯ (дополнение, если не противоречат подходу курса):\n{web_txt}\n\n"
               f"КАНДИДАТЫ-ИЛЛЮСТРАЦИИ (описания слайдов):\n{cand_txt}")
        try:
            ans = chat_complete([{"role": "system", "content": sys_p}, {"role": "user", "content": usr}])
        except Exception as e:
            ans = f"Не удалось получить ответ ({e}). Попробуйте позже или спросите преподавателя."
        picks = []
        m = re.search(r"ВЫБОР_ИЛЛЮСТРАЦИЙ\s*:\s*(.+)", ans, re.I)
        if m:
            picks = [int(x) for x in re.findall(r"\d+", m.group(1)) if 1 <= int(x) <= len(cands)][:2]
            ans = ans[:m.start()].strip()
        self.safe_send(chat, "🤖 <b>Консультант</b>\n\n" + md_to_html(ans[:3600])
                       + "\n\n<i>Можно задать ещё вопрос или нажать /menu.</i>")
        for p in picks:
            c = cands[p - 1]
            if os.path.exists(c["path"]):
                try:
                    self.tg.send_photo(chat, c["path"], caption="🖼 " + esc(c["caption"][:180]))
                except Exception as e:
                    print("[consult img]", e, flush=True)

    def show_refs_menu(self, chat, u):
        by = {}
        for r in self.db.refs():
            by.setdefault(r["task"], []).append(r)
        lines = ["🖼 <b>Образцы-эталоны в контексте оценивания</b>", "",
                 "Визуальные материалы (скриншоты/сканы эталонных работ), которые ИИ учитывает при оценке следующих работ.",
                 "Добавлять удобно после просмотра сводного отчёта по заданию.", ""]
        btns = []
        for n in sorted(self.tasks):
            k = len(by.get(n, []))
            lines.append(f"{n}. {esc(self.tasks[n]['title'])} — {k}")
            btns.append([(f"Задание {n} · образцы ({k})", f"rf:{n}")])
        self.tg.send_message(chat, "\n".join(lines), reply_markup=kb(btns))

    def show_refs_task(self, chat, u, n):
        refs = self.db.refs(n)
        lines = [f"🖼 <b>Образцы · задание {n} «{esc(self.tasks[n]['title'])}»</b>", ""]
        if not refs:
            lines.append("Образцов пока нет.")
        else:
            for r in refs:
                lines.append(f"#{r['id']} · {esc(r['name'])} — {esc((r['caption'] or '')[:200])}")
        self.tg.send_message(chat, "\n".join(lines),
                             reply_markup=kb([[("⬆️ Добавить образец", f"rfadd:{n}")], [("⬅️ К заданиям", "t:refs")]]))
        for r in refs:
            p = r["path"]
            if p and os.path.exists(p):
                try:
                    if p.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                        self.tg.send_photo(chat, p, caption=f"з.{n} · {esc(r['name'])}")
                    else:
                        self.tg.send_document(chat, p, caption=f"з.{n} · {esc(r['name'])}")
                except Exception as e:
                    print("ref send err", e, flush=True)

    def handle_ref_file(self, msg, u):
        chat = msg["chat"]["id"]
        n = int(u["state"].split(":")[1])
        doc, photo = msg.get("document"), msg.get("photo")
        caption = (msg.get("caption") or "").strip()
        if doc:
            fname, fid = doc.get("file_name") or "sample", doc["file_id"]
        elif photo:
            fid = sorted(photo, key=lambda x: x.get("file_size", 0))[-1]["file_id"]
            fname = f"photo_{int(time.time())}.jpg"
        else:
            return self.tg.send_message(chat, "Пришлите фото или файл образца.")
        try:
            fi = self.tg.get_file(fid)
            safe = re.sub(r'[\\/:*?"<>|]', "_", fname)[:120]
            dest = os.path.join(UPLOAD_DIR, "refs", f"task_{n}", safe)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            self.tg.download(fi["file_path"], dest)
        except Exception as e:
            return self.tg.send_message(chat, f"Не удалось скачать образец: {e}")
        rid = self.db.add_ref(n, fname, dest, caption)
        if caption:
            self.db.set_user(u["id"], state="")
            self.tg.send_message(chat, f"✅ Образец добавлен к заданию {n} и будет учтён в оценивании.")
        else:
            self.db.set_user(u["id"], state=f"ref_cap:{rid}")
            self.tg.send_message(chat, "Опишите словами, что показывает этот образец (1–2 предложения) — описание пойдёт в контекст ИИ.")

    def finish_ref_caption(self, chat, u, rid, text):
        self.db.ex("UPDATE refs SET caption=? WHERE id=?", (text.strip(), rid))
        self.db.set_user(u["id"], state="")
        self.tg.send_message(chat, "✅ Образец и описание добавлены в контекст оценивания следующих работ этого задания.")

    def show_about(self, chat, u):
        txt = (
            "🤖 <b>Что умеет ArchiOrg_bot</b>\n\n"
            "1. <b>Приём работ</b> — 8 заданий курса, загрузка файлов кнопкой в ответ на задание.\n"
            "2. <b>Читает любые форматы</b> — drawio, .archimate, BPMN/XML, docx, pdf, pptx, xlsx, zip; "
            "в ArchiMate/BPMN видит типы элементов (BusinessService, ApplicationService и т. д.).\n"
            "3. <b>ИИ-оценка</b> — рекомендованный балл 1–5 с обоснованием, проверкой по критериям этапа, "
            "пробелами и советом студенту.\n"
            "4. <b>Сквозная связность</b> — учитывает историю студента и прошлые сдачи: один кейс, те же A-блоки, "
            "границы IDEF0 = события BPMN = AS IS/TO BE = ArchiMate.\n"
            "5. <b>Самообучение</b> — корректировки преподавателя превращаются в «уроки» и учитываются в следующих проверках; "
            "сводный отчёт после каждого задания показывает, что система учла.\n"
            "6. <b>Лекции</b> — публикация преподавателем по мере прохождения, порядок, уведомления студентам.\n"
            "7. <b>Роли и доступ</b> — студент входит по персональному коду из таблицы; "
            "преподаватель — по коду.\n\n"
            "👨‍🏫 <b>Как показать с двух сторон</b>\n"
            "• «🎬 Демо» — прогнать реальный пример из базы 2026: автооценка → ваша корректировка → «как это видит студент».\n"
            "• «🧪 Тест оценивания» — прислать свою модель: рекомендация ИИ → корректировка → «урок» → переоценка с уроком.\n"
            "• «🖼 Образцы» — прикрепить визуальные эталоны (скриншоты работ) в контекст оценивания.\n"
            "• «🤖 Консультант» у студента — отвечает на вопросы по базе лекций.\n"
            "• /role → «Студент» — тот же чат в интерфейсе студента (задания, лекции, оценки).\n"
            "• /role → «Преподаватель» (код) — вернуться в меню преподавателя.\n\n"
            "<i>Концепция поэтапного внедрения ИИ-компетенций: ИИ берёт рутину первичной проверки, "
            "экспертное решение и ответственность остаются за преподавателем.</i>"
        )
        self.tg.send_message(chat, txt)

    # ------------------------- объявления, студенты -------------------------
    def start_announce(self, chat, u):
        self.db.set_user(u["id"], state="announce")
        self.tg.send_message(chat, "✍️ Напишите текст объявления для всех студентов (следующим сообщением).")

    def show_consult_stats(self, chat):
        """Статистика использования консультанта: число запросов по каждому студенту (весь ростер)."""
        rows = self.db.q("SELECT user_id, COUNT(*) AS cnt, MAX(created) AS last_at FROM consult_log GROUP BY user_id")
        users = {u["id"]: dict(u) for u in self.db.q("SELECT * FROM users")}
        people = {}
        for r in self.db.roster():
            people[r["full_name"]] = {"name": r["full_name"], "grp": r["grp"] or "", "cnt": 0, "last": None, "q": ""}
        for r in rows:
            uid_ = r["user_id"]
            if uid_ == DEMO_USER_ID:
                continue
            u = users.get(uid_) or {}
            nm = u.get("full_name") or u.get("username") or f"id {uid_}"
            rec = people.setdefault(nm, {"name": nm, "grp": u.get("grp") or "", "cnt": 0, "last": None, "q": ""})
            rec["cnt"] += r["cnt"]
            rec["last"] = r["last_at"]
            if not rec["grp"] and u.get("grp"):
                rec["grp"] = u["grp"]
            lq = self.db.one("SELECT question FROM consult_log WHERE user_id=? ORDER BY id DESC LIMIT 1", (uid_,))
            rec["q"] = (lq["question"] if lq else "") or ""
        items = sorted(people.values(), key=lambda x: (-x["cnt"], x["name"] or ""))
        total = sum(x["cnt"] for x in items)
        used = sum(1 for x in items if x["cnt"] > 0)
        lines = ["📊 <b>Статистика консультанта</b>",
                 f"Всего запросов: <b>{total}</b> · студентов: {len(items)} · задавали вопросы: <b>{used}</b>", ""]
        if not items:
            lines.append("Пока нет студентов в ростере.")
        for i, x in enumerate(items, 1):
            grp = f" ({x['grp']})" if x["grp"] else ""
            line = f"{i}. {esc(x['name'])}{esc(grp)} — <b>{x['cnt']}</b>"
            if x["last"]:
                line += f" · последний {esc(str(x['last'])[5:16])}"
            lines.append(line)
            if x["cnt"] and x["q"]:
                lines.append(f"      ↳ «{esc(x['q'][:70])}»")
        lines.append("")
        lines.append("<i>Считается каждый вопрос консультанту; накапливается в текущем курсе. Сброс — /reset.</i>")
        parts = split_text("\n".join(lines))
        for k, ch in enumerate(parts):
            self.tg.send_message(chat, ch, reply_markup=kb([[("🔄 Обновить", "t:consult_stats")]]) if k == 0 else None)

    def show_students(self, chat, u):
        rows = self.db.students()
        if not rows:
            return self.tg.send_message(chat, "Студенты ещё не зарегистрировались.")
        by_grp = {}
        for s in rows:
            by_grp.setdefault(s["grp"] or "—", []).append(s["full_name"] or "без имени")
        lines = ["👥 <b>Зарегистрированные студенты</b>", ""]
        for g, names in sorted(by_grp.items()):
            lines.append(f"<b>{esc(g)}</b> ({len(names)}): " + ", ".join(esc(n) for n in names))
        lines.append("")
        lines.append(f"Всего: {len(rows)}. Ростер курса: {len(self.db.roster())} чел.")
        self.safe_send(chat, "\n".join(lines)[:3900])

    # ------------------------- лекции -------------------------
    def cb_lectures_menu(self, chat, u):
        rows = self.db.lectures(only_published=True) if not self.is_teacher(u) else self.db.lectures()
        if not rows:
            return self.tg.send_message(chat, "Лекции ещё не опубликованы.")
        lines = ["📚 <b>Лекции курса</b>" if not self.is_teacher(u) else "📚 <b>Лекции: публикация</b>", ""]
        btns = []
        for r in rows:
            status = "" if not self.is_teacher(u) else (" · ✅ опубликована" if r["published"] else " · ⬜ не опубликована")
            lines.append(f"{r['ord']}. {esc(r['title'])}{status}")
            if self.is_teacher(u) and not r["published"]:
                btns.append([(f"⬆️ Опубликовать: {r['title'][:34]}", f"t:lec:{r['id']}")])
            elif not self.is_teacher(u):
                btns.append([(f"📄 {r['title'][:40]}", f"lec:{r['id']}")])
        self.tg.send_message(chat, "\n".join(lines), reply_markup=kb(btns) if btns else None)

    def cb_teacher_lectures(self, chat, u):
        self.cb_lectures_menu(chat, u)

    def cb_send_lecture(self, chat, u, idx):
        r = self.db.lecture(idx)
        if not r or not r["published"]:
            return self.tg.send_message(chat, "Лекция недоступна.")
        self.send_lecture_file(chat, r)

    def send_lecture_file(self, chat, r):
        try:
            if r["file_id"]:
                self.tg.send_document(chat, r["file_id"], caption=f"📚 <b>{esc(r['title'])}</b>")
            elif r["file"] and os.path.exists(r["file"]):
                res = self.tg.send_document(chat, r["file"], caption=f"📚 <b>{esc(r['title'])}</b>")
                if res and res.get("document"):
                    self.db.ex("UPDATE lectures SET file_id=? WHERE id=?", (res["document"]["file_id"], r["id"]))
            else:
                self.tg.send_message(chat, "Файл лекции не найден.")
        except Exception as e:
            self.tg.send_message(chat, f"Не удалось отправить лекцию: {e}")

    def cb_teacher_lectures_action(self, chat, u, idx):
        pass

    def cb_teacher_lecture_publish(self, chat, u, idx):
        r = self.db.lecture(idx)
        if not r:
            return self.tg.send_message(chat, "Лекция не найдена.")
        if r["published"]:
            return self.tg.send_message(chat, "Эта лекция уже опубликована.")
        if r["file"] and os.path.exists(r["file"]):
            self.db.ex("UPDATE lectures SET published=1, published_at=? WHERE id=?", (utcnow(), idx))
            self.tg.send_message(chat, f"✅ Лекция «{esc(r['title'])}» опубликована.")
            self.send_students(f"📚 <b>Новая лекция {r['ord']}</b>\n{esc(r['title'])}\n\nПолучить: /lectures",
                               reply_markup=kb([[("📄 Получить лекцию", f"lec:{idx}")]]))
            return
        self.db.set_user(u["id"], state=f"lecture_file:{idx}")
        self.tg.send_message(chat, f"Пришлите файл лекции «{esc(r['title'])}» документом (pptx/pdf). Он будет опубликован студентам.")

    def save_lecture_file(self, msg, u):
        chat = msg["chat"]["id"]
        state = u["state"]
        idx = int(state.split(":")[1])
        doc = msg.get("document")
        if not doc:
            return self.tg.send_message(chat, "Пришлите файл документом.")
        r = self.db.lecture(idx)
        try:
            fi = self.tg.get_file(doc["file_id"])
            fname = re.sub(r'[\\/:*?"<>|]', "_", doc.get("file_name") or f"lecture_{idx}")[:120]
            dest = os.path.join(LECTURE_DIR, fname)
            self.tg.download(fi["file_path"], dest)
        except Exception as e:
            return self.tg.send_message(chat, f"Ошибка загрузки: {e}")
        self.db.ex("UPDATE lectures SET file=?, file_id=?, published=1, published_at=? WHERE id=?",
                   (dest, doc["file_id"], utcnow(), idx))
        self.db.set_user(u["id"], state="")
        r = self.db.lecture(idx)
        self.tg.send_message(chat, f"✅ Лекция «{esc(r['title'])}» опубликована.")
        self.send_students(f"📚 <b>Новая лекция {r['ord']}</b>\n{esc(r['title'])}\n\nПолучить: /lectures",
                           reply_markup=kb([[("📄 Получить лекцию", f"lec:{idx}")]]))

    # ------------------------- оценки студента -------------------------
    def cb_grades(self, chat, u):
        rows = self.db.subs_of(u["id"])
        if not rows:
            return self.tg.send_message(chat, "Вы ещё не сдавали работы.")
        lines = ["📊 <b>Ваши оценки</b>", ""]
        for r in rows:
            t = self.tasks.get(r["task"], {"title": ""})
            sc = r["final_score"] if r["final_score"] is not None else None
            lines.append(f"<b>Задание {r['task']}</b> — {esc(t['title'])}")
            if sc is not None:
                lines.append(f"   Оценка: <b>{sc:g} / 5</b>" + (f"\n   Комментарий: {esc(r['teacher_comment'][:400])}" if r["teacher_comment"] else ""))
            elif r["status"] == "pending":
                lines.append("   ⏳ на проверке")
            else:
                lines.append("   👁 у преподавателя")
            lines.append("")
        self.safe_send(chat, "\n".join(lines))


# --------------------------------------------------------------------------- #
# Курсы, ростер, доступы, демо
# --------------------------------------------------------------------------- #
# Папка с исходными презентациями (pptx/pdf) для seed_lectures(); задаётся через окружение LECTURES_SRC.
# Если не задана — используются файлы из data/lectures/ (если они уже там лежат).
LECTURES_SRC_DEFAULT = ""
DEMO_USER_ID = 900001
DEFAULT_COURSE = "2026-2027"
TASK_FOLDER = {
    1: "01 — Классификация бизнес-процессов",
    2: "02 — Моделирование в IDEF0",
    3: "03 — Нотации нижнего уровня",
    4: "04 — Стратегическая карта и ССП",
    5: "05 — AS IS и TO BE",
    6: "06 — Архитектура в Archi (ArchiMate)",
    7: "07 — Мотивация и план перехода",
    8: "08 — Итоговый отчёт",
}


def _p(*parts):
    return os.path.join(DATA_DIR, *parts)


def current_file():
    return _p("current.json")


def courses_dir():
    return _p("courses")


def get_current_course() -> str:
    f = current_file()
    if os.path.exists(f):
        try:
            name = json.load(open(f, encoding="utf-8")).get("course")
            if name:
                return name
        except Exception:
            pass
    return env("COURSE_NAME", DEFAULT_COURSE)


def set_current_course(name: str):
    os.makedirs(DATA_DIR, exist_ok=True)
    json.dump({"course": name}, open(current_file(), "w", encoding="utf-8"), ensure_ascii=False)


def course_db_path(name: str) -> str:
    d = os.path.join(courses_dir(), name)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "course.db")


SETTINGS_DEFAULT = {"inherit_context": True}


def load_settings() -> dict:
    out = dict(SETTINGS_DEFAULT)
    try:
        d = json.load(open(_p("settings.json"), encoding="utf-8"))
        if isinstance(d, dict):
            out.update(d)
    except Exception:
        pass
    return out


def save_settings(d: dict):
    try:
        json.dump(d, open(_p("settings.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception as e:
        print("[settings]", e, flush=True)


def course_context_counts(store) -> dict:
    """Сколько контекста оценивания накоплено: уроки (demo=0) и образцы-эталоны."""
    out = {"lessons": 0, "refs": 0}
    try:
        out["lessons"] = store.q("SELECT COUNT(*) c FROM lessons WHERE demo=0")[0]["c"]
    except Exception:
        pass
    try:
        out["refs"] = store.q("SELECT COUNT(*) c FROM refs")[0]["c"]
    except Exception:
        pass
    return out


def course_context_counts_path(db_path: str) -> dict:
    """То же по файлу базы, без миграций и без открытия Store."""
    import sqlite3
    out = {"lessons": 0, "refs": 0}
    try:
        con = sqlite3.connect(db_path)
        for tbl, key, cond in (("lessons", "lessons", " WHERE demo=0"), ("refs", "refs", "")):
            try:
                out[key] = con.execute(f"SELECT COUNT(*) FROM {tbl}{cond}").fetchone()[0]
            except Exception:
                pass
        con.close()
    except Exception:
        pass
    return out


def inherit_context_into(dst, src_name: str) -> dict:
    """Переносит контекст оценивания прошлых лет (уроки преподавателя и образцы) в новую базу."""
    res = {"lessons": 0, "refs": 0, "source": src_name}
    if not src_name:
        return res
    src_path = course_db_path(src_name)
    if not os.path.exists(src_path):
        return res
    src = Store(src_path)
    try:
        have = {(r["task"], r["note"]) for r in dst.q("SELECT task, note FROM lessons")}
        for r in src.q("SELECT * FROM lessons WHERE demo=0 ORDER BY id"):
            if (r["task"], r["note"]) in have:
                continue
            dst.ex("INSERT INTO lessons(task, delta, note, created, demo) VALUES(?,?,?,?,0)",
                   (r["task"], r["delta"], r["note"], r["created"] or utcnow()))
            have.add((r["task"], r["note"]))
            res["lessons"] += 1
        have = {(r["task"], r["name"], r["caption"] or "") for r in dst.q("SELECT * FROM refs")}
        for r in src.q("SELECT * FROM refs ORDER BY id"):
            key = (r["task"], r["name"], r["caption"] or "")
            if key in have:
                continue
            dst.ex("INSERT INTO refs(task, name, path, caption, created) VALUES(?,?,?,?,?)",
                   (r["task"], r["name"], r["path"], r["caption"] or "", r["created"] or utcnow()))
            have.add(key)
            res["refs"] += 1
    finally:
        try:
            src.db.close()
        except Exception:
            pass
    dst.kv_set("inherited_from", src_name)
    dst.kv_set("inherited_at", utcnow())
    return res


def list_context_courses(exclude: str = "") -> list:
    """Курсы (кроме текущего), в которых есть что наследовать."""
    base = courses_dir()
    out = []
    if not os.path.isdir(base):
        return out
    for n in sorted(os.listdir(base)):
        if n == exclude:
            continue
        p = course_db_path(n)
        if not os.path.exists(p):
            continue
        c = course_context_counts_path(p)
        if c["lessons"] or c["refs"]:
            out.append({"name": n, **c})
    return out


def gen_code(existing: set) -> str:
    import random
    for _ in range(5000):
        code = "".join(random.choice("23456789") for _ in range(6))
        if code not in existing:
            existing.add(code)
            return code
    return str(int(time.time()))[-6:]


def ensure_codes(store: Store):
    rows = store.roster()
    existing = {r["code"] for r in rows if r["code"]}
    for r in rows:
        if not r["code"]:
            store.ex("UPDATE roster SET code=? WHERE id=?", (gen_code(existing), r["id"]))


def open_course(name: str, seed_roster_flag: bool = False) -> Store:
    global STORE
    os.makedirs(courses_dir(), exist_ok=True)
    STORE = Store(course_db_path(name))
    seed_lectures(STORE)
    if seed_roster_flag:
        seed_roster(STORE)
    ensure_codes(STORE)
    return STORE


def init_store(seed: bool = True):
    global STORE
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    os.makedirs(LECTURE_DIR, exist_ok=True)
    name = get_current_course()
    target = course_db_path(name)
    legacy = _p("course.db")
    if os.path.exists(legacy) and not os.path.exists(target):
        try:
            shutil.move(legacy, target)
        except Exception as e:
            print("[migrate] course.db:", e)
    if not os.path.exists(current_file()):
        set_current_course(name)
    fresh = not os.path.exists(target)
    is_default = (name == env("COURSE_NAME", DEFAULT_COURSE))
    STORE = open_course(name, seed_roster_flag=(fresh and is_default and seed))
    return STORE


def seed_lectures(store: Store = None):
    """Все лекции создаются НЕопубликованными: курс стартует с чистого листа."""
    store = store or STORE
    course = json.load(open(_p("course.json"), encoding="utf-8"))
    src_dir = env("LECTURES_SRC", LECTURES_SRC_DEFAULT)
    for i, L in enumerate(course["lectures"], 1):
        src = os.path.join(src_dir, L["file"])
        dest = os.path.join(LECTURE_DIR, L["file"])
        if os.path.exists(src) and not os.path.exists(dest):
            try:
                shutil.copy2(src, dest)
            except Exception as e:
                print("[lectures] copy err", e)
        path = dest if os.path.exists(dest) else ""
        row = store.lecture(i)
        if not row:
            store.ex("INSERT INTO lectures(id, ord, title, file, file_id, published, sub) VALUES(?,?,?,?,?,?,?)",
                     (i, L["ord"], L["title"], path, "", 0, 1 if L.get("sub") else 0))


def seed_roster(store: Store = None):
    store = store or STORE
    p = _p("roster.json")
    if not os.path.exists(p):
        return
    data = json.load(open(p, encoding="utf-8"))
    existing = {r["full_name"] for r in store.roster()}
    have_hist = {r["full_name"] for r in store.q("SELECT DISTINCT full_name FROM history")}
    for item in data:
        name = item["full_name"]
        if name not in existing:
            store.ex("INSERT OR IGNORE INTO roster(full_name, grp, org, phone, code) VALUES(?,?,?,?,?)",
                     (name, item.get("grp") or "", item.get("org") or "", "", ""))
        if name in have_hist:
            continue
        for h in item.get("history") or []:
            store.ex("INSERT INTO history(full_name, task, score, comment) VALUES(?,?,?,?)",
                     (name, h["task"], str(h["score"]), h.get("comment") or ""))


# --------------------------------------------------------------------------- #
# Разбор таблицы студентов (xlsx / csv)
# --------------------------------------------------------------------------- #
def read_xlsx_rows(path: str) -> list:
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            x = z.read("xl/sharedStrings.xml").decode("utf-8", "ignore")
            shared = [html.unescape(re.sub(r"<[^>]+>", "", s)) for s in re.findall(r"<si>(.*?)</si>", x, re.S)]
        sheets = sorted([n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)])
        if not sheets:
            return []
        x = z.read(sheets[0]).decode("utf-8", "ignore")
        rows = []
        for rm in re.finditer(r"<row[^>]*>(.*?)</row>", x, re.S):
            cells = {}
            for cm in re.finditer(r"<c\s+([^>]*?)(?:/>|>(.*?)</c>)", rm.group(1), re.S):
                attrs, body = cm.group(1), cm.group(2) or ""
                ref = re.search(r'r="([A-Z]+)\d+"', attrs)
                if not ref:
                    continue
                col = ref.group(1)
                t = re.search(r't="(\w+)"', attrs)
                v = re.search(r"<v>(.*?)</v>", body, re.S)
                if t and t.group(1) == "s" and v:
                    idx = int(v.group(1))
                    val = shared[idx] if idx < len(shared) else ""
                elif t and t.group(1) == "inlineStr":
                    val = " ".join(re.findall(r"<t[^>]*>(.*?)</t>", body, re.S))
                elif v:
                    val = v.group(1)
                else:
                    val = ""
                cells[col] = html.unescape(re.sub(r"<[^>]+>", " ", val)).strip()
            if cells:
                width = max(ord(c[0]) - 64 for c in cells)
                rows.append([cells.get(chr(64 + i), "") for i in range(1, width + 1)])
        return rows


def read_table_rows(path: str) -> list:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return read_xlsx_rows(path)
    raw = open(path, "rb").read()
    text = ""
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    if not text:
        text = raw.decode("utf-8", "ignore")
    lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    first = next((ln for ln in lines if ln.strip()), "")
    delim = max([";", ",", "\t"], key=lambda d: first.count(d)) if any(d in first for d in ";,\t") else ","
    import csv
    return [row for row in csv.reader(lines, delimiter=delim) if any(c.strip() for c in row)]


def parse_roster_text(text: str) -> list:
    """Таблица студентов, вставленная текстом (скопирована из Excel: ФИО<TAB>Группа)."""
    raw = [ln for ln in text.replace("\r", "").split("\n") if ln.strip()]
    if not raw:
        return []
    if any("\t" in ln for ln in raw):
        delim = "\t"
    elif any(";" in ln for ln in raw):
        delim = ";"
    elif any("," in ln for ln in raw):
        delim = ","
    else:
        delim = None
    rows = []
    for ln in raw:
        if delim:
            parts = [c.strip() for c in ln.split(delim)]
        else:
            parts = [c.strip() for c in re.split(r"\s{2,}", ln) if c.strip()]
        rows.append(parts)
    return rows


def norm_group(s: str) -> str:
    s = (s or "").strip()
    m = re.search(r"(?i)(ИТ\s*\d+\s*\(\d\))", s)
    if m:
        g = re.sub(r"\s+", "", m.group(1)).upper()
        mm = re.match(r"ИТ(\d+)\((\d)\)", g)
        if mm:
            return f"ИТ{int(mm.group(1)):02d}({mm.group(2)})"
    return s[:40]


def norm_phone(s: str) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    if len(d) == 11 and d[0] in "78":
        d = d[1:]
    return d if len(d) == 10 else ""


def parse_roster_rows(rows: list) -> list:
    """Возвращает [{'full_name','grp','phone'}] из таблицы (ФИО | Группа | Телефон)."""
    rows = [[re.sub(r"\s+", " ", str(c or "")).strip() for c in r] for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return []
    name_col, grp_col, phone_col, code_col, start = 0, 1, 2, None, 0
    low0 = " ".join(rows[0]).lower()
    if any(w in low0 for w in ("фио", "ф.и.о", "студент", "обучающ", "групп", "код", "телефон")):
        start = 1
        for i, c in enumerate(rows[0]):
            cl = c.lower()
            if name_col == 0 and any(w in cl for w in ("фио", "ф.и.о", "студент", "обучающ", "имя")):
                name_col = i
            elif grp_col == 1 and ("групп" in cl or cl == "гр."):
                grp_col = i
            elif phone_col == 2 and any(w in cl for w in ("телефон", "тел", "phone", "моб")):
                phone_col = i
            elif any(w in cl for w in ("код", "code", "пароль")):
                code_col = i
    out = []
    for r in rows[start:]:
        if name_col >= len(r):
            continue
        name = re.sub(r"\s+", " ", r[name_col]).strip(" ;")
        if len(name) < 4 or len(name.split()) < 2:
            continue
        if name.lower() in ("фио", "студент"):
            continue
        grp = norm_group(r[grp_col]) if grp_col < len(r) else ""
        phone = norm_phone(r[phone_col]) if phone_col < len(r) else ""
        code = ""
        if code_col is not None and code_col < len(r):
            code = re.sub(r"[^0-9A-Za-zА-Яа-я\-]", "", r[code_col])[:12].upper()
        out.append({"full_name": name, "grp": grp, "phone": phone, "code": code})
    return out


def roster_load(store: Store, items: list) -> dict:
    created = updated = 0
    for it in items:
        existing = store.one("SELECT * FROM roster WHERE lower(full_name)=lower(?)", (it["full_name"],))
        code = (it.get("code") or "").strip().upper()
        if code:
            other = store.roster_by_code(code)
            if other and (not existing or other["id"] != existing["id"]):
                code = ""  # код занят другим студентом — оставляем/сгенерируем свой
        res, _ = store.roster_upsert(it, code=code)
        if res == "created":
            created += 1
        elif existing and (it.get("phone") or it.get("grp") or code):
            updated += 1
    ensure_codes(store)
    return {"created": created, "updated": updated, "total": len(items)}


def codes_csv(store: Store, course: str) -> str:
    import csv
    exp = _p("exports")
    os.makedirs(exp, exist_ok=True)
    path = os.path.join(exp, f"codes_{course}.csv")
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["ФИО", "Группа", "Код доступа"])
        for r in store.roster():
            w.writerow([r["full_name"], r["grp"] or "", r["code"] or ""])
    return path


def ensure_demo_user(store: Store) -> dict:
    u = store.user(DEMO_USER_ID)
    if not u:
        store.ex("INSERT INTO users(id, username, full_name, grp, role, state, created) VALUES(?,?,?,?,?,?,?)",
                 (DEMO_USER_ID, "demo", "Демо-студент (пример из базы 2026)", "—", "student", "", utcnow()))
        u = store.user(DEMO_USER_ID)
    return u


def demo_items() -> list:
    p = _p("demo", "demo.json")
    if not os.path.exists(p):
        return []
    return json.load(open(p, encoding="utf-8"))


def reset_context(store, lectures=True):
    """Сброс накопленного контекста курса (для демонстраций «с нуля»)."""
    for tbl in ("submissions", "lessons", "announcements", "refs", "consult_log"):
        try:
            store.ex(f"DELETE FROM {tbl}")
        except Exception as e:
            print("[reset]", tbl, e)
    store.ex("DELETE FROM kv WHERE key LIKE 'reported:%' OR key LIKE 'pend:%'")
    if lectures:
        store.ex("UPDATE lectures SET published=0, published_at=NULL")


def run_check():
    tg = Telegram(CFG.bot_token)
    print("== CONFIG ==")
    print("bot_token:", "OK" if CFG.bot_token else "MISSING")
    print("teacher_code:", CFG.teacher_code)
    print("course:", get_current_course(), "| db:", course_db_path(get_current_course()))
    print("model:", CFG.model_base_url, CFG.model_name, "key:", "OK" if CFG.model_api_key else "MISSING")
    print("kb chunks:", len(kb_chunks()), "| demo items:", len(demo_items()))
    try:
        me = tg.call("getMe")
        print("telegram: @%s (%s)" % (me.get("username"), me.get("first_name")))
    except Exception as e:
        print("telegram ERROR:", e)
    try:
        out = chat_complete([{"role": "user", "content": 'Ответь JSON {"ok": true}'}])
        print("model ping:", out[:120].replace("\n", " "))
    except Exception as e:
        print("model ERROR:", e)
    if STORE:
        print("lectures:", len(STORE.lectures()), "published:", len(STORE.lectures(True)))
        print("roster:", len(STORE.roster()), "| codes:", len([r for r in STORE.roster() if r["code"]]),
              "| phones:", len([r for r in STORE.roster() if r["phone"]]),
              "| history:", len(STORE.q("SELECT * FROM history")))
        print("users:", len(STORE.q("SELECT * FROM users")), "| submissions:", len(STORE.q("SELECT * FROM submissions")))


def run_selftest():
    for raw in ['{"score": 4.5, "justification": "ок"}', '```json\n{"score": "3", "justification": "x"}\n```',
                'Вот результат: {"score": 5, "justification": "y"}']:
        r = parse_grade_json(raw)
        assert 1 <= r["score"] <= 5, raw
    print("ok: parse_grade_json")
    t = "\n".join("строка " * 100 for _ in range(30))
    parts = split_text(t)
    assert all(len(p) <= TG_LIMIT for p in parts) and len(parts) > 1
    print("ok: split_text", len(parts))
    tmp = os.path.join(DATA_DIR, "_test.drawio")
    open(tmp, "w", encoding="utf-8").write(
        '<mxfile><diagram name="Стр1"><mxGraphModel><root>'
        '<mxCell value="Контекстная диаграмма A-0"/><mxCell value="Оказывать услуги"/>'
        '</root></mxGraphModel></diagram></mxfile>')
    txt = extract_text(tmp)
    os.remove(tmp)
    assert "Оказывать услуги" in txt
    print("ok: extract_text drawio")
    ch = kb_chunks()
    res = retrieve("стратегическая карта перспективы KPI")
    assert ch and res, "kb empty"
    print("ok: kb", len(ch), "chunks; top:", res[0][1])
    # ростер: телефоны и группы
    assert norm_phone("+7 (900) 123-45-67") == "9001234567"
    assert norm_phone("8 900 123 45 67") == "9001234567"
    assert norm_group("СПБ24-1Б-ИТ01(1)") == "ИТ01(1)"
    assert norm_group("ИТ1 (2)") == "ИТ01(2)"
    rows = [["ФИО", "Группа", "Телефон"],
            ["Иванов Иван Иванович", "СПБ24-1Б-ИТ01(1)", "+7 900 111-22-33"],
            ["Петрова Анна Сергеевна", "ИТ01(2)", "89001112244"]]
    items = parse_roster_rows(rows)
    assert len(items) == 2 and items[0]["phone"] == "9001112233" and items[1]["grp"] == "ИТ01(2)", items
    print("ok: parse_roster_rows (csv, телефон — если указан)", len(items))
    rows_code = [["ФИО", "Группа", "Код"],
                 ["Демин Алексей Петрович", "ИТ01(1)", "100101"],
                 ["Орлов Никита Андреевич", "ИТ01(2)", "100201"]]
    items_code = parse_roster_rows(rows_code)
    assert len(items_code) == 2 and items_code[0]["code"] == "100101" and not items_code[0]["phone"], items_code
    print("ok: parse_roster_rows (без телефонов, колонка Код)")
    # xlsx (минимальный, inlineStr)
    xp = os.path.join(DATA_DIR, "_test_roster.xlsx")
    make_xlsx(xp, rows)
    items2 = parse_roster_rows(read_xlsx_rows(xp))
    os.remove(xp)
    assert len(items2) == 2 and items2[0]["full_name"] == "Иванов Иван Иванович", items2
    print("ok: read_xlsx_rows")
    # store + roster + codes
    global STORE
    tmpdb = os.path.join(DATA_DIR, "_selftest.db")
    if os.path.exists(tmpdb):
        os.remove(tmpdb)
    s2 = Store(tmpdb)
    STORE = s2
    r = roster_load(s2, items)
    assert r["created"] == 2
    codes = {x["code"] for x in s2.roster()}
    assert len(codes) == 2 and all(len(c) == 6 for c in codes), codes
    assert s2.roster_by_phone("9001112233")["full_name"] == "Иванов Иван Иванович"
    assert s2.roster_by_code(list(codes)[0]) is not None
    print("ok: roster_load + codes + поиск по телефону/коду")
    s2.db.close()
    os.remove(tmpdb)
    print("SELFTEST OK")


def make_xlsx(path: str, rows: list, sheet="Лист1"):
    """Минимальный xlsx с inline-строками (для тестов и шаблона)."""
    cols = "ABCDEFGHIJKLMNOP"
    sheet_rows = []
    for ri, row in enumerate(rows, 1):
        cells = "".join(
            f'<c r="{cols[ci]}{ri}" t="inlineStr"><is><t>{html.escape(str(v))}</t></is></c>'
            for ci, v in enumerate(row) if str(v) != "")
        sheet_rows.append(f'<row r="{ri}">{cells}</row>')
    sheet_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                 f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>')
    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
          f'<sheets><sheet name="{html.escape(sheet)}" sheetId="1" r:id="rId1"/></sheets></workbook>')
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
               '</Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def main():
    args = sys.argv[1:]
    init_store()
    if os.environ.get("RESET_CONTEXT_ON_START") == "1" or ENV.get("RESET_CONTEXT_ON_START") == "1":
        reset_context(STORE, lectures=True)
        print("[start] контекст курса сброшен (RESET_CONTEXT_ON_START=1)", flush=True)
    if "--check" in args:
        run_check()
        return
    if "--selftest" in args:
        run_selftest()
        return
    if "--make-template" in args:
        rows = [["ФИО", "Группа", "Код"],
                ["Демин Алексей Петрович", "ИТ01(1)", "100101"]]
        p = os.path.join(DATA_DIR, "roster_template.xlsx")
        make_xlsx(p, rows)
        print("template:", p)
        return
    tg = Telegram(CFG.bot_token)
    bot = Bot(tg, STORE, CFG)

    def stop(signum, frame):
        print("[bot] signal", signum, flush=True)
        sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    bot.run()


if __name__ == "__main__":
    main()
