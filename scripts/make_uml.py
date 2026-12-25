# -*- coding: utf-8 -*-
"""Светлые UML-подобные схемы архитектуры (для документации и презентации).
Запуск:  python scripts/make_uml.py   (Python 3.10, matplotlib)
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "docs", "img")
os.makedirs(OUT, exist_ok=True)

GREEN = "#37B34A"
DGREEN = "#244128"
PURPLE = "#724796"
LGREEN = "#EAF6EC"
LPURPLE = "#F1EAF7"
GREY = "#5E636B"
LGREY = "#F3F4F6"
EDGE = "#9AA3AE"
INK = "#1E1E1E"


def canvas(w=16, h=9):
    fig, ax = plt.subplots(figsize=(w, h), dpi=160)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 56)
    ax.axis("off")
    fig.patch.set_facecolor("white")
    return fig, ax


def box(ax, x, y, w, h, title, sub="", fc=LGREY, ec=EDGE, tc=INK, fs=13, sfs=10.5, bold=True,
        rounded=1.2, lw=1.4, tva="center"):
    p = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0.25,rounding_size={rounded}",
                       fc=fc, ec=ec, lw=lw, zorder=2)
    ax.add_patch(p)
    if sub:
        ax.text(x + w / 2, y + h * 0.66, title, ha="center", va="center", fontsize=fs,
                color=tc, fontweight="bold" if bold else "normal", zorder=3)
        ax.text(x + w / 2, y + h * 0.30, sub, ha="center", va="center", fontsize=sfs, color=GREY, zorder=3)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center", fontsize=fs,
                color=tc, fontweight="bold" if bold else "normal", zorder=3)
    return (x, y, w, h)


def arrow(ax, p1, p2, label="", color=DGREEN, ls="-", lw=1.8, rad=0.0, fs=10, lx=0, ly=0, style="-|>"):
    a = FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=16, lw=lw, color=color,
                        linestyle=ls, connectionstyle=f"arc3,rad={rad}", zorder=4)
    ax.add_patch(a)
    if label:
        mx, my = (p1[0] + p2[0]) / 2 + lx, (p1[1] + p2[1]) / 2 + ly
        ax.text(mx, my, label, ha="center", va="center", fontsize=fs, color=color, zorder=5,
                bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.92))


def actor(ax, x, y, name, w=15, h=6.5, fc=LGREEN, ec=GREEN):
    box(ax, x, y, w, h, name, fc=fc, ec=ec, fs=13)
    # условная «фигурка» UML-актора: голова и плечи
    cx = x + w / 2
    ax.add_patch(plt.Circle((cx, y + h + 1.8), 0.9, fc="white", ec=ec, lw=1.6, zorder=3))
    ax.plot([cx, cx], [y + h + 0.9, y + h - 0.6], color=ec, lw=1.6, zorder=3)
    ax.plot([cx - 1.6, cx + 1.6], [y + h - 0.6, y + h - 1.4], color=ec, lw=1.6, zorder=3)


def node(ax, x, y, w, h, title, sub="", fc="white", ec=PURPLE, fs=13.5, sfs=10.5):
    """UML-узел (device/node): объёмная рамка."""
    box(ax, x, y, w, h, "", fc=fc, ec=ec, lw=1.8, rounded=0.6)
    ax.text(x + w / 2, y + h - 3.0, title, ha="center", va="center", fontsize=fs, fontweight="bold", color=INK, zorder=3)
    if sub:
        ax.text(x + w / 2, y + h - 6.0, sub, ha="center", va="center", fontsize=sfs, color=GREY, zorder=3)


def save(fig, name):
    p = os.path.join(OUT, name)
    fig.savefig(p, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", p)


# --------------------------------------------------------------------------- #
# 01. AS IS: работа через Google Диск
# --------------------------------------------------------------------------- #
fig, ax = canvas()
ax.text(50, 53.4, "БЫЛО (AS IS): курс на Google Диске", ha="center", fontsize=19, fontweight="bold", color=INK)
ax.text(50, 50.4, "8 папок заданий · подпапки ФИО · ручная проверка · отчёты ассистента",
        ha="center", fontsize=12, color=GREY)

box(ax, 2, 26, 17, 9, "Студент", "загружает файлы\nзадания N", fc=LGREEN, ec=GREEN)
box(ax, 30, 17, 40, 26, "", "", fc="white", ec=PURPLE, fs=14, lw=1.8)
ax.text(50, 40.3, "Google Диск: 8 папок заданий", ha="center", va="center", fontsize=13.5, fontweight="bold", color=INK, zorder=3)
box(ax, 32, 24, 17, 12, "Папка ФИО", "задание 1 … 8:\ndrawio, docx, xlsx,\npdf, png", fc=LPURPLE, ec=PURPLE, fs=12, sfs=9.5)
box(ax, 51, 24, 17, 12, "КОММЕНТАРИЙ\nПРЕПОДАВАТЕЛЯ.txt", "замечания\nк работе", fc=LPURPLE, ec=PURPLE, fs=10.5, sfs=9.5)
box(ax, 34, 19, 32, 3.2, "работы всех студентов видны всем", fc="white", ec=EDGE, fs=10.5, bold=False)
box(ax, 78, 30, 20, 9, "Преподаватель", "открывает папки,\nсмотрит, пишет\nкомментарий .txt", fc=LGREEN, ec=GREEN)
box(ax, 40, 3, 30, 8.5, "ИИ-ассистент (в чате)", "читает папки → отчёты .md,\nсводный отчёт по заданию", fc=LGREY, ec=GREY)
box(ax, 78, 12, 20, 10, "Ручные действия", "● проверка глазами\n● комментарии .txt\n● без уведомлений", fc="white", ec=EDGE, fs=12, sfs=9.5)

arrow(ax, (19.7, 30), (29.3, 30), "загрузка", lx=0, ly=2.2, fs=10)
arrow(ax, (78, 34), (70.7, 31), "проверка", lx=0, ly=2.2, fs=10)
arrow(ax, (53, 17), (55, 11.8), "чтение", lx=4, ly=0, fs=10)
arrow(ax, (70.7, 7.5), (77.8, 15.0), "отчёт", lx=2.0, ly=-3.0, fs=10)
arrow(ax, (88, 30), (88, 22.3), "", lw=1.5, ls="--")
ax.text(50, 0.4, "Итог: ручной труд, нет автооценки, нет личного кабинета и уведомлений, работы лежат в общей папке",
        ha="center", fontsize=11, color=GREY, style="italic")
save(fig, "uml_01_as_is_google.png")

# --------------------------------------------------------------------------- #
# 02. TO BE: Telegram-бот на локальном ПК
# --------------------------------------------------------------------------- #
fig, ax = canvas()
ax.text(50, 53.4, "СТАЛО (TO BE): Telegram-бот на локальном ПК", ha="center", fontsize=19, fontweight="bold", color=INK)
ax.text(50, 50.4, "@ArchiOrg_bot · Python + SQLite · LLM DeepSeek · long polling",
        ha="center", fontsize=12, color=GREY)

actor(ax, 2, 31, "Студент", w=15)
actor(ax, 2, 12, "Преподаватель", w=15)
node(ax, 26, 8, 46, 40, "Локальный ПК (Windows)", "работает, пока ПК включён", fc="white", ec=PURPLE)
box(ax, 29, 31, 40, 9, "bot.py — @ArchiOrg_bot", "Telegram Bot API (long polling) · роли, меню, сценарии", fc=LGREEN, ec=GREEN, fs=12.5, sfs=9.5)
box(ax, 29, 17, 19, 10, "SQLite", "course.db:\nростер, сдачи,\nуроки, образцы,\nстатистика", fc=LPURPLE, ec=PURPLE, fs=12, sfs=9)
box(ax, 50, 17, 19, 10, "Файлы курса", "works/ФИО/NN\nuploads/ · черновики\nkb + kb_images", fc=LPURPLE, ec=PURPLE, fs=12, sfs=9)
box(ax, 29, 9.8, 40, 5.6, "Автозапуск и watchdog (раз в 10 мин)", fc="white", ec=EDGE, fs=10.5, bold=False)
box(ax, 78, 30, 20, 12, "DeepSeek API", "LLM deepseek-flash:\nавтооценка JSON\n+ Search API", fc=LGREY, ec=GREY, fs=12.5, sfs=9.5)

arrow(ax, (17.5, 35.5), (28.8, 35.5), "кнопки, файлы", lx=-1.5, ly=2.4, fs=9.5)
arrow(ax, (28.8, 33.2), (17.5, 33.2), "оценки, лекции", lx=-1.5, ly=-2.6, fs=9.5)
arrow(ax, (17.3, 16.0), (28.6, 31.6), "карточка · корректировка", lx=2.0, ly=3.0, fs=9.5, rad=-0.12)
arrow(ax, (46, 30.6), (46, 27.5), "", lw=1.6)
arrow(ax, (58, 30.6), (58, 27.5), "", lw=1.6)
arrow(ax, (69.2, 35.5), (77.5, 35.5), "промпт", lx=0, ly=2.2, fs=9.5)
arrow(ax, (77.5, 33.0), (69.2, 33.0), "JSON", lx=0, ly=-2.2, fs=9.5)
ax.text(50, 3.2, "Плюс: автооценка, уроки, консультант, личные уведомления, скрытые от других работы. Минус: зависит от включённого ПК.",
        ha="center", fontsize=10.5, color=GREY, style="italic")
save(fig, "uml_02_now_local_pc.png")

# --------------------------------------------------------------------------- #
# 03. Целевая: VPS 24/7
# --------------------------------------------------------------------------- #
fig, ax = canvas()
ax.text(50, 53.4, "ЦЕЛЬ (TARGET): VPS 24/7 · каналы MAX · GigaChat", ha="center", fontsize=19, fontweight="bold", color=INK)
ax.text(50, 50.4, "бот работает всегда, не зависит от ПК; мессенджер и модель — подключаемые адаптеры",
        ha="center", fontsize=12, color=GREY)

box(ax, 2, 36, 16, 8, "Студент", "Telegram / MAX", fc=LGREEN, ec=GREEN, fs=12.5, sfs=9.5)
box(ax, 2, 24, 16, 8, "Преподаватель", "Telegram / MAX", fc=LGREEN, ec=GREEN, fs=12.5, sfs=9.5)
box(ax, 21, 27, 12, 11, "HTTPS\nwebhook", "TLS · Caddy", fc="white", ec=EDGE, fs=11.5, sfs=9)
node(ax, 37, 6, 42, 40, "VPS (Linux, systemd/Docker)", "работает 24/7", fc="white", ec=PURPLE)
box(ax, 40, 32, 36, 9, "Ядро бота", "сценарии · роли · оценка · уроки", fc=LGREEN, ec=GREEN, fs=12.5, sfs=9.5)
box(ax, 40, 21, 17, 8.5, "БД (SQLite/Postgres)", "сдачи · уроки · ростер", fc=LPURPLE, ec=PURPLE, fs=11.5, sfs=9)
box(ax, 59, 21, 17, 8.5, "Тома (volume)", "works/ · uploads/\nkb_images", fc=LPURPLE, ec=PURPLE, fs=11.5, sfs=9)
box(ax, 40, 13, 17, 6.3, "Бэкапы", "ночной дамп + S3", fc="white", ec=EDGE, fs=11, bold=False)
box(ax, 59, 13, 17, 6.3, "Мониторинг", "логи · healthcheck", fc="white", ec=EDGE, fs=11, bold=False)
box(ax, 40, 8, 36, 4.6, "Адаптеры: Telegram · MAX · VK (позже)", fc="white", ec=EDGE, fs=10.5, bold=False)
box(ax, 83, 30, 15, 12, "GigaChat", "основная LLM\n(или DeepSeek)", fc=LGREY, ec=GREY, fs=12.5, sfs=9)
box(ax, 83, 14, 15, 12, "Search API", "пояснения\nдля консультанта", fc=LGREY, ec=GREY, fs=12.5, sfs=9)

arrow(ax, (18.2, 40), (21, 35.5), "", lw=1.7)
arrow(ax, (18.2, 28), (21, 30), "", lw=1.7)
arrow(ax, (33.2, 32.5), (39.5, 34.5), "", lw=1.7)
arrow(ax, (76.2, 36.5), (82.7, 36.5), "LLM", lx=0, ly=2.0, fs=9.5)
arrow(ax, (76.2, 20), (82.7, 20), "поиск", lx=0, ly=2.0, fs=9.5)
ax.text(50, 2.2, "Переход: тот же код + webhook + адаптер мессенджера (MAX) + провайдер LLM (GigaChat). Данные и уроки переносятся из SQLite.",
        ha="center", fontsize=10.5, color=GREY, style="italic")
save(fig, "uml_03_target_vps.png")

# --------------------------------------------------------------------------- #
# 04. Sequence: оценка работы
# --------------------------------------------------------------------------- #
fig, ax = canvas(16, 9)
ax.text(50, 53.4, "ПОСЛЕДОВАТЕЛЬНОСТЬ: путь работы от загрузки до оценки", ha="center", fontsize=19, fontweight="bold", color=INK)
lanes = [("Студент", 9), ("Бот", 27), ("Хранилище", 46), ("LLM", 65), ("Преподаватель", 87)]
for name, x in lanes:
    box(ax, x - 8, 43.5, 16, 6.2, name, fc=LGREEN if name in ("Студент", "Преподаватель") else LGREY,
        ec=GREEN if name in ("Студент", "Преподаватель") else EDGE, fs=12.5)
    ax.plot([x, x], [5.5, 43.5], color=EDGE, lw=1.0, ls=(0, (4, 4)), zorder=1)


def msg(y, x1, x2, text, color=DGREEN, ls="-"):
    arrow(ax, (x1, y), (x2, y), "", color=color, ls=ls, lw=1.7)
    ax.text((x1 + x2) / 2, y + 1.35, text, ha="center", va="bottom", fontsize=9.6, color=color, zorder=5)


msg(41.5, 9, 27, "1. файлы задания N")
msg(38.5, 27, 46, "2. сохранить сдачу + works/ФИО/NN")
msg(35.5, 27, 27, "")
ax.text(27, 35.0, "3. извлечь текст (drawio / docx / pdf)", ha="left", fontsize=9.6, color=DGREEN, zorder=5)
msg(31.5, 27, 65, "4. промпт: задание + KB + история + замечания + уроки")
msg(28.5, 65, 27, "5. JSON: оценка, обоснование, «учёт замечаний»", color=PURPLE)
msg(25.5, 27, 87, "6. карточка работы + файлы")
msg(22.5, 87, 27, "7. корректировка (текст/голос) → урок", color=PURPLE)
msg(19.5, 27, 46, "8. сохранить урок Δ + причину")
msg(16.5, 27, 9, "9. итоговая оценка + обоснование", color=DGREEN)
msg(13.5, 27, 65, "10. следующая работа → урок уже в промпте", color=GREY, ls="--")
ax.text(50, 4.2, "«Урок» (исправление преподавателя) встраивается в промпт следующих проверок — оценка становится ближе к решению преподавателя",
        ha="center", fontsize=10.5, color=GREY, style="italic")
save(fig, "uml_04_sequence_grading.png")

print("OK")
