# -*- coding: utf-8 -*-
"""设置页「最高画质」与新增「关于」页 · 界面预览图生成脚本。

按用户手机真实分辨率 1260×2800（360×800dp，密度 3.5）合成，
现有界面元素按 SettingsPage.java 的 dp 尺寸、字号和颜色绘制，
新增部分（性能模式第四档、关于入口、关于页）按交接说明的规格画。
这是示意图，不是真机截图——状态栏左侧有标注。
绘图助手复用 android_tone_panel_mock.py（import 方式，不改动它）。

运行：py -3 devtests/android_settings_mock.py
输出：devtests/安卓预览/ 下 6 张 1260×2800 手机图 + 2 张三联对比：
    最高画质_01_设置页_自动开启.png   性能模式=最高画质（16 GB 机型自动开启）
    最高画质_02_选择性能模式.png      同页之上弹出「性能模式」单选弹窗
    最高画质_03_设置页_未达门槛.png   8 GB 机型：自动 + 未达门槛提示
    关于页_02_设置页入口.png          设置页底部新增「关于」入口和版本文字
    关于页_00_页面顶部.png            新「关于」页上半部
    关于页_01_更新记录.png            关于页下半部（更新记录 + 开源许可）
    最高画质_98_对比.png              前三张一行排开
    关于页_98_对比.png                后三张一行排开
内部 2× 超采样（2520×5600），最后 LANCZOS 缩到 1260×2800。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from PIL import Image, ImageDraw, ImageFont

import android_tone_panel_mock as base
from android_tone_panel_mock import (  # noqa: F401  颜色与绘图助手
    ACCENT, BORDER, CANVAS, INK, MUTED, SELECTED, SURFACE, WHITE,
    P, W_DP, H_DP, W_PX, H_PX, OUT_PX,
    T, TW, rrect, circle, line, status_bar, slider_track,
)

OUT_DIR = base.OUT_DIR
TAG = "安卓版 1.3.0 · 界面预览（示意图）"

# ---------------------------------------------------------------- 布局常量（dp）
# 现有设置页按 SettingsPage.java；关于页新增部分按交接说明。
STATUS_H = 31            # 系统状态栏（示意）
HEADER_H = 52            # 顶栏：返回符号 26sp 占 52dp + 居中标题 18sp 粗体
CONTENT_TOP = STATUS_H + HEADER_H + 1   # 顶栏分隔线之下，内容起点
PAD_L, PAD_T, PAD_R, PAD_B = 16, 12, 16, 16   # 内容区 padding
SECT_H = 28              # 分区标题行高（13sp 粗体 MUTED，左内边距 4）
SECT_TOP = 16            # 分区标题与上方内容的间距
SECT_INDENT = 4
CARD_R = 14              # 卡片圆角
CARD_W = 328             # 卡片宽 = 360 - 16*2
ROW_PAD = (16, 4, 14, 4)  # 选择行内边距（SettingsPage.choice）
ROW_MIN_H = 56           # 选择行最小高
SUMMARY_H = 38           # 摘要行高：标签 15sp / 值 14sp / 箭头 › 21sp 占 24dp
HINT_LH = 17             # 选择行提示文字行距（12sp MUTED，底部留 5）
QUAL_TITLE_H = 36        # JPEG 质量标题行高
QUAL_BAR_H = 38          # JPEG 质量滑杆行高
EXIF_ROW_H = 72          # 保留相机和曝光信息行高（12 + 开关 48 + 12）
VERSION_TOP = 18         # 版本文字与上方内容的间距（12sp MUTED）
INTRO_LH = 20            # 关于页简介行距（14sp）
FEAT_ROW_H = 20          # 主要功能单行行距（名称 14sp 粗体 + 说明 13sp）
FEAT_GAP = 12            # 主要功能行间距
URL_LH = 20              # 项目主页地址行距（14sp ACCENT）
ENTRY_LH = 17.5          # 更新记录条目行距（版本号 13sp 粗体 + 说明 13sp）
ENTRY_GAP = 8            # 更新记录条目间距
MORE_GAP = 6             # 「更早版本见项目主页」与上方条目的间距
LIC_LH = 16              # 开源许可第三方组件行距（12sp MUTED）
DLG_MARGIN = 16          # 弹窗左右边距
DLG_R = 12               # 弹窗圆角
DLG_ROW_H = 58           # 弹窗选项行最小高（内边距 12/6/12/6）
DLG_ROW_PAD = 12         # 弹窗选项列表左右内边距
DLG_DIM = 100            # 弹窗背景压暗 alpha（0-255）
ABOUT_LAYER_H = 1360     # 关于页内容图层高度（dp，需 ≥ 实际内容高度）

# ---------------------------------------------------------------- 文案
PERF_HINT_16G = "本机 16 GB 内存 · 8 核，已自动开启；内存不足时才回退缩小"
PERF_HINT_8G = ("本机 8 GB 内存 · 8 核，未达自动开启门槛（12 GB 内存、8 核）；"
                "按可用内存尽量保留原尺寸")

PERFORMANCE_CHOICES = [
    ("省内存", "减少位图占用，适合内存紧张或大批量导出"),
    ("自动", "按设备档位和当前可用内存尽量保留原尺寸"),
    ("高画质", "给大图分配更多可用内存，适合高像素照片"),
    ("最高画质", "不降低分辨率，内存不足时才回退缩小"),
]

ABOUT_INTRO = ("开源的照片加水印工具：批量加水印、相机 RAW 显影、调色和拼图。"
               "成品保存在系统相册的「照片水印」相册。")
FEATURES = [
    ("水印样式", "9 种，含取色与徕卡参数卡"),
    ("RAW 显影", "内置 LibRaw，可按原尺寸导出"),
    ("调色", "光线、颜色混合、颜色分级、曲线"),
    ("拼图", "2–9 张，多种布局与画布比例"),
    ("签名", "可拖动定位，内置中文艺术字体"),
]
HOME_URL = "https://github.com/go-farther-and-farther/photo_watermark"
UPDATES = [
    ("1.3.0", "按内存和 CPU 自动开启最高画质，分辨率不降低；设置里新增项目介绍和更新记录"),
    ("1.2.2", "边框和文字可以独立设置。模糊边框同时显示机身型号和拍摄参数，"
              "文字可以放在边框底部、移到照片上或隐藏"),
    ("1.2.1", "签名拖动支持撤销和中线提示。批量选图时可以单独调整某张照片的签名，"
              "也可以保存常用款式"),
    ("1.2.0", "签名支持自由拖动，新增马善政楷书和龙藏手写两款中文艺术字体"),
    ("1.1.1", "修复系统相册授权入口和部分图片导入问题"),
    ("1.1.0", "照片浏览新增相册页，扩充文件夹浏览支持的图片格式"),
    ("1.0.1", "新增文件夹照片浏览器，支持在授权目录中浏览和多选"),
    ("1.0.0", "新增独立设置页、RGB 曲线，以及调色撤销和重做"),
    ("0.9.0", "新增三种调色面板布局、八色混合和颜色分级"),
    ("0.8.0", "RAW 曝光和白平衡改在显影阶段处理，新增高光恢复"),
]
LICENSE_MIT = "本项目采用 MIT 许可"
LICENSE_THIRD = ("第三方组件：LibRaw 0.22.3（CDDL 1.0）、马善政楷书与龙藏手写（SIL OFL 1.1）、"
                 "Playfair Display 与 Montserrat（SIL OFL 1.1）")


# ---------------------------------------------------------------- 基础助手
def dpx(v):
    return base.dpx(v)


def new_screen():
    """整屏画布：页面底色 CANVAS（SettingsPage 根布局 setBackgroundColor(CANVAS)）。"""
    im = Image.new("RGB", (W_PX, H_PX), CANVAS)
    return im, ImageDraw.Draw(im)


def finish(im, name):
    path = OUT_DIR / f"{name}.png"
    im.resize(OUT_PX, Image.LANCZOS).save(path)
    print("已生成", path)


def seg(text, sp, bold, color):
    return [(text, sp, bold, color)]


# 行首不允许出现的标点：宁可微微超宽也不让它顶到行首
_NO_LINE_START = "，。、；：）」』！？%·…"


def flow(d, x0, y0, w, segs, lh):
    """按字符贪心换行的流式排版。

    segs = [(text, sp, bold, color)]，首行基线 y0，行距 lh dp。
    d 传 None 时只测量不绘制。返回「下一行基线」y（最后一行基线 + lh）。
    同一行里不同字号按基线对齐；拉丁单词（字母数字连续段）不拆断，
    超长单词（如网址剩余部分）才按字符硬拆；行首标点上移一行（允许轻微超宽），
    行首行尾空格丢弃。
    """
    # 把每段拆成「不可拆单元」：拉丁字母数字连续段为一个单元，其余字符单算
    units = []
    for text, sp, b, c in segs:
        cur = ""
        for ch in text:
            if ch.isascii() and ch.isalnum():
                cur += ch
            else:
                if cur:
                    units.append((cur, sp, b, c))
                    cur = ""
                units.append((ch, sp, b, c))
        if cur:
            units.append((cur, sp, b, c))

    runs = []
    y = y0

    def runs_w():
        return sum(TW(t, sp, b) for t, sp, b, _ in runs)

    def flush():
        nonlocal y
        if d is not None:
            cx = x0
            for t, sp, b, c in runs:
                T(d, t, sp, c, (cx, y), anchor="ls", bold=b)
                cx += TW(t, sp, b)
        runs.clear()
        y += lh

    for u, sp, b, c in units:
        while True:
            if runs_w() + TW(u, sp, b) <= w:
                if u == " " and not runs:
                    break                       # 行首空格丢弃
                runs.append((u, sp, b, c))
                break
            if not runs:
                # 空行仍放不下：超长单元（网址剩余部分）按字符硬拆
                part = ""
                for ch in u:
                    if part and runs_w() + TW(part + ch, sp, b) > w:
                        runs.append((part, sp, b, c))
                        flush()
                        part = ch
                    else:
                        part += ch
                if part:
                    runs.append((part, sp, b, c))
                break
            if u in _NO_LINE_START:
                runs.append((u, sp, b, c))      # 行首标点上移，允许轻微超宽
                break
            if u == " ":
                break                           # 行尾空格丢弃
            flush()
    if runs:
        flush()
    return y


def measure_lines(text, sp, w, lh=10, bold=False):
    """文本在宽度 w 内的行数（用 flow 测量，行距无关行数）。"""
    return round(flow(None, 0, 0, w, [(text, sp, bold, INK)], lh) / lh)


# ---------------------------------------------------------------- 通用控件
def header(d, title):
    """顶栏 52dp：SURFACE 底 + 返回符号 26sp + 居中标题 18sp 粗体 + 底部分隔线。"""
    top = STATUS_H
    d.rectangle((0, dpx(top), dpx(W_DP), dpx(top + HEADER_H)), fill=SURFACE)
    T(d, "‹", 26, INK, (26, top + HEADER_H / 2), anchor="mm")
    T(d, title, 18, INK, (W_DP / 2, top + HEADER_H / 2), anchor="mm", bold=True)
    d.rectangle((0, dpx(top + HEADER_H), dpx(W_DP), dpx(top + HEADER_H + 1)), fill=BORDER)


def sect(d, y, title, top=0):
    """分区标题：行高 28，13sp 粗体 MUTED，左内边距 4。返回标题行底 y。"""
    y += top
    T(d, title, 13, MUTED, (PAD_L + SECT_INDENT, y + SECT_H / 2), anchor="lm", bold=True)
    return y + SECT_H


def choice(d, x0, y, cw, label, value=None, hint=None):
    """选择行（SettingsPage.choice）：最小高 56，内边距 16/4/14/4。

    摘要行：标签 15sp INK 在左、值 14sp MUTED 在右、箭头 › 21sp MUTED 占 24dp；
    hint 传值时在摘要行下画 12sp MUTED 提示（自动换行）。返回行高。
    """
    pl, pt, pr, pb = ROW_PAD
    c = y + pt + SUMMARY_H / 2                        # 摘要行中心
    T(d, label, 15, INK, (x0 + pl, c), anchor="lm")
    if value:
        T(d, value, 14, MUTED, (x0 + cw - pr - 24 - 4, c), anchor="rm")
    T(d, "›", 21, MUTED, (x0 + cw - pr - 3, c), anchor="rm")
    h = pt + SUMMARY_H + pb
    if hint:
        lines = measure_lines(hint, 12, cw - pl - pr)
        flow(d, x0 + pl, c + SUMMARY_H / 2 + 13, cw - pl - pr,
             [(hint, 12, False, MUTED)], HINT_LH)
        h = pt + SUMMARY_H + lines * HINT_LH + 5 + pb
    return max(ROW_MIN_H, h)


def dline(d, x0, y, cw, inset=16):
    """卡片内分隔线：左右各缩进 inset。"""
    d.rectangle((dpx(x0 + inset), dpx(y), dpx(x0 + cw - inset), dpx(y + 1)), fill=BORDER)


def switch(d, x, cy, on=True, w=36, h=20):
    """开关：36×20 胶囊 + 白色圆钮（开: ACCENT 底、钮在右）。"""
    rrect(d, x, cy - h / 2, x + w, cy + h / 2, h / 2, fill=ACCENT if on else BORDER)
    circle(d, x + w - 10 if on else x + 10, cy, 8, fill=WHITE)


def radio(d, cx, cy, on):
    """单选圈：未选中 MUTED 描边；选中 ACCENT 描边 + 实心圆点。"""
    if on:
        circle(d, cx, cy, 10, outline=ACCENT, width=2)
        circle(d, cx, cy, 4.5, fill=ACCENT)
    else:
        circle(d, cx, cy, 10, outline=MUTED, width=2)


def gesture_bar(d):
    """屏幕底部手势条（示意）。"""
    rrect(d, (W_DP - 108) / 2, H_DP - 9, (W_DP + 108) / 2, H_DP - 5, 2, fill=INK)


# ---------------------------------------------------------------- 设置页
def render_settings(perf_value, perf_hint, version_text, with_about=False):
    """画整页设置页（不含弹窗），返回 (im, d)。

    perf_value / perf_hint：性能模式的值和提示文字；
    version_text：底部版本文字（带「关于」入口时按新设计只有版本号）；
    with_about：是否在导出卡片之后画新增的「关于」入口卡片。
    """
    im, d = new_screen()
    status_bar(d, TAG)
    header(d, "设置")
    x0, cw = PAD_L, CARD_W
    y = CONTENT_TOP + PAD_T
    y = sect(d, y, "编辑", 0)
    rrect(d, x0, y, x0 + cw, y + ROW_MIN_H, CARD_R, fill=SURFACE)
    choice(d, x0, y, cw, "调色面板样式", "上拉展开")
    y += ROW_MIN_H

    y = sect(d, y, "导出", SECT_TOP)
    # 先算导出卡片总高（性能模式提示行数影响），再画卡片底和各行
    hint_lines = measure_lines(perf_hint, 12, cw - ROW_PAD[0] - ROW_PAD[2])
    h_perf = max(ROW_MIN_H, ROW_PAD[1] + SUMMARY_H + hint_lines * HINT_LH + 5 + ROW_PAD[3])
    h_card = (h_perf + 1 + ROW_MIN_H + 1 + ROW_MIN_H + 1
              + 1 + QUAL_TITLE_H + QUAL_BAR_H
              + 1 + EXIF_ROW_H)
    rrect(d, x0, y, x0 + cw, y + h_card, CARD_R, fill=SURFACE)
    cy = y
    cy += choice(d, x0, cy, cw, "性能模式", perf_value, perf_hint)
    dline(d, x0, cy, cw); cy += 1
    cy += choice(d, x0, cy, cw, "分辨率", "原图优先")
    dline(d, x0, cy, cw); cy += 1
    cy += choice(d, x0, cy, cw, "文件格式", "JPEG")
    dline(d, x0, cy, cw); cy += 1
    dline(d, x0, cy, cw); cy += 1
    qcy = cy + QUAL_TITLE_H / 2
    T(d, "JPEG 质量", 15, INK, (x0 + 16, qcy), anchor="lm")
    T(d, "93%", 14, MUTED, (x0 + cw - 16, qcy), anchor="rm")
    slider_track(d, x0 + 16, cy + QUAL_TITLE_H + QUAL_BAR_H / 2,
                 cw - 32, (93 - 50) / 50, bipolar=False)
    cy += QUAL_TITLE_H + QUAL_BAR_H
    dline(d, x0, cy, cw); cy += 1
    ey = cy + EXIF_ROW_H / 2
    T(d, "保留相机和曝光信息", 15, INK, (x0 + 16, ey - 8.5), anchor="lm")
    T(d, "导出照片时去掉定位信息", 12, MUTED, (x0 + 16, ey + 11), anchor="lm")
    switch(d, x0 + cw - 52, ey, on=True)
    cy += EXIF_ROW_H

    if with_about:
        y = sect(d, cy, "关于", SECT_TOP)
        rrect(d, x0, y, x0 + cw, y + ROW_MIN_H, CARD_R, fill=SURFACE)
        choice(d, x0, y, cw, "项目介绍")
        cy = y + ROW_MIN_H
    T(d, version_text, 12, MUTED, (PAD_L + SECT_INDENT, cy + VERSION_TOP + 8.5),
      anchor="lm")
    gesture_bar(d)
    return im, d


def draw_dialog(d, title, rows, selected):
    """单选弹窗（样式同 SettingsPage.chooseToneMode）：标题 + 可滚动列表。

    每行最小高 58、内边距 12/6/12/6，选中行 SELECTED 底圆角 10，
    左侧单选圈占 36dp，标签 14sp、说明 12sp MUTED，右下「取消」。
    """
    dx0, dx1 = DLG_MARGIN, W_DP - DLG_MARGIN
    head_h = 20 + 24 + 12                       # 顶部留白 + 标题行 + 与列表间距
    foot_h = 54
    dh = head_h + len(rows) * DLG_ROW_H + foot_h
    dtop = CONTENT_TOP + round(((H_DP - CONTENT_TOP) - dh) / 2)
    rrect(d, dx0 + 3, dtop + 3, dx1 + 3, dtop + dh + 3, DLG_R, fill=BORDER)  # 假阴影
    rrect(d, dx0, dtop, dx1, dtop + dh, DLG_R, fill=WHITE)
    T(d, title, 17, INK, (dx0 + 24, dtop + 20 + 12), anchor="lm", bold=True)
    ry = dtop + head_h
    for i, (label, desc) in enumerate(rows):
        if i == selected:
            rrect(d, dx0 + DLG_ROW_PAD, ry, dx1 - DLG_ROW_PAD, ry + DLG_ROW_H, 10,
                  fill=SELECTED)
        rcy = ry + DLG_ROW_H / 2
        radio(d, dx0 + DLG_ROW_PAD + 12 + 18, rcy, on=(i == selected))
        lx = dx0 + DLG_ROW_PAD + 12 + 36
        T(d, label, 14, INK, (lx, rcy - 9), anchor="lm")
        T(d, desc, 12, MUTED, (lx, rcy + 9), anchor="lm")
        ry += DLG_ROW_H
    T(d, "取消", 14, ACCENT, (dx1 - 24, dtop + dh - 27), anchor="rm")


def screen_auto_on():
    im, d = render_settings("最高画质", PERF_HINT_16G, "版本 1.3.0")
    finish(im, "最高画质_01_设置页_自动开启")


def screen_dialog():
    im, _ = render_settings("最高画质", PERF_HINT_16G, "版本 1.3.0")
    dim = Image.new("RGBA", im.size, (0, 0, 0, DLG_DIM))
    im = Image.alpha_composite(im.convert("RGBA"), dim).convert("RGB")
    d = ImageDraw.Draw(im)
    draw_dialog(d, "性能模式", PERFORMANCE_CHOICES, selected=3)
    finish(im, "最高画质_02_选择性能模式")


def screen_below_threshold():
    im, d = render_settings("自动", PERF_HINT_8G, "版本 1.3.0")
    finish(im, "最高画质_03_设置页_未达门槛")


def screen_about_entry():
    im, d = render_settings("最高画质", PERF_HINT_16G, "1.3.0", with_about=True)
    finish(im, "关于页_02_设置页入口")


# ---------------------------------------------------------------- 关于页
def app_card(d, x0, y, cw):
    """「应用」卡片：照片水印 20sp 粗体 + 版本行 13sp MUTED + 简介 14sp INK。

    d 传 None 只测量，返回卡片高（下同）。
    """
    ix, iw = x0 + 16, cw - 32
    name_c = 16 + 14.5                          # 名称行中心（行高 29）
    ver_c = 16 + 29 + 3 + 9.5                   # 版本行中心（行高 19）
    intro_b = 16 + 29 + 3 + 19 + 8 + 16         # 简介首行基线
    ret = flow(None, 0, 0, iw, seg(ABOUT_INTRO, 14, False, INK), INTRO_LH)
    h = intro_b + ret - INTRO_LH + 5 + 16
    if d is not None:
        rrect(d, x0, y, x0 + cw, y + h, CARD_R, fill=SURFACE)
        T(d, "照片水印", 20, INK, (ix, y + name_c), anchor="lm", bold=True)
        T(d, "安卓版 1.3.0 · 支持 Android 10 及以上", 13, MUTED, (ix, y + ver_c), anchor="lm")
        flow(d, ix, y + intro_b, iw, seg(ABOUT_INTRO, 14, False, INK), INTRO_LH)
    return h


def features_card(d, x0, y, cw):
    """「主要功能」卡片：五行「名称 · 说明」，同一行放不下时说明移到第二行。"""
    ix, iw = x0 + 16, cw - 32
    one_line = [TW(n, 14, True) + TW(" · ", 13) + TW(t, 13) <= iw for n, t in FEATURES]
    h = (14 + sum(FEAT_ROW_H if ol else FEAT_ROW_H * 2 for ol in one_line)
         + FEAT_GAP * (len(FEATURES) - 1) + 16)
    if d is not None:
        rrect(d, x0, y, x0 + cw, y + h, CARD_R, fill=SURFACE)
        ry = y + 14
        for (name, desc), ol in zip(FEATURES, one_line):
            yb = ry + 15.5
            T(d, name, 14, INK, (ix, yb), anchor="ls", bold=True)
            if ol:
                sx = ix + TW(name, 14, True)
                T(d, " · ", 13, MUTED, (sx, yb), anchor="ls")
                T(d, desc, 13, INK, (sx + TW(" · ", 13), yb), anchor="ls")
            else:
                flow(d, ix, yb + FEAT_ROW_H, iw, seg(desc, 13, False, INK), FEAT_ROW_H)
            ry += (FEAT_ROW_H if ol else FEAT_ROW_H * 2) + FEAT_GAP
    return h


def url_card(d, x0, y, cw):
    """「项目主页」卡片：14sp ACCENT 地址（可换行、不省略）+ 12sp MUTED 说明。"""
    ix, iw = x0 + 16, cw - 32
    n = measure_lines(HOME_URL, 14, iw)
    url_b = 16 + 16                             # 地址首行基线
    hint_b = url_b + n * URL_LH + 6 + 13        # 说明行基线
    h = hint_b + 4 + 16
    if d is not None:
        rrect(d, x0, y, x0 + cw, y + h, CARD_R, fill=SURFACE)
        flow(d, ix, y + url_b, iw, seg(HOME_URL, 14, False, ACCENT), URL_LH)
        T(d, "点按打开项目主页，长按复制地址", 12, MUTED, (ix, y + hint_b), anchor="ls")
    return h


def updates_card(d, x0, y, cw):
    """「更新记录」卡片：每条版本号 13sp 粗体 + 说明 13sp INK（同段内换行），
    末行 12sp MUTED「更早版本见项目主页」。"""
    ix, iw = x0 + 16, cw - 32
    b = 12 + 14                                 # 首条基线（卡片顶内边距 12）
    layout = []
    for ver, desc in UPDATES:
        segs = [(ver + " ", 13, True, INK), (desc, 13, False, INK)]
        ret = flow(None, 0, 0, iw, segs, ENTRY_LH)   # 相对首行基线 0 的测量
        layout.append((b, segs))
        b = b + ret + ENTRY_GAP                 # 累加到下一条的基线
    more_b = (b - ENTRY_GAP) + MORE_GAP + 13    # 「更早版本」行基线
    h = more_b + 4 + 12
    if d is not None:
        rrect(d, x0, y, x0 + cw, y + h, CARD_R, fill=SURFACE)
        for b0, segs in layout:
            flow(d, ix, y + b0, iw, segs, ENTRY_LH)
        T(d, "更早版本见项目主页", 12, MUTED, (ix, y + more_b), anchor="ls")
    return h


def license_card(d, x0, y, cw):
    """「开源许可」卡片：MIT 一行 13sp INK + 第三方组件 12sp MUTED（可换行）。"""
    ix, iw = x0 + 16, cw - 32
    mit_b = 12 + 15                             # MIT 行基线
    third_b = mit_b + 19 + 4 + 13               # 第三方组件首行基线
    ret = flow(None, 0, 0, iw, seg(LICENSE_THIRD, 12, False, MUTED), LIC_LH)
    h = third_b + ret - LIC_LH + 4 + 12
    if d is not None:
        rrect(d, x0, y, x0 + cw, y + h, CARD_R, fill=SURFACE)
        T(d, LICENSE_MIT, 13, INK, (ix, y + mit_b), anchor="ls")
        flow(d, ix, y + third_b, iw, seg(LICENSE_THIRD, 12, False, MUTED), LIC_LH)
    return h


def about_layer():
    """整页「关于」内容画到一块离屏图层（含 CANVAS 页面底）。

    返回 (layer, 位置表)，不同滚动位置的屏共用同一图层，保证内容一致。
    """
    layer = Image.new("RGB", (W_PX, dpx(ABOUT_LAYER_H)), CANVAS)
    d = ImageDraw.Draw(layer)
    x0, cw = PAD_L, CARD_W
    y = PAD_T
    y = sect(d, y, "应用", 0)
    y += app_card(d, x0, y, cw)
    y = sect(d, y, "主要功能", SECT_TOP)
    y += features_card(d, x0, y, cw)
    y = sect(d, y, "项目主页", SECT_TOP)
    y += url_card(d, x0, y, cw)
    pos = {"更新记录": y}
    y = sect(d, y, "更新记录", SECT_TOP)
    y += updates_card(d, x0, y, cw)
    y = sect(d, y, "开源许可", SECT_TOP)
    y += license_card(d, x0, y, cw)
    pos["end"] = y + PAD_B
    print("关于页内容总高", pos["end"], "dp；更新记录标题 y =", pos["更新记录"], "dp")
    return layer, pos


def about_screen(name, scroll, layer, pos):
    im, _ = new_screen()
    im.paste(layer, (0, dpx(CONTENT_TOP - scroll)))
    d = ImageDraw.Draw(im)
    # 真机上内容滚不到顶栏底下：盖掉滚入顶栏区域的部分，再画状态栏和顶栏
    d.rectangle((0, 0, dpx(W_DP), dpx(CONTENT_TOP)), fill=CANVAS)
    status_bar(d, TAG)
    header(d, "关于")
    gesture_bar(d)
    finish(im, name)
    bottom = CONTENT_TOP + pos["end"] - scroll
    print(f"  {name}：滚动 {scroll}dp，内容底部到 {bottom}dp（屏高 800）")


# ---------------------------------------------------------------- 三联对比
def compare(out_name, items):
    """三张手机图一行排开，每台上方中文小标题（排法同 调色面板_98_关键对比.png）。"""
    thumb_w, thumb_h = 720, 1600
    title_h, gap, margin = 64, 8, 8
    W = margin * 2 + len(items) * thumb_w + (len(items) - 1) * gap
    H = margin * 2 + title_h + thumb_h
    sheet = Image.new("RGB", (W, H), (245, 243, 248))
    sd = ImageDraw.Draw(sheet)
    bold = ImageFont.truetype(base.FONT_BOLD, 34)
    for i, (fname, title) in enumerate(items):
        x = margin + i * (thumb_w + gap)
        sd.text((x, margin + title_h // 2), title, font=bold, fill=INK, anchor="lm")
        im = Image.open(OUT_DIR / fname).resize((thumb_w, thumb_h), Image.LANCZOS)
        sheet.paste(im, (x, margin + title_h))
        sd.rectangle((x - 1, margin + title_h - 1, x + thumb_w,
                      margin + title_h + thumb_h), outline=BORDER, width=2)
    out = OUT_DIR / out_name
    sheet.save(out)
    print("已生成", out)


# ---------------------------------------------------------------- 主流程
def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    screen_auto_on()
    screen_dialog()
    screen_below_threshold()
    screen_about_entry()
    layer, pos = about_layer()
    about_screen("关于页_00_页面顶部", 0, layer, pos)
    scroll = pos["更新记录"] - 12               # 更新记录标题落在内容区顶部 12dp 处
    about_screen("关于页_01_更新记录", scroll, layer, pos)
    compare("最高画质_98_对比.png", [
        ("最高画质_01_设置页_自动开启.png", "1 设置页 · 最高画质已自动开启"),
        ("最高画质_02_选择性能模式.png", "2 选择性能模式"),
        ("最高画质_03_设置页_未达门槛.png", "3 设置页 · 未达门槛"),
    ])
    compare("关于页_98_对比.png", [
        ("关于页_02_设置页入口.png", "4 设置页 · 关于入口"),
        ("关于页_00_页面顶部.png", "5 关于页 · 页面顶部"),
        ("关于页_01_更新记录.png", "6 关于页 · 更新记录"),
    ])


if __name__ == "__main__":
    main()
