#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""超分成品画质验收：100% 同位置裁切对照 + 客观指标参考（只读工具）

给"这批成品到底行不行"一个统一口径的验收流程：

- 参考帧与成品经 **同一条渲染管线** 出显示图（sr_process.render_srgb_preview +
  同一实测 cam_to_srgb 变换，先例见 sr_process.py 约 2146-2164 行的 DNG 对比分支：
  transform 从参考帧 derive_camera_to_srgb 实测，两边共用）；
- 裁切位置在参考帧 1x 网格上给定，成品侧自动换算 (x*scale, y*scale, w*scale, h*scale)
  —— 同位置同视野；两边各按自己的网格取块后最近邻放大并排出图；
- 输出客观指标：月亮口径（盘缘 PSF σ、σ/r、角秒）或风景口径（细节指数、噪声 σ、
  纹理能量），全部标注口径来源与局限。

边界（硬性约定）：
- 本工具对输入图 **只读**：不修改、不删除任何文件，输出只写到 out_dir；
- 自动指标 **仅参考，不作为删片依据**：删片走 blur_cull（回收站）那套人工流程，
  本工具不做任何删除；
- 大批量/真实批次的验收由用户另行指定，本模块只提供工具与口径。

用法：
    import sr_acceptance
    rep = sr_acceptance.compare_paths(r'参考.NEF', r'成品_2x.dng', r'D:\输出\验收')
    # 或命令行：
    #   python sr_acceptance.py --ref 参考.NEF --result 成品_2x.jpg --out 输出目录
    #   可加 --crop 1000,600,400,300（可多次）--kind auto|moon|landscape --zoom 3
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import cv2

import sr_moon
import sr_process
import quad_compare

# 报告与文档里的固定声明（硬性要求：自动指标不作为删片依据）
声明 = '自动指标仅参考，不作为删片依据；本工具不做任何删除'

_MOON_METRICS = None


def _load_moon_metrics():
    """延迟加载 devtests/moon_metrics（无 __init__.py，需手动加 devtests 目录，
    先例见 devtests/sr_ab_psd.py 顶部）。用到 find_disk / band_rms。"""
    global _MOON_METRICS
    if _MOON_METRICS is None:
        import sys
        # 本文件在 modules/ 下，devtests/ 是它的上上级目录
        p = str(Path(__file__).resolve().parent.parent / 'devtests')
        if p not in sys.path:
            sys.path.insert(0, p)
        import moon_metrics
        _MOON_METRICS = moon_metrics
    return _MOON_METRICS


# ================================================================ 小指标（口径来源见各 docstring）

def noise_sigma(tile):
    """平坦区噪声 σ = 1.4826 × MAD(tile − 5×5 盒式滤波)

    口径同 devtests/sr_resolution.py 的 noise_sigma：高通残差的稳健 σ，
    1.4826 把 MAD 换算回高斯噪声的标准差，抗场景结构与离群点污染。
    """
    t = np.asarray(tile, np.float32)
    hp = t - cv2.blur(t, (5, 5))
    return float(1.4826 * np.median(np.abs(hp - np.median(hp))))


def detail_index(gray):
    """细节指数 = 拉普拉斯响应的方差

    对模糊极敏感；但 **锐化/反卷积同样会抬高它**——细节指数变大不代表分辨率
    提升（分辨率证据需要 MTF/斜边或 PSD 高频段，本工具不做，见文档）。
    """
    g = np.asarray(gray, np.float32)
    return float(cv2.Laplacian(g, cv2.CV_32F).var())


def texture_energy(gray):
    """纹理能量 = std(g − GaussianBlur(g, σ=2))

    高频成分的总量：锐化会抬高，堆栈降噪会压低——两者方向相反，
    必须结合噪声 σ 一起读，不能单看。
    """
    g = np.asarray(gray, np.float32)
    hp = g - cv2.GaussianBlur(g, (0, 0), 2.0)
    return float(np.std(hp))


def flat_noise_sigma(gray, tile=64):
    """全帧平坦区噪声：分块算 noise_sigma，取最平 25% 分块的中位

    整帧直接算会被场景结构污染（口径同 noise_sigma 但只在平坦块上成立）；
    取 σ 最小的四分位中位，等效于"画面里最平的那批区域的噪声水平"。
    全部块都空（图太小）时退化为整帧一次 noise_sigma。
    """
    g = np.asarray(gray, np.float32)
    h, w = g.shape
    step = max(int(tile), 8)
    sigmas = []
    for y in range(0, max(h - step, 0) + 1, step):
        for x in range(0, max(w - step, 0) + 1, step):
            t = g[y:y + step, x:x + step]
            if t.size >= step * step // 2 and float(t.std()) > 0.0:
                sigmas.append(noise_sigma(t))
    if not sigmas:
        return noise_sigma(g)
    sigmas = np.sort(np.asarray(sigmas, np.float64))
    k = max(1, len(sigmas) // 4)
    return float(np.median(sigmas[:k]))


def _landscape_metrics(gray, flat_tile=None):
    """风景口径三件套：细节指数 / 噪声σ / 纹理能量（flat_tile=None 用整帧平坦分块）"""
    if flat_tile is None:
        noise = flat_noise_sigma(gray)
        noise_key = '噪声σ_最平25%分块中位'
    else:
        noise = noise_sigma(gray)
        noise_key = '噪声σ_MAD'
    return {'细节指数_拉普拉斯方差': detail_index(gray),
            noise_key: noise,
            '纹理能量': texture_energy(gray)}


# ================================================================ 工具函数

def _u8(arr01):
    """0..1 float → u8（四舍五入）"""
    return (np.clip(np.asarray(arr01, np.float32), 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def _jsonable(obj):
    """把 numpy 类型 / Path / NaN 转成 JSON 可序列化结构（NaN → null，避免非法 JSON）"""
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        f = float(obj)
        return None if not np.isfinite(f) else f
    if isinstance(obj, float) and not np.isfinite(obj):
        return None
    if isinstance(obj, np.ndarray):
        return _jsonable(obj.tolist())
    return obj


def _ratio(a, b):
    """成品/参考 比值；任一侧缺失（None）或分母≈0 时返回 None（JSON 里为 null）"""
    if a is None or b is None:
        return None
    a, b = float(a), float(b)
    if not np.isfinite(a + b) or abs(b) < 1e-12:
        return None
    return a / b


def _clamp_crop(c, h, w):
    """把 (x, y, w, h) 裁到图像边界内，返回整数四元组"""
    x, y, cw, ch = (int(v) for v in c)
    x = int(np.clip(x, 0, max(w - 1, 0)))
    y = int(np.clip(y, 0, max(h - 1, 0)))
    cw = int(np.clip(cw, 1, w - x))
    ch = int(np.clip(ch, 1, h - y))
    return x, y, cw, ch


# ================================================================ 月亮盘定位与月亮口径

def _resolve_disk(gray):
    """月亮盘定位：先 sr_moon.detect_bright_subject（暗背景+紧凑亮小目标）；

    它对主体占画面 >6% 会返回 None（裁切过的成品必中招，见 devdocs/月面锐度度量.md
    已知坑 9）——此时退 devtests/moon_metrics.find_disk（15% 阈值 + 外接圆），
    再加暗背景门槛（P90 ≤ 10% 峰值，口径同 sr_moon.DARK_P90_RATIO）防把亮风景
    误判成月亮。返回 (disk dict 或 None, 定位来源说明)。"""
    subj = sr_moon.detect_bright_subject(gray)
    if subj:
        return ({'cx': float(subj['cx']), 'cy': float(subj['cy']), 'r': float(subj['r'])},
                'sr_moon.detect_bright_subject')
    mm = _load_moon_metrics()
    d = mm.find_disk(gray)
    if d:
        cx, cy, r = d[0], d[1], d[2]
        p90 = float(np.percentile(gray, 90))
        peak = float(np.max(gray))
        if peak > 0 and p90 <= 0.10 * peak:
            return ({'cx': float(cx), 'cy': float(cy), 'r': float(r)},
                    'moon_metrics.find_disk（主体面积超 6% 被拒后的兜底）')
    return None, None


def _moon_metrics(gray, scale, disk, source):
    """月亮口径：盘缘 PSF σ（sr_moon.estimate_psf_sigma）+ 带限高频 RMS + 天空噪声

    - σ = 盘缘 10-90% 宽度 / 2.563（高斯边缘响应，口径同 devtests/moon_metrics.py）；
    - σ_原生等效 = σ / scale（2x 网格上的像素要除回倍率，月面锐度度量.md 坑 6）；
    - σ/r 与 角秒 = σ/r × 930：跨焦距/跨机身唯一可比的量（月亮按 1860″ 算）；
    - 盘内高频 RMS：mask 内高通（g − GaussianBlur σ=3px@1x；2x 侧用 σ=3×scale，
      保证带限到同一物理频率——moon_metrics.analyze 里那段 if False 死代码的修正版）；
    - 天空噪声：1.3~2.0r 环带内 6×MAD 剔星点后的 std（口径同 moon_metrics.analyze）。
    """
    cx, cy, r = disk['cx'], disk['cy'], disk['r']
    sigma, edge_px, quality = sr_moon.estimate_psf_sigma(gray, cx, cy, r)
    h, w = gray.shape
    yy, xx = np.mgrid[0:h, 0:w]
    rr2 = (xx - cx) ** 2 + (yy - cy) ** 2
    disk_mask = rr2 <= (0.85 * r) ** 2
    mm = _load_moon_metrics()
    hf = mm.band_rms(gray, disk_mask, 3.0 * scale) if disk_mask.any() else float('nan')
    sky = (rr2 > (1.3 * r) ** 2) & (rr2 < (2.0 * r) ** 2)
    sv = gray[sky]
    med = float(np.median(sv))
    mad = float(np.median(np.abs(sv - med))) * 1.4826
    keep = np.abs(sv - med) < 6 * max(mad, 1e-9)
    sky_noise = float(sv[keep].std()) if keep.sum() > 100 else float('nan')
    d = {'定位来源': source,
         '盘心': [float(cx), float(cy)],
         '半径_px': float(r),
         '盘缘10-90宽度_px': float(edge_px),
         'PSFσ_px': float(sigma),
         'σ_原生等效px': float(sigma / scale) if np.isfinite(sigma) else None,
         '测量质量': float(quality),
         '盘内高频RMS_带限σ3px@1x': float(hf),
         '天空噪声σ': sky_noise}
    if np.isfinite(sigma) and r > 0:
        d['σ/r'] = float(sigma / r)
        d['角秒'] = float(sigma / r * 930.0)
    return d


# ================================================================ 自动挑裁切

def _auto_crops_landscape(gray):
    """风景口径自动裁切 3 处：细节最丰富 / 最平坦 / 居中

    在 4x 降采样灰度上滑窗扫描细节指数（拉普拉斯方差），取最大与最小的窗口；
    窗口边长 s = clamp(短边/4, 48, 512)。坐标一律参考帧 1x 网格。
    """
    h, w = gray.shape
    s = int(np.clip(min(h, w) // 4, 48, 512))
    small = cv2.resize(gray, (max(w // 4, s), max(h // 4, s)), interpolation=cv2.INTER_AREA)
    ss = max(s // 4, 8)
    sh, sw = small.shape
    best_det, best_flat = None, None
    for y in range(0, max(sh - ss, 0) + 1, max(ss // 2, 1)):
        for x in range(0, max(sw - ss, 0) + 1, max(ss // 2, 1)):
            d = detail_index(small[y:y + ss, x:x + ss])
            if best_det is None or d > best_det[0]:
                best_det = (d, x * 4, y * 4)
            if best_flat is None or d < best_flat[0]:
                best_flat = (d, x * 4, y * 4)
    dx, dy = _clamp_crop((best_det[1], best_det[2], s, s), h, w)[:2]
    fx, fy = _clamp_crop((best_flat[1], best_flat[2], s, s), h, w)[:2]
    cx, cy = (w - s) // 2, (h - s) // 2
    return [(dx, dy, s, s), (fx, fy, s, s), (cx, cy, s, s)]


def _auto_crops_moon(gray, disk, scale=1):
    """月亮口径自动裁切 3 处：盘面（含边缘）/ 天空平坦区 / 居中（坐标 1x 网格）

    disk 由成品灰度检出（成品网格坐标），除以 scale 换算回参考帧 1x 网格。"""
    h, w = gray.shape
    cx, cy, r = disk['cx'] / scale, disk['cy'] / scale, disk['r'] / scale
    s = int(np.clip(2.6 * r, 48, min(h, w)))
    disk_crop = _clamp_crop((int(cx - s / 2), int(cy - s / 2), s, s), h, w)
    # 天空块优先放盘面上方，放不下改放下方
    sky_y = int(cy - r - 0.9 * s)
    if sky_y < 0:
        sky_y = int(cy + r)
    sky_crop = _clamp_crop((int(cx - s / 2), sky_y, s, s), h, w)
    center_crop = _clamp_crop(((w - s) // 2, (h - s) // 2, s, s), h, w)
    return [disk_crop, sky_crop, center_crop]


# ================================================================ 出图

def _render_full(disp_ref, disp_res, ref_label, result_label, title, out_png, long_side):
    """整幅对比：两面板各自缩到 long_side 宽（内容尺度一致），复用 sr_process._render_compare"""
    return sr_process._render_compare(
        disp_ref, disp_res,
        (ref_label, result_label, title),
        out_png, long_side)


def _render_crop(disp_ref, disp_res, ref_xywh, res_xywh, scale, zoom,
                 out_dir, idx, ref_label, result_label):
    """单裁切对比图：参考块最近邻放大到成品网格（同视野），两边再放大 zoom 倍并排

    用 quad_compare.compose_grid（深底中文标签 2 列网格，先例 sr_process._render_compare）；
    面板最长边超 4000px 时自动压低放大倍数防内存爆。
    """
    x, y, w, h = ref_xywh
    xs, ys, ws, hs = res_xywh
    z = max(1, min(int(zoom), max(1, 4000 // max(ws, hs, 1))))
    ref_up = cv2.resize(disp_ref[y:y + h, x:x + w], (ws, hs),
                        interpolation=cv2.INTER_NEAREST)      # 1x → 成品网格，同视野
    ref_z = cv2.resize(ref_up, (ws * z, hs * z), interpolation=cv2.INTER_NEAREST)
    res_z = cv2.resize(disp_res[ys:ys + hs, xs:xs + ws], (ws * z, hs * z),
                       interpolation=cv2.INTER_NEAREST)
    zoom_note = '' if z == int(zoom) else f'（zoom 限幅 {int(zoom)}→{z}）'
    panels = [
        (f'{ref_label} 1x 网格 ({x},{y},{w},{h})', cv2.cvtColor(ref_z, cv2.COLOR_RGB2BGR)),
        (f'{result_label} ({xs},{ys},{ws},{hs}) {scale:g}x 网格',
         cv2.cvtColor(res_z, cv2.COLOR_RGB2BGR)),
    ]
    title = (f'裁切{idx + 1}  坐标(参考1x)=({x}, {y}, {w}, {h})  '
             f'显示放大 ×{z}（{scale:g}x 网格同视野）{zoom_note} —— 自动指标仅参考，不作为删片依据')
    canvas = quad_compare.compose_grid(panels, title=title)
    png = Path(out_dir) / f'裁切{idx + 1:02d}_x{x}_y{y}_w{w}_h{h}.png'
    canvas.save(str(png))       # PIL 存图，中文路径无障碍（cv2.imwrite 才有坑）
    return png


# ================================================================ 内核

def compare_arrays(ref_lin, result_lin, out_dir, scale=None, crops=None, kind='auto',
                   zoom=3, cam_to_srgb=None, domain='linear',
                   ref_label='参考帧', result_label='成品', title=None, long_side=2200):
    """内核：直接吃线性（或显示域）数组，出整幅对比 + 裁切对比 + 指标 JSON，返回报告 dict

    ref_lin / result_lin：HxWx3 float 0..1。domain='linear'（默认）时视为 nocam 线性域，
    用 render_srgb_preview(cam_to_srgb, stretch=True) 渲染显示图（cam_to_srgb=None 用
    单位阵）；指标在线性灰度（通道均值，口径同 devtests/moon_metrics.py）上算。
    domain='display' 时数组已是显示域（成品 JPG/PNG 分支），直接转 u8 出图、
    指标在显示灰度上算（口径局限见文档：显示域数字只能同表内比）。

    crops：[(x, y, w, h), ...]，坐标在参考帧 1x 网格；成品侧换算 (x*scale, ...)。
    scale=None 时按两图高度比推断（同尺寸数组即 1x）。None 时自动挑 3 处
    （月亮：盘面/天空/居中；风景：细节最丰富/最平坦/居中）。

    输出（全部写到 out_dir，输入数组不会被修改）：整幅对比 1 张 + 每裁切 1 张 +
    指标.json；控制台打印摘要。返回报告 dict（含"口径说明"与"声明"）。
    """
    ref = np.asarray(ref_lin, np.float32)
    res = np.asarray(result_lin, np.float32)
    if ref.ndim == 2:
        ref = cv2.cvtColor(ref, cv2.COLOR_GRAY2RGB)
    if res.ndim == 2:
        res = cv2.cvtColor(res, cv2.COLOR_GRAY2RGB)
    if ref.ndim != 3 or ref.shape[2] != 3 or res.ndim != 3 or res.shape[2] != 3:
        raise ValueError(f'输入必须是 HxWx3 数组: ref={ref.shape}, result={res.shape}')
    if res.shape[0] < ref.shape[0] or res.shape[1] < ref.shape[1]:
        raise ValueError(f'成品({res.shape[1]}x{res.shape[0]}) 比参考帧'
                         f'({ref.shape[1]}x{ref.shape[0]}) 还小，参数是不是传反了')
    # clip 产生副本：之后一切计算都不动调用方的数组（测试会校验输入未被修改）
    ref = np.clip(ref, 0.0, 1.0)
    res = np.clip(res, 0.0, 1.0)
    gray_ref = ref.mean(axis=2)
    gray_res = res.mean(axis=2)

    # 实际倍率：按宽/高各自比例推断，**支持小数倍率**（1.5x 母版是常规产物，
    # 取整到 2 会把裁切整体错到别处）。两轴比例不一致说明成品裁切区域与参考帧
    # 不成整比，同位换算只能近似——明确提示，并按各自轴比例换算（少错一轴）。
    sy = res.shape[0] / ref.shape[0]
    sx = res.shape[1] / ref.shape[1]
    scale_eff = max(1.0, sy)
    ratio_note = None
    if abs(sx - sy) > 0.02 * sy:
        print(f'  [提示] 成品/参考 宽比例 {sx:.3f} 与 高比例 {sy:.3f} 不一致'
              '（成品可能裁切了不同区域），裁切按各自轴比例换算')
        ratio_note = (f'宽比例 {sx:.3f} ≠ 高比例 {sy:.3f}：成品裁切区域与参考帧'
                      '不成整比，同位换算按各自轴比例，对照时注意视野偏差')
    if scale is not None and abs(scale - scale_eff) > 0.05 * scale:
        print(f'  [提示] 传入 scale={scale} 与实际尺寸比 {scale_eff:g} 不符，'
              f'按实际 {scale_eff:g} 取')
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 显示图：线性域走成品 JPG 同一条渲染管线（两边共用同一 cam_to_srgb）
    if domain == 'linear':
        cam = cam_to_srgb if cam_to_srgb is not None else (np.eye(3), np.zeros(3))
        disp_ref = sr_process.render_srgb_preview(ref, cam, stretch=True)
        disp_res = sr_process.render_srgb_preview(res, cam, stretch=True)
    elif domain == 'display':
        disp_ref, disp_res = _u8(ref), _u8(res)
    else:
        raise ValueError(f"domain 只能是 'linear' 或 'display'，收到 {domain!r}")

    # 口径判定：kind='auto' 在成品灰度上找月亮（detect 被拒→find_disk 兜底）
    disk_res, src_res = _resolve_disk(gray_res)
    if kind == 'moon':
        if disk_res is None:
            raise ValueError('kind=moon 但未能在成品上检出月亮/亮小主体'
                             '（亮天空月亮 estimate_psf_sigma 也会失效，见月面锐度度量.md 坑10）；'
                             '确认场景或改用 kind=auto / landscape')
        caliber = 'moon'
    elif kind == 'landscape':
        caliber = 'landscape'
    elif kind == 'auto':
        caliber = 'moon' if disk_res is not None else 'landscape'
    else:
        raise ValueError(f"kind 只能是 auto/moon/landscape，收到 {kind!r}")

    # ---- 整幅指标（风景口径三件套；月亮口径另出月亮节）----
    full_ref = _landscape_metrics(gray_ref)
    full_res = _landscape_metrics(gray_res)

    # ---- 月亮节 ----
    moon_sec = None
    if caliber == 'moon':
        disk_ref, src_ref = _resolve_disk(gray_ref)
        moon_sec = {'成品': _moon_metrics(gray_res, scale_eff, disk_res, src_res),
                    '局限': ['σ<1.3px 只说明"不软"、排不出优劣（采样决定，月面锐度度量.md 坑11）',
                             '临边昏暗本身占 ~1px 且随焦距等比缩放，σ/r 只能相对比较，不是真实 PSF',
                             '锐化/反卷积做小的 σ 不是真实分辨率提升',
                             '成品只有 JPG 时无线性域，σ 在显示域测得，仅供同表内相对比较']}
        if disk_ref is not None:
            moon_sec['参考帧'] = _moon_metrics(gray_ref, 1, disk_ref, src_ref)
        else:
            moon_sec['参考帧'] = None
            moon_sec['局限'].append('参考帧上未能定位月盘，参考帧侧无月亮指标')

    # ---- 裁切 ----
    if crops is None:
        if caliber == 'moon':
            crops = _auto_crops_moon(gray_ref, disk_res, scale_eff)
            crop_source = '自动（盘面 / 天空平坦 / 居中）'
        else:
            crops = _auto_crops_landscape(gray_ref)
            crop_source = '自动（细节最丰富 / 最平坦 / 居中）'
    else:
        crop_source = '用户指定（参考帧 1x 网格坐标）'
    crop_items = []
    crop_pngs = []
    for i, c in enumerate(crops):
        x, y, w, h = _clamp_crop(c, *gray_ref.shape)
        xs = int(round(x * sx))
        ys = int(round(y * sy))
        ws = min(int(round(w * sx)), res.shape[1] - xs)
        hs = min(int(round(h * sy)), res.shape[0] - ys)
        if ws < 1 or hs < 1:
            print(f'  [提示] 裁切 {c} 换算到成品网格后越界，跳过')
            continue
        g_ref_c = gray_ref[y:y + h, x:x + w]
        g_res_c = gray_res[ys:ys + hs, xs:xs + ws]
        # 同尺度对比：成品块 INTER_AREA 降回 1x（先例 moon_metrics：SR 降采样到原生尺度再比）
        g_res_1x = (cv2.resize(g_res_c, (w, h), interpolation=cv2.INTER_AREA)
                    if scale_eff > 1 else g_res_c)
        m_ref = _landscape_metrics(g_ref_c, flat_tile='crop')
        m_res = _landscape_metrics(g_res_c, flat_tile='crop')
        m_1x = _landscape_metrics(g_res_1x, flat_tile='crop')
        k_detail = '细节指数_拉普拉斯方差'
        k_noise = '噪声σ_MAD'
        k_texture = '纹理能量'
        png = _render_crop(disp_ref, disp_res, (x, y, w, h), (xs, ys, ws, hs),
                           scale_eff, zoom, out_dir, i, ref_label, result_label)
        crop_pngs.append(png)
        crop_items.append({
            '编号': i + 1,
            '坐标_ref1x': [x, y, w, h],
            '坐标_成品网格': [int(xs), int(ys), int(ws), int(hs)],
            '对比图': str(png),
            '参考帧': m_ref,
            '成品_原生尺度': m_res,
            '成品_同尺度降回1x': m_1x,
            '比值_成品除以参考_同尺度': {
                '细节指数': _ratio(m_1x[k_detail], m_ref[k_detail]),
                '噪声σ': _ratio(m_1x[k_noise], m_ref[k_noise]),
                '纹理能量': _ratio(m_1x[k_texture], m_ref[k_texture]),
            },
        })

    # ---- 口径说明（顶部数组，硬性要求）----
    notes = [
        '本工具对输入图只读：不修改、不删除任何文件，输出只写到输出目录',
        '参考帧与成品经同一渲染管线（render_srgb_preview + 同一 cam_to_srgb）渲染后对照，'
        '先例 sr_process.py 的 DNG 对比分支',
        '裁切坐标 (x,y,w,h) 在参考帧 1x 网格上；成品侧换算 (x*scale,y*scale,w*scale,h*scale)，同位置同视野',
        '平坦区噪声 σ = 1.4826×MAD(块 − 5×5盒式滤波)，口径同 devtests/sr_resolution.py noise_sigma；'
        '裁切内含结构时该值偏高，平坦裁切上的数字才可靠',
        '细节指数 = 拉普拉斯方差：锐化/反卷积会直接抬高，不代表分辨率提升'
        '（分辨率证据需 MTF/斜边或 PSD 高频段，本工具不做）',
        '纹理能量 = std(g − GaussianBlur σ=2)：锐化抬高、堆栈降噪压低，须结合噪声σ一起读',
        '同尺度比值：成品块 INTER_AREA 降回 1x 后与参考帧比（先例 moon_metrics：'
        'SR 降采样到原生尺度再比，同尺度同区域）',
    ]
    if caliber == 'moon':
        notes += ['月亮口径：σ = 盘缘 10-90% 宽度 / 2.563（sr_moon.estimate_psf_sigma）；'
                  'σ<1.3px 只说明"不软"，排不出优劣；临边昏暗占 ~1px；锐化做小的 σ 不是真实分辨率',
                  '跨焦距/跨机身只用 σ/r（角秒 = σ/r × 930），σ_px 直接比较是错的'
                  '（口径同 devdocs/月面锐度度量.md）']
    else:
        notes += ['风景口径：锐化会抬高细节指数与纹理能量，不代表分辨率提升；'
                  '多帧堆栈使噪声 σ 下降是预期收益',
                  '整幅指标受场景结构影响大，逐裁切数字更有意义']
    notes.append('成品为 JPG/PNG 时无线性域，指标在显示域测得，只能同表内相对比较'
                 '（月面锐度度量.md 口径 1：别在显示域比）')

    report = {
        '声明': 声明,
        '口径说明': notes,
        '生成时间': datetime.now().isoformat(timespec='seconds'),
        '判定口径': '月亮' if caliber == 'moon' else '风景',
        '参考帧': {'标签': ref_label, '尺寸': [int(ref.shape[0]), int(ref.shape[1])],
                   '数据域': '线性(nocam)' if domain == 'linear' else '显示(sRGB)'},
        '成品': {'标签': result_label, '尺寸': [int(res.shape[0]), int(res.shape[1])],
                 '数据域': '线性(nocam)' if domain == 'linear' else '显示(sRGB)',
                 '实际倍率': float(scale_eff),
                 '宽比例': float(sx), '高比例': float(sy)},
        '月亮': moon_sec,
        '整幅指标': {'参考帧': full_ref, '成品': full_res,
                     '注': '整幅指标受场景结构影响大，仅供整体参考；逐裁切数字更有意义'},
        '裁切来源': crop_source,
        '裁切': crop_items,
    }
    if ratio_note:
        report['比例提示'] = ratio_note

    # ---- 落盘：整幅对比 + 指标 JSON（一次写全，含输出索引）----
    title_full = title or f'{ref_label} vs {result_label} —— 同一渲染管线整幅对照（自动指标仅参考）'
    full_png = _render_full(disp_ref, disp_res, f'{ref_label}（同管线渲染）', result_label,
                            title_full, out_dir / '整幅对比.png', long_side)
    json_path = out_dir / '指标.json'
    report['输出文件'] = {'整幅对比': str(full_png),
                          '裁切图': [str(p) for p in crop_pngs],
                          '指标JSON': str(json_path)}
    json_path.write_text(json.dumps(_jsonable(report), ensure_ascii=False, indent=2),
                         encoding='utf-8')
    _print_summary(report)
    return report


def _print_summary(rep):
    """控制台摘要（人读；数字以指标.json 为准）"""
    print('\n—— 画质验收摘要（' + 声明 + '）——')
    rf, rr = rep['参考帧'], rep['成品']
    print(f"  参考帧: {rf['标签']}  {rf['尺寸'][1]}x{rf['尺寸'][0]}  {rf['数据域']}")
    print(f"  成品:   {rr['标签']}  {rr['尺寸'][1]}x{rr['尺寸'][0]}  {rr['数据域']}"
          f"  {rr['实际倍率']:g}x")
    print(f"  口径: {rep['判定口径']}（{rep['裁切来源']}）")
    if rep.get('月亮'):
        for side in ('参考帧', '成品'):
            m = rep['月亮'].get(side)
            if not m:
                continue
            sg = m['PSFσ_px']
            txt = f"    {side}: σ={sg:.3f}px"
            if m.get('σ_原生等效px') is not None:
                txt += f"（原生等效 {m['σ_原生等效px']:.3f}px）"
            if m.get('角秒') is not None:
                txt += f"  σ/r={m['σ/r'] * 100:.2f}% ≈ {m['角秒']:.1f}″"
            print(txt)
    for c in rep['裁切']:
        r = c['比值_成品除以参考_同尺度']
        fmt = lambda v: 'n/a' if v is None else f'{v:.2f}'          # noqa: E731
        print(f"    裁切{c['编号']} ref1x={tuple(c['坐标_ref1x'])}  "
              f"细节指数 ×{fmt(r['细节指数'])}  噪声σ ×{fmt(r['噪声σ'])}  "
              f"纹理 ×{fmt(r['纹理能量'])}")
    print(f"  整幅对比: {rep['输出文件']['整幅对比']}")
    print(f"  指标 JSON: {rep['输出文件']['指标JSON']}")


# ================================================================ 路径入口

def compare_paths(ref_path, result_path, out_dir, scale=2, crops=None, kind='auto',
                  zoom=3, long_side=2200):
    """路径入口：ref=参考帧（RAW 或普通图），result=成品（.dng/.tif/.jpg/.png）

    渲染口径（与 sr_process 成品 JPG 完全同一管线）：
    - result 是 .dng/.tif → load_subifd_rgb 读 16bit 线性域；ref 是 RAW →
      read_raw_camera_linear；transform 从 ref 实测（derive_camera_to_srgb），
      两边共用并各走 render_srgb_preview(stretch=True)。
    - result 是 .jpg/.png（已显示域）→ ref 走同一渲染管线渲染成显示域后与之对比；
      ref 本身是普通图时两边都按显示域处理（无线性域可derive，色彩变换为单位阵）。
    - ref 是 RAW 而 result 是线性（.dng/.tif）→ 全程线性域，指标最可信。

    crops：[(x,y,w,h),...]，参考帧 1x 网格坐标；None 时自动挑 3 处。
    scale 只是预期倍率（用于核对提示），实际倍率按两图尺寸推断。
    返回报告 dict；对输入文件只读。"""
    ref_path, result_path = Path(ref_path), Path(result_path)
    if not ref_path.is_file():
        raise FileNotFoundError(f'参考帧不存在: {ref_path}')
    if not result_path.is_file():
        raise FileNotFoundError(f'成品不存在: {result_path}')
    ref_ext = ref_path.suffix.lower()
    res_ext = result_path.suffix.lower()

    # ---- 读参考帧（只读）----
    if ref_ext in sr_process.RAW_EXTS:
        print(f'参考帧: {ref_path}（RAW → read_raw_camera_linear，nocam 线性域）')
        ref_lin = sr_process.read_raw_camera_linear(ref_path).astype(np.float32)
        transform = sr_process.derive_camera_to_srgb(ref_path)
        if transform is None:
            transform = (np.eye(3), np.zeros(3))
            print('  [提示] derive_camera_to_srgb 失败，色彩变换退单位阵（仅观感退化）')
        ref_domain = 'linear'
        ref_note = 'read_raw_camera_linear（nocam 线性 0..1）'
        transform_note = 'derive_camera_to_srgb 实测自参考帧（两边共用）'
    else:
        print(f'参考帧: {ref_path}（普通图 → read_raw_full，显示域）')
        ref_lin = sr_process.read_raw_full(ref_path).astype(np.float32)
        ref_domain = 'display'
        ref_note = 'read_raw_full（显示域 0..1，字节流解码，兼容中文路径）'
        transform = None
        transform_note = '单位阵（参考帧非 RAW，无法实测 cam_to_srgb）'

    # ---- 读成品（只读）----
    if res_ext in ('.dng', '.tif', '.tiff'):
        print(f'成品: {result_path}（load_subifd_rgb 读 16bit 线性域）')
        res_lin = sr_process.load_subifd_rgb(result_path).astype(np.float32) / 65535.0
        res_domain = 'linear'
        res_note = 'load_subifd_rgb（最大 uint16 序列，LinearRaw/SubIFD）→ 0..1'
    elif res_ext in ('.jpg', '.jpeg', '.png'):
        print(f'成品: {result_path}（显示域 JPG/PNG → read_raw_full）')
        res_lin = sr_process.read_raw_full(result_path).astype(np.float32)
        res_domain = 'display'
        res_note = 'read_raw_full（显示域 0..1）'
    else:
        raise ValueError(f'不支持的成品格式 {res_ext}（支持 .dng/.tif/.tiff/.jpg/.png）')

    # ---- 统一域：两边都线性 → 内核里共同渲染；否则统一到显示域再进内核 ----
    ref_label = f'参考帧 {ref_path.name}'
    result_label = f'成品 {result_path.name}'
    if ref_domain == 'linear' and res_domain == 'linear':
        domain, cam = 'linear', transform
        a_ref, a_res = ref_lin, res_lin
    else:
        domain, cam = 'display', None
        if ref_domain == 'linear':
            # 成品只有 JPG/PNG：参考帧走同一渲染管线渲染成显示域（同 transform）
            a_ref = sr_process.render_srgb_preview(ref_lin, transform, stretch=True) / 255.0
        else:
            a_ref = ref_lin
        if res_domain == 'linear':
            # 成品是线性 TIF/DNG 而参考帧是普通图：成品按单位阵渲染成显示域
            a_res = sr_process.render_srgb_preview(
                res_lin, (np.eye(3), np.zeros(3)), stretch=True) / 255.0
        else:
            a_res = res_lin

    # 预期倍率核对（实际倍率由内核按尺寸推断）
    eff = max(1, int(round(a_res.shape[0] / a_ref.shape[0])))
    if abs(eff - int(scale)) > max(1, int(0.02 * scale)):
        print(f'  [提示] 预期 scale={scale} 与实际尺寸比 {eff} 不符，按实际 {eff} 取')

    report = compare_arrays(
        a_ref, a_res, out_dir, scale=None, crops=crops, kind=kind, zoom=zoom,
        cam_to_srgb=cam, domain=domain, ref_label=ref_label, result_label=result_label,
        title=f'{ref_path.name} vs {result_path.name}（同一渲染管线，自动指标仅参考）',
        long_side=long_side)
    # 路径信息补进报告
    report['参考帧'].update({'路径': str(ref_path), '读取方式': ref_note,
                             '色彩变换': transform_note})
    report['成品'].update({'路径': str(result_path), '读取方式': res_note})
    json_path = Path(report['输出文件']['指标JSON'])
    json_path.write_text(json.dumps(_jsonable(report), ensure_ascii=False, indent=2),
                         encoding='utf-8')
    return report


# ================================================================ CLI

def main(argv=None):
    """命令行入口（也可函数式调用）：python sr_acceptance.py --ref .. --result .. --out .."""
    ap = argparse.ArgumentParser(
        description='超分成品画质验收（只读；自动指标仅参考，不作为删片依据）',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='示例:\n'
               '  python sr_acceptance.py --ref DSC_0001.NEF --result 成品_2x.dng --out D:\\验收\\批次A\n'
               '  python sr_acceptance.py --ref ref.png --result out.jpg --out 验收 --crop 1000,600,400,300 --crop 200,200,256,256\n'
               '  python sr_acceptance.py --ref ref.NEF --result moon_2x.tif --out 验收 --kind moon --zoom 4')
    ap.add_argument('--ref', required=True, help='参考帧（RAW 或普通图）')
    ap.add_argument('--result', required=True, help='成品（.dng/.tif/.tiff/.jpg/.png）')
    ap.add_argument('--out', required=True, help='输出目录（对比图与指标.json 写到这里）')
    ap.add_argument('--scale', type=float, default=2, help='预期倍率，支持小数（如 1.5 母版）；实际按尺寸推断，不符时提示')
    ap.add_argument('--crop', action='append', default=[],
                    help='裁切 x,y,w,h（参考帧 1x 网格），可多次；不给则自动挑 3 处')
    ap.add_argument('--kind', choices=['auto', 'moon', 'landscape'], default='auto',
                    help='指标口径：auto 自动判月亮/风景')
    ap.add_argument('--zoom', type=int, default=3, help='裁切图显示放大倍数（最近邻）')
    ap.add_argument('--long-side', type=int, default=2200, help='整幅对比长边像素')
    args = ap.parse_args(argv)
    crops = []
    for c in args.crop:
        parts = [int(v) for v in str(c).replace('，', ',').split(',')]
        if len(parts) != 4:
            raise SystemExit(f'--crop 需要 4 个整数 x,y,w,h，收到: {c}')
        crops.append(tuple(parts))
    report = compare_paths(args.ref, args.result, args.out, scale=args.scale,
                           crops=crops or None, kind=args.kind, zoom=args.zoom,
                           long_side=args.long_side)
    print('\n' + report['声明'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
