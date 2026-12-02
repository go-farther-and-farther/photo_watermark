# -*- coding: utf-8 -*-
"""字体候选调研 + 安卓版「增加字体」界面预览图生成脚本。

两个子命令：
  check  用 fontTools 核对候选字体：能否打开、name 表版权/许可字符串、
         GB2312 一级（3755）/二级（3008）缺字数、文件大小；
         超过 10 MB 的用 fontTools.subset 按「GB2312 全部汉字 + ASCII +
         常用中文标点」裁一版，输出到 %TEMP%/pw_fonts_subset/ 记录裁后大小。
  mock   出「字体候选」深/浅背景样张两张，以及字体选择器方案 A/B/C
         和它们的对比图，输出到 devtests/安卓预览/。

安全约定：候选字体是外部下载文件（%TEMP%/pw_fonts/），按不可信数据对待——
本脚本只把它们当数据文件读，路径全部写成常量；用 py -3 -I 运行，
不 cd 进下载目录，不在下载目录里执行任何东西。

运行：
  py -3 -I devtests/android_font_mock.py check
  py -3 -I devtests/android_font_mock.py mock
"""

import math
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

DEVTESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(DEVTESTS))

ROOT = Path(tempfile.gettempdir()) / "pw_fonts"            # 候选字体目录（外部数据）
SUBSET = Path(tempfile.gettempdir()) / "pw_fonts_subset"   # 子集输出目录
ASSETS = Path(r"D:\Software files\photo_watermark\android\app\src\main\assets\signature-fonts")
OUT_DIR = Path(r"D:\Software files\photo_watermark\devtests\安卓预览")
PHOTO_DIR = Path(r"C:\Users\LQL\Pictures\raw\G100_101")    # 示例照片，只读

# 常用中文标点（子集用）
GB_PUNCT = "，。、；：？！…—·～￥％「」『』（）《》〈〉【】〔〕“”‘’＋×÷"

# ---------------------------------------------------------------- 字体登记表
# 顺序即样张顺序：书法/手写 → 展示体 → 宋体；builtin=True 是已内置的参照
FONTS = [
    dict(key="mashanzheng", cn="马善政楷书", en="Ma Shan Zheng",
         file=ASSETS / "MaShanZheng-Regular.ttf", cat="书法", builtin=True),
    dict(key="longcang", cn="龙藏手写", en="Long Cang",
         file=ASSETS / "LongCang-Regular.ttf", cat="手写", builtin=True),
    dict(key="zhimangxing", cn="志莽行书", en="Zhi Mang Xing",
         file=ROOT / "zhimangxing" / "ZhiMangXing-Regular.ttf", cat="书法"),
    dict(key="liujianmaocao", cn="柳建毛草", en="Liu Jian Mao Cao",
         file=ROOT / "liujianmaocao" / "LiuJianMaoCao-Regular.ttf", cat="手写"),
    dict(key="lxgwwenkai", cn="霞鹜文楷", en="LXGW WenKai",
         file=ROOT / "lxgwwenkai" / "LXGWWenKai-Regular.ttf", cat="书法"),
    dict(key="yozai", cn="悠哉", en="Yozai",
         file=ROOT / "yozai" / "Yozai-Regular.ttf", cat="手写", optional=True),
    dict(key="zcoolkuaile", cn="站酷快乐体", en="ZCOOL KuaiLe",
         file=ROOT / "zcoolkuaile" / "ZCOOLKuaiLe-Regular.ttf", cat="展示"),
    dict(key="zcoolxiaowei", cn="站酷小薇体", en="ZCOOL XiaoWei",
         file=ROOT / "zcoolxiaowei" / "ZCOOLXiaoWei-Regular.ttf", cat="展示"),
    dict(key="huangyou", cn="站酷庆科黄油体", en="ZCOOL QingKe HuangYou",
         file=ROOT / "zcoolqingkehuangyou" / "ZCOOLQingKeHuangYou-Regular.ttf", cat="展示"),
    dict(key="smileysans", cn="得意黑", en="Smiley Sans",
         file=ROOT / "smileysans" / "SmileySans-Oblique.ttf", cat="展示"),
    dict(key="notoserifsc", cn="思源宋体", en="Noto Serif SC",
         file=Path(r"C:\Windows\Fonts\NotoSerifSC-VF.ttf"), cat="宋体", vf=True),
]
BY_KEY = {f["key"]: f for f in FONTS}

# 选择器方案图里假设新内置的 4 款中文
NEW_KEYS = ["lxgwwenkai", "smileysans", "zcoolkuaile", "notoserifsc"]
# 选择器卡片顺序（现有 6 款 + 新 4 款）
SELECTOR_ORDER = ["mashanzheng", "longcang", "lxgwwenkai", "smileysans",
                  "zcoolkuaile", "notoserifsc", "sans", "default",
                  "playfair", "montserrat"]
# 随样式/系统无衬线/Playfair/Montserrat 没有中文轮廓，渲染样字时回退系统字体
LATIN = {"sans", "default", "playfair", "montserrat"}
LATIN_FONTS = {
    "sans": dict(key="sans", cn="系统无衬线", en="Roboto / MiSans", cat="现代"),
    "default": dict(key="default", cn="随样式", en="follow style", cat="现代"),
    "playfair": dict(key="playfair", cn="Playfair 斜体", en="Playfair Display", cat="西文"),
    "montserrat": dict(key="montserrat", cn="Montserrat 斜体", en="Montserrat", cat="西文"),
}
# 方案图里选中的字体（示意一款新字体的选中态）
CHEVRON_SEL = "lxgwwenkai"


# ================================================================ GB2312 统计
def gb_hanzi():
    """用 gb2312 编码枚举双字节区，返回 (一级 3755, 二级 3008) 字符列表。"""
    l1, l2 = [], []
    for lead in range(0xB0, 0xD8):          # 一级：区 16–55
        for trail in range(0xA1, 0xFF):
            try:
                l1.append(bytes([lead, trail]).decode("gb2312"))
            except UnicodeDecodeError:
                pass
    for lead in range(0xD8, 0xF8):          # 二级：区 56–87
        for trail in range(0xA1, 0xFF):
            try:
                l2.append(bytes([lead, trail]).decode("gb2312"))
            except UnicodeDecodeError:
                pass
    assert len(l1) == 3755 and len(l2) == 3008, (len(l1), len(l2))
    return l1, l2


_GB1, _GB2 = gb_hanzi()
_GB1_SET, _GB2_SET = set(_GB1), set(_GB2)


def missing_gb2312(cmap):
    """返回 (一级缺字数, 二级缺字数)。cmap 是 fontTools 的字符映射字典。"""
    m1 = sum(1 for ch in _GB1 if ord(ch) not in cmap)
    m2 = sum(1 for ch in _GB2 if ord(ch) not in cmap)
    return m1, m2


def subset_text():
    """子集字符集：GB2312 全部汉字 + ASCII 可打印 + 常用中文标点。"""
    chars = set(_GB1) | set(_GB2) | set(chr(c) for c in range(0x20, 0x7F)) | set(GB_PUNCT)
    return "".join(sorted(chars))


def read_names(font):
    """读 name 表：返回 (版权, 家族, 许可, 许可地址)。"""
    n = font["name"]

    def g(i):
        s = n.getDebugName(i)
        return (s or "").strip()

    return g(0), g(1), g(13), g(14)


def lic_short(lic, cpr):
    """许可摘要：识别 SIL OFL，其余截断。"""
    text = " ".join([lic or "", cpr or ""])
    if "OFL" in text or "Open Font License" in text:
        return "SIL OFL 1.1"
    return (lic or cpr or "?")[:20]


def font_missing(f):
    """GB2312 缺字统计（每个字体只打开一次，结果挂在登记项上）。"""
    if f.get("_missing") is None:
        from fontTools.ttLib import TTFont
        font = TTFont(str(f["file"]), lazy=True)
        f["_missing"] = missing_gb2312(font.getBestCmap())
        f["_names"] = read_names(font)
        font.close()
    return f["_missing"]


def font_license(f):
    """许可摘要。"""
    font_missing(f)
    cpr, _fam, lic, _url = f["_names"]
    return lic_short(lic, cpr)


def subset_font(src, key):
    """用 fontTools.subset 裁一版 GB2312+ASCII+常用标点，返回裁后字节数。"""
    SUBSET.mkdir(parents=True, exist_ok=True)
    txt = Path(tempfile.gettempdir()) / "pw_gb2312_text.txt"
    txt.write_text(subset_text(), encoding="utf-8")
    out = SUBSET / (Path(src).stem + ".subset.ttf")
    cmd = [sys.executable, "-I", "-m", "fontTools.subset", str(src),
           f"--output-file={out}", f"--text-file={txt}"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("子集失败:", r.stderr[-300:])
        return 0
    return out.stat().st_size


def check():
    """核对全部登记字体；>10 MB 的裁一版 GB2312 子集并记录大小。"""
    print(f"{'字体':<10}{'文件':<36}{'原始':>8}{'子集':>8}{'一级缺':>7}{'二级缺':>7}  许可")
    for f in FONTS:
        p = f["file"]
        if not p.exists():
            tag = "（可选，未下载成功，跳过）" if f.get("optional") else "（缺失！）"
            print(f"{f['cn']:<10}{p.name:<36}{tag}")
            continue
        try:
            from fontTools.ttLib import TTFont
            font = TTFont(str(p), lazy=True)
            cmap = font.getBestCmap()
        except Exception as e:                     # 打不开的字体不放进样张
            print(f"{f['cn']:<10}{p.name:<36}打不开：{e}")
            continue
        m1, m2 = missing_gb2312(cmap)
        cpr, fam, lic, url = read_names(font)
        font.close()
        size = p.stat().st_size
        sub = ""
        if size > 10 * 1024 * 1024:
            n = subset_font(p, f["key"])
            sub = f"{n / 1048576:6.1f}M" if n else "  失败"
        print(f"{f['cn']:<10}{p.name:<36}{size / 1048576:6.1f}M{sub:>9}"
              f"{m1:>7}{m2:>7}  {lic_short(lic, cpr)}")
        if cpr:
            print(f"    版权: {cpr[:92]}")
        if lic:
            print(f"    许可: {lic[:92]}")
        if url:
            print(f"    地址: {url[:92]}")
        lack = [ch for ch in "风景如画" if ord(ch) not in cmap]
        if lack:
            print(f"    签名用字缺：{''.join(lack)}")
    print("GB2312 一级 3755 字 / 二级 3008 字；子集输出目录：" + str(SUBSET))


# ================================================================ 出图部分
PILL_CACHE = {}


def pill_font(path, px, vf=False):
    """Pillow 字体缓存：同一文件每种字号只加载一次。"""
    key = (str(path), px, vf)
    if key not in PILL_CACHE:
        f = ImageFont.truetype(str(path), px)
        if vf:
            try:
                f.set_variation_by_name("Regular")
            except Exception:
                try:
                    f.set_variation_by_axes([400])
                except Exception:
                    pass
        PILL_CACHE[key] = f
    return PILL_CACHE[key]


def mock():
    """出全部 6 张预览图。"""
    import android_tone_panel_mock as base
    globals()["base"] = base
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sample_sheet("00_样张_深色背景", "P1092865.JPG", "字体候选样张 · 深色背景（日落）")
    sample_sheet("01_样张_浅色背景", "P1092826.JPG", "字体候选样张 · 浅色背景（绿树）")
    screen_a()
    screen_b()
    screen_c()
    compare()
    print("全部完成 →", OUT_DIR)


# ---------------------------------------------------------------- 样张网格
CELL_W, CELL_H = 530, 350          # 每格照片裁切（1× 输出尺寸）
SS = 2                             # 样张 2× 超采样
STRIP_H = 160                      # 白底信息条高（1×）
TITLE_H = 64                       # 顶部标题行高（1×）


def sample_sheet(suffix, photo_name, title):
    """3 列样张网格：每格 = 530×350 照片裁切 + 白底信息条 + 大样字。"""
    base = globals()["base"]
    fonts = _avail_fonts()
    cols, margin, gap = 3, 24, 20
    cell_h = CELL_H + STRIP_H
    rows = math.ceil(len(fonts) / cols)
    W1 = margin * 2 + CELL_W * cols + gap * (cols - 1)
    H1 = margin * 2 + TITLE_H + rows * cell_h + gap * (rows - 1)
    im = Image.new("RGB", (W1 * SS, H1 * SS), (245, 243, 248))
    d = ImageDraw.Draw(im)

    def bold_font(px):
        return ImageFont.truetype(base.FONT_BOLD, px)

    def reg_font(px):
        return ImageFont.truetype(base.FONT_REG, px)

    def T2(xy, s, px, color, anchor="lm", fnt=None):
        """按 1× 设计坐标写字（内部 ×2 超采样）。"""
        d.text((xy[0] * SS, xy[1] * SS), s,
               font=fnt or reg_font(px * SS), fill=color, anchor=anchor)

    # 标题行
    T2((margin, margin + 22), title, 26, base.INK, fnt=bold_font(26 * SS))
    T2((W1 - margin, margin + 24), "右下白色签名 = 艺术字体样式（字号=短边×0.048）",
       17, base.MUTED, anchor="rm")

    # 照片裁切只算一次，整页复用（2× 裁切 1060×700）
    crop = base.center_crop(base.load_photo(PHOTO_DIR / photo_name, 2400),
                            CELL_W * SS, CELL_H * SS)

    for i, f in enumerate(fonts):
        col, row = i % cols, i // cols
        x0 = margin + col * (CELL_W + gap)
        y0 = margin + TITLE_H + row * (cell_h + gap)
        cell = crop.copy()
        draw_signature(cell, f)
        im.paste(cell, (x0 * SS, y0 * SS))
        d.rectangle((x0 * SS, y0 * SS, (x0 + CELL_W) * SS, (y0 + CELL_H) * SS),
                    outline=base.BORDER, width=SS)
        # ---- 白底信息条 ----
        sy = y0 + CELL_H                                    # 信息条顶（1×）
        d.rectangle((x0 * SS, sy * SS, (x0 + CELL_W) * SS, (y0 + cell_h) * SS),
                    fill=(255, 255, 255))
        T2((x0 + 14, sy + 22), f["cn"], 25, base.INK, fnt=bold_font(25 * SS))
        if f.get("builtin"):                                # 已内置徽标
            bw = _tw("已内置", 15) + 22
            bx = x0 + CELL_W - 14 - bw
            d.rounded_rectangle((bx * SS, (sy + 11) * SS, (bx + bw) * SS, (sy + 33) * SS),
                                radius=11 * SS, fill=(235, 230, 251),
                                outline=(83, 69, 186), width=SS)
            T2((bx + bw / 2, sy + 22.5), "已内置", 15, base.ACCENT, anchor="mm")
        size_mb = f["file"].stat().st_size / 1048576
        T2((x0 + 14, sy + 54), f"{f['en']} · {size_mb:.1f} MB · {font_license(f)}",
           17, base.MUTED)
        m1, m2 = font_missing(f)
        T2((x0 + 14, sy + 80), f"GB2312 缺 {m1 + m2} 字（一级 {m1} / 二级 {m2}）",
           17, base.MUTED)
        # 大样字：40px 起，放不下就缩小
        sample = "风景如画 山川湖海 人间烟火"
        px = 40
        while px > 28 and pill_font(f["file"], px * SS, f.get("vf", False)).getlength(sample) / SS > CELL_W - 28:
            px -= 1
        T2((x0 + 14, sy + 128), sample, px, base.INK,
           fnt=pill_font(f["file"], px * SS, f.get("vf", False)))

    out = OUT_DIR / f"字体候选_{suffix}.png"
    im.resize((W1, H1), Image.LANCZOS).save(out)
    print("已生成", out)


def _tw(s, px):
    """系统字体测宽（1× px），用于徽标等 UI 元素。"""
    base = globals()["base"]
    return ImageFont.truetype(base.FONT_REG, int(px * SS)).getlength(s) / SS


def draw_signature(cell, f):
    """在照片裁切右下角画白色签名（带柔和阴影），字号 = 短边×0.048。"""
    base = globals()["base"]
    w, h = cell.size                       # 2× 裁切 1060×700
    px = int(round(h * 0.048))             # 700×0.048 ≈ 34px（2×）
    ft = None
    if f.get("file") is not None and f["key"] not in LATIN:
        try:
            ft = pill_font(f["file"], px, f.get("vf", False))
        except Exception:
            ft = None
    if ft is None:                         # 加载失败回退系统字体（不应出现）
        ft = ImageFont.truetype(base.FONT_REG, px)
    s = "风景如画"
    x, y = w - 40, h - 30
    # 阴影参数与 App 一致（WatermarkRenderer.setTextShadow）：
    # 半径 = 字号×0.16，纵向偏移 = 字号×0.06，透明度为文字的 80%
    layer = Image.new("RGBA", cell.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.text((x, y + max(1, round(px * 0.06))), s, font=ft,
            fill=(40, 40, 48, 204), anchor="rs")
    layer = layer.filter(ImageFilter.GaussianBlur(max(2, round(px * 0.16))))
    ImageDraw.Draw(layer).text((x, y), s, font=ft, fill=(255, 255, 255, 255),
                               anchor="rs")
    cell.paste(layer, (0, 0), layer)


def _avail_fonts():
    """登记表里文件齐备且能打开的字体（fontTools + Pillow 双重校验）。"""
    out = []
    for f in FONTS:
        if not f["file"].exists():
            print("跳过（缺文件）:", f["cn"])
            continue
        try:
            font_missing(f)                       # fontTools 能打开（顺带缓存统计）
            pill_font(f["file"], 32, f.get("vf", False))   # Pillow 也能打开
        except Exception as e:
            print("跳过（打不开）:", f["cn"], e)
            continue
        out.append(f)
    return out


# ---------------------------------------------------------------- 编辑页框架
PANEL_AB = 264      # 方案 A/B 面板高度（与「位置」页带范围切换一致）
PANEL_C = 145       # 方案 C 字体页只剩入口时的面板高度
# 面板内部结构：签名输入框 42 + 标签行 38 + 分隔线 1，页面再留 8dp 上边距
SIG_H, TABS_H, PAGE_TOP = 42, 38, 8


def layout_text(panel_h):
    """文字工具页布局（无结果行）：返回各区块 y（dp）。"""
    b = globals()["base"]
    fixed = (b.STATUS_H + b.HEADER_H + b.VF_MARGIN + b.THUMB_GAP + b.THUMB_H
             + b.NAV_H + b.DIVIDER_GAP + b.DIVIDER_H + b.DOCK_H)
    vf_h = b.H_DP - fixed - panel_h
    vf_y = b.STATUS_H + b.HEADER_H + b.VF_MARGIN
    thumb_y = vf_y + vf_h + b.THUMB_GAP
    nav_y = thumb_y + b.THUMB_H
    divider_y = nav_y + b.NAV_H + b.DIVIDER_GAP
    panel_y = divider_y + b.DIVIDER_H
    return dict(vf_y=vf_y, vf_h=vf_h, thumb_y=thumb_y, nav_y=nav_y,
                divider_y=divider_y, panel_y=panel_y, dock_y=panel_y + panel_h)


def status(d, name):
    b = globals()["base"]
    b.status_bar(d, f"安卓版 1.3.x · 界面预览（示意图）· {name}")


def thumb_strip2(im, d, y):
    """缩略图条：当前照片（选中）+ 另一张 + 加号。"""
    b = globals()["base"]
    x = 12
    for i, n in enumerate(("P1092865", "P1092826")):
        sel = i == 0
        b.rrect(d, x, y + 1, x + 52, y + 49, 9,
                fill=b.ACCENT if sel else b.CANVAS,
                outline=b.ACCENT if sel else b.BORDER, width=1)
        tile = b.rounded_photo(b.center_crop(b.load_photo(n + ".JPG", 320),
                                             b.dpx(42), b.dpx(42)), b.dpx(6))
        im.paste(tile, (b.dpx(x + 5), b.dpx(y + 6)), tile)
        x += 58
    b.chip(d, x, y + 1, 48, 48, "＋", 24, outlined=False)


def nav_row2(d, y, name):
    """导航行：文件名 + 详情/原图胶囊。"""
    b = globals()["base"]
    b.T(d, name, 12, b.MUTED, (20, y + 24), anchor="lm")
    b.chip(d, 252, y, 48, 48, "详情", 12, outlined=False)
    b.chip(d, 300, y, 48, 48, "原图", 12, outlined=False)


def editor_frame(im, d, panel_h, name):
    """画状态栏到分隔线的整页框架，返回布局字典。"""
    b = globals()["base"]
    L = layout_text(panel_h)
    status(d, name)
    b.header(d, b.STATUS_H)
    b.viewfinder(im, d, 12, L["vf_y"], b.W_DP - 24, L["vf_h"],
                 b.load_photo("P1092865.JPG", 2400))
    thumb_strip2(im, d, L["thumb_y"])
    nav_row2(d, L["nav_y"], "P1092865.RW2")
    b.divider(d, L["divider_y"])
    return L


def sig_input(d, y):
    """签名输入框 42dp。"""
    b = globals()["base"]
    b.rrect(d, 16, y, 344, y + SIG_H, 12, fill=b.WHITE, outline=b.BORDER, width=1)
    b.T(d, "风景如画", 16, b.INK, (30, y + SIG_H / 2), anchor="lm")


def text_tabs(d, y, sel_idx=1):
    """位置/字体/外观 标签行 38dp + 1dp 分隔线。"""
    b = globals()["base"]
    labels = ["位置", "字体", "外观"]
    each = b.W_DP / 3
    for i, t in enumerate(labels):
        cx = each * i + each / 2
        sel = i == sel_idx
        b.T(d, t, 14, b.INK if sel else b.MUTED, (cx, y + 19), anchor="mm")
        if sel:
            uy = y + 35
            d.rectangle((b.dpx(cx - 24), b.dpx(uy), b.dpx(cx + 24), b.dpx(uy + 2)),
                        fill=b.ACCENT)
    d.rectangle((0, b.dpx(y + TABS_H), b.dpx(b.W_DP), b.dpx(y + TABS_H + 1)),
                fill=b.BORDER)


def selector_fonts():
    """选择器图里的 10 款（含无文件路径的拉丁/系统项；文件打不开的跳过）。"""
    out = []
    for k in SELECTOR_ORDER:
        if k in LATIN:
            out.append(LATIN_FONTS[k])
            continue
        f = BY_KEY[k]
        try:
            font_missing(f)
            pill_font(f["file"], 32, f.get("vf", False))
        except Exception as e:
            print("选择器跳过（打不开）:", f["cn"], e)
            continue
        out.append(f)
    return out


def draw_card_sample(d, cx, cy, sp, f):
    """卡片样字：中文字体用自身轮廓，拉丁/系统项或加载失败时回退 MiSans。"""
    b = globals()["base"]
    ft = None
    if f["key"] not in LATIN and f.get("file") is not None:
        try:
            ft = pill_font(f["file"], b.dpx(sp), f.get("vf", False))
        except Exception:
            ft = None
    if ft is None:
        b.T(d, "风景如画", sp, b.INK, (cx, cy), anchor="mm")
    else:
        d.text((b.dpx(cx), b.dpx(cy)), "风景如画", font=ft, fill=b.INK, anchor="mm")


def font_card(d, x, y, w, h, f, sp, selected=False):
    """字体卡片：样字 + 名称；选中 SELECTED 底 + ACCENT 描边（chipBackground）。"""
    b = globals()["base"]
    b.rrect(d, x, y, x + w, y + h, 10,
            fill=b.SELECTED if selected else b.CANVAS,
            outline=b.ACCENT if selected else b.BORDER, width=1)
    draw_card_sample(d, x + w / 2, y + h * 0.42, sp, f)
    b.T(d, f["cn"], 11, b.ACCENT if selected else b.MUTED,
        (x + w / 2, y + h * 0.77), anchor="mm")


# ---------------------------------------------------------------- 方案 A/B/C
def screen_a():
    """方案 A：分类胶囊 + 横向卡片带（面板 264dp）。"""
    b = globals()["base"]
    im, d = b.new_canvas()
    L = editor_frame(im, d, PANEL_AB, "方案A · 分类横滑")
    panel, pd = b.clip_layer(b.W_DP, PANEL_AB)
    sig_input(pd, 0)
    text_tabs(pd, SIG_H)
    y = SIG_H + TABS_H + 1 + PAGE_TOP          # 页面内容起点 89
    # 分类胶囊行
    x = 16.0
    for cat in ("全部", "手写", "书法", "现代"):
        w = b.TW(cat, 13) + 26
        b.chip(pd, x, y, w, 32, cat, 13, selected=(cat == "全部"))
        x += w + 6
    # 横向卡片带：第 4 张起被面板裁切，示意可滑动
    cy = y + 32 + 12
    x = 16.0
    for f in selector_fonts()[:6]:
        font_card(pd, x, cy, 104, 86, f, 19, selected=(f["key"] == CHEVRON_SEL))
        x += 104 + 7
    b.T(pd, "左右滑动查看全部 10 款", 12, b.MUTED,
        (b.W_DP / 2, cy + 86 + 26), anchor="mm")
    im.paste(panel, (0, b.dpx(L["panel_y"])))
    b.dock_bar(d, L["dock_y"], selected="TEXT")
    finish_selector(im, "方案A_分类横滑")


def screen_b():
    """方案 B：两列网格（卡片 160×84，样字 22sp），一屏 4 款 + 滚动条。"""
    b = globals()["base"]
    im, d = b.new_canvas()
    L = editor_frame(im, d, PANEL_AB, "方案B · 两列网格")
    panel, pd = b.clip_layer(b.W_DP, PANEL_AB)
    sig_input(pd, 0)
    text_tabs(pd, SIG_H)
    y0 = SIG_H + TABS_H + 1 + PAGE_TOP         # 89
    cw, ch, gx, gy = 160, 84, 8, 7
    for i, f in enumerate(selector_fonts()):
        col, row = i % 2, i // 2
        font_card(pd, 16 + col * (cw + gx), y0 + row * (ch + gy), cw, ch, f, 22,
                  selected=(f["key"] == CHEVRON_SEL))
    # 右缘细滚动条：示意列表可继续下滚
    b.rrect(pd, 353, y0 + 4, 355, y0 + 96, 1, fill=(130, 125, 138))
    im.paste(panel, (0, b.dpx(L["panel_y"])))
    b.dock_bar(d, L["dock_y"], selected="TEXT")
    finish_selector(im, "方案B_两列网格")


def screen_c():
    """方案 C：字体页只留「更多字体 ›」入口；点开是全屏字体列表面板。"""
    b = globals()["base"]
    im, d = b.new_canvas()
    L = editor_frame(im, d, PANEL_C, "方案C · 全屏字体页")
    panel, pd = b.clip_layer(b.W_DP, PANEL_C)
    sig_input(pd, 0)
    text_tabs(pd, SIG_H)
    y = SIG_H + TABS_H + 1 + PAGE_TOP          # 89
    b.rrect(pd, 16, y, 344, y + 48, 12, fill=b.CANVAS, outline=b.BORDER, width=1)
    b.T(pd, "更多字体", 14, b.INK, (30, y + 24), anchor="lm")
    b.T(pd, "10 款", 12, b.MUTED, (324, y + 24), anchor="rm")
    b.line(pd, [(334, y + 18), (340, y + 24), (334, y + 30)], b.MUTED, 1.6)
    im.paste(panel, (0, b.dpx(L["panel_y"])))
    b.dock_bar(d, L["dock_y"], selected="TEXT")
    # ---- 全屏字体面板（盖在编辑页上） ----
    fullscreen_fonts(im, d)
    finish_selector(im, "方案C_全屏字体页")


def fullscreen_fonts(im, d):
    """盖在编辑页上的字体选择面板：顶部露出取景器、底部保留工具栏，
    中部按分类列出全部字体，每行 26sp 签名 + 名称；列表超出即裁切，示意可滚动。"""
    b = globals()["base"]
    top, bottom = 200, 736          # 面板上下边（上留取景器、下留工具栏）
    # 假阴影 + 面板体（顶部圆角 24）
    b.rrect(d, 6, top + 4, b.W_DP - 6, bottom + 6, 24, fill=b.BORDER)
    d.rounded_rectangle((0, b.dpx(top), b.dpx(b.W_DP), b.dpx(bottom)),
                        radius=b.dpx(24), fill=b.SURFACE, outline=b.BORDER,
                        width=b.dpx(1))
    b.drag_handle(d, top + 4)
    hy = top + 30
    b.T(d, "‹", 22, b.INK, (24, hy + 14), anchor="mm")
    b.T(d, "选择字体", 16, b.INK, (b.W_DP / 2, hy + 14), anchor="mm", bold=True)
    b.T(d, "10 款", 12, b.MUTED, (344, hy + 14), anchor="rm")
    d.rectangle((0, b.dpx(hy + 32), b.dpx(b.W_DP), b.dpx(hy + 33)), fill=b.BORDER)
    groups = [
        ("手写", ["longcang", "zcoolkuaile"]),
        ("书法", ["mashanzheng", "lxgwwenkai"]),
        ("现代", ["smileysans", "sans"]),
        ("宋体", ["notoserifsc"]),
        ("西文", ["playfair", "montserrat"]),
        ("默认", ["default"]),
    ]
    all_f = {f["key"]: f for f in selector_fonts()}
    # 列表画进裁剪图层，超出面板底边的内容被裁掉（示意可滚动）
    content_top = hy + 33                    # 标题行分隔线
    layer, ld = b.clip_layer(b.W_DP, bottom - content_top)
    y = 12                                   # 相对列表图层顶部
    for gname, keys in groups:
        b.T(ld, gname, 13, b.MUTED, (20, y + 16), anchor="lm", bold=True)
        y += 34
        for k in keys:
            f = all_f.get(k)
            if f is None:
                continue
            sel = k == CHEVRON_SEL
            if k in LATIN:
                b.T(ld, "风景如画", 26, b.INK, (24, y + 31), anchor="lm")
            else:
                try:
                    ft = pill_font(f["file"], b.dpx(26), f.get("vf", False))
                except Exception:
                    ft = None
                if ft is None:
                    b.T(ld, "风景如画", 26, b.INK, (24, y + 31), anchor="lm")
                else:
                    ld.text((b.dpx(24), b.dpx(y + 31)), "风景如画", font=ft,
                            fill=b.INK, anchor="lm")
            if sel:      # 选中：名称 ACCENT 加粗 + 右侧小圆点
                b.T(ld, f["cn"], 12, b.ACCENT, (308, y + 31), anchor="rm", bold=True)
                b.circle(ld, 330, y + 31, 3, fill=b.ACCENT)
            else:
                b.T(ld, f["cn"], 12, b.MUTED, (336, y + 31), anchor="rm")
            y += 62
        y += 4
    im.paste(layer, (0, b.dpx(content_top)))
    # 「现代」一行的字体在面板底边被裁切（只露上半截），示意可继续滚动


def finish_selector(im, name):
    b = globals()["base"]
    out = OUT_DIR / f"字体选择器_{name}.png"
    im.resize(b.OUT_PX, Image.LANCZOS).save(out)
    print("已生成", out)


# ---------------------------------------------------------------- 对比图
def compare():
    """三方案一行排开，每台手机上方加中文小标题。"""
    b = globals()["base"]
    items = [
        ("字体选择器_方案A_分类横滑.png", "A · 分类胶囊 + 横向卡片带"),
        ("字体选择器_方案B_两列网格.png", "B · 两列网格 · 一屏 4 款"),
        ("字体选择器_方案C_全屏字体页.png", "C · 更多字体 · 全屏列表"),
    ]
    tw, th, title_h, gap, margin = 720, 1600, 64, 8, 8
    W = margin * 2 + len(items) * tw + (len(items) - 1) * gap
    H = margin * 2 + title_h + th
    sheet = Image.new("RGB", (W, H), (245, 243, 248))
    sd = ImageDraw.Draw(sheet)
    bold = ImageFont.truetype(b.FONT_BOLD, 34)
    for i, (fname, title) in enumerate(items):
        x = margin + i * (tw + gap)
        sd.text((x, margin + title_h // 2), title, font=bold, fill=b.INK, anchor="lm")
        im = Image.open(OUT_DIR / fname).resize((tw, th), Image.LANCZOS)
        sheet.paste(im, (x, margin + title_h))
        sd.rectangle((x - 1, margin + title_h - 1, x + tw, margin + title_h + th),
                     outline=b.BORDER, width=2)
    out = OUT_DIR / "字体选择器_98_对比.png"
    sheet.save(out)
    print("已生成", out)


# ================================================================ 入口
def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # 避免 GBK 控制台报错
    cmd = sys.argv[1] if len(sys.argv) > 1 else "mock"
    if cmd == "check":
        check()
    elif cmd == "mock":
        mock()
    else:
        print("用法: py -3 -I devtests/android_font_mock.py [check|mock]")


if __name__ == "__main__":
    main()
