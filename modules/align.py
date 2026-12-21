#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""帧间对齐：中心裁切 + 相位相关

解码是这条链路的瓶颈（45MP 单帧 libraw 约 1.5s），而 rawpy 的 postprocess
会释放 GIL，所以逐帧解码 + 相位相关可以真并行：实测 4 帧 5.9s → 1.8s（3.2x）。
"""

import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import cv2


def _decode_workers(jobs, workers=0, half_size=True):
    """按 CPU、任务数、内存估算并行解码量。

    半尺寸灰度一帧约 45MB（45MP），全尺寸约 180MB，rawpy 内部峰值再加
    约一倍；保守按每路 0.3GB 控制，避免和融合/强化的高内存阶段叠在一起。
    """
    if jobs <= 1:
        return 1
    cpu = os.cpu_count() or 4
    n = min(int(workers or 0) or cpu, cpu, jobs)
    # 内存闸：可用物理内存的一半 / 每路 0.3GB
    try:
        import ctypes

        class _MemoryStatus(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in
                ('total', 'available', 'page_total', 'page_available',
                 'virtual_total', 'virtual_available', 'extended')]

        state = _MemoryStatus()
        state.length = ctypes.sizeof(state)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
            per_worker = (0.3 if half_size else 0.8) * 1024 ** 3
            limit = max(1, int(state.available * 0.5 // per_worker))
            n = min(n, limit)
    except Exception:                              # noqa: BLE001
        pass
    return max(1, n)


def read_raw_as_gray(raw_path, half_size=False):
    """读取 RAW 或 JPG 并转灰度（带 gamma）"""
    path = str(raw_path).lower()
    if path.endswith(('.jpg', '.jpeg', '.png', '.tif', '.tiff')):
        # 普通图片直接读取。cv2.imread 在 Windows 下不认中文路径（静默返回
        # None），一律走字节流 imdecode——用户照片目录带中文是常态
        img = cv2.imdecode(np.fromfile(str(raw_path), dtype=np.uint8),
                           cv2.IMREAD_COLOR)
        if img is None:
            raise FileNotFoundError(f"无法读取: {raw_path}")
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
        if half_size:
            gray = cv2.resize(gray, (gray.shape[1]//2, gray.shape[0]//2))
    else:
        # RAW 文件
        import rawpy
        raw = rawpy.imread(str(raw_path))
        rgb = raw.postprocess(
            half_size=half_size,
            use_camera_wb=True,
            use_auto_wb=False,
            output_bps=16,
            output_color=rawpy.ColorSpace.sRGB,
            no_auto_bright=True,
            gamma=(1, 1),
        )
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 65535.0
    # gamma 校正让暗部可见
    gray = np.power(np.clip(gray, 0, 1), 1/2.2)
    return gray


def sharpness_score(gray):
    """单帧锐度：3x3 拉普拉斯方差（越大越锐）。

    输入应是 read_raw_as_gray(half_size=True) 的半尺寸灰度：rawpy 的
    half_size 解码已按 2x2 合并像素，噪声被天然压掉，直接求梯度即可——
    若再降采样到 1/4 分辨率，几像素的运动模糊会被抹平（实测 46 帧防抖
    A/B 组：与全分辨率真值的排序一致性 0.840 vs 0.997，门控决策一致率
    27% vs 97%）。无参考帧依赖，单帧即可判定；得分只在同一解码尺度下
    可比，门控按组内相对比例取阈，绝对值无意义。
    跨曝光组可比性：先按本帧中位亮度归一。拉普拉斯方差里噪声与内容各占
    一份，而噪声能量随曝光/ISO 走——学校跨 ISO 阶梯（8000→51200）实测
    最暗帧得分 0.031、最亮帧 0.124，0.35 相对门限把 ISO8000/11400 整层
    剔光；按中位归一后同曝光组排序不变、跨曝光组消掉亮度差。
    """
    g = np.asarray(gray, np.float64)
    med = float(np.median(g))
    if med > 1e-6:
        g = g / med
    return float(cv2.Laplacian(g, cv2.CV_64F, ksize=3).var())


def windowed_shift(ref, target, win=None):
    """对同尺寸灰度窗做相位相关，按实际傅里叶变换长度校正半像素偏差。"""
    h, w = ref.shape
    if win is None:
        win = cv2.createHanningWindow((w, h), cv2.CV_32F)
    (dx, dy), response = cv2.phaseCorrelate(ref * win, target * win)
    # 即使输入宽高为偶数，OpenCV 补零后的长度也可能为奇数（如 224 → 225）。
    # 这时零位移峰在整数中心，返回值却从长度的一半起算。
    dx -= 0.5 * (cv2.getOptimalDFTSize(w) % 2)
    dy -= 0.5 * (cv2.getOptimalDFTSize(h) % 2)
    return dx, dy, response


def estimate_shift(ref_gray, target_gray, crop_ratio=0.6):
    """
    中心裁切 + 相位相关估计位移

    参数:
        ref_gray: 参考帧灰度图
        target_gray: 目标帧灰度图
        crop_ratio: 中心裁切比例 (0.6 = 只用中间60%区域)

    返回:
        (dx, dy, response) 亚像素位移与相位相关响应值（0..1，越高越可信）
    """
    h, w = ref_gray.shape

    # 保持原有中心裁窗范围，粗对齐与全尺寸精修共用同一套相位坐标。
    ch = max(2, (int(h * crop_ratio) // 2) * 2)
    cw = max(2, (int(w * crop_ratio) // 2) * 2)
    y0 = (h - ch) // 2
    x0 = (w - cw) // 2

    ref_crop = ref_gray[y0:y0+ch, x0:x0+cw]
    tgt_crop = target_gray[y0:y0+ch, x0:x0+cw]

    return windowed_shift(ref_crop, tgt_crop)


def align_frame(ref_img, target_img, dx, dy):
    """用位移对齐目标帧"""
    h, w = ref_img.shape[:2]
    M = np.float32([[1, 0, -dx], [0, 1, -dy]])
    aligned = cv2.warpAffine(
        target_img, M, (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REFLECT_101
    )
    return aligned


def _read_gray_or_raise(path, half_size):
    """read_raw_as_gray 的带上下文包装：解码失败时指明是哪个文件（长连拍里
    裸异常只有底层报错，定位不到坏帧）；遇到不支持的压缩 RAW 转为明确 ValueError。"""
    try:
        return read_raw_as_gray(path, half_size=half_size)
    except Exception as exc:
        ename = type(exc).__name__
        emsg = str(exc)
        if 'Unsupported' in ename or 'Unsupported' in emsg or 'unsupported' in emsg:
            raise ValueError(
                f"RAW 压缩格式暂不支持（如高效率 HE/HE* 编码，需无损压缩或未压缩 RAW）: {path}"
            ) from exc
        raise RuntimeError(f"读帧失败: {path}（原因: {exc}）") from exc


def find_best_ref_frame(raw_files, half_size=True, workers=0, *, gray_cache=None, cache_bytes=0):
    """
    找到最稳定的参考帧（位移最接近中位数的帧）

    策略：用中间帧预对齐，选位移最接近中位数的帧作为最终参考帧
    workers>0 时逐帧解码 + 相位相关并行（结果与串行逐位一致）。
    """
    n = len(raw_files)
    if n == 0:
        raise ValueError("帧列表为空，无法选取参考帧")
    temp_ref = n // 2  # 临时用中间帧

    print(f"  预对齐（找最佳参考帧）...")
    temp_ref_gray = _read_gray_or_raise(raw_files[temp_ref], half_size)
    # 预对齐与正式对齐读同一组灰度图。按首张实际大小限额，各线程只写自己的槽位；
    # 超出预算的帧照常解码，不减少合成帧数。
    slots = cache_bytes // temp_ref_gray.nbytes if gray_cache is not None else 0
    if temp_ref < slots:
        gray_cache[raw_files[temp_ref], half_size] = temp_ref_gray

    # 算每帧相对于中间帧的位移
    others = [i for i in range(n) if i != temp_ref]
    nw = _decode_workers(len(others), workers, half_size)
    if nw > 1:
        print(f"  预对齐并行: 请求 {workers or '自动'}，实际 {nw}")

    def measure(i):
        tgt_gray = _read_gray_or_raise(raw_files[i], half_size)
        if i < slots and tgt_gray.nbytes <= temp_ref_gray.nbytes:
            gray_cache[raw_files[i], half_size] = tgt_gray
        dx, dy, _ = estimate_shift(temp_ref_gray, tgt_gray)
        if half_size:
            dx *= 2
            dy *= 2
        return i, dx, dy

    shifts = [(0.0, 0.0)] * n
    if nw > 1:
        with ThreadPoolExecutor(max_workers=nw) as ex:
            for i, dx, dy in ex.map(measure, others):
                shifts[i] = (dx, dy)
    else:
        for k, i in enumerate(others):
            print(f"\r  预对齐: {k+1}/{len(others)}", end="", flush=True)
            _, dx, dy = measure(i)
            shifts[i] = (dx, dy)

    print()

    # 找位移最接近中位数的帧
    shift_arr = np.array(shifts)
    median_shift = np.median(shift_arr, axis=0)

    # 计算每帧到中位数的距离
    dists = [np.linalg.norm(shift_arr[i] - median_shift) for i in range(n)]
    best_ref = int(np.argmin(dists))

    print(f"  最佳参考帧: {raw_files[best_ref].name} (位移 {shifts[best_ref][0]:.2f}, {shifts[best_ref][1]:.2f})")

    return best_ref


def align_all_frames(raw_files, ref_idx, half_size=True, workers=0, return_responses=False,
                     *, gray_cache=None):
    """
    对齐所有帧到参考帧

    参数:
        raw_files: RAW 文件路径列表
        ref_idx: 参考帧索引
        half_size: 是否用半尺寸做对齐（快）
        workers: 并行解码/相位相关的线程数（0=自动），结果与串行逐位一致
        return_responses: 为 True 时额外返回各帧相位相关置信度列表 responses
        gray_cache: 本组预对齐留下的灰度图，取出后立即从缓存移除

    返回:
        shifts: [(dx, dy), ...] 每帧位移
        sharp:  [score, ...] 每帧单帧锐度（LapVar2x，与 raw_files 同序，
                供选帧阶段的糊片门控使用；复用本函数已解码的灰度图，零额外成本）
        (可选) responses: [resp, ...] 每帧相位相关响应度（参考帧固定为 1.0）
    """
    n = len(raw_files)
    if n == 0:
        raise ValueError("帧列表为空，无法对齐")

    def read_gray(path):
        if gray_cache is not None:
            cached = gray_cache.pop((path, half_size), None)
            if cached is not None:
                return cached
        return _read_gray_or_raise(path, half_size)

    print(f"  参考帧: {raw_files[ref_idx].name}")
    ref_gray = read_gray(raw_files[ref_idx])

    shifts = [(0.0, 0.0)] * n
    sharp = [0.0] * n
    responses = [1.0] * n
    sharp[ref_idx] = sharpness_score(ref_gray)

    others = [i for i in range(n) if i != ref_idx]
    nw = _decode_workers(len(others), workers, half_size)
    if nw > 1:
        print(f"  对齐并行: 请求 {workers or '自动'}，实际 {nw}")

    def measure(i):
        tgt_gray = read_gray(raw_files[i])
        dx, dy, resp = estimate_shift(ref_gray, tgt_gray)
        if half_size:
            dx *= 2
            dy *= 2
        return i, dx, dy, resp, sharpness_score(tgt_gray)

    if nw > 1:
        with ThreadPoolExecutor(max_workers=nw) as ex:
            results = list(ex.map(measure, others))
    else:
        results = [measure(i) for i in others]

    for i, dx, dy, resp, score in results:
        shifts[i] = (dx, dy)
        sharp[i] = score
        responses[i] = float(resp)
        dist = (dx**2 + dy**2)**0.5
        frac_x = abs(dx) % 1
        frac_y = abs(dy) % 1
        print(f"  [{i+1:2d}/{n}] {raw_files[i].name:<25} dx={dx:+8.2f}  dy={dy:+8.2f}  dist={dist:7.2f}px  "
              f"亚像素=({frac_x:.3f},{frac_y:.3f})  响应={resp:.3f}")

    print()
    if return_responses:
        return shifts, sharp, responses
    return shifts, sharp
