#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""引导式拜耳核回归直融引擎（Guided Bayer Kernel Regression）。

面向无硬件像素位移的平面 2x2 拜耳传感器（如 Nikon Z7 / Z7 II / Z6、松下 G100 等）：
  1. 直接读取单通道 uint16 拜耳马赛克（省去多帧 LibRaw AHD 解拜耳，读帧缓存省 67%，融合期常驻省 ~54%）；
  2. 逐 CFA 通道扣黑电平、归一化满井跨度、均衡 G1/G2，并按 EXIF flip 同步旋转图像与 CFA 相位；
  3. 分块执行两阶段重建：
     - 第一阶段：窄核重建高密度绿色骨干通道 G_hat（辅以 CFA 均衡低频结构防鬼影权重）；
     - 第二阶段：按红/蓝通道采样点的局部颜色比例补充绿色细节。

仅依赖打包白名单库：numpy、cv2、rawpy（严禁引入 scipy / torch / numba）。
"""

from concurrent.futures import ThreadPoolExecutor
from collections import deque
from contextlib import nullcontext
import os
from pathlib import Path

import cv2
import numpy as np

RAW_BAYER_EXTS = ('.nef', '.nrw', '.arw', '.cr2', '.cr3', '.orf', '.raf', '.dng', '.rw2')

# (y%2, x%2) 展平后的 RGB 通道号元组 -> OpenCV 16-bit 边缘感知/双线性解拜耳枚举
# 注意 OpenCV 历史命名以 (1,1) 位置命名，故标准 RGGB (0,1,1,2) 对应 COLOR_BayerBG2RGB*
_CFA_TO_CV2_EA = {
    (0, 1, 1, 2): cv2.COLOR_BayerBG2RGB_EA,  # RGGB
    (2, 1, 1, 0): cv2.COLOR_BayerRG2RGB_EA,  # BGGR
    (1, 0, 2, 1): cv2.COLOR_BayerGB2RGB_EA,  # GRBG
    (1, 2, 0, 1): cv2.COLOR_BayerGR2RGB_EA,  # GBRG
}

_FLIP_TO_ROT90_K = {
    0: 0,  # 正立不旋转
    3: 2,  # 180°
    5: 1,  # 逆时针 90° (270° CW)
    6: 3,  # 顺时针 90°
}


def _decode_color_desc(color_desc) -> dict:
    """将 raw.color_desc (如 b'RGBG') 映射为 raw_color_idx -> RGB 通道号 {0:R, 1:G, 2:B}。"""
    if isinstance(color_desc, bytes):
        desc = color_desc.decode('ascii', errors='ignore').upper()
    else:
        desc = str(color_desc).upper()
    char_map = {'R': 0, 'G': 1, 'B': 2}
    if len(desc) < 3 or any(ch not in char_map for ch in desc[:4] if ch):
        return {}
    return {idx: char_map[ch] for idx, ch in enumerate(desc)}


def _compute_as_shot_neutral(desc_str: str, cam_mul, black_per_ch, white_per_ch):
    """统一推导计入逐通道满井跨度比的传感器原生 AsShotNeutral（消除多处重复公式）。

    中性灰物理条件：r_mul * span_R * V_R = g_mul * span_G1 * V_G1 = b_mul * span_B * V_B。
    返回 (as_shot_neutral_list, (r_mul, g_mul, b_mul))；若白平衡乘数无效返回 (None, None)。
    """
    cm = [float(x) for x in cam_mul]
    r_idx = next((idx for idx, ch in enumerate(desc_str) if ch == 'R'), -1)
    g_idx = next((idx for idx, ch in enumerate(desc_str) if ch == 'G'), -1)
    b_idx = next((idx for idx, ch in enumerate(desc_str) if ch == 'B'), -1)
    if min(r_idx, g_idx, b_idx) < 0 or max(r_idx, g_idx, b_idx) >= len(cm):
        return None, None
    r_mul, g_mul, b_mul = cm[r_idx], cm[g_idx], cm[b_idx]
    if r_mul <= 1e-6 or g_mul <= 1e-6 or b_mul <= 1e-6:
        return None, None

    def _span(rc: int) -> float:
        bl = float(black_per_ch[rc]) if rc < len(black_per_ch) else float(black_per_ch[0])
        wl = (float(white_per_ch[rc])
              if rc < len(white_per_ch) and float(white_per_ch[rc]) > bl
              else float(max(white_per_ch)))
        return max(wl - bl, 1.0)

    span_r, span_g, span_b = _span(r_idx), _span(g_idx), _span(b_idx)
    n_r = (g_mul * span_g) / (r_mul * span_r)
    n_b = (g_mul * span_g) / (b_mul * span_b)
    neutral = [float(np.clip(n_r, 0.1, 10.0)), 1.0, float(np.clip(n_b, 0.1, 10.0))]
    return neutral, (float(r_mul), float(g_mul), float(b_mul))


def probe_bayer_raw(raw_path) -> bool:
    """判定是否为标准 2x2 平面拜耳 RAW（自动排除 JPG/TIFF、X-Trans 6x6、Foveon、LinearRaw DNG）。"""
    if raw_path is None:
        return False
    p = Path(raw_path)
    if not p.is_file() or p.suffix.lower() not in RAW_BAYER_EXTS:
        return False
    try:
        import rawpy
        with rawpy.imread(str(p)) as raw:
            if getattr(raw, 'raw_type', None) != rawpy.RawType.Flat:
                return False
            pat = getattr(raw, 'raw_pattern', None)
            if pat is None or getattr(pat, 'shape', None) != (2, 2):
                return False
            vis = getattr(raw, 'raw_image_visible', None)
            cvis = getattr(raw, 'raw_colors_visible', None)
            if vis is None or cvis is None or vis.ndim != 2 or vis.shape[0] < 4 or vis.shape[1] < 4:
                return False
            cmap = _decode_color_desc(raw.color_desc)
            if not cmap:
                return False
            cfa0 = np.vectorize(lambda x: cmap.get(int(x), -1))(cvis[:2, :2])
            if sorted(cfa0.ravel().tolist()) != [0, 1, 1, 2]:
                return False
            cfa4 = np.vectorize(lambda x: cmap.get(int(x), -1))(cvis[:4, :4])
            if not np.array_equal(cfa4, np.tile(cfa0, (2, 2))):
                return False
            return True
    except Exception:
        return False


def prepare_bayer_data(raw_vis, raw_colors_vis, color_desc, black_per_ch,
                       white_per_ch, cam_mul, flip: int = 0) -> dict:
    """将可见区原始传感器数组归一化为正立 uint16 拜耳马赛克与精确白平衡元数据。

    纯数组函数，便于对任意旋转 flip 与奇偶裁剪做合成单测。
    """
    hv, wv = raw_vis.shape[:2]
    he, we = (hv // 2) * 2, (wv // 2) * 2
    if he < 4 or we < 4:
        raise ValueError(f"拜耳传感器可见尺寸过小: {wv}x{hv}")

    vis = raw_vis[:he, :we]
    cvis = raw_colors_vis[:he, :we]
    cmap = _decode_color_desc(color_desc)
    if not cmap:
        raise ValueError(f"不支持的 CFA 颜色描述: {color_desc!r}")

    cfa_raw_cell = cvis[:2, :2].astype(np.int32)
    cfa0 = np.array([[cmap[int(cfa_raw_cell[r, c])] for c in range(2)] for r in range(2)],
                    dtype=np.uint8)
    if sorted(cfa0.ravel().tolist()) != [0, 1, 1, 2]:
        raise ValueError(f"非标准 2x2 拜耳排布: {cfa0.tolist()}")

    # 识别 G1 / G2 原始通道索引以做灵敏度微差均衡
    desc_str = color_desc.decode('ascii', errors='ignore').upper() if isinstance(color_desc, bytes) else str(color_desc).upper()
    g_raw_indices = [idx for idx, ch in enumerate(desc_str) if ch == 'G']
    g_ref_idx = g_raw_indices[0]
    cm = [float(x) for x in cam_mul]

    # 逐 2x2 相位切片线性归一化（零全图布尔掩膜分配）
    norm = np.empty((he, we), dtype=np.float32)
    rgb_spans = {0: 1.0, 1: 1.0, 2: 1.0}
    for py in range(2):
        for px in range(2):
            rc = int(cfa_raw_cell[py, px])
            rgb_c = int(cfa0[py, px])
            bl = float(black_per_ch[rc]) if rc < len(black_per_ch) else float(black_per_ch[0])
            wl = float(white_per_ch[rc]) if rc < len(white_per_ch) and white_per_ch[rc] > bl else float(max(white_per_ch))
            span = max(wl - bl, 1.0)
            scale_factor = 1.0 / span
            # 若存在 G2 与 G1 增益差，将 G2 均衡到 G1 量纲
            if rgb_c == 1 and rc != g_ref_idx and rc < len(cm) and g_ref_idx < len(cm):
                if cm[g_ref_idx] > 1e-6 and cm[rc] > 1e-6 and abs(cm[rc] - cm[g_ref_idx]) > 1e-4:
                    scale_factor *= (cm[rc] / cm[g_ref_idx])
            else:
                rgb_spans[rgb_c] = span
            sub = (vis[py::2, px::2].astype(np.float32) - np.float32(bl)) * np.float32(scale_factor)
            np.clip(sub, 0.0, 1.0, out=sub)
            norm[py::2, px::2] = sub

    mosaic_u16 = (norm * np.float32(65535.0) + np.float32(0.5)).astype(np.uint16)
    del norm

    # 同步按 EXIF flip 旋转马赛克与 2x2 CFA 矩阵（he, we 为偶数，2x2 周期严格保持）
    rot_k = _FLIP_TO_ROT90_K.get(int(flip), 0)
    if rot_k:
        mosaic_u16 = np.ascontiguousarray(np.rot90(mosaic_u16, k=rot_k))
        cfa_rgb = np.ascontiguousarray(np.rot90(cfa0, k=rot_k))
    else:
        cfa_rgb = cfa0

    # 提取 R, G1, B 原生白平衡乘数并计入满井跨度比，算出精确无偏 AsShotNeutral
    as_shot_neutral, rgb_muls = _compute_as_shot_neutral(desc_str, cm, black_per_ch, white_per_ch)
    if as_shot_neutral is None:
        r_idx = next(idx for idx, ch in enumerate(desc_str) if ch == 'R')
        b_idx = next(idx for idx, ch in enumerate(desc_str) if ch == 'B')
        rgb_muls = (1.0, 1.0, 1.0)
        n_r = rgb_spans[1] / rgb_spans[0]
        n_b = rgb_spans[1] / rgb_spans[2]
        as_shot_neutral = [float(np.clip(n_r, 0.1, 10.0)), 1.0, float(np.clip(n_b, 0.1, 10.0))]

    return {
        'mosaic': mosaic_u16,
        'cfa_rgb': cfa_rgb,
        'cam_mul': rgb_muls,
        'as_shot_neutral': as_shot_neutral,
    }


def extract_bayer_wb_neutral(raw_path) -> list[float] | None:
    """快速从拜耳 RAW 头部提取与 prepare_bayer_data 完全一致的精确 AsShotNeutral。"""
    try:
        import rawpy
        with rawpy.imread(str(raw_path)) as raw:
            desc_str = (raw.color_desc.decode('ascii', errors='ignore').upper()
                        if isinstance(raw.color_desc, bytes) else str(raw.color_desc).upper())
            cm = [float(x) for x in raw.camera_whitebalance]
            bl = [float(x) for x in raw.black_level_per_channel]
            wl_g = float(raw.white_level)
            cwl = getattr(raw, 'camera_white_level_per_channel', None)
            if cwl is not None and len(cwl) >= 4 and any(int(x) > 0 for x in cwl):
                wl = [float(x) if float(x) > bl[i] else wl_g for i, x in enumerate(cwl[:4])]
            else:
                wl = [wl_g] * 4
            neutral, _ = _compute_as_shot_neutral(desc_str, cm, bl, wl)
            return neutral
    except Exception:
        return None


def read_bayer_frame(raw_path) -> dict:
    """读取单帧原生拜耳马赛克并完成逐通道黑/白电平线性归一化与 EXIF 旋转对齐。"""
    import rawpy
    with rawpy.imread(str(raw_path)) as raw:
        raw_vis = raw.raw_image_visible.copy()
        raw_colors_vis = raw.raw_colors_visible.copy()
        color_desc = raw.color_desc
        black_per_ch = list(raw.black_level_per_channel)
        wl_global = int(raw.white_level)
        cwl = getattr(raw, 'camera_white_level_per_channel', None)
        if cwl is not None and len(cwl) >= 4 and any(int(x) > 0 for x in cwl):
            white_per_ch = [int(x) if int(x) > black_per_ch[i] else wl_global
                            for i, x in enumerate(cwl[:4])]
        else:
            white_per_ch = [wl_global] * 4
        cam_mul = list(raw.camera_whitebalance)
        flip = int(getattr(raw.sizes, 'flip', 0))
    return prepare_bayer_data(raw_vis, raw_colors_vis, color_desc,
                              black_per_ch, white_per_ch, cam_mul, flip=flip)


def build_reference_guide(raw_path, target_cfa_norm=None) -> np.ndarray:
    """对单张参考帧生成与 mosaic 严格同量纲的 (H, W, 3) uint16 边缘感知引导底图。

    直接在已对齐旋转和黑白电平的参考帧 mosaic 上执行 16-bit 边缘感知解拜耳：
    1) 与 mosaic 尺寸、裁剪相位及 [0, 65535] 线性量纲 100% 逐像素严丝合缝；
    2) 彻底规避 LibRaw ColorSpace.raw 内部乘 daylight_whitebalance 导致的高光提前削顶。
    """
    if target_cfa_norm is None:
        if raw_path is None:
            raise ValueError("raw_path 与 target_cfa_norm 不能同时为空")
        target_cfa_norm = read_bayer_frame(raw_path)
    mosaic = target_cfa_norm['mosaic']
    cfa_key = tuple(int(x) for x in target_cfa_norm['cfa_rgb'].ravel())
    code = _CFA_TO_CV2_EA.get(cfa_key)
    if code is None:
        raise ValueError(f"不支持的旋转后 CFA 相位: {cfa_key}")
    return cv2.cvtColor(mosaic, code)


def bayer_frame_to_gray(frame_dict: dict, half_size: bool = False) -> np.ndarray:
    """直接从已加载的拜耳帧提取带相机白平衡与 gamma 2.2 的对齐灰度图（省去二次 LibRaw 解码）。"""
    mosaic = frame_dict['mosaic']
    cfa = frame_dict['cfa_rgb']
    n_r, _, n_b = frame_dict['as_shot_neutral']
    wb_r = 1.0 / max(float(n_r), 1e-4)
    wb_g = 1.0
    wb_b = 1.0 / max(float(n_b), 1e-4)
    # 归一使最大通道增益不把常规高光无故顶爆，保持与 rawpy use_camera_wb 接近的亮度段
    wb_norm = 1.0 / max(min(wb_r, wb_g, wb_b), 1e-4)
    gains_rgb = (
        np.float32(wb_r / wb_norm / 65535.0),
        np.float32(wb_g / wb_norm / 65535.0),
        np.float32(wb_b / wb_norm / 65535.0),
    )

    if half_size:
        acc = np.zeros((mosaic.shape[0] // 2, mosaic.shape[1] // 2), dtype=np.float32)
        weights = {0: 0.299, 1: 0.2935, 2: 0.114}  # 两个 G 合占 0.587
        for py in range(2):
            for px in range(2):
                c = int(cfa[py, px])
                acc += mosaic[py::2, px::2].astype(np.float32) * (gains_rgb[c] * np.float32(weights[c]))
        return np.power(np.clip(acc, 0.0, 1.0), np.float32(1.0 / 2.2))

    cfa_key = tuple(int(x) for x in cfa.ravel())
    rgb_u16 = cv2.cvtColor(mosaic, _CFA_TO_CV2_EA[cfa_key])
    lum = (
        rgb_u16[:, :, 0].astype(np.float32) * (gains_rgb[0] * np.float32(0.299))
        + rgb_u16[:, :, 1].astype(np.float32) * (gains_rgb[1] * np.float32(0.587))
        + rgb_u16[:, :, 2].astype(np.float32) * (gains_rgb[2] * np.float32(0.114))
    )
    del rgb_u16
    return np.power(np.clip(lum, 0.0, 1.0), np.float32(1.0 / 2.2))


def _project_coords(W, is_proj: bool, SX: np.ndarray, SY: np.ndarray):
    """将参考帧 1x 场景坐标 (SX, SY) 映射到目标帧 1x 传感器坐标 (mx, my)（float32）。"""
    if is_proj:
        W32 = np.asarray(W, dtype=np.float32)
        den = W32[2, 0] * SX + W32[2, 1] * SY + W32[2, 2]
        mx = (W32[0, 0] * SX + W32[0, 1] * SY + W32[0, 2]) / den
        my = (W32[1, 0] * SX + W32[1, 1] * SY + W32[1, 2]) / den
        return mx, my
    A = np.asarray(W[:2], dtype=np.float32)
    mx = A[0, 0] * SX + A[0, 1] * SY + A[0, 2]
    my = A[1, 0] * SX + A[1, 1] * SY + A[1, 2]
    return mx, my


def _apply_local_field(off: np.ndarray, SX: np.ndarray, SY: np.ndarray, tile_full: float = 256.0):
    """半尺寸视差场的双线性插值。一维输入是网格两轴，二维输入是逐点坐标。"""
    def indices(coord, count):
        # 先夹住连续坐标，再算权重。只限制整数部分会在最外侧半格来回跳变。
        grid = np.clip(coord / tile_full - 0.5, 0, count - 1)
        lo = grid.astype(np.int32)
        hi = np.minimum(lo + 1, count - 1)
        frac = (grid - lo).astype(np.float32)[..., None]
        return lo, hi, frac

    ix, ix1, fx = indices(SX, off.shape[1])
    iy, iy1, fy = indices(SY, off.shape[0])
    if SX.ndim == 1 and SY.ndim == 1:
        # 先在控制格的列上插值，避免为高像素整幅图建立四份邻域数组。
        row0 = off[iy]
        rows = row0 + (off[iy1] - row0) * fy[:, None]
        left, right = rows[:, ix], rows[:, ix1]
    else:
        left, right = off[iy, ix], off[iy, ix1]
        left += (off[iy1, ix] - left) * fy
        right += (off[iy1, ix1] - right) * fy
    result = (left + (right - left) * fx) * np.float32(2.0)
    return np.ascontiguousarray(result[..., 0]), np.ascontiguousarray(result[..., 1])


def _available_mem():
    try:
        if os.name == 'nt':
            import ctypes

            class _MemStat(ctypes.Structure):
                _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in
                    ('total', 'available', 'page_total', 'page_available',
                     'virtual_total', 'virtual_available', 'extended')]

            st = _MemStat()
            st.length = ctypes.sizeof(st)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return int(st.available)
    except Exception:
        pass
    return None


def _pick_workers(workers: int, jobs: int, bytes_per_worker: int) -> int:
    cpu = os.cpu_count() or 4
    req = int(workers or 0)
    # 分离高斯核映射转由释放 GIL 的 C++ cv2.remap 执行，可高效扩展至 12 路并发且控制内存峰值
    eff_cap = min(cpu, 12) if req == 0 else min(req, cpu)
    n = min(eff_cap, max(1, jobs))
    avail = _available_mem()
    if avail is not None:
        mem_cap = max(1, int(avail * 0.6) // max(bytes_per_worker, 1))
        n = min(n, mem_cap)
    return max(1, n)


def _bounded_submit(executor, fn, items, limit):
    src = iter(items)
    q = deque()
    for _ in range(limit):
        it = next(src, None)
        if it is None:
            break
        q.append(executor.submit(fn, it))
    while q:
        yield q.popleft().result()
        it = next(src, None)
        if it is not None:
            q.append(executor.submit(fn, it))


def _build_lowfreq_struct(frame_dict: dict, *, need_chroma: bool = True,
                          return_ref_hf: bool = False, need_clip: bool = False):
    """构建 1/4 分辨率亮度、色差图。跨曝光时另存裁切比例，参考帧另取半尺寸边缘与高频图。"""
    mosaic = frame_dict['mosaic']
    cfa = frame_dict['cfa_rgb']
    n_r, _, n_b = frame_dict['as_shot_neutral']
    wb_r = 1.0 / max(float(n_r), 1e-4)
    wb_b = 1.0 / max(float(n_b), 1e-4)
    w_sum = 0.25 * wb_r + 0.50 + 0.25 * wb_b
    wr = np.float32(0.25 * wb_r / w_sum)
    wg = np.float32(0.25 / w_sum)
    wb = np.float32(0.25 * wb_b / w_sum)

    inv_u16 = np.float32(1.0 / 65535.0)
    g_planes = []
    r_plane = b_plane = None
    for py in range(2):
        for px in range(2):
            c = int(cfa[py, px])
            sub = mosaic[py::2, px::2].astype(np.float32) * inv_u16
            if c == 0:
                r_plane = sub
            elif c == 1:
                g_planes.append(sub)
            else:
                b_plane = sub

    # 2x2 全色元加权亮度在 0.5 cycle/px 处为零点，黑白细条纹不混叠为假低频波纹
    luma_cell = wr * r_plane + wg * (g_planes[0] + g_planes[1]) + wb * b_plane
    l_low = cv2.GaussianBlur(luma_cell, (0, 0), 1.2)
    del luma_cell
    if need_clip:
        # 任一通道接近满井，色差就不再可靠。只看亮度会漏掉单色灯光。
        peak = np.maximum(r_plane, b_plane)
        for green in g_planes:
            np.maximum(peak, green, out=peak)
        peak -= np.float32(0.95)
        peak *= np.float32(20.0)
        np.clip(peak, 0.0, 1.0, out=peak)

    grad_ref_h = hf_ref_h = None
    if return_ref_hf:
        gx = cv2.Sobel(l_low, cv2.CV_32F, 1, 0, ksize=3) * np.float32(0.125)
        gy = cv2.Sobel(l_low, cv2.CV_32F, 0, 1, ksize=3) * np.float32(0.125)
        grad_ref_h = np.hypot(gx, gy).astype(np.float32)
        del gx, gy
        g_avg = np.float32(0.5) * (g_planes[0] + g_planes[1])
        hf_raw = (np.abs(g_planes[0] - g_planes[1])
                  + np.float32(2.0) * np.abs(g_avg - cv2.GaussianBlur(g_avg, (0, 0), 1.5)))
        hf_ref_h = cv2.GaussianBlur(hf_raw, (0, 0), 2.5).astype(np.float32)
        del hf_raw
    elif need_chroma:
        g_avg = np.float32(0.5) * (g_planes[0] + g_planes[1])
    else:
        g_avg = None
    del g_planes

    hs, ws = l_low.shape[:2]
    qh, qw = max(2, hs // 2), max(2, ws // 2)
    l_q = cv2.resize(l_low, (qw, qh), interpolation=cv2.INTER_AREA)
    del l_low

    if need_chroma:
        cr_low = cv2.GaussianBlur(r_plane - g_avg, (0, 0), 2.5)
        cb_low = cv2.GaussianBlur(b_plane - g_avg, (0, 0), 2.5)
        del r_plane, b_plane, g_avg
        cr_q = cv2.resize(cr_low, (qw, qh), interpolation=cv2.INTER_AREA)
        cb_q = cv2.resize(cb_low, (qw, qh), interpolation=cv2.INTER_AREA)
        del cr_low, cb_low
    else:
        del r_plane, b_plane, g_avg
        cr_q = cb_q = None

    maps = (l_q, cr_q, cb_q)
    if need_clip:
        # 亮度和色差都经过低通滤波，裁切的影响会越过高光边缘，向外多保护一格。
        clipped = cv2.resize(peak, (qw, qh), interpolation=cv2.INTER_AREA)
        maps += (cv2.dilate(clipped, np.ones((3, 3), np.uint8)),)
    if return_ref_hf:
        return maps, grad_ref_h, hf_ref_h
    return maps


def _separable_gaussian_remap_coords(uf: np.ndarray, vf: np.ndarray, qinv, bufs=None):
    """把 2×2 感光点的高斯加权和化为双线性插值坐标和总权重。

    相邻同色感光点相距两个原生像素。每轴以 w1/(w0+w1) 为插值小数，
    轴向权重和相乘即为二维总权重。直接计算指数，避免有理近似的长尾
    把远处纹理带进窄核。传入缓冲区时，返回的视图仅在下次调用前有效。
    """
    if bufs is None:
        bufs = tuple(np.empty_like(uf) for _ in range(9))
    u0, v0, uw, vw, weight, frac, w0, w1, q_buf = bufs
    q = (np.float32(-4.0) * qinv if np.ndim(qinv) == 0
         else np.multiply(qinv, np.float32(-4.0), out=q_buf))

    def axis(coord, base, mapped, total):
        np.floor(coord, out=base)
        np.subtract(coord, base, out=frac)
        np.square(frac, out=w0)
        np.multiply(w0, q, out=w0)
        cv2.exp(w0, dst=w0)
        np.subtract(np.float32(1.0), frac, out=frac)
        np.square(frac, out=w1)
        np.multiply(w1, q, out=w1)
        cv2.exp(w1, dst=w1)
        np.add(w0, w1, out=total)
        np.divide(w1, total, out=mapped)
        np.add(base, mapped, out=mapped)

    axis(uf, u0, uw, weight)
    axis(vf, v0, vw, frac)
    np.multiply(weight, frac, out=weight)
    return u0, v0, uw, vw, weight


def _detail_precision(luma, gradient, high_freq, noise_scale, sigma_narrow):
    """按局部信噪比选择绿色重建核，返回高斯指数中的 1/(2σ²)。"""
    # 线性域散粒噪声幅度近似随亮度平方根增长，近黑处给读出噪声留余量。
    noise = noise_scale * np.sqrt(luma + np.float32(0.001))
    signal = np.maximum(high_freq - noise, 0) + np.float32(1.2) * gradient
    # 暗部用相对对比度保护弱纹理。限制两端，避免把黑场噪点当细节或抹掉亮部细纹。
    threshold = np.clip(luma * 0.25 + 0.004 + 2 * noise, 0.008, 0.065)
    detail = np.clip(signal / threshold, 0.0, 1.0)
    sigma_flat = np.float32(0.65)
    sigma = sigma_flat + detail * (np.float32(sigma_narrow) - sigma_flat)
    return np.float32(0.5) / np.square(sigma)


def reconstruct_bayer(raw_files, warps, proj, fields, usable, ref_idx,
                      gains_u, biases_u, w_us, wexp_active,
                      crop_xywh, scale: float, use_deghost: bool = True,
                      tile: int = 512, workers: int = 0,
                      bayer_frames: list | None = None,
                      release_input: bool = False) -> np.ndarray:
    """在目标网格 (round(crop_h*scale), round(crop_w*scale), 3) 执行两阶段引导式拜耳核回归。

    返回 float32 [0, 1] 相机原生线性 RGB（纯净无锐化母版数据）。
    """
    scale = float(scale)
    if scale <= 0:
        raise ValueError(f"目标倍率必须 > 0，当前: {scale}")

    if bayer_frames is None:
        bayer_frames = [None] * len(raw_files)
        for i in usable:
            bayer_frames[i] = read_bayer_frame(raw_files[i])
        if bayer_frames[ref_idx] is None:
            bayer_frames[ref_idx] = read_bayer_frame(raw_files[ref_idx])

    ref_fd = bayer_frames[ref_idx]
    h_full, w_full = ref_fd['mosaic'].shape[:2]
    h_sub, w_sub = h_full // 2, w_full // 2

    crop_x0, crop_y0, crop_w, crop_h = [int(v) for v in crop_xywh]
    sr_h = max(1, int(round(crop_h * scale)))
    sr_w = max(1, int(round(crop_w * scale)))

    # 单张参考帧边缘感知底图（防鬼影回退与稀疏覆盖软融合锚点）
    ref_guide_u16 = build_reference_guide(
        raw_files[ref_idx] if raw_files and ref_idx < len(raw_files) else None,
        ref_fd,
    )

    usable = list(usable)
    n_u = len(usable)
    ref_pos_in_u = usable.index(ref_idx) if ref_idx in usable else 0
    gains_arr = np.asarray(gains_u, dtype=np.float32)
    biases_arr = np.asarray(biases_u, dtype=np.float32)
    ref_gain = gains_arr[ref_pos_in_u]
    ref_bias = biases_arr[ref_pos_in_u]
    frame_weights = (np.asarray(w_us, dtype=np.float32)
                     if w_us is not None else np.ones(n_u, dtype=np.float32))

    # 预先构建各可用帧的 4 子平面紧凑视图、精确齐次逆变换矩阵与 1/4 分辨率低频结构图
    qh_lf, qw_lf = max(2, h_sub // 2), max(2, w_sub // 2)
    q_scale_x = np.float32(float(qw_lf) / float(max(w_sub, 1)))
    q_scale_y = np.float32(float(qh_lf) / float(max(h_sub, 1)))

    sub_views = []
    lf_maps = []
    inv_warps = []
    grad_ref_h = hf_ref_h = None
    need_lf_nonref = (use_deghost and n_u >= 2) or wexp_active
    need_chr_nonref = bool(use_deghost and n_u >= 2)

    for j, i in enumerate(usable):
        W_mat = np.asarray(warps[i], dtype=np.float64)
        if W_mat.shape == (2, 3):
            W_mat = np.vstack([W_mat, [0.0, 0.0, 1.0]])
        try:
            inv_W = np.linalg.inv(W_mat)
        except np.linalg.LinAlgError:
            print(f"  [警告] 第 {i} 帧对齐矩阵奇异，二阶段色差逆映射回退单位阵")
            inv_W = np.eye(3, dtype=np.float64)
        inv_warps.append(inv_W if bool(proj[i]) else inv_W[:2])

        fd = bayer_frames[i]
        is_ref_slot = (j == ref_pos_in_u)
        if is_ref_slot and n_u >= 2:
            lf_q, grad_ref_h, hf_ref_h = _build_lowfreq_struct(
                fd, need_chroma=need_chr_nonref, return_ref_hf=True, need_clip=wexp_active
            )
            lf_maps.append(lf_q)
        elif need_lf_nonref:
            lf_maps.append(_build_lowfreq_struct(fd, need_chroma=need_chr_nonref, need_clip=wexp_active))
        else:
            lf_maps.append(None)

        mos = fd['mosaic']
        cfa = fd['cfa_rgb']
        g_subs, r_sub, b_sub = [], None, None
        for py in range(2):
            for px in range(2):
                c = int(cfa[py, px])
                entry = (py, px, np.ascontiguousarray(mos[py::2, px::2]))
                if c == 1:
                    g_subs.append(entry)
                elif c == 0:
                    r_sub = entry
                else:
                    b_sub = entry
        sub_views.append((g_subs, r_sub, b_sub))
        del mos
        if release_input:
            # 4 个连续子平面已完整接管全部像素，立即释放原整幅 mosaic 避免融合期双份驻留
            fd['mosaic'] = None

    if n_u >= 2:
        l_ref_q, cr_ref_q, cb_ref_q = lf_maps[ref_pos_in_u][:3]
        # 全图只估计一次噪声底，防止分块各自定标引起接缝。取低分位以减小纹理污染，
        # 高频图是半尺寸，亮度图是四分之一尺寸，两者都按约 16 个原生像素抽样。
        hf = hf_ref_h[:qh_lf * 2:8, :qw_lf * 2:8]
        noise_samples = hf / np.sqrt(l_ref_q[::4, ::4] + np.float32(0.001))
        noise_scale = np.float32(np.clip(1.15 * np.percentile(noise_samples, 10), 0.002, 0.18))

    # 核宽均以原生像素计。少帧时采样稀疏，略放宽细节区的核，降低回退单帧的概率。
    sigma_g_narrow = 0.27 if scale >= 1.8 else 0.28 if scale >= 1.3 else 0.30
    if n_u < 8:
        sigma_g_narrow = 0.32
    qinv_chr = np.float32(0.5 / 0.78**2)
    inv_u16 = np.float32(1.0 / 65535.0)

    halo = 6
    tile_used = 512 if (tile >= 512 and sr_w * sr_h > 20_000_000) else int(tile)
    tile_jobs = [(ty, tx) for ty in range(0, sr_h, tile_used) for tx in range(0, sr_w, tile_used)]
    ph_max = min(tile_used, sr_h) + 2 * halo
    pw_max = min(tile_used, sr_w) + 2 * halo
    # 每帧缓存 mx、my、综合权重；其余包括引导图、两阶段累加器和插值缓冲。
    bytes_per_worker = ph_max * pw_max * 4 * (3 * n_u + 64)
    nw = _pick_workers(workers, len(tile_jobs), bytes_per_worker)
    print(f"  拜耳直融并行: 请求 {workers or '自动'}，实际 {nw}（分块 {tile_used}，外扩 halo={halo}）")

    out_rgb = np.empty((sr_h, sr_w, 3), dtype=np.float32)

    def process_tile(ty: int, tx: int):
        th = min(tile_used, sr_h - ty)
        tw = min(tile_used, sr_w - tx)
        ph = th + 2 * halo
        pw = tw + 2 * halo

        x_pad = np.arange(tx - halo, tx + tw + halo, dtype=np.float32)
        y_pad = np.arange(ty - halo, ty + th + halo, dtype=np.float32)
        sx_vec = (x_pad + np.float32(0.5)) / np.float32(scale) - np.float32(0.5) + np.float32(crop_x0)
        sy_vec = (y_pad + np.float32(0.5)) / np.float32(scale) - np.float32(0.5) + np.float32(crop_y0)
        SX, SY = np.meshgrid(sx_vec, sy_vec)

        # 参考底图重采样到外扩分块 (ph, pw, 3) float32 [0, 1]
        ref_pad = cv2.remap(ref_guide_u16, SX, SY, interpolation=cv2.INTER_CUBIC,
                            borderMode=cv2.BORDER_REPLICATE).astype(np.float32) * inv_u16
        # 跨曝光时母版锚在最暗帧。运动区和采样稀疏区的参考底图也要在同一曝光域。
        if ref_gain != 1.0 or ref_bias != 0.0:
            ref_pad *= ref_gain
            ref_pad += ref_bias
            np.clip(ref_pad, 0.0, 1.0, out=ref_pad)

        if n_u >= 2:
            hx_ref = np.float32(0.5) * (SX - np.float32(0.5))
            hy_ref = np.float32(0.5) * (SY - np.float32(0.5))
            qx_ref = (hx_ref + np.float32(0.5)) * q_scale_x - np.float32(0.5)
            qy_ref = (hy_ref + np.float32(0.5)) * q_scale_y - np.float32(0.5)
            L_ref_t = cv2.remap(l_ref_q, qx_ref, qy_ref, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            G_grad_t = cv2.remap(grad_ref_h, hx_ref, hy_ref, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            HF_ref_t = cv2.remap(hf_ref_h, hx_ref, hy_ref, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            sigma_min = sigma_g_narrow
            if wexp_active:
                clip_ref = cv2.remap(lf_maps[ref_pos_in_u][3], qx_ref, qy_ref,
                                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                # 三脚架上相位可能完全重复。参考帧过曝时，红蓝位置缺少绿色样本，
                # 适当扩大取样半径，让邻近的暗帧绿色参与，避免隔点退回过曝底图。
                sigma_min = sigma_g_narrow + (0.45 - sigma_g_narrow) * clip_ref
            qinv_g_map = _detail_precision(L_ref_t, G_grad_t, HF_ref_t, noise_scale, sigma_min)
            if use_deghost:
                CR_ref_t = cv2.remap(cr_ref_q, qx_ref, qy_ref, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                CB_ref_t = cv2.remap(cb_ref_q, qx_ref, qy_ref, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                denom_luma = np.float32(0.008) + np.float32(0.15) * G_grad_t + np.float32(0.06) * L_ref_t
                denom_chr = np.float32(0.012) + np.float32(0.08) * L_ref_t + np.float32(2.20) * HF_ref_t
        else:
            qinv_g_map = np.float32(0.5 / sigma_g_narrow**2)

        pad_bufs = tuple(np.empty((ph, pw), dtype=np.float32) for _ in range(9))
        uf_pad = np.empty((ph, pw), dtype=np.float32)
        vf_pad = np.empty((ph, pw), dtype=np.float32)
        ws_pad = np.empty((ph, pw), dtype=np.float32)

        # 缓存本块每帧映射后的 (mx, my) 与综合帧权重 w_tot (ph, pw)
        mx_list = [None] * n_u
        my_list = [None] * n_u
        wtot_list = [None] * n_u
        nonref_w_sum = np.zeros((ph, pw), dtype=np.float32)

        # 第一阶段累加器：外扩块上的绿色骨干 G_hat_pad
        num_g = np.zeros((ph, pw), dtype=np.float32)
        den_g = np.zeros((ph, pw), dtype=np.float32)

        for j, i in enumerate(usable):
            mx, my = _project_coords(warps[i], bool(proj[i]), SX, SY)
            if i in fields:
                dxf, dyf = _apply_local_field(fields[i], sx_vec, sy_vec)
                mx = mx + dxf
                my = my + dyf
            mx_list[j] = mx
            my_list[j] = my

            w_frame = np.float32(frame_weights[j])
            gain_j = np.float32(gains_arr[j])
            bias_j = np.float32(biases_arr[j])

            if (use_deghost and n_u >= 2 and i != ref_idx) or wexp_active:
                qx = (np.float32(0.5) * (mx - np.float32(0.5)) + np.float32(0.5)) * q_scale_x - np.float32(0.5)
                qy = (np.float32(0.5) * (my - np.float32(0.5)) + np.float32(0.5)) * q_scale_y - np.float32(0.5)
                l_j_raw = cv2.remap(lf_maps[j][0], qx, qy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            else:
                qx = qy = l_j_raw = None

            if wexp_active:
                clip_j = cv2.remap(lf_maps[j][3], qx, qy, cv2.INTER_LINEAR,
                                   borderMode=cv2.BORDER_REPLICATE)

            if use_deghost and n_u >= 2 and i != ref_idx:
                # 防鬼影的阈值和引导图都在参考帧原生域，与母版的曝光锚点无关。
                rel_gain = gain_j / ref_gain
                l_j = l_j_raw * rel_gain + (bias_j - ref_bias) / ref_gain
                cr_j = cv2.remap(lf_maps[j][1], qx, qy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) * rel_gain
                cb_j = cv2.remap(lf_maps[j][2], qx, qy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) * rel_gain
                delta = l_j - L_ref_t
                r_chr = np.maximum(np.abs(cr_j - CR_ref_t), np.abs(cb_j - CB_ref_t)) / denom_chr
                if wexp_active:
                    # 裁切只给出亮度下界。暗帧中恢复的更亮高光不应被判为运动，
                    # 反方向的亮度变化仍要检查，避免移动暗物体混进高光。
                    delta *= 1 - np.where(delta > 0, clip_ref, clip_j)
                    r_chr *= 1 - np.maximum(clip_ref, clip_j)
                r_luma = np.abs(delta) / denom_luma
                r_eff = np.maximum(np.maximum(r_luma, r_chr) - np.float32(0.65), np.float32(0.0))
                t_c = np.float32(1.0) + (r_eff / np.float32(1.2)) ** 2
                w_tot = (w_frame / (t_c * t_c)).astype(np.float32)
            else:
                w_tot = np.full((ph, pw), w_frame, dtype=np.float32)

            if wexp_active:
                g_gam = np.power(np.clip(l_j_raw, 0.0, 1.0), np.float32(1.0 / 2.2))
                w_exp = np.exp(np.float32(-0.5) * ((g_gam - np.float32(0.5)) / np.float32(0.22)) ** 2)
                w_exp *= np.clip((np.float32(1.0) - g_gam) * np.float32(30.0), 0.0, 1.0) ** 2
                w_exp *= 1 - clip_j
                w_tot = w_tot * (w_exp + np.float32(1e-3))

            wtot_list[j] = w_tot
            if i != ref_idx:
                nonref_w_sum += w_tot

            # 累加该帧两个绿色子平面：可分离高斯坐标变换 + 单次释放 GIL 的 C++ cv2.remap
            g_subs = sub_views[j][0]
            scale_j = inv_u16 * gain_j
            for py, px, sub_arr in g_subs:
                np.subtract(mx, np.float32(px), out=uf_pad)
                np.multiply(uf_pad, np.float32(0.5), out=uf_pad)
                np.subtract(my, np.float32(py), out=vf_pad)
                np.multiply(vf_pad, np.float32(0.5), out=vf_pad)
                _u0, _v0, uw, vw, w_sep = _separable_gaussian_remap_coords(uf_pad, vf_pad, qinv_g_map, pad_bufs)
                g_interp = cv2.remap(sub_arr, uw, vw, interpolation=cv2.INTER_LINEAR,
                                     borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
                g_interp *= scale_j
                if bias_j != 0.0:
                    g_interp += bias_j
                np.multiply(w_tot, w_sep, out=ws_pad)
                den_g += ws_pad
                cv2.accumulateProduct(ws_pad, g_interp, num_g)

        g_raw = num_g / np.maximum(den_g, np.float32(1e-6))
        alpha_g = np.clip(den_g / np.float32(0.22), 0.0, 1.0)
        if use_deghost and n_u >= 2:
            w_ref_base = np.maximum(wtot_list[ref_pos_in_u], np.float32(1e-4))
            eta_static_pad = np.clip(nonref_w_sum / (np.float32(0.75) * w_ref_base), 0.0, 1.0)
            alpha_g = alpha_g * eta_static_pad
        g_hat_pad = alpha_g * g_raw + (np.float32(1.0) - alpha_g) * ref_pad[:, :, 1]
        np.clip(g_hat_pad, 0.0, 1.0, out=g_hat_pad)

        # 核心区切片坐标 (th, tw)
        sl_y = slice(halo, halo + th)
        sl_x = slice(halo, halo + tw)
        g_hat_core = g_hat_pad[sl_y, sl_x]
        ref_core = ref_pad[sl_y, sl_x]
        if use_deghost and n_u >= 2:
            eta_core = eta_static_pad[sl_y, sl_x]
        else:
            eta_core = None

        # 第二阶段：在同一批真实 R/B 感光点上，以完全相同的核分别估计颜色和绿色。
        tile_out = np.empty((th, tw, 3), dtype=np.float32)
        tile_out[:, :, 1] = g_hat_core
        x0_pad_off = np.float32(tx - halo)
        y0_pad_off = np.float32(ty - halo)
        crop_x0_f = np.float32(crop_x0)
        crop_y0_f = np.float32(crop_y0)
        scale_f = np.float32(scale)

        core_bufs = tuple(np.empty((th, tw), dtype=np.float32) for _ in range(9))
        uf_core = np.empty((th, tw), dtype=np.float32)
        vf_core = np.empty((th, tw), dtype=np.float32)
        wc_core = np.empty((th, tw), dtype=np.float32)

        for sub_slot, out_ch in ((1, 0), (2, 2)):
            num_color = np.zeros((th, tw), dtype=np.float32)
            num_guide = np.zeros((th, tw), dtype=np.float32)
            den_chr = np.zeros((th, tw), dtype=np.float32)

            for j, i in enumerate(usable):
                py, px, sub_arr = sub_views[j][sub_slot]
                mx_c = mx_list[j][sl_y, sl_x]
                my_c = my_list[j][sl_y, sl_x]
                wt_c = wtot_list[j][sl_y, sl_x]
                gain_j = np.float32(gains_arr[j])
                bias_j = np.float32(biases_arr[j])
                scale_j = inv_u16 * gain_j

                np.subtract(mx_c, np.float32(px), out=uf_core)
                np.multiply(uf_core, np.float32(0.5), out=uf_core)
                np.subtract(my_c, np.float32(py), out=vf_core)
                np.multiply(vf_core, np.float32(0.5), out=vf_core)
                u0_f, v0_f, uw, vw, w_sep = _separable_gaussian_remap_coords(uf_core, vf_core, qinv_chr, core_bufs)

                u_min = max(0, int(u0_f.min()) - 1)
                u_max = min(w_sub - 1, int(u0_f.max()) + 2)
                v_min = max(0, int(v0_f.min()) - 1)
                v_max = min(h_sub - 1, int(v0_f.max()) + 2)

                # 构造该子块内所有真实 R/B 感光点的 1x 帧传感器坐标网格 (ph_sub, pw_sub)
                u_vec = np.arange(u_min, u_max + 1, dtype=np.float32) * np.float32(2.0) + np.float32(px)
                v_vec = np.arange(v_min, v_max + 1, dtype=np.float32) * np.float32(2.0) + np.float32(py)
                MX_sub, MY_sub = np.meshgrid(u_vec, v_vec)
                if i in fields:
                    sx_approx, sy_approx = _project_coords(inv_warps[j], bool(proj[i]), MX_sub, MY_sub)
                    dxf_s, dyf_s = _apply_local_field(fields[i], sx_approx, sy_approx)
                    sx_sub, sy_sub = _project_coords(inv_warps[j], bool(proj[i]),
                                                     MX_sub - dxf_s, MY_sub - dyf_s)
                else:
                    sx_sub, sy_sub = _project_coords(inv_warps[j], bool(proj[i]), MX_sub, MY_sub)

                xp_sub = (sx_sub - crop_x0_f + np.float32(0.5)) * scale_f - np.float32(0.5) - x0_pad_off
                yp_sub = (sy_sub - crop_y0_f + np.float32(0.5)) * scale_f - np.float32(0.5) - y0_pad_off
                g_at_sub = cv2.remap(g_hat_pad, xp_sub, yp_sub,
                                     interpolation=cv2.INTER_CUBIC,
                                     borderMode=cv2.BORDER_REPLICATE)

                color_patch = sub_arr[v_min:v_max + 1, u_min:u_max + 1].astype(np.float32)
                color_patch *= scale_j
                if bias_j != 0.0:
                    color_patch += bias_j
                np.subtract(uw, np.float32(u_min), out=uw)
                np.subtract(vw, np.float32(v_min), out=vw)
                np.multiply(wt_c, w_sep, out=wc_core)
                den_chr += wc_core
                # 此时子平面坐标已经用完，复用缓冲区存放插值结果。
                for patch, numerator in ((color_patch, num_color), (g_at_sub, num_guide)):
                    cv2.remap(patch, uw, vw, cv2.INTER_LINEAR, dst=uf_core,
                              borderMode=cv2.BORDER_REPLICATE)
                    cv2.accumulateProduct(wc_core, uf_core, numerator)

            # 未乘白平衡的 RAW 中，即使是灰色细纹，R/G 和 B/G 通常也不等于 1。
            # 只把采样点缺少的绿色细节按局部通道比例补回，暗部向等量色差回归，
            # 并限制绿色很弱时的噪声放大。均匀区域及落在真实采样点时不改变底色。
            den = np.maximum(den_chr, np.float32(1e-6))
            mean_color = num_color / den
            mean_guide = num_guide / den
            floor = np.float32(0.015)
            ratio = (mean_color + floor) / (np.maximum(mean_guide, 0) + floor)
            np.clip(ratio, 0.0, 1.2, out=ratio)
            c_multi = mean_color + ratio * (g_hat_core - mean_guide)
            alpha_c = np.clip(den_chr / np.float32(0.25), 0.0, 1.0)
            if eta_core is not None:
                alpha_c = alpha_c * eta_core
            c_final = alpha_c * c_multi + (np.float32(1.0) - alpha_c) * ref_core[:, :, out_ch]
            np.clip(c_final, 0.0, 1.0, out=c_final)
            tile_out[:, :, out_ch] = c_final

        return ty, tx, tile_out

    cv_prev = cv2.getNumThreads()
    cv2.setNumThreads(1)
    done = 0
    try:
        with (ThreadPoolExecutor(max_workers=nw) if nw > 1 else nullcontext()) as ex:
            runner = lambda job: process_tile(job[0], job[1])
            it = (_bounded_submit(ex, runner, tile_jobs, nw) if ex is not None
                  else map(runner, tile_jobs))
            for ty, tx, blk in it:
                th, tw = blk.shape[:2]
                out_rgb[ty:ty + th, tx:tx + tw] = blk
                done += 1
                print(f"\r  拜耳融合: {done}/{len(tile_jobs)} 块", end="", flush=True)
    finally:
        cv2.setNumThreads(cv_prev)
    print()
    return out_rgb
