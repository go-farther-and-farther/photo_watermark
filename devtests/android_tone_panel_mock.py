# -*- coding: utf-8 -*-
"""编辑页 · 调色面板改版示意图生成脚本。

按用户手机真实分辨率 1260×2800（360×800dp，密度 3.5）合成，
界面元素按 MainActivity.java 里的 dp 数值和颜色常量绘制。
这是示意图，不是真机截图——每张图状态栏左侧都有标注。

运行：py -3 devtests/android_tone_panel_mock.py
输出：devtests/安卓预览/调色面板_*.png
    9 张 1260×2800 方案图：00/00b 现状、01 方案A、02–05 方案B（收起/展开×3）、
    06/07 方案C 全屏调色页；
  + 调色面板_98_关键对比.png（5 张关键图一行排开）和 _99_总览.png（3×3）两张拼图。
内部按 2×（2520×5600）绘制，LANCZOS 缩到 1260×2800 保证圆角和文字平滑。
"""

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

# ---------------------------------------------------------------- 基本常量
DPI = 3.5                 # 用户手机密度
SS = 2                    # 2× 超采样
P = DPI * SS              # 1dp = 7px（超采样画布上）
W_DP, H_DP = 360, 800     # 逻辑分辨率
W_PX, H_PX = 2520, 5600   # 超采样画布
OUT_PX = (1260, 2800)     # 最终输出

OUT_DIR = Path(r"D:\Software files\photo_watermark\devtests\安卓预览")
PHOTO_DIR = Path(r"C:\Users\LQL\Pictures\raw\G100_101")   # 只读，不改动任何文件

FONT_REG = r"C:\Windows\Fonts\MiSans-Regular.otf"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"

# ---- 颜色（MainActivity.java 85–94 行） ----
INK = (35, 33, 42)          # 0xff23212a
MUTED = (101, 95, 112)      # 0xff655f70
BORDER = (226, 221, 231)    # 0xffe2dde7
SURFACE = (250, 249, 246)   # 0xfffaf9f6
CANVAS = (238, 234, 230)    # 0xffeeeae6
VIEWFINDER = (37, 36, 43)   # 0xff25242b
ON_VF = (233, 229, 238)     # 0xffe9e5ee
ACCENT = (83, 69, 186)      # 0xff5345ba
SELECTED = (235, 230, 251)  # 0xffebe6fb
WHITE = (255, 255, 255)
GRAY_DOT = (130, 125, 138)  # 双极滑杆 0 位小点的深灰

# ---- 布局常量（dp，全部集中在顶部方便按用户意见调整后重出） ----
STATUS_H = 31        # 系统状态栏（示意）
HEADER_H = 54        # 顶栏
VF_MARGIN = 3        # 取景器上边距
THUMB_H = 50         # 缩略图条
THUMB_GAP = 4        # 缩略图条上边距
NAV_H = 48           # 导航行（文件名 + 详情/原图）
RESULT_H = 48        # 结果行（导出状态 + 分享）
DIVIDER_GAP = 5      # 分隔线与上方内容的间距
DIVIDER_H = 1
DOCK_H = 56          # 底部工具栏

PANEL_CURRENT = 144  # 现状：工具面板高度（EditorTool.panelHeight 上限）
PANEL_A = 232        # 方案A：钉住分类 + 固定加高
PANEL_B_MIN = 176    # 方案B：收起态
PANEL_B_MAX = 400    # 方案B：展开态
TAB_H = 40           # 新分类标签行高度
TAB_H_C = 44         # 方案C 独立页的标签行高度
SLIDER_ROW = 52      # 滑杆行高度：标签行 18 + 轨道行 34（400dp 面板放得下 6 行加多半行）
SEG_H = 32           # 分段控件高度
C_HEADER_H = 52      # 方案C 顶栏
C_PHOTO_H = 284      # 方案C 照片区（3:2 照片宽 336dp 时高 224dp，放得下；再高滑杆区就少一行）
C_BOTTOM_H = 48      # 方案C 底部一行

# 滚动偏移：现状图把调色面板内容向下滚 73dp
# （144dp 视口里：分类行 11..59 完全滚出视口，预设行 67..115 顶部被裁 6dp 但文字可认，
#   色调强度文字 119..138 + 滑杆行 138..186 完整可见，重置调色 188..236 只露上半截）
CURRENT_SCROLL = 73

TABS = ["预设", "光线", "颜色", "曲线", "效果"]        # 新分类
GROUPS = ["预设", "光线", "色彩", "橙红", "绿叶", "蓝天"]  # 现状分类（代码 897 行）
PRESETS = ["原色", "暖色", "冷色", "黑白", "柔和", "鲜艳", "人像柔调"]

MIX_COLORS = [(229, 72, 77), (240, 140, 58), (232, 197, 71), (98, 184, 92),
              (63, 191, 176), (74, 127, 224), (154, 92, 208), (214, 79, 166)]
# 颜色分级三段色块（示意：阴影偏青、中间调中性、高光偏暖）
RANGE_SWATCHES = [(46, 127, 163), (168, 162, 154), (232, 200, 122)]


def bip(v):
    """双极滑杆位置：值域 ±100 → 0..1。"""
    return (v + 100) / 200


# 光线分类滑杆（标签, 数值文本, 位置 0..1）
LIGHT_SLIDERS = [
    ("曝光", "+0.25", (0.25 + 2) / 4),   # 曝光值域 ±2EV
    ("对比度", "+15", bip(15)),
    ("高光", "−20", bip(-20)),
    ("阴影", "+10", bip(10)),
    ("白色色阶", "0", bip(0)),
    ("黑色色阶", "−5", bip(-5)),
    ("亮度", "+5", bip(5)),
]

# 取景器主图：海 + 人 + 天（肤色 / 蓝天都有，适合演示调色）
MAIN_PHOTO = PHOTO_DIR / "P1092860.JPG"
# 缩略图条：同批其它照片，第一格 = 当前照片（选中态）
THUMB_PHOTOS = ["P1092860", "P1092845", "P1092940", "P1093147", "P1093010", "P1093330"]


def layout_docked(panel_h):
    """带缩略图条/导航行/结果行的页面，返回各区块 y 坐标（dp）。"""
    vf_h = H_DP - (STATUS_H + HEADER_H + VF_MARGIN + THUMB_GAP + THUMB_H
                   + NAV_H + RESULT_H + DIVIDER_GAP + DIVIDER_H + panel_h + DOCK_H)
    top = STATUS_H + HEADER_H
    vf_y = top + VF_MARGIN
    y = vf_y + vf_h
    return {
        "vf_y": vf_y, "vf_h": vf_h,
        "thumb_y": y + THUMB_GAP,
        "nav_y": y + THUMB_GAP + THUMB_H,
        "result_y": y + THUMB_GAP + THUMB_H + NAV_H,
        "divider_y": y + THUMB_GAP + THUMB_H + NAV_H + RESULT_H + DIVIDER_GAP,
        "panel_y": y + THUMB_GAP + THUMB_H + NAV_H + RESULT_H + DIVIDER_GAP + DIVIDER_H,
    }


def layout_expanded(panel_h):
    """方案B 展开态：隐藏缩略图条/导航行/结果行。"""
    vf_h = H_DP - (STATUS_H + HEADER_H + VF_MARGIN + DIVIDER_GAP + DIVIDER_H
                   + panel_h + DOCK_H)
    vf_y = STATUS_H + HEADER_H + VF_MARGIN
    return {
        "vf_y": vf_y, "vf_h": vf_h,
        "divider_y": vf_y + vf_h + DIVIDER_GAP,
        "panel_y": vf_y + vf_h + DIVIDER_GAP + DIVIDER_H,
    }


# ---------------------------------------------------------------- 照片素材
_photo_cache = {}


def load_photo(path, max_px):
    """读照片：按 EXIF 转正 → 缩到 max_px 内。只读，不动原文件。"""
    path = Path(path)
    if not path.is_absolute():
        path = PHOTO_DIR / path
    key = (str(path), max_px)
    if key not in _photo_cache:
        im = Image.open(path)
        im = ImageOps.exif_transpose(im)
        im.draft("RGB", (im.width // 4, im.height // 4))
        im.thumbnail((max_px, max_px), Image.LANCZOS)
        _photo_cache[key] = im.convert("RGB")
    return _photo_cache[key]


def fit_contain(im, box_w, box_h):
    """等比缩放到恰好放进 box（对应 ImageView FIT_CENTER）。"""
    scale = min(box_w / im.width, box_h / im.height)
    return im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))),
                     Image.LANCZOS)


def center_crop(im, w, h):
    """居中裁到 w×h（对应 CENTER_CROP，用于缩略图）。"""
    scale = max(w / im.width, h / im.height)
    im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))),
                   Image.LANCZOS)
    x = (im.width - w) // 2
    y = (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def rounded_photo(im, radius_px):
    """给照片加圆角（透明背景）。"""
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1),
                                           radius=radius_px, fill=255)
    out = Image.new("RGBA", im.size)
    out.paste(im, (0, 0), mask)
    return out


# ---------------------------------------------------------------- 绘图小工具
_fonts = {}


def font(sp, bold=False):
    key = (round(sp * P), bold)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(FONT_BOLD if bold else FONT_REG, key[0])
    return _fonts[key]


def dpx(v):
    return int(round(v * P))


def T(d, s, sp, color, xy, anchor="lm", bold=False):
    d.text((dpx(xy[0]), dpx(xy[1])), s, font=font(sp, bold), fill=color, anchor=anchor)


def TW(s, sp, bold=False):
    return font(sp, bold).getlength(s) / P


def rrect(d, x0, y0, x1, y1, r, fill=None, outline=None, width=1):
    d.rounded_rectangle((dpx(x0), dpx(y0), dpx(x1), dpx(y1)), radius=dpx(r),
                        fill=fill, outline=outline, width=dpx(width))


def circle(d, cx, cy, r, fill=None, outline=None, width=1):
    d.ellipse((dpx(cx - r), dpx(cy - r), dpx(cx + r), dpx(cy + r)),
              fill=fill, outline=outline, width=dpx(width))


def line(d, pts, color, width_dp):
    pp = [(dpx(x), dpx(y)) for x, y in pts]
    d.line(pp, fill=color, width=dpx(width_dp),
           joint="curve" if len(pp) > 2 else None)
    r = dpx(width_dp) / 2          # PIL 线段没有圆端点，补小圆
    for x, y in (pp[0], pp[-1]):
        d.ellipse((x - r, y - r, x + r, y + r), fill=color)


def new_canvas():
    im = Image.new("RGB", (W_PX, H_PX), SURFACE)
    return im, ImageDraw.Draw(im)


def clip_layer(w_dp, h_dp, bg=SURFACE):
    """建一块面板大小的裁剪图层，画完 paste 回主画布实现内容裁切。"""
    im = Image.new("RGB", (dpx(w_dp), dpx(h_dp)), bg)
    return im, ImageDraw.Draw(im)


def finish(im, name):
    path = OUT_DIR / f"调色面板_{name}.png"
    im.resize(OUT_PX, Image.LANCZOS).save(path)
    print("已生成", path)


# ---------------------------------------------------------------- 通用控件
def chip(d, x, y, w, h, label, sp=14, selected=False, outlined=True):
    """胶囊按钮。outlined=True 对应 chipBackground(13,true)（分类/预设胶囊：
    CANVAS 底 + BORDER 描边，选中 SELECTED 底 + ACCENT 描边和文字）；
    outlined=False 对应 chipButton（详情/原图等：普通态无可见描边）。"""
    if selected:
        rrect(d, x, y, x + w, y + h, 13, fill=SELECTED,
              outline=ACCENT if outlined else SELECTED, width=1)
        fg = ACCENT
    else:
        rrect(d, x, y, x + w, y + h, 13, fill=CANVAS if outlined else SURFACE,
              outline=BORDER if outlined else SURFACE, width=1)
        fg = INK
    T(d, label, sp, fg, (x + w / 2, y + h / 2 + 0.5), anchor="mm", bold=True)


def primary_button(d, x, y, w, h, label, sp=14):
    """主按钮（保存）：ACCENT 底白字圆角 22。"""
    rrect(d, x, y, x + w, y + h, 22, fill=ACCENT)
    T(d, label, sp, WHITE, (x + w / 2, y + h / 2 + 0.5), anchor="mm", bold=True)


def secondary_button(d, x, y, w, h, label, sp=14):
    """次按钮（分享/重置调色等）：SURFACE 底 + BORDER 描边，ACCENT 字。"""
    rrect(d, x, y, x + w, y + h, 12, fill=SURFACE, outline=BORDER, width=1)
    T(d, label, sp, ACCENT, (x + w / 2, y + h / 2 + 0.5), anchor="mm", bold=True)


def status_bar(d, tag):
    """状态栏：左侧示意图标注，右侧时间/信号/电量示意。"""
    T(d, tag, 10, MUTED, (10, 16), anchor="lm")
    T(d, "12:30", 12, INK, (292, 16), anchor="rm")
    for i in range(4):                       # 信号四格柱
        h = 3 + i * 2.2
        x = 303 + i * 4.2
        d.rectangle((dpx(x), dpx(21.5 - h), dpx(x + 2.6), dpx(21.5)), fill=INK)
    rrect(d, 325, 11.5, 340, 20.5, 2.5, outline=INK, width=1.2)   # 电量
    d.rectangle((dpx(341), dpx(14), dpx(343), dpx(18)), fill=INK)
    d.rectangle((dpx(327), dpx(13.5), dpx(335), dpx(18.5)), fill=INK)


def header(d, y):
    """顶栏：水印|拼图 单选组（156×44） + 保存（68×48）。单张模式不显示撤销。"""
    rrect(d, 12, y + 3, 90, y + 47, 16, fill=SELECTED)     # 选中：SELECTED 底
    T(d, "水印", 13, ACCENT, (51, y + 25.5), anchor="mm")
    rrect(d, 90, y + 3, 168, y + 47, 16, fill=SURFACE)     # 未选中：SURFACE 底
    T(d, "拼图", 13, MUTED, (129, y + 25.5), anchor="mm")
    primary_button(d, 280, y + 3, 68, 48, "保存")


def viewfinder(im, d, x, y, w, h, photo, watermark=True):
    """取景器：圆角 18 VIEWFINDER 底，照片内缩 8dp 等比居中、圆角裁切。"""
    rrect(d, x, y, x + w, y + h, 18, fill=VIEWFINDER)
    inset = 8
    box_w, box_h = w - inset * 2, h - inset * 2
    ph = fit_contain(photo, dpx(box_w), dpx(box_h))
    masked = rounded_photo(ph, dpx(10))
    px = dpx(x + inset) + (dpx(box_w) - ph.width) // 2
    py = dpx(y + inset) + (dpx(box_h) - ph.height) // 2
    im.paste(masked, (px, py), masked)
    if watermark:   # 照片左下角一条淡色水印文字，模拟带水印的成品预览
        # 锚定照片矩形（不是取景器内框）：照片没铺满时也不会飘到黑边上
        wx = (px + dpx(9)) / P
        wy = (py + ph.height - dpx(9)) / P
        T(d, "2026-12-02 · LQL", 9, (30, 30, 40), (wx + 0.7, wy + 0.7), anchor="ls")
        T(d, "2026-12-02 · LQL", 9, (235, 233, 240), (wx, wy), anchor="ls")


def thumb_strip(im, d, y):
    """缩略图条 50dp：tile 52×48（内缩 3dp、圆角 9、间距 6）+ 加号按钮。"""
    x = 12
    for i, name in enumerate(THUMB_PHOTOS):
        sel = i == 0
        if sel:
            rrect(d, x, y + 1, x + 52, y + 49, 9, fill=ACCENT)
        else:
            rrect(d, x, y + 1, x + 52, y + 49, 9, fill=CANVAS, outline=BORDER, width=1)
        tile = rounded_photo(center_crop(load_photo(name + ".JPG", 320),
                                         dpx(42), dpx(42)), dpx(6))
        im.paste(tile, (dpx(x + 5), dpx(y + 6)), tile)
        x += 58
    chip(d, x, y + 1, 48, 48, "＋", 24, outlined=False)


def nav_row(d, y):
    """导航行：文件名 + 详情/原图（48×48 胶囊）。"""
    T(d, "P1092860.JPG", 12, MUTED, (20, y + 24), anchor="lm")
    chip(d, 252, y, 48, 48, "详情", 12, outlined=False)
    chip(d, 300, y, 48, 48, "原图", 12, outlined=False)


def result_row(d, y):
    """结果行：导出状态文字 + 分享按钮（失败明细仅失败时出现，此处不画）。"""
    T(d, "已导出 6 张 · 12.4 秒", 12, MUTED, (16, y + 24), anchor="lm")
    secondary_button(d, 296, y, 52, 48, "分享", 14)


def divider(d, y):
    d.rectangle((0, dpx(y), dpx(W_DP), dpx(y + DIVIDER_H)), fill=BORDER)


# ---- 底部工具栏图标（按 EditorGlyph 的 24 单位线稿绘制） ----
def glyph(d, name, cx, cy, color):
    u = dpx(22) / 24.0
    x0, y0 = dpx(cx) - 11 * u, dpx(cy) - 11 * u
    w = max(1, int(round(1.6 * u)))

    def pt(x, y):
        return (x0 + x * u, y0 + y * u)

    segs = []

    def L(x1, y1, x2, y2):
        segs.append((pt(x1, y1), pt(x2, y2)))

    if name == "STYLE":
        d.rounded_rectangle((*pt(3, 3), *pt(21, 21)), radius=int(3 * u),
                            outline=color, width=w)
        L(3, 15, 21, 15)
        L(8, 18, 16, 18)
    elif name == "TEXT":
        L(4, 5, 20, 5)
        L(12, 5, 12, 20)
        L(8, 20, 16, 20)
    elif name == "FILTER":
        L(4, 6, 20, 6)
        L(4, 12, 20, 12)
        L(4, 18, 20, 18)
        L(8, 4, 8, 8)
        L(15, 10, 15, 14)
        L(10, 16, 10, 20)
    elif name == "EXPORT":   # 设置：双圆 + 8 齿
        for r in (6.5, 2.5):
            d.ellipse((x0 + (12 - r) * u, y0 + (12 - r) * u,
                       x0 + (12 + r) * u, y0 + (12 + r) * u), outline=color, width=w)
        for k in range(8):
            a = math.radians(k * 45)
            L(12 + 6.5 * math.sin(a), 12 - 6.5 * math.cos(a),
              12 + 9.5 * math.sin(a), 12 - 9.5 * math.cos(a))
    for a, b in segs:
        d.line((a, b), fill=color, width=w)
        r = w / 2
        for p in (a, b):
            d.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=color)


def dock_bar(d, y, selected="FILTER"):
    """底部工具栏 56dp：样式 · 文字 · 调色 ｜ 设置（调色为选中态）。"""
    tools = [("STYLE", "样式"), ("TEXT", "文字"), ("FILTER", "调色")]
    each = (W_DP - 12 - 56) / 3          # dock 左右 padding 6，右侧设置按钮 56
    for i, (g, label) in enumerate(tools):
        cx = 6 + each * i + each / 2
        c = ACCENT if g == selected else MUTED
        glyph(d, g, cx, y + 15, c)
        T(d, label, 12, c, (cx, y + 37), anchor="mm")
    cx = W_DP - 6 - 28
    glyph(d, "EXPORT", cx, y + 15, MUTED)
    T(d, "设置", 12, MUTED, (cx, y + 37), anchor="mm")


# ---- 新元素 -----------------------------------------------------------
def tab_row(d, y, sel, h=TAB_H, with_divider=True, expand=None, reset=False,
            spacing=28):
    """下划线式分类标签行：15sp、间距 spacing、内容从左 16dp 起；
    选中 INK + 2dp ACCENT 下划线（宽 = 文字 + 8）；未选中 MUTED。
    expand='up'/'down'：行右端画 28×28 圆形展开/收起按钮；
    reset：右端再放「重置」文字按钮（14sp MUTED，无底色无边框，点击区 40×40，
    文字距圆按钮 12dp；没有圆按钮时贴右内边距 16）。
    右端有固定按钮时标签间距收窄到 24，避免最后一个标签与「重置」文字重叠。"""
    x = 16.0
    for i, t in enumerate(TABS):
        tw = TW(t, 15)
        sel_i = i == sel
        T(d, t, 15, INK if sel_i else MUTED, (x, y + (h - 2) / 2), anchor="lm")
        if sel_i:
            uy = y + h - 3
            d.rectangle((dpx(x - 4), dpx(uy), dpx(x + tw + 4), dpx(uy + 2)), fill=ACCENT)
        x += tw + spacing
    if reset:
        tx = W_DP - 16 - 28 - 12 if expand else W_DP - 16   # 文字右缘位置
        T(d, "重置", 14, MUTED, (tx, y + (h - 2) / 2), anchor="rm")
    if expand:
        cx, cy = W_DP - 16 - 14, y + h / 2
        circle(d, cx, cy, 14, fill=SURFACE, outline=BORDER, width=1)
        if expand == "up":
            line(d, [(cx - 5, cy + 2), (cx, cy - 3), (cx + 5, cy + 2)], INK, 1.8)
        else:
            line(d, [(cx - 5, cy - 2), (cx, cy + 3), (cx + 5, cy - 2)], INK, 1.8)
    if with_divider:
        d.rectangle((0, dpx(y + h), dpx(W_DP), dpx(y + h + 1)), fill=BORDER)


def drag_handle(d, panel_y):
    """面板顶部正中 32×4 圆角短横条（可拖动提示）。"""
    rrect(d, (W_DP - 32) / 2, panel_y + 4, (W_DP + 32) / 2, panel_y + 8, 2, fill=BORDER)


def seg_control(d, x, y, w, items, sel, swatches=None):
    """分段控件：高 32，CANVAS 底圆角 16；选中段 SURFACE + BORDER 描边 + INK 字。"""
    rrect(d, x, y, x + w, y + SEG_H, 16, fill=CANVAS)
    seg_w = w / len(items)
    for i, it in enumerate(items):
        cx0 = x + seg_w * i
        if i == sel:
            rrect(d, cx0 + 1.5, y + 1.5, cx0 + seg_w - 1.5, y + SEG_H - 1.5, 15,
                  fill=SURFACE, outline=BORDER, width=1)
        tw = TW(it, 13)
        tx = cx0 + seg_w / 2
        if swatches:          # 段内小色块（颜色分级的范围当前色）
            circle(d, tx - tw / 2 - 9, y + SEG_H / 2, 5, fill=swatches[i])
            tx += 5
        T(d, it, 13, INK if i == sel else MUTED, (tx, y + SEG_H / 2 + 0.5), anchor="mm")


def slider_track(d, x, cy, w, frac, bipolar=True):
    """轨道 + 滑块：轨道高 4 圆角，已填充 ACCENT；滑块 16dp ACCENT 圆点 + 2dp 白边；
    双极滑杆在 0 位画 3dp 深灰小点。cy = 轨道中心 y。"""
    ty = cy - 2
    rrect(d, x, ty, x + w, ty + 4, 2, fill=BORDER)
    if bipolar:
        circle(d, x + w / 2, cy, 1.5, fill=GRAY_DOT)
    tx = x + w * frac
    rrect(d, x, ty, tx, ty + 4, 2, fill=ACCENT)
    circle(d, tx, cy, 8, fill=ACCENT, outline=WHITE, width=2)


def slider_row(d, x, y, w, label, val, frac, bipolar=True):
    """滑杆行（高 SLIDER_ROW）：上行 18dp，标签 14sp INK 居左、数值 13sp MUTED 居右；
    下行轨道，滑块中心在轨道中线。"""
    T(d, label, 14, INK, (x, y + 9), anchor="lm")
    T(d, val, 13, MUTED, (x + w, y + 9), anchor="rm")
    slider_track(d, x, y + 35, w, frac, bipolar)


def switch_row(d, x, y, label, on=True, h=36):
    """开关行：36×20 胶囊开关 + 13sp 文字（行高默认 36）。"""
    cy = y + h / 2
    rrect(d, x, cy - 10, x + 36, cy + 10, 10, fill=ACCENT if on else BORDER)
    circle(d, x + 25 if on else x + 11, cy, 8, fill=WHITE)
    T(d, label, 13, INK, (x + 46, cy), anchor="lm")


def color_dots(d, x, y, colors, sel):
    """颜色混合色点：28dp 实心圆间距 10；选中外画 2dp INK 圆环（间隔 2dp）。"""
    cx = x + 14
    for i, c in enumerate(colors):
        if i == sel:
            circle(d, cx, y + 14, 16, outline=INK, width=2)
        circle(d, cx, y + 14, 14, fill=c)
        cx += 38


def color_wheel(layer, d, cx, cy, r, dot_hue=190, dot_sat=0.40):
    """色轮：色相沿角度、饱和度沿半径的 HSL(L=0.5) 圆盘；白点为当前取色。
    坐标相对 layer（面板图层）原点。"""
    size = dpx(r) * 2
    yy, xx = np.mgrid[0:size, 0:size]
    dx = xx - size / 2 + 0.5
    dy = yy - size / 2 + 0.5
    rr = np.hypot(dx, dy) / (size / 2)
    ang = np.degrees(np.arctan2(dy, dx)) % 360
    sat = np.clip(rr, 0, 1)
    # HSL（L=0.5）→ RGB：C = S，X = C*(1-|H/60 mod 2 -1|)，m = L - C/2
    c = sat
    hp = ang / 60
    x1 = c * (1 - np.abs(hp % 2 - 1))
    m = 0.5 - c / 2
    z = np.zeros_like(c)
    conds = [hp < 1, hp < 2, hp < 3, hp < 4, hp < 5]
    rch = np.select(conds, [c, x1, z, z, x1], default=c)
    gch = np.select(conds, [x1, c, c, x1, z], default=z)
    bch = np.select(conds, [z, z, x1, c, c], default=x1)
    rgb = (np.stack([rch + m, gch + m, bch + m], axis=2) * 255).astype(np.uint8)
    alpha = np.clip((1 - rr) * (size / 2), 0, 1) * (rr <= 1) * 255   # 边缘 1px 抗锯齿
    disc = Image.fromarray(rgb).convert("RGBA")
    disc.putalpha(Image.fromarray(alpha.astype(np.uint8)))
    layer.paste(disc, (dpx(cx) - size // 2, dpx(cy) - size // 2), disc)
    a = math.radians(dot_hue)
    # 14dp 白色实心取色点 + 2dp INK 描边（浅色区也醒目）
    circle(d, cx + dot_sat * r * math.cos(a), cy + dot_sat * r * math.sin(a),
           7, fill=WHITE, outline=INK, width=2)
    # 色轮正下方一行小字，说明当前取色与数值的对应关系
    T(d, f"色相 {dot_hue} · 饱和度 {round(dot_sat * 100)}", 12, MUTED,
      (cx, cy + r + 12), anchor="mm")


def draw_light_rows(d, x, y, w, n):
    for label, val, frac in LIGHT_SLIDERS[:n]:
        slider_row(d, x, y, w, label, val, frac)
        y += SLIDER_ROW
    return y


def preset_chip_row(d, y):
    """预设胶囊行（现状外观：和分类行一模一样的 CANVAS 胶囊）。"""
    x = 16.0
    for i, p in enumerate(PRESETS):
        pw = TW(p, 14) + 26
        chip(d, x, y, pw, 48, p, 14, selected=(i == 0), outlined=True)
        x += pw + 5


TAG = "示意图 · 非真机截图 · "


# ================================================================ 各屏幕
def screen_current(offset, name):
    """现状：调色面板（144dp）滚过 offset 时的样子。"""
    im, d = new_canvas()
    L = layout_docked(PANEL_CURRENT)
    status_bar(d, TAG + name)
    header(d, STATUS_H)
    viewfinder(im, d, 12, L["vf_y"], W_DP - 24, L["vf_h"], load_photo(MAIN_PHOTO, 2400))
    thumb_strip(im, d, L["thumb_y"])
    nav_row(d, L["nav_y"])
    result_row(d, L["result_y"])
    divider(d, L["divider_y"])

    # ---- 调色面板现状（内容 padding 16/7/16/4，整体上移 offset） ----
    panel, pd = clip_layer(W_DP, PANEL_CURRENT)
    oy = -offset
    gx = 16.0
    for i, g in enumerate(GROUPS):            # 分类胶囊行 11..59
        gw = TW(g, 14) + 26
        chip(pd, gx, oy + 11, gw, 48, g, 14, selected=(i == 0), outlined=True)
        gx += gw + 5
    preset_chip_row(pd, oy + 67)              # 预设胶囊行 67..115（外观与上行相同）
    T(pd, "色调强度 70%", 13, MUTED, (16, oy + 128), anchor="lm")   # 119..138
    slider_track(pd, 16, oy + 162, W_DP - 32, 0.70, bipolar=False)  # 滑杆行 138..186
    secondary_button(pd, 16, oy + 188, W_DP - 32, 48, "重置调色", 13)  # 188..236
    im.paste(panel, (0, dpx(L["panel_y"])))

    dock_bar(d, L["panel_y"] + PANEL_CURRENT)
    finish(im, name)


def screen_a(name):
    """方案A：钉住分类 + 固定加高（232dp），画「光线」分类。"""
    im, d = new_canvas()
    L = layout_docked(PANEL_A)
    status_bar(d, TAG + name)
    header(d, STATUS_H)
    viewfinder(im, d, 12, L["vf_y"], W_DP - 24, L["vf_h"], load_photo(MAIN_PHOTO, 2400))
    thumb_strip(im, d, L["thumb_y"])
    nav_row(d, L["nav_y"])
    result_row(d, L["result_y"])
    divider(d, L["divider_y"])

    panel, pd = clip_layer(W_DP, PANEL_A)
    # 分类行钉在面板顶部不随内容滚动；右端「重置」固定（A 没有展开按钮，只有重置）
    tab_row(pd, 0, sel=1, reset=True)
    y = TAB_H + 1 + 4
    draw_light_rows(pd, 16, y, W_DP - 32, 3)  # 曝光 / 对比度 / 高光
    slider_row(pd, 16, y + 3 * SLIDER_ROW, W_DP - 32,
               "阴影", "+10", bip(10))        # 第 4 行被面板底边裁掉，示意可滚动
    im.paste(panel, (0, dpx(L["panel_y"])))

    dock_bar(d, L["panel_y"] + PANEL_A)
    finish(im, name)


def screen_b_collapsed(name):
    """方案B 收起态：176dp，拖动条 + 钉住分类行 + 展开按钮 + 预设胶囊 + 强度滑杆。"""
    im, d = new_canvas()
    L = layout_docked(PANEL_B_MIN)
    status_bar(d, TAG + name)
    header(d, STATUS_H)
    viewfinder(im, d, 12, L["vf_y"], W_DP - 24, L["vf_h"], load_photo(MAIN_PHOTO, 2400))
    thumb_strip(im, d, L["thumb_y"])
    nav_row(d, L["nav_y"])
    result_row(d, L["result_y"])
    divider(d, L["divider_y"])

    panel, pd = clip_layer(W_DP, PANEL_B_MIN)
    drag_handle(pd, 0)
    # 收起态：上箭头提示可上拉展开；右端「重置」固定，标签间距收窄防重叠
    tab_row(pd, 14, sel=0, expand="up", reset=True, spacing=24)
    preset_chip_row(pd, 59)                   # 59..107
    slider_row(pd, 16, 113, W_DP - 32, "色调强度", "70%", 0.70, bipolar=False)
    im.paste(panel, (0, dpx(L["panel_y"])))

    dock_bar(d, L["panel_y"] + PANEL_B_MIN)
    finish(im, name)


def screen_b_expanded(kind, name):
    """方案B 展开态：400dp，隐藏缩略图条/导航行/结果行。"""
    im, d = new_canvas()
    L = layout_expanded(PANEL_B_MAX)
    status_bar(d, TAG + name)
    header(d, STATUS_H)
    viewfinder(im, d, 12, L["vf_y"], W_DP - 24, L["vf_h"], load_photo(MAIN_PHOTO, 2400))
    divider(d, L["divider_y"])

    panel, pd = clip_layer(W_DP, PANEL_B_MAX)
    drag_handle(pd, 0)
    content_y = 14 + TAB_H + 1                # 拖动条 + 标签行 + 分隔线
    w = W_DP - 32
    tab_row(pd, 14, sel={"light": 1, "mix": 2, "grade": 2}[kind],
            expand="down", reset=True, spacing=24)
    if kind == "light":
        # 滑杆按序排列（曝光 … 亮度 共 7 条），开关放在列表最后。
        # 面板里放得下 6 条加多半条：第 7 条「亮度」被面板底边裁掉约一半，
        # 表示列表还能继续滚（高光恢复开关在滚动窗口之外）。
        y = content_y + 2                     # 57
        draw_light_rows(pd, 16, y, w, len(LIGHT_SLIDERS))
        switch_row(pd, 16, y + len(LIGHT_SLIDERS) * SLIDER_ROW, "高光恢复（仅 RAW 显影）", on=True)
    elif kind == "mix":
        y = content_y + 11                    # 66
        seg_control(pd, 16, y, w, ["基本", "颜色混合", "颜色分级"], sel=1)
        color_dots(pd, 16, y + SEG_H + 16, MIX_COLORS, sel=1)
        sy = y + SEG_H + 16 + 28 + 16
        slider_row(pd, 16, sy, w, "色相", "−12", bip(-12))
        slider_row(pd, 16, sy + SLIDER_ROW, w, "饱和度", "+25", bip(25))
        slider_row(pd, 16, sy + 2 * SLIDER_ROW, w, "明度", "+8", bip(8))
    else:                                     # 颜色分级
        y = content_y + 2                     # 57
        seg_control(pd, 16, y, w, ["基本", "颜色混合", "颜色分级"], sel=2)      # 57..89
        seg_control(pd, 16, y + SEG_H + 8, w, ["阴影", "中间调", "高光"], sel=0,
                    swatches=RANGE_SWATCHES)                                      # 97..129
        wy = y + (SEG_H + 8) + SEG_H + 10 + 60   # 色轮中心 199（轮 139..259）
        color_wheel(panel, pd, W_DP / 2, wy, 60, dot_hue=190, dot_sat=0.40)
        sy = wy + 60 + 27                     # 色轮下小字约 16dp → 滑杆 286 起
        slider_row(pd, 16, sy, w, "混合", "30", 0.30, bipolar=False)  # 0–100 单向
        slider_row(pd, 16, sy + SLIDER_ROW, w, "平衡", "−15", bip(-15))  # 342..398
    im.paste(panel, (0, dpx(L["panel_y"])))

    dock_bar(d, L["panel_y"] + PANEL_B_MAX)
    finish(im, name)


def screen_c(kind, name):
    """方案C 独立全屏调色页：无底部工具栏。"""
    im, d = new_canvas()
    status_bar(d, TAG + name)
    hy = STATUS_H                             # 顶栏 52：‹ 返回 / 调色 / 重置
    T(d, "‹", 26, INK, (20, hy + 26), anchor="mm")
    T(d, "调色", 16, INK, (W_DP / 2, hy + 26), anchor="mm", bold=True)
    secondary_button(d, 280, hy + 6, 64, 40, "重置", 14)
    py = hy + C_HEADER_H + 3                  # 照片区 300
    viewfinder(im, d, 12, py, W_DP - 24, C_PHOTO_H, load_photo(MAIN_PHOTO, 2400))
    ty = py + C_PHOTO_H                       # 分类标签 44
    tab_row(d, ty, sel=1 if kind == "light" else 2, h=TAB_H_C)
    cy = ty + TAB_H_C + 1
    w = W_DP - 32
    content_h = H_DP - C_BOTTOM_H - cy
    panel, pd = clip_layer(W_DP, content_h)
    if kind == "light":
        y = 4
        draw_light_rows(pd, 16, y, w, len(LIGHT_SLIDERS))
        # 6 条整行之后，第 7 条「亮度」只露出标签，被底栏裁掉，示意可滚动
    else:
        y = 2
        seg_control(pd, 16, y, w, ["基本", "颜色混合", "颜色分级"], sel=2)       # 2..34
        seg_control(pd, 16, y + SEG_H + 6, w, ["阴影", "中间调", "高光"], sel=0,
                    swatches=RANGE_SWATCHES)                                     # 40..72
        wy = y + (SEG_H + 6) + SEG_H + 8 + 60    # 色轮中心 140（轮 80..200）
        color_wheel(panel, pd, W_DP / 2, wy, 60, dot_hue=190, dot_sat=0.40)
        sy = wy + 86                              # 色轮下小字约 16dp → 滑杆 226 起
        slider_row(pd, 16, sy, w, "混合", "30", 0.30, bipolar=False)  # 0–100 单向
        slider_row(pd, 16, sy + SLIDER_ROW, w, "平衡", "−15", bip(-15))
        # 平衡行超出内容区被底栏裁切，示意可滚动
    im.paste(panel, (0, dpx(cy)))
    by = H_DP - C_BOTTOM_H                    # 底部一行 48：两个等高描边按钮
    d.rectangle((0, dpx(by), dpx(W_DP), dpx(by + 1)), fill=BORDER)
    secondary_button(d, 12, by + 4, 104, 40, "按住看原图", 13)
    secondary_button(d, 240, by + 4, 108, 40, "重置调色", 13)
    finish(im, name)


# ================================================================ 总览
def overview(items, thumb_h=1000):
    cell_w = round(1260 * thumb_h / 2800)     # 450
    gap, title_h, margin, cols = 24, 40, 24, 3
    rows = (len(items) + cols - 1) // cols
    W = margin * 2 + cols * cell_w + (cols - 1) * gap
    H = margin * 2 + rows * (title_h + thumb_h) + (rows - 1) * gap
    sheet = Image.new("RGB", (W, H), (245, 243, 248))
    sd = ImageDraw.Draw(sheet)
    bold = ImageFont.truetype(FONT_BOLD, 26)
    for i, (fname, title) in enumerate(items):
        col, row = i % cols, i // cols
        x = margin + col * (cell_w + gap)
        y = margin + row * (title_h + thumb_h + gap)
        sd.text((x, y + 20), title, font=bold, fill=INK, anchor="lm")
        im = Image.open(OUT_DIR / fname).resize((cell_w, thumb_h), Image.LANCZOS)
        sheet.paste(im, (x, y + title_h))
        sd.rectangle((x - 1, y + title_h - 1, x + cell_w, y + title_h + thumb_h),
                     outline=BORDER, width=2)
    out = OUT_DIR / "调色面板_99_总览.png"
    sheet.save(out)
    print("已生成", out)


def key_compare(thumb_w=720, thumb_h=1600):
    """关键对比：5 张关键图一行排开（每张宽 720px），手机上也看得清。"""
    items = [
        ("调色面板_00_现状.png", "0. 现状 · 滚过 73dp"),
        ("调色面板_01_方案A.png", "A. 钉住分类 · 232dp"),
        ("调色面板_02_方案B_收起.png", "B. 收起 · 176dp"),
        ("调色面板_03_方案B_展开_光线.png", "B. 展开 · 光线"),
        ("调色面板_06_方案C_全屏调色页.png", "C. 全屏调色页 · 光线"),
    ]
    title_h, gap, margin = 64, 8, 8
    W = margin * 2 + len(items) * thumb_w + (len(items) - 1) * gap
    H = margin * 2 + title_h + thumb_h
    sheet = Image.new("RGB", (W, H), (245, 243, 248))
    sd = ImageDraw.Draw(sheet)
    bold = ImageFont.truetype(FONT_BOLD, 34)
    for i, (fname, title) in enumerate(items):
        x = margin + i * (thumb_w + gap)
        sd.text((x, margin + title_h // 2), title, font=bold, fill=INK, anchor="lm")
        im = Image.open(OUT_DIR / fname).resize((thumb_w, thumb_h), Image.LANCZOS)
        sheet.paste(im, (x, margin + title_h))
        sd.rectangle((x - 1, margin + title_h - 1, x + thumb_w,
                      margin + title_h + thumb_h), outline=BORDER, width=2)
    out = OUT_DIR / "调色面板_98_关键对比.png"
    sheet.save(out)
    print("已生成", out)


# ================================================================ 主流程
def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    screen_current(CURRENT_SCROLL, "00_现状")
    screen_current(0, "00b_现状_滚到顶")
    screen_a("01_方案A")
    screen_b_collapsed("02_方案B_收起")
    screen_b_expanded("light", "03_方案B_展开_光线")
    screen_b_expanded("mix", "04_方案B_展开_颜色混合")
    screen_b_expanded("grade", "05_方案B_展开_颜色分级")
    screen_c("light", "06_方案C_全屏调色页")
    screen_c("grade", "07_方案C_颜色分级")
    overview([
        ("调色面板_00_现状.png", "0. 现状 · 滚过 73dp"),
        ("调色面板_00b_现状_滚到顶.png", "0b. 现状 · 滚到顶"),
        ("调色面板_01_方案A.png", "A. 钉住分类 · 232dp"),
        ("调色面板_02_方案B_收起.png", "B. 收起 · 176dp"),
        ("调色面板_03_方案B_展开_光线.png", "B. 展开 · 光线"),
        ("调色面板_04_方案B_展开_颜色混合.png", "B. 展开 · 颜色混合"),
        ("调色面板_05_方案B_展开_颜色分级.png", "B. 展开 · 颜色分级"),
        ("调色面板_06_方案C_全屏调色页.png", "C. 全屏调色页 · 光线"),
        ("调色面板_07_方案C_颜色分级.png", "C. 全屏 · 颜色分级"),
    ])
    key_compare()


if __name__ == "__main__":
    main()
