# -*- coding: utf-8 -*-
"""调色面板改版的结构示意图：线框 + 标注，只表示结构，大小不按比例。

和写实的预览图（android_tone_panel_mock.py）互补：那张用来看真实观感，这张用来看
「现状 → A → B（收起 / 展开）→ C」每一处改动在哪里。
运行：py -3 schematic.py    输出：devtests/安卓预览/调色面板_97_结构示意.png
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

U = 4                                   # 1 个示意单位 = 4 像素（画完缩一半，等效 2 像素，抗锯齿）
OUT = Path("D:/Software files/photo_watermark/devtests/安卓预览")
REG = "C:/Windows/Fonts/MiSans-Regular.otf"
BOLD = "C:/Windows/Fonts/msyhbd.ttc"

INK = (35, 33, 42)
MUTED = (110, 104, 120)
FAINT = (168, 162, 176)
BORDER = (214, 208, 220)
SURFACE = (250, 249, 246)
CANVAS = (238, 234, 230)
VIEWFINDER = (37, 36, 43)
ACCENT = (83, 69, 186)
WHITE = (255, 255, 255)
SELECTED = (235, 230, 251)
PAPER = (245, 243, 248)
RED = (198, 62, 52)

W, H = 300, 600                         # 示意里的手机尺寸（单位）
HEADER, DOCK = 40, 44
TABS = ["预设", "光线", "颜色", "曲线", "效果"]
SLIDERS = [("曝光", "+0.25", .56), ("对比度", "+15", .58), ("高光", "−20", .40), ("阴影", "+10", .55),
           ("白色色阶", "0", .50), ("黑色色阶", "−5", .48), ("亮度", "+5", .52)]
PANEL = {"now": 90, "a": 140, "bmin": 110, "bmax": 240}


def font(size, bold=False):
    return ImageFont.truetype(BOLD if bold else REG, int(size * U))


def text(d, s, size, fill, x, y, anchor="lm", bold=False):
    d.text((x * U, y * U), s, font=font(size, bold), fill=fill, anchor=anchor)


def width(d, s, size, bold=False):
    return d.textlength(s, font=font(size, bold)) / U


def box(d, x0, y0, x1, y1, r=0, fill=None, outline=None, w=0):
    d.rounded_rectangle((x0 * U, y0 * U, x1 * U, y1 * U), radius=r * U, fill=fill, outline=outline,
                        width=max(1, int(w * U)) if w else 0)


def dot(d, cx, cy, r, fill=None, outline=None, w=0):
    d.ellipse(((cx - r) * U, (cy - r) * U, (cx + r) * U, (cy + r) * U), fill=fill, outline=outline,
              width=max(1, int(w * U)) if w else 0)


def line(d, pts, fill, w):
    d.line([(x * U, y * U) for x, y in pts], fill=fill, width=max(1, int(w * U)))


def marker(d, n, x, y):
    """带圈数字标注，图下方有对应说明。"""
    dot(d, x, y, 10, ACCENT)
    text(d, str(n), 14, WHITE, x, y + .5, anchor="mm", bold=True)


def slider(d, x, y, w, label, value, frac):
    text(d, label, 16, INK, x, y + 8)
    text(d, value, 15, MUTED, x + w, y + 8, anchor="rm")
    ty = y + 23
    box(d, x, ty - 2, x + w, ty + 2, r=2, fill=BORDER)
    tx = x + w * frac
    box(d, x, ty - 2, tx, ty + 2, r=2, fill=ACCENT)
    dot(d, x + w / 2, ty, 1.7, FAINT)            # 0 位
    dot(d, tx, ty, 6.5, ACCENT, WHITE, 1.5)


def tab_row(d, selected, chevron=None):
    x = 25
    for t in TABS:
        on = t == selected
        text(d, t, 17, INK if on else MUTED, x, 15)
        if on:
            box(d, x - 1, 27, x + width(d, t, 17) + 1, 29.5, r=1, fill=ACCENT)
        x += width(d, t, 17) + 14
    if chevron:
        box(d, 276, 4, 298, 26, r=11, fill=SURFACE, outline=BORDER, w=1)
        if chevron == "up":
            line(d, [(282, 17), (287, 11.5), (292, 17)], INK, 2)
        else:
            line(d, [(282, 13), (287, 18.5), (292, 13)], INK, 2)
    line(d, [(0, 30.5), (W, 30.5)], BORDER, 1)


def photo(d, y0, y1):
    """取景器 + 3:2 的照片。四个方案里照片本身的大小完全一样，变的是深色留白。"""
    box(d, 10, y0, W - 10, y1, r=14, fill=VIEWFINDER)
    ph, top_y = 186, (y0 + y1) / 2 - 93
    for i in range(ph):
        t = i / (ph - 1)
        c = tuple(int(a + (b - a) * t) for a, b in zip((122, 180, 228), (56, 112, 98)))
        line(d, [(10, top_y + i), (W - 10, top_y + i)], c, 1)
    text(d, "照片", 20, WHITE, W / 2, top_y + 93 - 30, anchor="mm", bold=True)


def panel(kind):
    """工具面板。返回 (图像, 面板高度)。超出面板底部的内容画了但会被裁掉，表示可以滚动。"""
    p = PANEL.get(kind, H - DOCK - 318)     # c 没有固定高度：填满照片区和底部一栏之间
    lay = Image.new("RGB", (W * U, p * U), SURFACE)
    d = ImageDraw.Draw(lay)
    if kind == "now":
        # 现状：整块面板是一个滚动区，这里画的是向下滚过之后的样子
        x = 14
        for i, c in enumerate(["原色", "暖色", "冷色", "黑白", "柔和"]):
            cw = width(d, c, 16) + 16
            box(d, x, -8, x + cw, 28, r=13, fill=SELECTED if i == 0 else CANVAS,
                outline=ACCENT if i == 0 else BORDER, w=1)
            text(d, c, 16, ACCENT if i == 0 else INK, x + cw / 2, 10, anchor="mm")
            x += cw + 5
        slider(d, 14, 34, W - 28, "色调强度", "70%", .7)
        box(d, 14, 74, W - 14, 122, r=14, outline=BORDER, w=1)
        text(d, "重置调色", 16, ACCENT, W / 2, 96, anchor="mm")
    else:
        tab_row(d, "预设" if kind == "bmin" else "光线",
                chevron="up" if kind == "bmin" else "down" if kind == "bmax" else None)
        if kind != "c":
            marker(d, 1, 11, 15)
        y = 38
        if kind == "bmin":
            x = 14
            for i, c in enumerate(["原色", "暖色", "冷色", "黑白", "柔和"]):
                cw = width(d, c, 16) + 16
                box(d, x, y, x + cw, y + 34, r=15, fill=SELECTED if i == 0 else CANVAS,
                    outline=ACCENT if i == 0 else BORDER, w=1)
                text(d, c, 16, ACCENT if i == 0 else INK, x + cw / 2, y + 17.5, anchor="mm")
                x += cw + 5
            slider(d, 14, y + 42, W - 28, "色调强度", "70%", .7)
            marker(d, 3, 264, 15)
        else:
            for i, s in enumerate(SLIDERS):
                slider(d, 14, y + i * 34, W - 28, *s)
    return lay, p


def phone(kind):
    im = Image.new("RGB", (W * U, H * U), SURFACE)
    d = ImageDraw.Draw(im)
    if kind == "c":
        line(d, [(22, 12), (15, 20), (22, 28)], INK, 2.2)           # 返回箭头
        text(d, "调色", 18, INK, W / 2, 20, anchor="mm", bold=True)
        box(d, 238, 6, 290, 34, r=12, outline=BORDER, w=1)
        text(d, "重置", 16, ACCENT, 264, 20.5, anchor="mm")
        marker(d, 5, 42, 20)
        photo(d, 46, 318)
        lay, p = panel("c")
        im.paste(lay, (0, 318 * U))
        marker(d, 2, W - 14, 556 - 12)
        line(d, [(0, 556), (W, 556)], BORDER, 1)
        box(d, 12, 564, 126, 592, r=12, outline=BORDER, w=1)
        text(d, "按住看原图", 15, ACCENT, 69, 578.5, anchor="mm")
        box(d, 174, 564, 288, 592, r=12, outline=BORDER, w=1)
        text(d, "重置调色", 15, ACCENT, 231, 578.5, anchor="mm")
        return im.resize((W * 2, H * 2), Image.LANCZOS)

    expanded = kind == "bmax"
    text(d, "水印", 17, ACCENT, 34, 20, anchor="mm")
    text(d, "拼图", 17, MUTED, 88, 20, anchor="mm")
    box(d, 238, 6, 290, 34, r=14, fill=ACCENT)
    text(d, "保存", 16, WHITE, 264, 20.5, anchor="mm")

    rows_h = 0 if expanded else 3 * 24 + 2 * 2 + 4
    photo_h = H - HEADER - DOCK - 4 - 4 - PANEL[kind] - rows_h
    photo(d, HEADER + 4, HEADER + 4 + photo_h)
    y = HEADER + 4 + photo_h + 4
    if expanded:
        marker(d, 4, W - 22, y - 12)
    else:
        for label in ["缩略图条", "文件名 · 详情 · 原图", "导出状态 · 分享"]:
            box(d, 10, y, W - 10, y + 24, r=8, fill=CANVAS)
            text(d, label, 15, MUTED, W / 2, y + 12.5, anchor="mm")
            y += 26
    top = H - DOCK - PANEL[kind]
    lay, p = panel(kind)
    im.paste(lay, (0, top * U))
    if kind == "now":
        line(d, [(0, top + .5), (W, top + .5)], RED, 1.5)
    if kind in ("a", "bmax"):
        marker(d, 2, W - 14, H - DOCK - 12)
    line(d, [(0, H - DOCK + .5), (W, H - DOCK + .5)], BORDER, 1)
    for label, x in [("样式", 46), ("文字", 126), ("调色", 196), ("设置", 266)]:
        text(d, label, 17, ACCENT if label == "调色" else MUTED, x, H - 22, anchor="mm",
             bold=label == "调色")
    return im.resize((W * 2, H * 2), Image.LANCZOS)


TITLES = {
    "now": ("现状", "面板 144dp · 一滚动分类行就被卷走", RED),
    "a": ("A · 钉住分类", "分类行固定在顶部，面板 232dp", MUTED),
    "bmin": ("B · 收起（平时）", "分类行固定，面板 176dp", MUTED),
    "bmax": ("B · 展开（点箭头或上拉）", "面板 400dp，一屏 6 条半滑杆", MUTED),
    "c": ("C · 全屏调色页", "点「调色」进入独立整页", MUTED),
}
LEGEND = [
    (1, ["分类行固定在面板顶部、带下划线，", "不随内容滚动（A、B 都有）"]),
    (2, ["滑杆区可以上下滚动，", "点右边的数值就把这一条复位"]),
    (3, ["B 点右上角的箭头或上拉就展开，", "再往下拉收起"]),
    (4, ["B 展开时隐去缩略图条、文件名行、", "导出状态行，照片本身的大小不变"]),
    (5, ["C 是独立整页，", "左上角返回编辑页"]),
    (None, ["线框只表示结构，位置和大小不按比例；", "3:2 横构图的照片在四个方案里", "都和现在一样大，变的只是深色留白。"]),
]
ROWS = [["now", "a", "bmin"], ["bmax", "c"]]


def ptext(d, s, size, fill, x, y, anchor="lm", bold=False):
    """整图上的文字：坐标和字号都是像素。"""
    d.text((x, y), s, font=ImageFont.truetype(BOLD if bold else REG, size), fill=fill, anchor=anchor)


def pmarker(d, n, x, y, r=19):
    d.ellipse((x - r, y - r, x + r, y + r), fill=ACCENT)
    ptext(d, str(n), 25, WHITE, x, y + 1, anchor="mm", bold=True)


def main():
    pw, ph = W * 2, H * 2
    gap, margin, cols = 44, 44, 3
    header_h, row_gap, title_h = 190, 60, 116
    cell = pw + gap
    sheet_w = margin * 2 + cols * pw + (cols - 1) * gap
    rows_y = [header_h + r * (title_h + ph + row_gap) for r in range(len(ROWS))]
    sheet_h = rows_y[-1] + title_h + ph + margin
    sheet = Image.new("RGB", (sheet_w, sheet_h), PAPER)
    d = ImageDraw.Draw(sheet)
    ptext(d, "调色面板改版 · 结构示意图", 54, INK, margin, margin + 24, bold=True)
    ptext(d, "第一行：现状 → A → B 收起；第二行：B 展开 → C。红字是现状的问题，带圈数字见右下角的说明框。",
          32, MUTED, margin, margin + 96)
    for r, row in enumerate(ROWS):
        for c, k in enumerate(row):
            x0 = margin + c * cell
            y0 = rows_y[r]
            name, sub, color = TITLES[k]
            ptext(d, name, 40, INK, x0 + 4, y0 + 26, bold=True)
            ptext(d, sub, 30, color, x0 + 4, y0 + 76)
            sheet.paste(phone(k), (x0, y0 + title_h))
            d.rectangle((x0 - 2, y0 + title_h - 2, x0 + pw + 1, y0 + title_h + ph + 1), outline=BORDER, width=3)
    # 说明框：占第二行第三格
    x0 = margin + 2 * cell
    y0 = rows_y[1] + title_h
    d.rounded_rectangle((x0, y0, x0 + pw, y0 + ph), radius=24, fill=WHITE, outline=BORDER, width=3)
    ptext(d, "说明", 40, INK, x0 + 36, y0 + 60, bold=True)
    y = y0 + 140
    for n, lines in LEGEND:
        if n:
            pmarker(d, n, x0 + 56, y + 18)
        for i, ln in enumerate(lines):
            ptext(d, ln, 32, MUTED if n is None else INK, x0 + (96 if n else 36), y + 18 + i * 46)
        y += 46 * len(lines) + (34 if n else 16)
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / "调色面板_97_结构示意.png"
    sheet.save(out)
    print("已生成", out, sheet.size)


if __name__ == "__main__":
    main()
