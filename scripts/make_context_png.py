# -*- coding: utf-8 -*-
"""Рисует PNG «контекстная диаграмма A-0 + декомпозиция A0» для сценария Зайцевой (v2, чистая вёрстка)."""
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch


def box(ax, x, y, w, h, text, fs=9.5):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.006,rounding_size=0.008",
                                linewidth=1.3, edgecolor="#333333", facecolor="#f2f2f2"))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, fontweight="bold")


def arrow(ax, x1, y1, x2, y2):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>", color="#333333", lw=1.1))


fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(19, 9.5), dpi=130)
for ax in (ax1, ax2):
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")

# ---------------- A-0 ----------------
ax1.set_title("A-0. Контекстная диаграмма", fontsize=14, fontweight="bold", pad=14)
box(ax1, 0.35, 0.42, 0.30, 0.14, "A0\nОказывать стоматологические услуги", fs=10.5)
# входы
ax1.text(0.01, 0.60, "Обращение пациента", ha="left", va="center", fontsize=9);            arrow(ax1, 0.20, 0.60, 0.35, 0.55)
ax1.text(0.01, 0.33, "Медицинские материалы", ha="left", va="center", fontsize=9);       arrow(ax1, 0.21, 0.33, 0.35, 0.45)
# управления
ax1.text(0.33, 0.80, "Лицензии и стандарты", ha="center", fontsize=9);                    arrow(ax1, 0.33, 0.77, 0.40, 0.56)
ax1.text(0.60, 0.80, "Клинические протоколы", ha="center", fontsize=9);                  arrow(ax1, 0.60, 0.77, 0.58, 0.56)
# выходы
arrow(ax1, 0.65, 0.53, 0.80, 0.60); ax1.text(0.81, 0.61, "Вылеченный пациент", ha="left", fontsize=9)
arrow(ax1, 0.65, 0.45, 0.80, 0.34); ax1.text(0.81, 0.33, "Медицинская документация", ha="left", fontsize=9)
# механизмы
for x, t in [(0.20, "Врачи"), (0.36, "Ассистенты"), (0.52, "Стомат. установка"), (0.68, "МИС")]:
    ax1.text(x, 0.13, t, ha="center", fontsize=8.5); arrow(ax1, x, 0.17, x, 0.42)
ax1.text(0.01, 0.02, "Цель: описать процесс для оптимизации · Точка зрения: главный врач", fontsize=8.5, style="italic")

# ---------------- A0 ----------------
ax2.set_title("A0. Декомпозиция (A1 → A2 → A3), те же граничные стрелки", fontsize=14, fontweight="bold", pad=14)
box(ax2, 0.09, 0.44, 0.21, 0.12, "A1\nПринимать пациента", fs=9.5)
box(ax2, 0.40, 0.44, 0.21, 0.12, "A2\nПроводить лечение", fs=9.5)
box(ax2, 0.71, 0.44, 0.21, 0.12, "A3\nОформлять документы", fs=9.5)
arrow(ax2, 0.30, 0.50, 0.40, 0.50); ax2.text(0.35, 0.545, "Пациент", ha="center", fontsize=8)
arrow(ax2, 0.61, 0.50, 0.71, 0.50); ax2.text(0.66, 0.545, "Результат\nлечения", ha="center", fontsize=8)
# входы
ax2.text(0.005, 0.60, "Обращение\nпациента", ha="left", fontsize=8.5); arrow(ax2, 0.085, 0.58, 0.09, 0.54)
ax2.text(0.255, 0.28, "Медицинские\nматериалы", ha="center", fontsize=8.5); arrow(ax2, 0.255, 0.33, 0.40, 0.46)
# управления
ax2.text(0.14, 0.82, "Лицензии и стандарты", ha="center", fontsize=8.5); arrow(ax2, 0.14, 0.79, 0.16, 0.56)
ax2.text(0.52, 0.82, "Клинические протоколы", ha="center", fontsize=8.5); arrow(ax2, 0.52, 0.79, 0.51, 0.56)
# выходы
ax2.text(0.62, 0.80, "Вылеченный пациент", ha="left", fontsize=8.5); arrow(ax2, 0.55, 0.56, 0.66, 0.76)
ax2.text(0.76, 0.24, "Медицинская\nдокументация", ha="center", fontsize=8.5); arrow(ax2, 0.84, 0.44, 0.80, 0.33)
# механизмы
for x, t in [(0.19, "Ассистенты"), (0.46, "Врачи"), (0.60, "Стомат. установка"), (0.81, "МИС")]:
    ax2.text(x, 0.14, t, ha="center", fontsize=8); arrow(ax2, x, 0.18, x, 0.44)
ax2.text(0.01, 0.02, "Блоки названы в несовершенном виде (Принимать / Проводить / Оформлять)", fontsize=8.5, style="italic")

plt.suptitle("Зайцева П.И. · Задание 2. IDEF0: контекстная диаграмма A-0 и декомпозиция A0", fontsize=15.5, fontweight="bold", y=0.975)
plt.tight_layout(rect=(0, 0, 1, 0.94))
out = sys.argv[1] if len(sys.argv) > 1 else "zaytseva_idef0_context_A0.png"
plt.savefig(out, facecolor="white")
print("saved", out)
