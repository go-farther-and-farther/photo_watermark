# -*- coding: utf-8 -*-
"""照片浏览 · 相册页改版示意图生成脚本。

按用户手机真实分辨率 1260×2800（360×800dp，密度 3.5）合成，
界面元素按 FolderBrowserPage.java 的 dp 尺寸和颜色常量绘制。
这是示意图，不是真机截图——每张图状态栏左侧都有标注。
绘图助手复用 android_tone_panel_mock.py（导入方式，不改动它）。

运行：py -3 devtests/android_album_page_mock.py
输出：devtests/安卓预览/相册页_*.png，共 5 张 1260×2800：
    00 方案一 · 相册列表（两页制：先列相册，再平铺）
    01 方案一 · 全部照片平铺（筛选/多选/底部导入）
    02 方案二 · 平铺 + 相册下拉（QQ 发图式，一屏直接看图）
    03 无权限引导（READ_MEDIA_IMAGES 拒绝后的相册页状态）
    04 文件夹页 · 格式补全后（JPEG/PNG 筛选改「图片」，HEIC/WEBP 可见）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from PIL import Image, ImageDraw

import android_tone_panel_mock as base
from android_tone_panel_mock import (  # noqa: F401  颜色与绘图助手
    ACCENT, BORDER, CANVAS, INK, MUTED, SELECTED, SURFACE, WHITE,
    P, W_DP, H_DP, W_PX, H_PX, OUT_PX,
    T, TW, rrect, circle, line, new_canvas, center_crop, rounded_photo,
    load_photo, status_bar, chip,
)

OUT_DIR = base.OUT_DIR

STATUS_H = 31      # 系统状态栏（示意）
HEADER_H = 54      # 顶栏
TABS_H = 46        # 相册/文件夹 切换行
CARD_H = 48        # 路径卡（当前相册/文件夹）
CHIPS_H = 44       # 筛选行
TILE_H = 132       # 照片瓦片（FolderBrowserPage.tileHeightDp 默认值）
FOOTER_H = 60      # 底部已选/导入行


# ---------------------------------------------------------------- 本脚本控件
def finish(im, name):
    path = OUT_DIR / f"相册页_{name}.png"
    im.resize(OUT_PX, Image.LANCZOS).save(path)
    print("已生成", path)


def header(d):
    """顶栏：‹ + 照片浏览 + 分隔线。"""
    top = STATUS_H
    cy = top + HEADER_H / 2
    line(d, [(28, cy - 8), (20, cy), (28, cy + 8)], INK, 2.2)
    T(d, "照片浏览", 18, INK, (W_DP / 2, cy), anchor="mm", bold=True)
    d.rectangle((0, dpx(top + HEADER_H), dpx(W_DP), dpx(top + HEADER_H + 1)), fill=BORDER)
    return top + HEADER_H + 1


def tabs(d, y, selected):
    """相册/文件夹 切换胶囊，样式沿用筛选 chip：选中 SELECTED 底 + ACCENT。"""
    for name, x0 in (("相册", 16), ("文件夹", 108)):
        on = name == selected
        rrect(d, x0, y, x0 + 84, y + 36, 13,
              fill=SELECTED if on else CANVAS,
              outline=ACCENT if on else BORDER, width=1)
        T(d, name, 12, ACCENT if on else INK, (x0 + 42, y + 18.5), anchor="mm", bold=True)
    return y + 36


def location_card(d, y, name, action, arrow=False):
    """路径卡：左侧当前位置，右侧「换文件夹 / 换相册」。arrow=True 时在名字前画下拉三角。"""
    rrect(d, 16, y, 344, y + CARD_H, 13, fill=SURFACE, outline=BORDER, width=1)
    cy = y + CARD_H / 2
    x0 = 28
    if arrow:   # MiSans 没有 ▾ 字形，用多边形画
        d.polygon([(dpx(x0), dpx(cy - 5)), (dpx(x0 + 9), dpx(cy - 5)), (dpx(x0 + 4.5), dpx(cy + 1))],
                  fill=INK)
        x0 += 18
    T(d, name, 15, INK, (x0, cy), anchor="lm", bold=True)
    T(d, action, 13, ACCENT, (332, cy), anchor="rm")
    return y + CARD_H


def chips_row(d, y, selected):
    """筛选行：全部 / RAW / 图片 + 时间↓。文件夹页沿用，名称把 JPEG/PNG 改「图片」。"""
    labels = ["全部", "RAW", "图片"]
    widths = [68, 76, 88]
    x = 16
    for name, w in zip(labels, widths):
        chip(d, x, y, w, 36, name, sp=12, selected=(name == selected))
        x += w + 5
    T(d, "时间 ↓", 13, MUTED, (344, y + 18.5), anchor="rm")
    return y + CHIPS_H


def footer(d, picked):
    """底部：已选 N 张 + 导入胶囊，最底部画一条手势条。"""
    y = H_DP - FOOTER_H
    d.rectangle((0, dpx(y), dpx(W_DP), dpx(y + 1)), fill=BORDER)
    d.rectangle((0, dpx(y), dpx(W_DP), dpx(H_DP)), fill=SURFACE)
    T(d, f"已选 {picked} 张", 14, INK, (16, y + FOOTER_H / 2), anchor="lm")
    enabled = picked > 0
    rrect(d, 232, y + 8, 344, y + 52, 22,
          fill=ACCENT if enabled else CANVAS,
          outline=ACCENT if enabled else BORDER, width=1)
    label = f"导入 {picked} 张" if enabled else "导入"
    T(d, label, 14, WHITE if enabled else MUTED, (288, y + 30.5), anchor="mm", bold=True)
    # 手势条
    rrect(d, (W_DP - 108) / 2, H_DP - 9, (W_DP + 108) / 2, H_DP - 5, 2, fill=INK)
    return y


def photo_tile(im, d, x, y, checked, name, detail, photo):
    """照片瓦片，按 FolderBrowserPage.Tile 画：封面 + 文件名 + 类型·大小。"""
    w = 104
    rrect(d, x, y, x + w, y + TILE_H, 12,
          fill=SELECTED if checked else SURFACE,
          outline=ACCENT if checked else BORDER, width=1)
    cover = center_crop(photo, dpx(w - 8), dpx(84))
    cover = rounded_photo(cover, dpx(8))
    im.paste(cover, (dpx(x + 4), dpx(y + 4)), cover)
    T(d, name, 12, INK, (x + w / 2, y + 96.5), anchor="mm")
    T(d, detail, 10, MUTED, (x + w / 2, y + 116.5), anchor="mm")
    if checked:
        cx, cy = x + w - 14, y + 14
        circle(d, cx, cy, 11, fill=ACCENT, outline=WHITE, width=1.2)
        line(d, [(cx - 4.5, cy), (cx - 1.5, cy + 3), (cx + 4.5, cy - 3)], WHITE, 1.6)


def photo_grid(im, d, y0, tiles, checked_names=()):
    """三列照片网格，tiles = [(文件名, 类型·大小)]。"""
    for i, (name, detail) in enumerate(tiles):
        col, row = i % 3, i // 3
        x = 16 + col * 112
        y = y0 + row * 140
        photo = load_photo(photos[(i * 7) % len(photos)], 900)
        photo_tile(im, d, x, y, name in checked_names, name, detail, photo)


# 示例照片（只读 G100_101 的 JPG，与本仓库素材无关，不入库）
photos = [
    "P1092735.JPG", "P1092736.JPG", "P1092737.JPG", "P1092738.JPG",
    "P1092745.JPG", "P1092746.JPG", "P1092747.JPG", "P1092748.JPG",
    "P1092749.JPG", "P1092750.JPG", "P1092759.JPG", "P1092760.JPG",
    "P1092761.JPG", "P1092762.JPG", "P1092765.JPG", "P1092767.JPG",
]


# ================================================================ 方案一
def screen_album_list():
    """方案一 · 相册列表：第一项「全部照片」，下面按目录分相册。"""
    im, d = new_canvas()
    status_bar(d, "照片浏览 · 方案一 · 相册列表（示意图）")
    y = header(d)
    y = tabs(d, y + 6, "相册") + 10
    albums = [
        ("全部照片", "460 张"), ("相机", "386 张"),
        ("Nikon", "21 张"), ("Screenshots", "15 张"),
        ("微信", "8 张"), ("SnapBridge", "6 张"),
    ]
    for i, (name, count) in enumerate(albums):
        col, row = i % 2, i // 2
        x = 16 + col * 168
        yy = y + row * 194
        cover = load_photo(photos[(i * 5) % len(photos)], 900)
        cover = center_crop(cover, dpx(160), dpx(140))
        cover = rounded_photo(cover, dpx(10))
        rrect(d, x, yy, x + 160, yy + 186, 12, fill=SURFACE, outline=BORDER, width=1)
        im.paste(cover, (dpx(x + 4), dpx(yy + 4)), cover)
        T(d, name, 12, INK, (x + 80, yy + 160), anchor="mm")
        T(d, count, 10, MUTED, (x + 80, yy + 178), anchor="mm")
    footer(d, 0)
    finish(im, "00_方案一_相册列表")


def screen_album_flat():
    """方案一 · 进入「全部照片」后的平铺页：筛选 + 多选 + 导入。"""
    im, d = new_canvas()
    status_bar(d, "照片浏览 · 方案一 · 全部照片平铺（示意图）")
    y = header(d)
    y = tabs(d, y + 6, "相册") + 8
    y = location_card(d, y, "全部照片", "换相册") + 8
    y = chips_row(d, y, "全部") + 4
    tiles = [
        ("P1092735.JPG", "JPEG · 4.1 MB"), ("IMG_1101.HEIC", "HEIC · 3.2 MB"),
        ("P1092736.JPG", "JPEG · 4.4 MB"),
        ("P1092826.DNG", "RAW · 24.6 MB"), ("IMG_1098.WEBP", "WEBP · 0.9 MB"),
        ("P1092737.JPG", "JPEG · 4.2 MB"),
        ("Screenshot_1201.PNG", "PNG · 0.8 MB"), ("P1092738.JPG", "JPEG · 3.9 MB"),
        ("IMG_1102.HEIC", "HEIC · 3.6 MB"),
        ("P1092745.JPG", "JPEG · 4.0 MB"), ("P1092746.JPG", "JPEG · 4.3 MB"),
        ("P1092747.JPG", "JPEG · 4.1 MB"),
    ]
    photo_grid(im, d, y, tiles, checked_names={"P1092735.JPG", "IMG_1101.HEIC"})
    footer(d, 2)
    finish(im, "01_方案一_全部照片平铺")


def screen_album_dropdown():
    """方案二 · QQ 发图式：打开直接平铺，点顶部相册名弹出下拉列表。"""
    im, d = new_canvas()
    status_bar(d, "照片浏览 · 方案二 · 平铺 + 相册下拉（示意图）")
    y = header(d)
    y = tabs(d, y + 6, "相册") + 8
    y = location_card(d, y, "全部照片", "切换相册", arrow=True) + 8
    y = chips_row(d, y, "全部") + 4
    tiles = [
        ("P1092735.JPG", "JPEG · 4.1 MB"), ("IMG_1101.HEIC", "HEIC · 3.2 MB"),
        ("P1092736.JPG", "JPEG · 4.4 MB"),
        ("P1092826.DNG", "RAW · 24.6 MB"), ("IMG_1098.WEBP", "WEBP · 0.9 MB"),
        ("P1092737.JPG", "JPEG · 4.2 MB"),
        ("Screenshot_1201.PNG", "PNG · 0.8 MB"), ("P1092738.JPG", "JPEG · 3.9 MB"),
        ("IMG_1102.HEIC", "HEIC · 3.6 MB"),
    ]
    photo_grid(im, d, y, tiles, checked_names={"P1092735.JPG"})
    # 下拉相册列表浮层（盖在筛选行和第一行瓦片上）
    top = y - 40
    rrect(d, 19, top + 3, 347, top + 308, 12, fill=BORDER)          # 假阴影
    rrect(d, 16, top, 344, top + 304, 12, fill=SURFACE, outline=BORDER, width=1)
    albums = [("全部照片", "460 张"), ("相机", "386 张"), ("Nikon", "21 张"),
              ("Screenshots", "15 张"), ("微信", "8 张")]
    for i, (name, count) in enumerate(albums):
        ry = top + 12 + i * 56
        cover = load_photo(photos[(i * 3) % len(photos)], 600)
        cover = center_crop(cover, dpx(40), dpx(40))
        cover = rounded_photo(cover, dpx(8))
        im.paste(cover, (dpx(32), dpx(ry + 4)), cover)
        color = ACCENT if i == 0 else INK
        T(d, name, 13, color, (84, ry + 20), anchor="lm", bold=(i == 0))
        T(d, count, 11, MUTED, (332, ry + 20), anchor="rm")
        if i < len(albums) - 1:
            d.rectangle((dpx(32), dpx(ry + 48), dpx(328), dpx(ry + 49)), fill=BORDER)
    footer(d, 1)
    finish(im, "02_方案二_平铺加相册下拉")


# ================================================================ 权限与文件夹页
def screen_no_permission():
    """相册页无权限引导：说明 + 去授权按钮，文件夹页不受影响。"""
    im, d = new_canvas()
    status_bar(d, "照片浏览 · 相册页无权限引导（示意图）")
    y = header(d)
    tabs(d, y + 6, "相册")
    cy = 330
    # 两张叠起来的照片示意
    rrect(d, 128, cy - 60, 216, cy + 8, 12, fill=CANVAS, outline=BORDER, width=1.5)
    rrect(d, 144, cy - 44, 232, cy + 24, 12, fill=SURFACE, outline=ACCENT, width=2)
    circle(d, 172, cy - 20, 8, outline=ACCENT, width=2)
    line(d, [(152, cy + 14), (176, cy - 4), (192, cy + 8), (224, cy - 8)], ACCENT, 2)
    T(d, "无法读取系统相册", 19, INK, (W_DP / 2, cy + 72), anchor="mm", bold=True)
    T(d, "需要「照片和视频」权限，", 13, MUTED, (W_DP / 2, cy + 106), anchor="mm")
    T(d, "才能在这里看到手机里的全部照片。", 13, MUTED, (W_DP / 2, cy + 128), anchor="mm")
    T(d, "也可以切到「文件夹」页浏览已授权目录。", 13, MUTED,
      (W_DP / 2, cy + 150), anchor="mm")
    rrect(d, 108, cy + 156, 252, cy + 204, 22, fill=ACCENT)
    T(d, "去授权", 14, WHITE, (180, cy + 180.5), anchor="mm", bold=True)
    footer(d, 0)
    finish(im, "03_无权限引导")


def screen_folder_page():
    """文件夹页 · 格式补全后：JPEG/PNG 筛选改名「图片」，HEIC/WEBP 出现。"""
    im, d = new_canvas()
    status_bar(d, "照片浏览 · 文件夹页 · 格式补全（示意图）")
    y = header(d)
    y = tabs(d, y + 6, "文件夹") + 8
    y = location_card(d, y, "DCIM / Camera", "换文件夹") + 8
    y = chips_row(d, y, "图片") + 4
    tiles = [
        ("IMG_2026.HEIC", "HEIC · 3.8 MB"), ("IMG_2027.HEIC", "HEIC · 3.5 MB"),
        ("P1092735.JPG", "JPEG · 4.1 MB"),
        ("Screenshot_1201.PNG", "PNG · 0.8 MB"), ("IMG_2028.HEIC", "HEIC · 3.6 MB"),
        ("IMG_1098.WEBP", "WEBP · 0.4 MB"),
    ]
    photo_grid(im, d, y, tiles, checked_names={"IMG_2026.HEIC"})
    footer(d, 1)
    finish(im, "04_文件夹页_格式补全")


def dpx(v):  # base.dpx 的别名，保持本文件内调用一致
    return base.dpx(v)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    screen_album_list()
    screen_album_flat()
    screen_album_dropdown()
    screen_no_permission()
    screen_folder_page()


if __name__ == "__main__":
    main()
