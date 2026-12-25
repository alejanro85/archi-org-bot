# -*- coding: utf-8 -*-
"""Сборка презентации для программы ДПО (СПбПУ, 16:9, шрифт Onest, крупные заголовки).
Запуск: python scripts/make_presentation.py
"""
import os
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(BASE, "docs", "presentation")
os.makedirs(OUT_DIR, exist_ok=True)
OUT = os.path.join(OUT_DIR, "ArchiOrg_ИИ_в_образовании_ДПО_2026.pptx")
IMG = os.path.join(BASE, "docs", "img")

GREEN = RGBColor(0x37, 0xB3, 0x4A)
DGREEN = RGBColor(0x24, 0x41, 0x28)
PURPLE = RGBColor(0x72, 0x47, 0x96)
LGREEN = RGBColor(0xEA, 0xF6, 0xEC)
LPURPLE = RGBColor(0xF1, 0xEA, 0xF7)
LGREY = RGBColor(0xF3, 0xF4, 0xF6)
INK = RGBColor(0x1E, 0x1E, 0x1E)
GREY = RGBColor(0x5E, 0x63, 0x6B)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
ORANGE = RGBColor(0xE8, 0x8B, 0x5B)

FONT = "Onest"
FONT_B = "Onest SemiBold"
FONT_XB = "Onest ExtraBold"

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]
SW = 13.333
SH = 7.5


def tb(slide, x, y, w, h, text, size=18, bold=False, color=INK, font=None, align=PP_ALIGN.LEFT,
       anchor=MSO_ANCHOR.TOP, spacing=1.0, space_after=0, caps=False, italic=False):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.02)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    tf.vertical_anchor = anchor
    lines = text.split("\n") if isinstance(text, str) else list(text)
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        if space_after:
            p.space_after = Pt(space_after)
        r = p.add_run()
        r.text = line.upper() if caps else line
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.italic = italic
        r.font.name = font or (FONT_B if bold else FONT)
        r.font.color.rgb = color
    return box


def rect(slide, x, y, w, h, fill=None, line=None, radius=0.06, shape=MSO_SHAPE.ROUNDED_RECTANGLE, lw=1.0):
    if shape == MSO_SHAPE.RECTANGLE:
        sp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    else:
        sp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        try:
            sp.adjustments[0] = radius
        except Exception:
            pass
    if fill is None:
        sp.fill.background()
    else:
        sp.fill.solid()
        sp.fill.fore_color.rgb = fill
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line
        sp.line.width = Pt(lw)
    sp.shadow.inherit = False
    return sp


def card(slide, x, y, w, h, title, body="", fill=LGREEN, tcolor=INK, size=17, bsize=12.5, bw=False, title_font=None):
    rect(slide, x, y, w, h, fill=fill)
    tb(slide, x + 0.22, y + 0.14, w - 0.44, 0.5, title, size=size, bold=True, color=tcolor, font=title_font)
    if body:
        tb(slide, x + 0.22, y + 0.62, w - 0.44, h - 0.7, body, size=bsize, color=INK, spacing=1.05)
    if bw:
        pass


def slide_base(title=None, num=None, subtitle=None):
    s = prs.slides.add_slide(BLANK)
    # нижняя фирменная полоса
    segs = [(0.0, 3.3, ORANGE), (3.3, 2.1, PURPLE), (5.4, 1.5, GREY), (6.9, 2.6, DGREEN), (9.5, SW - 9.5, GREEN)]
    for x, w, c in segs:
        rect(s, x, SH - 0.14, w, 0.14, fill=c, shape=MSO_SHAPE.RECTANGLE)
    # логотип-блок
    rect(s, SW - 0.75, 0.28, 0.40, 0.40, fill=GREEN, radius=0.04, shape=MSO_SHAPE.RECTANGLE)
    tb(s, SW - 0.75, 0.28, 0.40, 0.40, "П", size=20, bold=True, color=WHITE, align=PP_ALIGN.CENTER,
       anchor=MSO_ANCHOR.MIDDLE, font=FONT_XB)
    tb(s, SW - 0.95, 0.70, 0.80, 0.25, "ПОЛИТЕХ", size=8.5, bold=True, color=INK, align=PP_ALIGN.CENTER, font=FONT_B)
    if num is not None:
        tb(s, SW - 0.75, SH - 0.50, 0.55, 0.3, str(num), size=12, color=GREY, align=PP_ALIGN.RIGHT)
    if title:
        tb(s, 0.62, 0.38, 11.4, 1.0, title, size=30, bold=True, color=INK, font=FONT_B, spacing=0.98)
    if subtitle:
        tb(s, 0.62, 1.30, 11.4, 0.45, subtitle, size=14, color=GREY)
    return s


def pic(slide, path, x, y, w=None, h=None):
    kw = {}
    if w: kw["width"] = Inches(w)
    if h: kw["height"] = Inches(h)
    return slide.shapes.add_picture(path, Inches(x), Inches(y), **kw)


# =========================================================================== #
# 1. Титул
# =========================================================================== #
s = prs.slides.add_slide(BLANK)
rect(s, 0.55, 0.45, 7.6, 3.35, fill=LPURPLE, radius=0.2)
tb(s, 0.95, 0.80, 6.9, 2.7,
   "ИИ-АССИСТЕНТ КУРСА\n«АРХИТЕКТУРА ОРГАНИЗАЦИИ»",
   size=40, bold=True, color=INK, font=FONT_XB, spacing=0.95)
tb(s, 0.62, 4.05, 8.4, 1.2,
   "Автоматизация оценивания сквозного проекта:\nот Google-папок к Telegram-боту с самообучением",
   size=19, color=PURPLE, font=FONT_B, spacing=1.05)
tb(s, 0.62, 6.30, 8.0, 0.5, "Программа ДПО «Внедрение ИИ в образование» · СПбПУ · 2026",
   size=13, color=GREY)
tb(s, 8.85, 1.55, 4.0, 2.6,
   "Опыт разработки\nи внедрения\nв реальном курсе",
   size=22, color=DGREEN, font=FONT_B, spacing=1.05)
rect(s, SW - 0.75, 0.28, 0.40, 0.40, fill=GREEN, shape=MSO_SHAPE.RECTANGLE)
tb(s, SW - 0.75, 0.28, 0.40, 0.40, "П", size=20, bold=True, color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, font=FONT_XB)
tb(s, SW - 0.95, 0.70, 0.80, 0.25, "ПОЛИТЕХ", size=8.5, bold=True, color=INK, align=PP_ALIGN.CENTER, font=FONT_B)
for x, w, c in [(0, 3.3, ORANGE), (3.3, 2.1, PURPLE), (5.4, 1.5, GREY), (6.9, 2.6, DGREEN), (9.5, SW - 9.5, GREEN)]:
    rect(s, x, SH - 0.14, w, 0.14, fill=c, shape=MSO_SHAPE.RECTANGLE)

# =========================================================================== #
# 2. Задача и исходная точка
# =========================================================================== #
s = slide_base("Задача: проверять сквозной проект 62 студентов без ручного труда", 2)
nums = [("62", "студента"), ("8", "заданий сквозного проекта"), ("234", "файла работ"), ("36", "комментариев преподавателя")]
for i, (n, t) in enumerate(nums):
    x = 0.62 + i * 3.08
    rect(s, x, 1.45, 2.85, 1.55, fill=LGREEN)
    tb(s, x + 0.2, 1.55, 2.5, 0.9, n, size=44, bold=True, color=DGREEN, font=FONT_XB)
    tb(s, x + 0.2, 2.45, 2.5, 0.45, t, size=12.5, color=GREY)
tb(s, 0.62, 3.25, 5.9, 0.4, "Что не работало в Google-папках", size=19, bold=True, color=INK, font=FONT_B)
tb(s, 0.62, 3.70, 6.0, 3.0,
   "• работы лежали в общей папке — всё видели все;\n"
   "• проверка вручную: открыть, прочитать, написать .txt;\n"
   "• нет автооценки, уведомлений и личного кабинета;\n"
   "• одни и те же ошибки: нейрослоп и разрывы связности;\n"
   "• замечания не влияли на следующие проверки.",
   size=14, color=INK, spacing=1.14)
rect(s, 7.0, 3.25, 5.7, 3.25, fill=LPURPLE)
tb(s, 7.25, 3.42, 5.2, 0.4, "Что нужно системе", size=17, bold=True, color=PURPLE, font=FONT_B)
tb(s, 7.25, 3.90, 5.25, 2.5,
   "1. Принимать работы в удобном канале (Telegram)\n"
   "2. Давать рекомендованную оценку с обоснованием\n"
   "3. Учиться на корректировках преподавателя\n"
   "4. Показывать, учёл ли студент прошлые замечания\n"
   "5. Отвечать на вопросы и не зависеть от одного ПК",
   size=14, color=INK, spacing=1.16)

# =========================================================================== #
# 3. AS IS
# =========================================================================== #
s = slide_base("Было: курс на Google Диске (AS IS)", 3)
pic(s, os.path.join(IMG, "uml_01_as_is_google.png"), 0.55, 1.30, w=12.2)
tb(s, 0.62, 6.85, 12.0, 0.35,
   "• 8 общих папок заданий · • ручная проверка и комментарии .txt · • ИИ-ассистент готовил отчёты .md",
   size=12.5, color=GREY)

# =========================================================================== #
# 4. TO BE — сейчас
# =========================================================================== #
s = slide_base("Стало: Telegram-бот на локальном ПК (TO BE)", 4)
pic(s, os.path.join(IMG, "uml_02_now_local_pc.png"), 0.55, 1.30, w=12.2)
tb(s, 0.62, 6.85, 12.0, 0.35,
   "• один бот вместо переписки · • SQLite и файлы курса · • LLM DeepSeek + база знаний лекций · • работает, пока включён ПК",
   size=12.5, color=GREY)

# =========================================================================== #
# 5. TARGET — VPS
# =========================================================================== #
s = slide_base("Целевая архитектура: VPS 24/7, MAX и GigaChat", 5)
pic(s, os.path.join(IMG, "uml_03_target_vps.png"), 0.55, 1.30, w=12.2)
tb(s, 0.62, 6.85, 12.0, 0.35,
   "• VPS + HTTPS-webhook · • мессенджер и модель — подключаемые адаптеры · • бэкапы и мониторинг",
   size=12.5, color=GREY)

# =========================================================================== #
# 6. Sequence
# =========================================================================== #
s = slide_base("Путь работы: от файла до оценки и «урока»", 6)
pic(s, os.path.join(IMG, "uml_04_sequence_grading.png"), 0.55, 1.32, w=12.2)

# =========================================================================== #
# 7. Функционал студента
# =========================================================================== #
s = slide_base("Что умеет студент", 7)
items = [
    ("📋 Задания", "8 заданий: постановка, срок,\nстатус, загрузка файлов", LGREEN),
    ("🔍 Черновик", "предварительная оценка с замечаниями\nдо итоговой сдачи", LGREEN),
    ("📎 Загрузка", "drawio, docx, pdf, png,\nbpmn, archimate", LGREEN),
    ("📚 Лекции", "по порядку; уведомление\nо новой лекции", LPURPLE),
    ("🤖 Консультант", "короткий ответ, веб-поиск,\nсмысловые схемы-иллюстрации", LPURPLE),
    ("📊 Оценки", "итоговый балл и\nобоснование преподавателя", LPURPLE),
]
for i, (t, b, c) in enumerate(items):
    r, col = divmod(i, 3)
    x = 0.62 + col * 4.12
    y = 1.60 + r * 2.55
    rect(s, x, y, 3.85, 2.30, fill=c)
    tb(s, x + 0.25, y + 0.20, 3.4, 0.5, t, size=20, bold=True, color=INK, font=FONT_B)
    tb(s, x + 0.25, y + 0.85, 3.4, 1.2, b, size=14, color=INK, spacing=1.1)

# =========================================================================== #
# 8. Функционал преподавателя
# =========================================================================== #
s = slide_base("Что умеет преподаватель", 8)
items = [
    ("📥 Работы", "очередь сдач, карточка с\nоценкой и файлами", LGREEN),
    ("✏️ Корректировка", "балл + причина голосом\nили текстом → «урок»", LGREEN),
    ("📈 Отчёт и уроки", "сводный отчёт по заданию,\nчто система учла", LGREEN),
    ("📊 Консультант", "статистика запросов\nпо каждому студенту", LPURPLE),
    ("📋 Ростер и коды", "таблица → персональные коды;\nновый курс", LPURPLE),
    ("🧬 Наследование", "уроки и образцы прошлых\nлет — в новую базу", LPURPLE),
    ("🧪 Тест оценивания", "проверка на своём файле,\n«было → стало»", LGREY),
    ("🖼 Образцы", "эталоны с подписью →\nв промпт оценки", LGREY),
]
for i, (t, b, c) in enumerate(items):
    r, col = divmod(i, 4)
    x = 0.62 + col * 3.12
    y = 1.55 + r * 2.60
    rect(s, x, y, 2.92, 2.35, fill=c)
    tb(s, x + 0.20, y + 0.18, 2.5, 0.45, t, size=16.5, bold=True, color=INK, font=FONT_B)
    tb(s, x + 0.20, y + 0.78, 2.55, 1.3, b, size=12.5, color=INK, spacing=1.12)

# =========================================================================== #
# 9. Самообучение
# =========================================================================== #
s = slide_base("Самообучение: «урок» преподавателя меняет следующие оценки", 9)
steps = [("1. Работа", "студент загрузил файл"),
         ("2. Автооценка", "LLM: балл + обоснование"),
         ("3. Решение", "преподаватель: принять\nили скорректировать"),
         ("4. Урок", "балл + причина →\nlessons(Δ, note)"),
         ("5. Промпт", "урок в следующих\nпроверках задания")]
for i, (t, b) in enumerate(steps):
    x = 0.62 + i * 2.50
    c = LGREEN if i < 3 else LPURPLE
    rect(s, x, 1.55, 2.22, 1.75, fill=c)
    tb(s, x + 0.15, 1.68, 1.95, 0.45, t, size=15.5, bold=True, color=INK, font=FONT_B)
    tb(s, x + 0.15, 2.15, 1.95, 1.05, b, size=11.8, color=INK, spacing=1.05)
    if i < 4:
        tb(s, x + 2.22, 2.15, 0.28, 0.5, "→", size=20, bold=True, color=GREEN, font=FONT_XB)
# пример
rect(s, 0.62, 3.70, 12.1, 1.55, fill=LGREY)
tb(s, 0.90, 3.84, 5.0, 0.4, "Пример (проверено на модели):", size=14, bold=True, color=GREY, font=FONT_B)
ex = [("Авто: 4,0", GREY), ("Урок: «нейрослоп — не выше 2»", PURPLE), ("Следующая работа: 3,5", DGREEN)]
for i, (t, c) in enumerate(ex):
    x = 0.90 + i * 4.0
    tb(s, x, 4.35, 3.7, 0.5, t, size=19, bold=True, color=c, font=FONT_B)
    if i < 2:
        tb(s, x + 3.55, 4.30, 0.4, 0.5, "→", size=22, bold=True, color=GREEN)
tb(s, 0.62, 5.55, 12.0, 0.9,
   "Чем чаще преподаватель корректирует оценки — тем точнее рекомендации ИИ на следующих работах.\n"
   "Одно замечание работает на всех студентов потока, а не на одного.",
   size=15, color=INK, spacing=1.2)
tb(s, 0.62, 6.60, 12.0, 0.4,
   "Урок хранится в БД: task, delta (итог − авто), note (причина) · в промпт попадает до 10 уроков задания + 8 общих",
   size=11.5, color=GREY)

# =========================================================================== #
# 10. Учёт замечаний
# =========================================================================== #
s = slide_base("Видно, учёл ли студент замечания предыдущего этапа", 10)
cards = [
    ("1-я сдача", "3,0", "н/д", "A0 не повторяет три стрелки A-0", LGREY, INK),
    ("Повтор без исправлений", "3,0", "нет", "«Замечание не устранено»", LPURPLE, PURPLE),
    ("Исправленная версия", "5,0", "да", "«Стрелки добавлены»", LGREEN, DGREEN),
]
for i, (t, sc, ad, cm, c, tc) in enumerate(cards):
    x = 0.62 + i * 4.12
    rect(s, x, 1.60, 3.86, 3.05, fill=c)
    tb(s, x + 0.25, 1.78, 3.4, 0.35, t, size=13, color=GREY, font=FONT_B)
    tb(s, x + 0.25, 2.12, 2.0, 1.0, sc, size=46, bold=True, color=tc, font=FONT_XB)
    tb(s, x + 2.15, 2.42, 1.5, 0.5, "учёт: " + ad, size=14, bold=True, color=tc, font=FONT_B)
    tb(s, x + 0.25, 3.30, 3.4, 1.1, cm, size=13, color=INK, spacing=1.1)
    if i < 2:
        tb(s, x + 3.86, 2.85, 0.3, 0.5, "→", size=22, bold=True, color=GREEN)
tb(s, 0.62, 4.95, 12.0, 1.3,
   "В промпт добавляется «предыдущий проверенный этап»: комментарий преподавателя и пробелы прошлой сдачи.\n"
   "Модель возвращает поле previous_review {addressed: да / частично / нет / н.д., comment} —\n"
   "оно показывается в карточке преподавателя.",
   size=14.5, color=INK, spacing=1.2)

# =========================================================================== #
# 11. История улучшений 1
# =========================================================================== #
s = slide_base("История улучшений: этапы 0–2", 11)
stages = [
    ("0 · Анализ вручную", "8 папок Google, 62 студента,\n234 файла, 36 комментариев.\nПарсер drawio/docx/pdf,\nотчёты по каждому студенту.\nВыявлены нейрослоп и разрывы\nсвязности.", LGREY),
    ("1 · MVP-бот", "Telegram, роли (код/телефон),\nSQLite по курсам, автооценка LLM\nс обоснованием, карточка\nпреподавателю, корректировка\nголосом, «уроки» → промпт,\nсводный отчёт.", LGREEN),
    ("2 · Демо и тесты", "Демо-комплект из реальных\nработ (ФИО вымышленные),\n«🧪 Тест оценивания»,\n«переоценить с уроком»,\nавтотесты e2e без сети.", LPURPLE),
]
for i, (t, b, c) in enumerate(stages):
    x = 0.62 + i * 4.12
    rect(s, x, 1.55, 3.86, 4.25, fill=c)
    tb(s, x + 0.25, 1.75, 3.4, 0.5, t, size=20, bold=True, color=INK, font=FONT_B)
    tb(s, x + 0.25, 2.40, 3.4, 3.2, b, size=13, color=INK, spacing=1.16)

# =========================================================================== #
# 12. История улучшений 2
# =========================================================================== #
s = slide_base("История улучшений: этапы 3–6", 12)
stages = [
    ("3 · UX", "Консультант для студентов,\n/role, таблица текстом,\nчтение .archimate/.bpmn,\nголосовые обоснования.", LGREY),
    ("4 · Связность", "works/<ФИО>/<NN — задание>,\n«учёт замечаний предыдущего\nэтапа» (previous_review),\nсценарий «учтено/не учтено»,\nубрана ссылка на Google-папку.", LGREEN),
    ("5 · Управление", "Черновики-предпроверка,\nстатистика консультанта,\nнаследование уроков и образцов\nв новый год, фильтр иллюстраций,\nустойчивый polling, watchdog.", LPURPLE),
    ("6 · Открытость", "GitHub-репозиторий: код,\nдокументация, UML-схемы,\nдемо-комплект и тестовая база\n(без реальных студентов).\nПрезентация ДПО.", LGREY),
]
for i, (t, b, c) in enumerate(stages):
    x = 0.62 + i * 3.12
    rect(s, x, 1.55, 2.92, 4.25, fill=c)
    tb(s, x + 0.20, 1.72, 2.5, 0.45, t, size=16, bold=True, color=INK, font=FONT_B)
    tb(s, x + 0.20, 2.28, 2.55, 3.3, b, size=11.5, color=INK, spacing=1.14)

# =========================================================================== #
# 13. Перспективы
# =========================================================================== #
s = slide_base("Перспективы: масштабирование и устойчивость", 13)
items = [
    ("VPS 24/7", "Linux, systemd/Docker,\nHTTPS-webhook, бэкапы,\nhealthcheck. Бот не зависит\nот включённого ПК.", GREEN),
    ("Мессенджер MAX", "Адаптер канала за общим\nинтерфейсом: Telegram —\nсейчас, MAX — следующий,\nсценарии не меняются.", GREEN),
    ("GigaChat", "Провайдер LLM через\nMODEL_BASE_URL / MODEL_NAME;\nпромпты и JSON-схема —\nбез изменений.", GREEN),
    ("Другие дисциплины", "Задания, критерии и лекции —\nв конфиг курса; шаблоны\nрубрик; один бот на несколько\nпредметов.", PURPLE),
    ("Аналитика", "Дашборд потока: динамика\nоценок, типовые пробелы,\nэффективность «уроков»,\nкто не сдал.", PURPLE),
    ("Интеграции", "Выгрузка ведомости,\nMoodle / e-learning,\n1С:Университет,\nбанк эталонов.", PURPLE),
]
for i, (t, b, c) in enumerate(items):
    r, col = divmod(i, 3)
    x = 0.62 + col * 4.12
    y = 1.55 + r * 2.55
    rect(s, x, y, 3.86, 2.30, fill=LGREEN if c == GREEN else LPURPLE)
    rect(s, x, y, 0.10, 2.30, fill=c, radius=0.03, shape=MSO_SHAPE.RECTANGLE)
    tb(s, x + 0.28, y + 0.16, 3.4, 0.45, t, size=18, bold=True, color=INK, font=FONT_B)
    tb(s, x + 0.28, y + 0.72, 3.4, 1.45, b, size=12.2, color=INK, spacing=1.1)

# =========================================================================== #
# 14. Эффекты
# =========================================================================== #
s = slide_base("Что это даёт программе ДПО", 14)
eff = [("− время преподавателя", "проверка одной работы —\nминуты вместо десятков минут\nна папку и переписку"),
       ("+ обратная связь 24/7", "студент получает разбор\nсразу, черновики — до\nитоговой сдачи"),
       ("Единые критерии", "шкала, рубрика и уроки\nделают оценку прозрачной\nи воспроизводимой"),
       ("Масштабирование", "тот же бот и база знаний —\nдля других дисциплин\nи потоков")]
for i, (t, b) in enumerate(eff):
    x = 0.62 + i * 3.12
    rect(s, x, 1.60, 2.92, 2.55, fill=LGREEN)
    tb(s, x + 0.20, 1.78, 2.55, 0.85, t, size=17, bold=True, color=DGREEN, font=FONT_B, spacing=0.98)
    tb(s, x + 0.20, 2.70, 2.55, 1.3, b, size=12.5, color=INK, spacing=1.1)
rect(s, 0.62, 4.50, 12.1, 1.55, fill=LPURPLE)
tb(s, 0.90, 4.68, 11.6, 1.2,
   "Проверено на реальном курсе: 62 студента · 8 заданий · 234 файла · 36 комментариев преподавателя.\n"
   "Бот работает на этом потоке, а демо-база из репозитория позволяет повторить показ с нуля.",
   size=15, color=INK, spacing=1.2)
tb(s, 0.62, 6.45, 12.0, 0.5, "github.com/alejanro85/archi-org-bot — код, документация, UML-схемы, демо-комплект и тестовая база",
   size=12.5, color=PURPLE, font=FONT_B)

# =========================================================================== #
# 15. Финал
# =========================================================================== #
s = prs.slides.add_slide(BLANK)
rect(s, 0, 0, SW, SH, fill=LPURPLE)
tb(s, 0.9, 2.3, 11.5, 1.4, "СПАСИБО ЗА ВНИМАНИЕ", size=54, bold=True, color=DGREEN, font=FONT_XB, align=PP_ALIGN.LEFT)
tb(s, 0.95, 3.9, 11.5, 0.6, "ИИ-ассистент курса «Архитектура организации» · ДПО · 2026", size=18, color=PURPLE, font=FONT_B)
tb(s, 0.95, 4.7, 11.5, 0.5, "github.com/alejanro85/archi-org-bot", size=16, color=GREY)
rect(s, SW - 0.75, 0.28, 0.40, 0.40, fill=GREEN, shape=MSO_SHAPE.RECTANGLE)
tb(s, SW - 0.75, 0.28, 0.40, 0.40, "П", size=20, bold=True, color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, font=FONT_XB)
tb(s, SW - 0.95, 0.70, 0.80, 0.25, "ПОЛИТЕХ", size=8.5, bold=True, color=INK, align=PP_ALIGN.CENTER, font=FONT_B)
for x, w, c in [(0, 3.3, ORANGE), (3.3, 2.1, PURPLE), (5.4, 1.5, GREY), (6.9, 2.6, DGREEN), (9.5, SW - 9.5, GREEN)]:
    rect(s, x, SH - 0.14, w, 0.14, fill=c, shape=MSO_SHAPE.RECTANGLE)

prs.save(OUT)
print("saved:", OUT, os.path.getsize(OUT) // 1024, "КБ; slides:", len(prs.slides))
