# -*- coding: utf-8 -*-
"""人像组识别：人像连拍（漫展/合影）不适合多帧合成。

为什么单独判：现有"运动占比 > 15%"的门控只挡住大幅走动的画面；人物站定
摆姿势时位移很小，逐帧误差（呼吸、眨眼、头发、微动）却在 2x 放大后被当成
细节固定下来，得到的是"看起来合成过、实际糊/重影"的结果。所以需要一条
与人像相关的独立判据，在合成前就跳过整组。

判据（三项投票，≥2 项命中即判人像）：
  1. 肤色像素占比 ≥ 3%（YCbCr 阈值 + 形态学开运算去碎点）
  2. 最大人脸高度 ≥ 画面高度 8%（Haar 正脸 + 侧脸）
  3. HOG 行人检测到 ≥1 个超过画面 1% 的框
单独任一项都会误判：风景里也有假人脸（Haar 误检），暖色调场景也能触发
肤色，所以要求两项同时成立（2026-11-11 用 4 张漫展人像 + 4 张风景实测）。
"""
from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

SKIN_MIN_PCT = 3.0      # 肤色像素占比阈值（%）
FACE_MIN_H_PCT = 8.0    # 最大人脸高度占比阈值（%）
HOG_MIN_BOXES = 1       # HOG 行人框数量阈值
MIN_VOTES = 2           # 三项中至少命中几项判为人像

_CASCADES = None
_HOG = None
CASCADE_FILES = ('haarcascade_frontalface_default.xml', 'haarcascade_profileface.xml')


def _cascade_dirs():
    """级联文件可能的位置：源码运行、PyInstaller 单文件解包目录。

    打包时若忘了把 cv2/data 里的 XML 带上，人脸一项会静默失效（返回 0），
    仍可退化成"肤色 + 行人"两票，不会崩。
    """
    import sys

    dirs = []
    try:
        dirs.append(cv2.data.haarcascades)
    except Exception:                                  # noqa: BLE001
        pass
    dirs.append(str(Path(cv2.__file__).parent / 'data'))
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        dirs.append(str(Path(meipass) / 'cv2' / 'data'))
        dirs.append(str(Path(meipass) / 'data'))
    return [d for d in dict.fromkeys(dirs) if d]


def _load_detectors():
    global _CASCADES, _HOG
    if _CASCADES is None:
        found = []
        for d in _cascade_dirs():
            paths = [str(Path(d) / n) for n in CASCADE_FILES]
            hit = [p for p in paths if Path(p).is_file()]
            if len(hit) == len(paths):
                found = hit
                break
        _CASCADES = [cv2.CascadeClassifier(p) for p in found]
    if _HOG is None:
        hog = cv2.HOGDescriptor()
        hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
        _HOG = hog
    return _CASCADES, _HOG


def skin_fraction(rgb) -> float:
    """肤色像素占比（%）。RGB 顺序入参；碎点开运算去掉，避免噪点凑数。"""
    ycrcb = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2YCrCb)
    y, cr, cb = cv2.split(ycrcb)
    mask = (cr > 133) & (cr < 173) & (cb > 77) & (cb < 127) & (y > 40) & (y < 250)
    m = mask.astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    return float(m.mean()) / 255.0 * 100.0


def max_face_height_pct(gray) -> float:
    """最大人脸高度占画面高度（%）。半尺寸灰度上跑两条 Haar 级联。"""
    cascades, _ = _load_detectors()
    h, w = gray.shape[:2]
    min_side = max(24, w // 40)
    best = 0
    for cas in cascades:
        try:
            boxes = cas.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5,
                                         minSize=(min_side, min_side))
        except cv2.error:
            continue
        for (_x, _y, _fw, fh) in boxes:
            best = max(best, int(fh))
    return best / max(1, h) * 100.0


def hog_people(gray) -> int:
    """HOG 行人框里面积超过画面 1% 的个数（小框多是背景误检）。"""
    _, hog = _load_detectors()
    try:
        rects, _weights = hog.detectMultiScale(gray, winStride=(8, 8), padding=(8, 8), scale=1.05)
    except cv2.error:
        return 0
    area = gray.shape[0] * gray.shape[1]
    return int(sum(1 for (_x, _y, w, h) in rects if w * h > 0.01 * area))


def decide(skin_pct: float, face_h_pct: float, hog_boxes: int) -> dict:
    """三项投票：纯函数，便于单测（不依赖真实图像）。"""
    votes = [skin_pct >= SKIN_MIN_PCT,
             face_h_pct >= FACE_MIN_H_PCT,
             hog_boxes >= HOG_MIN_BOXES]
    return {'skin_pct': round(float(skin_pct), 2),
            'face_h_pct': round(float(face_h_pct), 1),
            'hog_boxes': int(hog_boxes),
            'votes': int(sum(votes)),
            'is_portrait': sum(votes) >= MIN_VOTES}


def analyze_rgb(rgb) -> dict:
    gray = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2GRAY)
    return decide(skin_fraction(rgb), max_face_height_pct(gray), hog_people(gray))


def load_small_rgb(path, max_side: int = 1200):
    """半尺寸解码到 ≤max_side 的 RGB 图（RAW 走 rawpy，JPG 走 imdecode）。"""
    import rawpy

    p = Path(path)
    if p.suffix.lower() in {'.jpg', '.jpeg', '.png', '.tif', '.tiff'}:
        img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise FileNotFoundError(f'无法读取: {p}')
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    else:
        with rawpy.imread(str(p)) as raw:
            rgb = raw.postprocess(half_size=True, use_camera_wb=True, no_auto_bright=True,
                                  output_bps=8, output_color=rawpy.ColorSpace.sRGB,
                                  gamma=(2.2, 4.5))
    h, w = rgb.shape[:2]
    if max(h, w) > max_side:
        s = max_side / max(h, w)
        rgb = cv2.resize(rgb, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    return rgb


def _sample_indices(n: int, k: int) -> list[int]:
    """等距抽样下标；n<=k 时全取。用于整组判定。"""
    if n <= 0:
        return []
    if n <= k:
        return list(range(n))
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


def group_is_portrait(files, sample: int = 0, max_scan: int = 16) -> tuple[bool, dict]:
    r"""整组判定：逐帧检测，任一帧成人像即判整组人像（命中即停）。

    为什么要逐帧而不是抽几帧：同一组里往往只有个别帧能检出（实测
    ZRZ9Z63\DSC_1040-1055 只有 1042/1043/1045 的 HOG 命中，
    Z30_101\DSC_8759-8763 只有 8762 命中），抽样必漏。
    组超过 max_scan 帧时等距抽 max_scan 帧，兼顾耗时。

    返回 (是否人像, 说明 dict)。解码失败/检测异常一律当作"不是人像"，
    绝不因为检测器问题把整组丢掉。
    """
    files = [Path(f) for f in files]
    if not files:
        return False, {}
    idx = _sample_indices(len(files), max(1, sample or max_scan))
    best = None
    for i in idx:
        try:
            rgb = load_small_rgb(files[i])
            info = analyze_rgb(rgb)
        except Exception as exc:                       # noqa: BLE001
            return False, {'error': f'{type(exc).__name__}: {exc}'}
        if best is None or info['votes'] > best['votes']:
            best = dict(info, frame=files[i].name)
        if info['is_portrait']:
            return True, best
    return False, best or {}
