#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
手持多帧超分辨率合成工具

用法:
    python sr_process.py --input ./raw_burst/ --output result.tif
"""

import argparse
import gc
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path

import numpy as np
import cv2
import tifffile
import rawpy

from align import align_all_frames, align_frame, find_best_ref_frame, read_raw_as_gray
from super_res import enhance_sharpness, denoise
import sr_bayer
import sr_moon


def read_raw_full(raw_path, camera_space=False):
    """读取完整 RGB（支持 RAW 和 JPG/PNG/TIFF）

    camera_space=True 时 RAW 走线性相机原生色彩空间（Linear DNG 融合用），
    JPG/PNG/TIFF 无相机空间，忽略该参数。
    """
    path = str(raw_path).lower()
    if path.endswith(('.jpg', '.jpeg', '.png', '.tif', '.tiff')):
        # cv2.imread 不认 Windows 中文路径（静默 None），走字节流 imdecode
        img = cv2.imdecode(np.fromfile(str(raw_path), dtype=np.uint8),
                           cv2.IMREAD_UNCHANGED)
        if img is None:
            raise FileNotFoundError(f"无法读取: {raw_path}")
        if len(img.shape) == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
        else:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        if img.dtype == np.uint8:
            return img.astype(np.float32) / 255.0
        elif img.dtype == np.uint16:
            return img.astype(np.float32) / 65535.0
        else:
            return img.astype(np.float32)
    else:
        if camera_space:
            return read_raw_camera_linear(raw_path)
        raw = rawpy.imread(str(raw_path))
        rgb = raw.postprocess(
            demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD,
            half_size=False,
            use_camera_wb=True,
            use_auto_wb=False,
            output_bps=16,
            output_color=rawpy.ColorSpace.sRGB,
            no_auto_bright=True,
            gamma=(1, 1),
        )
        return rgb.astype(np.float32) / 65535.0


def _parse_rational(s):
    """把 exifread 的值字符串解析为 (分子, 分母)，如 '1/250' 或 '0.005'"""
    s = str(s).strip()
    if '/' in s:
        a, b = s.split('/', 1)
        try:
            den = int(float(b))
            return (int(float(a)), den if den else 1)
        except ValueError:
            return None
    try:
        from fractions import Fraction
        fr = Fraction(s).limit_denominator(1000000)
        return (fr.numerator, fr.denominator)
    except (ValueError, ZeroDivisionError):
        return None


def build_tiff_exif_tags(exif_data):
    """
    生成 tifffile extratags（piexif 不支持 TIFF，只能走 extratags）

    说明：Make/Model/DateTime 是普通 TIFF tag；快门/ISO/镜头等在 Exif 子 IFD，
    tifffile 不支持直接写子 IFD，这些信息保留在 JPG 里；Software(305) 是
    tifffile 保留 tag，extratags 写不进去。
    """
    tags = []

    def add(code, value):
        if value:
            tags.append((code, 's', 0, str(value), False))

    add(271, exif_data.get("Image Make"))              # Make
    add(272, exif_data.get("Image Model"))             # Model
    add(306, exif_data.get("EXIF DateTimeOriginal"))   # DateTime
    return tags


def run_exiftool(exiftool, args, timeout=120):
    """跑 exiftool 返回 CompletedProcess；启动/超时失败返回 returncode=1 的替身。

    非 ASCII 参数走 -@ 参数文件。ExifTool 的 Windows 启动器把命令行按 ANSI
    代码页转码，中文路径会变成 GBK 乱码（2026-10-26 实锤：学校_ISO3200_2x.dng
    → \\xd1\\xa7\\xd0\\xa3，exiftool 报 File not found；同一调用在前一天还
    正常——代码页行为会漂移，不能赌）。-@ 参数文件按 UTF-8 读取 + 显式
    charset，路径/值怎么都不会坏。
    """
    import subprocess
    import tempfile
    args = [str(a) for a in args]
    # -@ 按行取参，参数里带换行会拆错，先于临时文件创建时校验
    if any('\n' in a for a in args):
        raise ValueError('exiftool 参数不含换行（-@ 按行取参）')
    argfile = None
    if all(a.isascii() for a in args):
        argv = [exiftool, *args]
    else:
        fd, argfile = tempfile.mkstemp(suffix='.etargs')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write('-charset\nfilename=UTF8\n')
            for a in args:
                f.write(a + '\n')      # 一行一个参数，空格合法、不能加引号
        argv = [exiftool, '-@', argfile]
    try:
        return subprocess.run(argv, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"  [exiftool 失败] {exc}")
        return subprocess.CompletedProcess(argv, 1)
    finally:
        # 超时/启动失败也要清掉临时参数文件（旧版只在成功路径清理，超时即泄漏）
        if argfile is not None:
            try:
                os.unlink(argfile)
            except OSError:
                pass


def copy_exif_from_frame(exiftool, ref_path, target_path, width, height):
    """把参考帧完整 EXIF（含镜头型号、快门、ISO 等）用 ExifTool 拷到输出文件

    JPG/TIFF/DNG 均可（ExifTool 能写 TIFF 的 Exif 子 IFD，补上 tifffile 的短板）；
    Lightroom 依据 LensModel/LensMake 自动挂镜头矫正配置。
    拷贝时排除并改写尺寸标签（输出分辨率与源帧不同）；**排除 MakerNotes 整块移植**
    ——NEF 的 makernote 内含预览指针，跨文件移植后指向零长度数据
    （PreviewImageLength=0），Lightroom 的严格解析器会因此拒收整个 DNG；
    同时排除 CFAPattern（Bayer 排布对 LinearRaw 无意义，纯残留）。
    失败返回 False（调用方回退基础 EXIF）。
    """
    return run_exiftool(exiftool, [
        '-tagsfromfile', str(ref_path),
        '-EXIF:all', '--MakerNotes', '--PreviewImage', '--CFAPattern',
        '--Orientation',
        '--EXIF:ExifImageWidth', '--EXIF:ExifImageHeight',
        f'-ExifImageWidth={width}', f'-ExifImageHeight={height}',
        '-IFD0:Orientation#=1',
        '-overwrite_original', '-q', str(target_path)]).returncode == 0


def _atomic_write(path, writer):
    """成品原子落盘：先写同目录 .part 临时文件，成功后 os.replace 原子替换。

    中断（崩溃/关窗）最多留下 .part 垃圾，不会出现"半截文件顶着成品名
    被登记表误判为成功"。临时名保留原扩展名（xxx.part.png）——PIL 按扩展名
    推断格式、exiftool 靠它识别文件类型，丢了扩展名两边都会失败。
    writer 接收临时路径字符串；失败时清理临时文件。"""
    path = Path(path)
    tmp = path.with_name(path.stem + '.part' + path.suffix)
    try:
        writer(str(tmp))
        tmp.replace(path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _write_jpg(path, rgb_u8, quality=90):
    """JPG 落盘（RGB u8 入参）：cv2.imwrite 不认非 ASCII 路径，统一走 imencode+直写。

    编码失败抛 RuntimeError 并带路径——旧逻辑只打印警告后继续，
    随后 stat 不存在的文件只会抛一个莫名的 FileNotFoundError。
    原子替换：断点恢复要求成品要么完整要么不存在。"""
    ok, buf = cv2.imencode('.jpg', cv2.cvtColor(rgb_u8, cv2.COLOR_RGB2BGR),
                           [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError(f"JPG 编码失败: {path}")
    data = buf.tobytes()
    _atomic_write(path, lambda tmp: Path(tmp).write_bytes(data))


def verify_sr_output(path):
    """成品验收：可读 + 尺寸 + 位深 + 数据区完整。断点恢复据此判断"输出验收通过"
    才允许跳过。

    JPG/PNG 全解码（十几 MB，代价可忽略）；TIF/DNG 只读头部元数据——
    数百 MB 的 16bit 母版不必为验收整载，但**必须核对数据区边界**：头里声明的
    最后一个 tile/strip 的"偏移+字节数"不得超过文件实际大小，否则是写入中断
    留下的截断文件（头元数据完好、尺寸位深全对，只读头拦不住）。
    DNG 特别要求存在 16bit 序列（LinearRaw 丢了就只剩预览，等于废品）。
    返回 (True, info) / (False, 原因)；info = {"width","height","bits","bytes"}。"""
    path = Path(path)
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False, "文件缺失或为空"
        suffix = path.suffix.lower()
        if suffix in ('.jpg', '.jpeg', '.png'):
            img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8),
                               cv2.IMREAD_COLOR)
            if img is None:
                return False, "图像解码失败（文件损坏）"
            h, w = img.shape[:2]
            bits = 8
        else:
            import tifffile
            fsize = path.stat().st_size
            with tifffile.TiffFile(str(path)) as tf:
                if suffix == '.dng':
                    series = [s for s in tf.series
                              if s.dtype == np.uint16 and len(s.shape) >= 2]
                    if not series:
                        return False, "DNG 中没有 16bit LinearRaw 序列"
                else:
                    series = [s for s in tf.series if len(s.shape) >= 2]
                    if not series:
                        return False, "TIF 中没有图像序列"
                s = max(series, key=lambda s: int(np.prod(s.shape)))
                if suffix == '.dng':
                    raw = s.pages[0]
                    if raw.photometric != 34892 or raw.samplesperpixel != 3:
                        return False, 'DNG 的 LinearRaw 必须包含三个颜色通道'
                    if raw.extrasamples:
                        return False, 'DNG 的颜色通道误标为附加通道（ExtraSamples），Lightroom 无法读取'
                    if not tf.pages[0].subifds:
                        return False, 'DNG 缺少 LinearRaw 子图结构'
                    required = {50706, 50708, 50721, 50728}
                    if not all(code in tf.pages[0].tags for code in required):
                        return False, 'DNG 缺少版本、相机型号或色彩元数据'
                h, w = int(s.shape[0]), int(s.shape[1])
                bits = int(s.dtype.itemsize * 8) if s.dtype else 0
                # 数据区完整性：所有图像序列（含 DNG 的 SubIFD）里声明的
                # 最后一字节都必须真实落盘。走 series.pages——pg.subifds 在
                # 部分 tifffile 版本返回的是 IFD 偏移列表而非页对象，不可靠。
                for sr in tf.series:
                    for pg in sr.pages:
                        end = max((o + b for o, b in zip(pg.dataoffsets or (),
                                                         pg.databytecounts or ())),
                                  default=0)
                        if end > fsize:
                            return False, (f"文件截断：数据区需要 {end} 字节，"
                                           f"实际只有 {fsize} 字节（写入中断或传输不完整）")
    except OSError as exc:
        return False, f"读取失败：{exc}"
    except Exception as exc:                              # noqa: BLE001
        return False, f"解析失败：{type(exc).__name__}: {exc}"
    return True, {"width": w, "height": h, "bits": bits,
                  "bytes": path.stat().st_size}


def _output_base(output_path):
    """输出路径去掉扩展名（成品文件名前缀）。

    用 Path.with_suffix 而非 rsplit('.', 1)：目录名里带点时 rsplit 会切错
    （'D:\\照片.v2\\result' 会被切成 'D:\\照片'，输出全跑偏）。"""
    return str(Path(output_path).with_suffix(''))


# ===== Linear DNG 母版输出（LR 可调 Kelvin 色温）=====
# 设计见 docs/superpowers/specs/2026-10-16-linear-dng-design.md

RAW_EXTS = ('.arw', '.cr2', '.cr3', '.nef', '.orf', '.raf', '.dng', '.rw2')


def neutral_from_cam_mul(cam_mul):
    """rawpy camera_whitebalance(R,G,B,G2) -> AsShotNeutral（取倒数）

    仅作末级兜底：假设数据未烙任何 WB（纯相机原生域）才成立；本管线数据烙有
    daylight 乘数，精确值应走 as_shot_neutral_from_metadata / 实测比值。
    """
    m = [float(v) for v in list(cam_mul)[:3]]
    if len(m) < 3 or min(m) <= 0:
        return None
    return [1.0 / v for v in m]


def _undo_daylight_bake(rgb, day):
    """把 libraw 烙进去的 daylight 白平衡除回去，得到相机原生域。

    必须是 **1/day**，不能是 max(day)/day：两者只差一个全局常数 max(day)，
    色比不变，但后者会把整幅数据放大 max(day) 倍（G100 是 2.3x）。那样写出的
    DNG 比原始 RAW 亮一倍多，LR 里高光成片裁切、颜色跑偏（2026-11-11 夜景组
    实测：同渲染器下 R/G 1.15 但整体亮度是原片的 2.3 倍，看着发紫）。
    """
    day = np.asarray(day, np.float32)
    if day.shape != (3,) or not np.isfinite(day).all() or day.min() <= 0:
        return rgb
    return rgb / day


def read_raw_camera_linear(raw_path, half_size=False, use_camera_wb=False):
    """线性相机原生 RGB 解码（ColorSpace.raw、gamma=1，供 Linear DNG 融合）

    use_camera_wb=False（融合数据域）时 libraw 会把 daylight 乘数烙进数据——
    除回去得到相机原生域（undo = max(day)/day，仅 nocam 分支）：DNG 母版存
    原生域，AsShotNeutral=1/cam_mul 才落在 LR 色温滑块中段（烙 daylight 时
    标签被顶到 2250K、贴近滑块下限）。undo 与 libraw 实际烙入量在 B 通道有
    ~4% 级偏差，由 AsShotNeutral 的实测链路（measure_as_shot_neutral）吸收。
    """
    import rawpy
    raw = rawpy.imread(str(raw_path))
    try:
        rgb = raw.postprocess(
            demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD,
            half_size=half_size,
            use_camera_wb=use_camera_wb,
            use_auto_wb=False,
            output_bps=16,
            output_color=rawpy.ColorSpace.raw,
            no_auto_bright=True,
            gamma=(1, 1),
        )
        rgb = rgb.astype(np.float32) / 65535.0
        if not use_camera_wb:
            day = np.asarray(raw.daylight_whitebalance[:3], np.float32)
            rgb = _undo_daylight_bake(rgb, day)
            rgb = np.clip(rgb, 0.0, 1.0)
        return rgb
    finally:
        raw.close()


def measure_as_shot_neutral(ref_path):
    """实测 AsShotNeutral：同帧两种 WB 解码的通道中位数比值（nocam/cam）

    nocam 分支已除回 daylight 烙印（原生域），其灰色 ∝ 1/cam_mul，
    故 AsShotNeutral = median(nocam)/median(cam) ≈ 1/cam_mul（Kelvin 落中段）。
    **注意是 nocam 在分子**：此前写成 cam/nocam 导致标签整组取倒，LR 渲染
    强偏黄、色温滑块被顶到极端（2026-10-16 实测）。
    连 libraw 内部归一化细节一起消掉；异常返回 None（回退 1/cam_mul 换算）。
    """
    try:
        nocam = read_raw_camera_linear(ref_path, half_size=True, use_camera_wb=False)
        cam = read_raw_camera_linear(ref_path, half_size=True, use_camera_wb=True)
        mn = np.median(nocam.reshape(-1, 3), axis=0)
        mc = np.median(cam.reshape(-1, 3), axis=0)
        ratio = mn / np.maximum(mc, 1e-6)
        if not np.isfinite(ratio).all() or ratio[1] <= 0:
            return None
        ratio = ratio / ratio[1]   # Adobe 惯例 G=1（量纲只取比值，LR 内部亦归一）
        return [float(np.clip(v, 0.25, 4.0)) for v in ratio]
    except Exception:
        return None


def extract_dng_metadata(raw_path):
    """从 RAW 提取 DNG 色彩元数据（XYZ→相机矩阵 + 机型）；非 RAW 或异常返回 None"""
    try:
        import rawpy
        with rawpy.imread(str(raw_path)) as raw:
            m = np.array(raw.rgb_xyz_matrix, dtype=np.float64)[:3, :3]
            if m.shape != (3, 3) or not np.isfinite(m).all() or abs(np.linalg.det(m)) < 1e-6:
                return None
        # 机型从 EXIF 读（rawpy 0.27 的 other 结构不含 make/model）
        import exifread
        with open(str(raw_path), 'rb') as f:
            tags = exifread.process_file(f, details=False, stop_tag='Image Model')
        model = str(tags.get('Image Model', '')).strip()
        if not model:
            return None
        return {'matrix': m.tolist(), 'model': model}
    except Exception:
        return None


def derive_camera_to_srgb(ref_path):
    """实测「相机原生RGB(nocam域) -> 线性sRGB(含as-shot WB)」的仿射变换 (A, b)

    同一帧解码两次（ColorSpace.raw 不带 WB / sRGB 带 WB，同 gamma=1），对中亮度
    非饱和像素做带截距的最小二乘回归。libraw 的真实变换与理论公式
    （inv(cam_xyz)@标准sRGB矩阵）不一致（理论路线强洋红偏色），且两种解码
    的黑电平处理不同导致存在截距——仿射回归把矩阵约定与偏移全部吸收。
    返回 (A, b)：linear_srgb ≈ nocam @ A.T + b。异常返回 None。
    """
    try:
        import rawpy
        with rawpy.imread(str(ref_path)) as raw:
            kw = dict(use_auto_wb=False, half_size=True,
                      output_bps=16, no_auto_bright=True, gamma=(1, 1))
            N = raw.postprocess(use_camera_wb=False, output_color=rawpy.ColorSpace.raw,
                                **kw).astype(np.float64) / 65535.0
            # nocam 分支与 read_raw_camera_linear 一致：除回 daylight 烙印（原生域），
            # 否则回归出的仿射与融合数据（已 undo）不匹配
            day = np.asarray(raw.daylight_whitebalance[:3], np.float64)
            if day.shape == (3,) and np.isfinite(day).all() and day.min() > 0:
                N = np.clip(N * (day.max() / day), 0.0, 1.0)
            L = raw.postprocess(use_camera_wb=True, output_color=rawpy.ColorSpace.sRGB,
                                **kw).astype(np.float64) / 65535.0
        n, l = N.reshape(-1, 3), L.reshape(-1, 3)
        lum = l.mean(axis=1)
        mask = (lum > np.percentile(lum, 25)) & (lum < 0.98) & (n.max(axis=1) < 0.98)
        X = np.hstack([n[mask], np.ones((int(mask.sum()), 1))])
        coef, *_ = np.linalg.lstsq(X, l[mask], rcond=None)
        A, b = coef[:3].T, coef[3]
        if not (np.isfinite(A).all() and np.isfinite(b).all()):
            return None
        return A, b
    except Exception:
        return None


def _available_memory_bytes():
    """查询系统当前可用物理内存；查询失败时由调用方保守分配。"""
    try:
        if os.name == 'nt':
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong) for name in
                    ('total', 'available', 'page_total', 'page_available',
                     'virtual_total', 'virtual_available', 'extended')]

            state = MemoryStatus()
            state.length = ctypes.sizeof(state)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
                return int(state.available)
        else:
            return int(os.sysconf('SC_AVPHYS_PAGES') * os.sysconf('SC_PAGE_SIZE'))
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _frame_cache_bytes(width, height, frames, channels=3):
    """重建期同时缓存全部帧的占用：三通道 uint16 约 274MB/45MP，拜耳单通道约 91MB/45MP。"""
    return int(width) * int(height) * int(channels) * 2 * max(0, int(frames))


def _frame_cache_note(width, height, frames, available_bytes, channels=3):
    """缓存远超当前可用内存时给出可操作提示。

    只提醒，不减少帧数、不改母版尺寸、不阻止输出——用户明确要求这三项
    不能因为体积或性能被自动改动。available_bytes=None（查询不到）不出提示。
    """
    if available_bytes is None:
        return None
    need = _frame_cache_bytes(width, height, frames, channels=channels)
    if need <= available_bytes * 0.5:
        return None
    gib = 1024 ** 3
    head = (f'{frames} 帧全尺寸缓存约 {need / gib:.1f} GB，'
            f'当前可用 {available_bytes / gib:.1f} GB')
    if need > available_bytes:
        return ('  警告：' + head
                + '，可能内存不足；请减少帧数或改用性能档，不会自动改你的设置。')
    return ('  注意：' + head
            + '，同时运行其他程序会更慢；可按需减少帧数或改用性能档，不会自动改你的设置。')


def _memory_shortage(cached, total):
    """读帧缓存中途失败的可操作错误，不让 MemoryError 变成空泛的读帧失败。"""
    return RuntimeError(
        f'内存不足：缓存中断（已缓存 {cached}/{total} 帧）。'
        '请减少帧数、改用性能档或关闭其他程序；输出尺寸不会被自动改动')


def _worker_count(threads, *, jobs=None, bytes_per_worker=128 * 1024**2,
                  available_bytes=None):
    """按请求、逻辑处理器、任务数和剩余内存确定并行量，留出四成内存余量。"""
    cpu = os.cpu_count() or 4
    requested = int(threads or 0)
    if requested < 0:
        raise ValueError('并行数不能为负数（0 表示自动）')
    n = min(requested or cpu, cpu, jobs if jobs is not None else cpu)
    available = _available_memory_bytes() if available_bytes is None else available_bytes
    memory_limit = (int(available * 0.6) // max(1, bytes_per_worker)
                    if available is not None else 8)
    return max(1, min(n, memory_limit))


def _bounded_map(executor, function, items, limit):
    """限制在途任务数；按提交顺序收结果，避免大量分块结果积压内存。"""
    source = iter(items)
    pending = deque()
    for _ in range(limit):
        item = next(source, None)
        if item is None:
            break
        pending.append(executor.submit(function, item))
    while pending:
        yield pending.popleft().result()
        item = next(source, None)
        if item is not None:
            pending.append(executor.submit(function, item))


def rl_deconvolve_u16(arr_u16, iterations=12, sigma=1.0, tile=1024, halo=48, workers=0):
    """Richardson-Lucy 反卷积（高斯 PSF），分块流式，uint16 进出

    JPG/预览的可选锐化：反卷积恢复单帧共有的光学+手持模糊（对齐/选帧都无法
    修复的分量），锐度可到 SRHQ v2.5 水平。母版 DNG 保持线性原样——锐化是
    渲染观感，不进 raw 数据。分块+halo：97MP 全幅三次浮点副本会吃 4GB+，
    流式后峰值 <300MB；halo 远大于 3σ，核心区无边界伪迹。
    迭代间串行（12 轮依赖上一轮），迭代内的块互相独立——多线程并行。
    """
    obs = arr_u16.astype(np.float32) / 65535.0
    est = obs.copy()
    h, w = est.shape[:2]
    eps = 1e-4
    blocks = [(y0, x0) for y0 in range(0, h, tile) for x0 in range(0, w, tile)]
    block_pixels = min(h, tile + 2 * halo) * min(w, tile + 2 * halo)
    nw = _worker_count(workers, jobs=len(blocks), bytes_per_worker=block_pixels * 3 * 4 * 8)
    print(f"  锐化并行: 请求 {workers or '自动'}，实际 {nw}（按任务数及可用内存分配）")
    cv_prev = cv2.getNumThreads()
    cv2.setNumThreads(1)       # 块内不叠线程；请求 1 时也不能暗中使用全部核心
    try:
        # 各轮有数据依赖，但同一线程池可复用；数组不含循环引用，无需逐轮全量 GC。
        with (ThreadPoolExecutor(max_workers=nw) if nw > 1 else nullcontext()) as ex:
            for step in range(iterations):
                prev = est
                est = np.empty_like(est)

                def rl_block(y0, x0):
                    y1, x1 = min(y0 + tile, h), min(x0 + tile, w)
                    ya, yb = max(0, y0 - halo), min(h, y1 + halo)
                    xa, xb = max(0, x0 - halo), min(w, x1 + halo)
                    e = prev[ya:yb, xa:xb]
                    o = obs[ya:yb, xa:xb]
                    dist = cv2.GaussianBlur(e, (0, 0), sigma)
                    # 复用卷积结果作比例缓冲，避免每块每轮分配三份浮点临时数组。
                    np.maximum(dist, eps, out=dist)
                    np.divide(o, dist, out=dist)
                    np.minimum(dist, 4.0, out=dist)  # 上限仍为 4，不改变暗部噪声约束
                    corr = cv2.GaussianBlur(dist, (0, 0), sigma)
                    block = (e[y0-ya:y1-ya, x0-xa:x1-xa]
                             * corr[y0-ya:y1-ya, x0-xa:x1-xa])
                    np.clip(block, 0.0, 1.0, out=block)
                    return y0, x0, block

                if nw > 1:
                    for y0, x0, blk in _bounded_map(ex, lambda b: rl_block(b[0], b[1]), blocks, nw):
                        est[y0:y0 + min(tile, h - y0), x0:x0 + min(tile, w - x0)] = blk
                else:
                    for y0, x0 in blocks:
                        _, _, blk = rl_block(y0, x0)
                        est[y0:y0 + min(tile, h - y0), x0:x0 + min(tile, w - x0)] = blk
                del prev
                print(f"\r  锐化: {step + 1}/{iterations} 轮", end='', flush=True)
    finally:
        cv2.setNumThreads(cv_prev)
    print()
    return (est * 65535.0 + 0.5).astype(np.uint16)


def _chroma_denoise(rgb, shift=1):
    """色度降噪：色差通道降采样+轻微模糊后还原。

    多帧平均后残余噪点以色彩噪斑为主（亮度颗粒观感可接受）——色度带宽本来就低，
    降采样处理几乎无成本、不伤亮度结构。
    """
    rgb = rgb.astype(np.float32)
    y = rgb.mean(axis=2)
    cb = rgb[:, :, 2] - y
    cr = rgb[:, :, 0] - y
    f = 2 ** shift
    h, w = y.shape
    hs, ws = max(h // f, 1), max(w // f, 1)
    cb_s = cv2.GaussianBlur(cv2.resize(cb, (ws, hs), interpolation=cv2.INTER_AREA), (0, 0), 1.0)
    cr_s = cv2.GaussianBlur(cv2.resize(cr, (ws, hs), interpolation=cv2.INTER_AREA), (0, 0), 1.0)
    cb = cv2.resize(cb_s, (w, h), interpolation=cv2.INTER_LINEAR)
    cr = cv2.resize(cr_s, (w, h), interpolation=cv2.INTER_LINEAR)
    out = np.empty_like(rgb)
    out[:, :, 0] = y + cr
    out[:, :, 1] = y
    out[:, :, 2] = y + cb
    np.clip(out, 0, 1, out=out)
    # 双线性上采样在色度边缘会过冲，把极亮像素顶出原值 → 高光被推到 255
    # （2026-10-26 消融实测：软肩后本不该有 255，树冠裁切仍 5% 顶格全来自这里）。
    # 收回到本像素原最大值以内——去色度噪不需要越过原极值。
    np.minimum(out, rgb.max(axis=2)[..., None], out=out)
    return out


def _stretch_soft_shoulder(img, lo, hi, t=0.88, w=0.30):
    """亮度拉伸 + 高光软肩：黑点硬切、白点以上 tanh 压缩（保序、渐近 1）

    P99.5 硬切白点会把白点以上的层次齐刷刷变成 255（2026-10-26 视觉复检
    G100 ISO6400 夜景对比图：斑马线条纹核心、灯下树冠死白，光晕渐变带
    环状色阶断层；同一位置单帧有层次、合成 JPG 没有——是渲染丢的不是
    数据曝的）。

    w 是肩部宽度：tanh 渐近段若只占 (1-t)=0.12，路灯夜景里高出白点 26% 的
    光晕（实测 0.2% 像素）会被压进 8bit 最顶上 2-3 个档位，出来就是等高线
    条带；w=0.30 把这段摊到 10+ 个档位（白点以上略暗一点，换来层次）。
    """
    out = (np.asarray(img, np.float64) - lo) / (hi - lo + 1e-8)
    np.maximum(out, 0.0, out=out)
    over = out > t
    if over.any():
        out[over] = t + (1.0 - t) * np.tanh((out[over] - t) / w)
    return out


_XYZ_TO_SRGB = np.array([[3.2406, -1.5372, -0.4986],
                         [-0.9689, 1.8758, 0.0415],
                         [0.0557, -0.2040, 1.0570]], np.float64)

_BRADFORD = np.array([[0.8951, 0.2664, -0.1614],
                      [-0.7502, 1.7135, 0.0367],
                      [0.0389, -0.0685, 1.0296]], np.float64)
_BRADFORD_INV = np.linalg.inv(_BRADFORD)


def dng_camera_to_srgb(color_matrix, as_shot_neutral):
    """按写进 DNG 的标签推 camera->线性sRGB 变换（Bradford 白点适应），与 Lightroom 同口径。

    Adobe DNG 规范中 ColorMatrix1 将 XYZ 映射到未乘白平衡的相机原生 RGB，
    故 inv(ColorMatrix1) @ as_shot_neutral 即现场光源在 XYZ 空间下的白点，
    经 Bradford 锥体空间适应到 sRGB D65 白点后，严格满足 A @ as_shot_neutral == [1, 1, 1]。
    """
    m = np.asarray(color_matrix, np.float64)
    n = np.asarray(as_shot_neutral, np.float64).reshape(3)
    if m.shape != (3, 3) or not np.isfinite(m).all() or n.min() <= 0:
        return None
    try:
        m_inv = np.linalg.inv(m)
        xyz_scene = m_inv @ n
        xyz_d65 = np.linalg.inv(_XYZ_TO_SRGB) @ np.ones(3, np.float64)
        cone_scene = _BRADFORD @ xyz_scene
        cone_d65 = _BRADFORD @ xyz_d65
        if np.any(np.abs(cone_scene) < 1e-8):
            return None
        adapt = _BRADFORD_INV @ np.diag(cone_d65 / cone_scene) @ _BRADFORD
        A = _XYZ_TO_SRGB @ adapt @ m_inv
    except np.linalg.LinAlgError:
        return None
    return A, np.zeros(3, np.float64)


def _camera_look_preview(ref_path, out_w, out_h, geometry_crop=None, max_side=4096):
    """内嵌预览用相机口径渲染：rawpy 相机白平衡 + sRGB，裁成与成品同构图。

    返回 uint8 RGB（长边 ≤ max_side），失败返回 None（调用方退回旧口径）。
    """
    try:
        import rawpy
        with rawpy.imread(str(ref_path)) as raw:
            rgb = raw.postprocess(use_camera_wb=True, no_auto_bright=True,
                                  output_bps=8, gamma=(2.2, 4.5),
                                  output_color=rawpy.ColorSpace.sRGB)
    except Exception:                                  # noqa: BLE001
        return None
    try:
        if geometry_crop:
            x0, y0, cw, ch = [int(v) for v in geometry_crop]
            h, w = rgb.shape[:2]
            x0, y0 = max(0, x0), max(0, y0)
            cw, ch = min(cw, w - x0), min(ch, h - y0)
            if cw > 8 and ch > 8:
                rgb = rgb[y0:y0 + ch, x0:x0 + cw]
        h, w = rgb.shape[:2]
        if max(h, w) > max_side:
            s = max_side / max(h, w)
            rgb = cv2.resize(rgb, (max(1, round(w * s)), max(1, round(h * s))),
                             interpolation=cv2.INTER_AREA)
        return np.ascontiguousarray(rgb)
    except Exception:                                  # noqa: BLE001
        return None


def render_srgb_preview(linear_nocam, cam_to_srgb, stretch=True):
    """融合后的 nocam 域线性数据 -> 线性sRGB（实测仿射）-> 2.2 幂 ->（可选）逐通道拉伸

    stretch=True（默认）：sRGB TIF 管线观感口径（gamma 2.2 + 0.5-99.9 拉伸
    + 高光软肩），独立 JPG 预览用，暗场提亮。
    stretch=False：LR 默认渲染口径（只 gamma 不拉伸）——DNG 内嵌预览用。
    Windows 图片看的是内嵌预览，拉伸版会和 LR 的 raw 渲染明显不一致（实测）。
    cam_to_srgb 为 derive_camera_to_srgb 返回的 (A, b)。

    末尾两步修复（均为预览观感，不影响 DNG 数据）：
    - 高光去色：通道裁剪差异会让过曝区偏紫/偏粉（LR 有高光修复所以正常），
      按最大通道向中性白收敛，亮度保留、色度归零
    - 色度降噪：压掉色彩噪斑
    拉伸段的高光一律走 _stretch_soft_shoulder 软肩，不再硬切白点。
    """
    A, b = cam_to_srgb
    srgb = np.clip(linear_nocam.astype(np.float64) @ np.asarray(A, np.float64).T
                   + np.asarray(b, np.float64), 0, 1)
    out = np.power(srgb, 1.0 / 2.2)
    if stretch:
        # 亮度单增益拉伸：从亮度百分位算统一 offset+gain，三通道共用。
        # 不能逐通道拉伸——各通道直方图不同，会掰歪色度（实测近距组白墙发绿）
        luma = out[:, :, 0] * 0.2126 + out[:, :, 1] * 0.7152 + out[:, :, 2] * 0.0722
        med = float(np.median(luma))
        # 白点取 P99.9（原 P99.5）：高对比夜景里 P99.5 会落在光晕内部，
        # 白点以上 0.2% 像素高出 26%，再宽的软肩也压不进 8bit——2026-10-26
        # 与 LR 导出消融实测：P99.5→P99.9 把死白比例 3.1%→0.2%（LR 自身 1.4%）
        hi = float(np.percentile(luma, 99.9))
        if hi > 0 and med < 0.02 * hi:
            # 黑主导画面（月亮/行星/星空/深空）：99% 像素是黑天空。全帧 0.5/99.5
            # 定标会把白点落在天空上（P99.5 仍是天空），主体被拉顶成白饼
            # ——2026-10-17 月亮实测 DNG 里盘面 0.49，JPG 里 80% 像素 ≥250。
            # 正确做法：黑点保持 0（天空不许抬灰度），按"主体中位"曝光，
            # 0.9 以上走软肩，既不过曝也不把天空拉灰。
            subj = luma[luma > 0.25 * hi]
            if subj.size > max(256, int(0.0005 * luma.size)):
                m = float(np.median(subj))
                out = np.clip(out * (0.62 / max(m, 1e-6)), 0, 1)
                t = 0.90
                over = out > t
                if over.any():
                    out[over] = t + (1.0 - t) * np.tanh((out[over] - t) / (1.0 - t))
                print(f"  预览: 黑主导画面，按主体中位定标（中位 {m:.3f}→0.62，"
                      f"天空不抬）")
            else:
                out = _stretch_soft_shoulder(out, 0.0, hi)
        else:
            lo = float(np.percentile(luma, 0.5))
            # 有真实亮部内容的场景，白点还要看向内容最大值：只锚 P99.9 会让
            # 0.1% 的亮部（路灯/光晕）整体骑在 237-253，比 LR 的 200-240 过曝
            # 一档（2026-10-26 与 LR 导出对照实测，用户判定"还是过曝"）。
            # 上浮到 0.97×最大值，让内容顶部落到 ~240 以下；封顶 1.3×P99.9
            # 防止"暗场景里一盏小灯"把白点拉太高、整图压黑。
            # 只作用于普通场景分支：黑主导分支（月亮/星空）锚 lmax 会让
            # 单个星点把整幅压黑，保持原口径。
            if hi > 0:
                hi = max(hi, min(0.97 * float(luma.max()), 1.3 * hi))
            # 大面积亮部（白天天空/白墙）：P99.5 会落在亮部内部，直接按它定白点
            # 会把亮部顶成纯白（2026-10-18 实测：24mm 白天组天空 73% 像素 ≥250，
            # 而 DNG 里天空峰值只有 0.90）。判据不是"亮部多"而是"顶部是个平台"：
            # hi 与 P90 几乎重合（差 <0.05）说明有 10% 以上的像素挤在白点附近，
            # 这时把白点抬高 25% 留出层次；夜拍/室内/普通风景 hi-P90 都在 0.1 以上，
            # 行为完全不变。
            p90 = float(np.percentile(luma, 90))
            bright = float((luma > 0.85 * hi).mean()) if hi > 0 else 0.0
            if bright > 0.10 and (hi - p90) < 0.05:
                hi += 0.25 * (hi - lo)
                print(f"  预览: 亮部平台（占 {bright:.0%}，hi-P90={hi - p90:.3f}），"
                      f"白点留余量（hi={hi:.3f}）")
            out = _stretch_soft_shoulder(out, lo, hi)
    out = _chroma_denoise(out.astype(np.float32))
    # 高光去色：0.95（伽马后）起向中性白平滑收敛。起点低会把钠灯等有色高光
    # 洗成中性白（2026-10-26 视觉复检：合成格白线偏白、单帧保持橙黄）；
    # 通道裁剪型偏紫/粉的像素在拉伸后本就 ≥1.0，0.95 起仍能全量收敛
    mx = out.max(axis=2)
    k = np.clip((mx - 0.95) / (1.0 - 0.95), 0.0, 1.0)
    k = k * k * (3.0 - 2.0 * k)
    if k.any():
        out = out * (1.0 - k[..., None]) + mx[..., None] * k[..., None]
    return (out * 255 + 0.5).astype(np.uint8)


@lru_cache(maxsize=1)
def _lossless_jpeg_supported():
    """确认本机编码器支持三通道 16 位无损，而不只支持普通 8 位 JPG。"""
    try:
        import imagecodecs
        probe = np.array([0, 1, 65535, 32768, 127, 1024] * 2, np.uint16).reshape(2, 2, 3)
        encoded = imagecodecs.jpeg_encode(probe, lossless=True, bitspersample=16,
                                          outcolorspace='RGB')
        return np.array_equal(imagecodecs.jpeg_decode(encoded), probe)
    except (ImportError, AttributeError, TypeError, ValueError, RuntimeError, OSError):
        return False


def write_linear_dng(path, arr_u16, color_matrix, as_shot_neutral, camera_model,
                     exiftool, preview_rgb=None, orig_raw_name=None,
                     compression='jpeg_lossless', compressionargs=None,
                     dng_version='1.4.0.0', preview_max_side=4096,
                     preview_compression=None, workers=1):
    """写 Linear DNG：Adobe 结构（IFD0 预览 + SubIFD LinearRaw 512 瓦片），ExifTool 补标签

    LR/ACR 打开后即为 raw：Kelvin 色温、相机配置文件、镜头矫正全部可用。
    结构必须遵 Adobe 惯例：raw 在 SubIFD（NewSubfileType=0）、IFD0 放 RGB 预览
    （NewSubfileType=1）、raw 数据 512 瓦片分块——单 IFD 裸结构（raw 直接在 IFD0、
    单条巨 strip）Lightroom 一律拒收（实测同标签集下 Adobe 结构可导入、单 IFD 被拒）。

    compression：默认 jpeg_lossless=传统 JPEG 无损、保留全部 16 位；None=无压缩；
    'jpegxl_dng'=DNG 1.7 的 JPEG XL
    （默认无损；compressionargs={'lossless': False, 'distance': 0.5} 为有损，
    体积可到无压缩的 1/20，LR 13+/ACR 16+ 支持）。
    Adobe Deflate 对 LinearRaw 会被 LR 拒收，不要用。

    exiftool 写 DNG 标签的坑（exiftool 13.59 实测）：
    - BlackLevel/WhiteLevel/DefaultCrop*/ActiveArea 等 raw 几何标签被路由到 SubIFD
      组且要求特定值数量（BlackLevel 4 值、WhiteLevel 按通道数），不符即静默丢弃；
      其缺省值恰为本管线数据（黑 0/白满/无裁剪），故干脆不写。
    - 数值枚举必须用 `TAG#=` 语法：`-Orientation=1` 经 print 转换会写成 3；
      全局 `-n` 则会连累 `-CalibrationIlluminant1=D65`（解析成 0xD65=3429）和
      `-DNGVersion=1.4.0.0`（解析失败整条丢弃）。
    preview_rgb 为 sRGB u8（RGB 序），超宽自动缩到 preview_max_side（默认 4096）；
    preview_compression=None（默认，预览无压缩——Windows 资源管理器/照片应用
    最稳，2026-10-26 实测 JPEG 压缩预览在 Raw Image Extension 下渲染成条形）
    或 'jpeg'（体积小 ~30MB→3MB，兼容性自负）。None 时退化为对 raw
    直接 gamma（仅供无预览管线的兜底）。orig_raw_name 写入 OriginalRawFileName。
    """
    import subprocess
    import uuid
    path = Path(path)

    def _ver(v):
        try:
            return tuple(int(x) for x in str(v).split('.'))
        except ValueError:
            return (1, 4)

    if compression == 'jpegxl_dng' and _ver(dng_version) > (1, 4):
        # 反直觉但实测如此（2026-11-11，Windows 11 + Raw Image Extension）：
        # JXL 压缩配 DNGVersion 1.7 会被微软的 Raw 扩展拒（"不支持该格式或文件
        # 已损坏"），而 1.4 + JXL 反而能正常显示。严格说 1.4 里没有 JXL 这个
        # 压缩方式，但微软的实现只认版本号、不校验组合，LR 两边都吃。
        # 所以这里往 1.4 拉，别“修正”成 1.7——那样资源管理器/照片会报错。
        dng_version = '1.4.0.0'

    lossless_jpeg = compression == 'jpeg_lossless'
    if lossless_jpeg:
        if _lossless_jpeg_supported():
            compression = 'jpeg'
            compressionargs = {'lossless': True, 'bitspersample': 16, 'outcolorspace': 'RGB'}
        else:
            print('  [体积提示] 缺少16位无损JPEG编码能力，回退无压缩DNG；安装/更新 imagecodecs 可减小母版')
            compression, compressionargs, lossless_jpeg = None, None, False
    h, w = arr_u16.shape[:2]
    if preview_rgb is None:
        prev = (np.clip(arr_u16.astype(np.float32) / 65535.0, 0, 1) ** (1 / 2.2)
                * 255 + 0.5).astype(np.uint8)
    else:
        prev = np.ascontiguousarray(preview_rgb)
        if prev.shape[1] > preview_max_side:
            ph = max(1, round(prev.shape[0] * preview_max_side / prev.shape[1]))
            prev = cv2.resize(prev, (preview_max_side, ph), interpolation=cv2.INTER_AREA)
    tile = min(512, -(-max(w, h) // 16) * 16)  # 瓦片须为 16 的倍数且小于图时取整图
    prev_comp = None if preview_compression is None else 'jpeg'
    prev_args = None if preview_compression is None else {
        'level': 88, 'outcolorspace': 'rgb'}   # JPEG 必须保持 photometric=2（Adobe 惯例）
    # 原子落盘：tifffile 写 .part 临时文件 → exiftool 对临时文件补标签 →
    # 全部成功才替换成成品名。中断不会留下顶着成品名的半截 DNG
    #（断点恢复据此才敢相信登记表）。exiftool 必须在替换前跑：它要改文件内容。
    tmp = path.with_name(path.stem + '.part' + path.suffix)
    try:
        with tifffile.TiffWriter(str(tmp)) as tw:
            tw.write(prev, photometric=2, compression=prev_comp,
                     compressionargs=prev_args,
                     planarconfig='CONTIG', subfiletype=1, subifds=1,
                     resolution=(72, 72))
            # 先按三颜色通道写像素，再由 ExifTool 设置 LinearRaw。
            # tifffile 2026.6 起把 LinearRaw 默认视为单通道，即使 CONTIG
            # 仍会把 G/B 标为两个 ExtraSamples，导致 Lightroom 拒收。
            # RGB 写法兼容新旧 tifffile，避免依赖新版独有的 extrasamples=False。
            tw.write(arr_u16, photometric=2, compression=compression,
                     compressionargs=compressionargs,
                     subsampling=((1, 1) if lossless_jpeg else None),
                     maxworkers=max(1, int(workers or 1)),
                     planarconfig='CONTIG', subfiletype=0, tile=(tile, tile))
        m = ' '.join(f'{float(v):.6g}' for v in np.asarray(color_matrix).ravel())
        n = ' '.join(f'{float(v):.6g}' for v in as_shot_neutral)
        cmd = [f'-DNGVersion={dng_version}',
               '-SubIFD:PhotometricInterpretation#=34892',
               f'-DNGBackwardVersion={dng_version}',
               f'-UniqueCameraModel={camera_model}',
               f'-ColorMatrix1={m}',
               '-CalibrationIlluminant1=D65',
               f'-AsShotNeutral={n}',
               '-BaselineExposure=0', '-BaselineNoise=0', '-BaselineSharpness=0',
               f'-RawDataUniqueID={uuid.uuid4().hex}',
               '-IFD0:Orientation#=1',
               '-overwrite_original', '-q', str(tmp)]
        if orig_raw_name:
            cmd.insert(len(cmd) - 2, f'-OriginalRawFileName={orig_raw_name}')
        ok = run_exiftool(exiftool, cmd).returncode == 0
        if ok:
            tmp.replace(path)
        else:
            tmp.unlink(missing_ok=True)
        return ok
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def find_input_files(folder_path):
    """查找输入文件（RAW + JPG/PNG/TIFF）"""
    folder = Path(folder_path)
    files = []
    for ext in ('.arw', '.cr2', '.cr3', '.nef', '.orf', '.raf', '.dng', '.rw2',
                '.jpg', '.jpeg', '.png', '.tif', '.tiff'):
        files.extend(folder.glob(f"*{ext}"))
        files.extend(folder.glob(f"*{ext.upper()}"))
    from sr_suggest import generated_output_paths, is_generated_output
    generated = generated_output_paths(folder)
    files = sorted(p for p in set(files) if not is_generated_output(p, generated))
    if not files:
        raise FileNotFoundError(f"在 {folder_path} 中没有找到图片文件")
    return files


# 单帧锐度门控（糊片剔除）：得分 < 组内最佳×RATIO 判为糊片。
# 绝对比例而非中位数相对——过半糊片时中位数会被抬高，相对门限全体豁免。
SHARP_GATE_RATIO = 0.35
# 剔除后至少保留的帧数；候选不足此数或剔除后不足此数时不启用门控，
# 保底交给重建期的运动/模糊 RMS 门限（中位数锚定至少 4 帧才稳，留余量）。
SHARP_GATE_MIN_KEEP = 6


def select_best_frames(raw_files, shifts, ref_idx, max_frames=16, max_shift=150.0,
                       sharp=None, sharp_gate=True, phase_period=1.0):
    """选择最佳帧

    sharp（各帧 sharpness_score 得分，与 raw_files 同序）给出且 sharp_gate=True
    时，先做单帧锐度门控剔除糊片，再做位移过滤与亚像素均匀选帧。

    返回 (selected_indices, files, shifts, ref_idx)。**selected_indices 相对
    传入的原始列表**：锐度门控剔除中间若干帧后，筛选清单的下标与原清单错位，
    返回原下标才能让调用方把逐帧统计量（如锐度分）正确映射到筛选后的清单
    （此前返回筛选后下标，映射会取错帧的分数）；files/shifts/ref_idx 相对
    筛选后的清单（ref_idx 为参考帧在返回 files 中的下标）。
    """
    n = len(raw_files)
    origin = list(range(n))   # 当前清单各帧在原始输入中的下标（供返回值反查）

    # 锐度门控（最先执行：糊帧的相位相关位移本来就不可信）
    if sharp_gate and sharp is not None and n > SHARP_GATE_MIN_KEEP:
        best = max(sharp)
        limit = best * SHARP_GATE_RATIO
        blurry = [i for i in range(n) if i != ref_idx and sharp[i] < limit]
        if blurry and n - len(blurry) >= SHARP_GATE_MIN_KEEP:
            for i in blurry:
                print(f"  [剔除] {raw_files[i].name}: 锐度 {sharp[i]:.3f} < 门限 {limit:.3f}"
                      f"（组内最佳 {best:.3f}×{SHARP_GATE_RATIO}），单帧糊片")
            bset = set(blurry)
            order = [i for i in range(n) if i not in bset]
            raw_files = [raw_files[i] for i in order]
            shifts = [shifts[i] for i in order]
            sharp = [sharp[i] for i in order]
            origin = [origin[i] for i in order]
            ref_idx = order.index(ref_idx)
            n = len(raw_files)

    # 过滤位移太大的帧
    candidates = []
    for i in range(n):
        dx, dy = shifts[i]
        dist = (dx**2 + dy**2)**0.5
        if dist <= max_shift or i == ref_idx:
            candidates.append(i)
        else:
            print(f"  过滤（位移{dist:.1f}px）: {raw_files[i].name}")

    if len(candidates) < 2:
        print(f"  警告: 过滤后只剩{len(candidates)}帧，放宽阈值")
        candidates = list(range(n))

    # 从候选中选相位分布最均匀的（拜耳直融取 phase_period=2.0 同步覆盖 2x2 色彩晶胞与亚像素）
    if len(candidates) <= max_frames:
        selected_indices = sorted(candidates)
    else:
        period = float(phase_period) if phase_period and phase_period > 0 else 1.0
        phase_arr = np.mod(np.asarray(shifts, dtype=np.float64), period)
        selected = [ref_idx]
        while len(selected) < max_frames:
            best_idx = -1
            best_min_dist = -1
            for i in candidates:
                if i in selected:
                    continue
                min_dist = min(
                    np.linalg.norm(np.minimum(np.abs(phase_arr[i] - phase_arr[j]),
                                              period - np.abs(phase_arr[i] - phase_arr[j])))
                    for j in selected
                )
                if min_dist > best_min_dist:
                    best_min_dist = min_dist
                    best_idx = i
            if best_idx >= 0:
                selected.append(best_idx)
        selected_indices = sorted(selected)

    selected_files = [raw_files[i] for i in selected_indices]
    selected_shifts = [shifts[i] for i in selected_indices]
    new_ref_idx = selected_indices.index(ref_idx)

    dropped = [raw_files[i].name for i in range(n) if i not in set(selected_indices)]
    if dropped:
        print(f"  跳过 {len(dropped)} 帧")

    # 返回原始清单口径的下标（见 docstring：调用方要用它映射逐帧统计量）
    return [origin[i] for i in selected_indices], selected_files, selected_shifts, new_ref_idx


def _crop_window_pair(shape, crop_ratio, dx, dy):
    """中心裁窗 + 按整数位移预平移的对侧同尺寸窗（精修/光度估计共用）

    返回 (x0, y0, fx0, fy0, cw, ch, ix, iy)：参考帧取中心窗，目标帧取按
    (dx,dy) 整数部分平移并夹回图内的同尺寸窗——预平移后相位相关/ECC 只需
    解亚像素残差。ix/iy 为 (dx,dy) 的四舍五入整数，供需要残差初值的调用方。
    """
    h, w = shape
    ch, cw = int(h * crop_ratio), int(w * crop_ratio)
    y0, x0 = (h - ch) // 2, (w - cw) // 2
    ix, iy = int(round(dx)), int(round(dy))
    fy0 = int(np.clip(y0 + iy, 0, h - ch))
    fx0 = int(np.clip(x0 + ix, 0, w - cw))
    return x0, y0, fx0, fy0, cw, ch, ix, iy


def _refine_shift(ref_gray, frame_gray, d, crop_ratio=0.5):
    """
    在全分辨率上精修帧间位移

    半尺寸相位相关的精度只有 ~0.2px，映射到全分辨率后误差放大一倍；
    用整数部分预平移取窗后再做一次全分辨率相位相关，把残差补回来。
    """
    x0, y0, fx0, fy0, cw, ch, ix, iy = _crop_window_pair(ref_gray.shape,
                                                          crop_ratio, d[0], d[1])
    ref_c = ref_gray[y0:y0 + ch, x0:x0 + cw]
    frm_c = frame_gray[fy0:fy0 + ch, fx0:fx0 + cw]
    win = cv2.createHanningWindow((cw, ch), cv2.CV_32F)
    (rx, ry), _ = cv2.phaseCorrelate(ref_c * win, frm_c * win)
    return (ix + rx, iy + ry)


def _estimate_gain_bias(ref_gray, frame_gray, d):
    """
    估计帧间光度差异，返回把本帧校正到参考帧曝光域的线性仿射系数:
    ref_lin ≈ G·frame_lin + B

    融合与对齐统计都按 frame·G + B 使用（方向：帧→参考）。跨曝光/跨 ISO
    序列的帧间亮度差可达数档（学校 ISO 8000–51200 阶梯实测 6.4×），
    旧版 [0.9, 1.1] 截断会把归一砍没、纯曝光差被当成内容移动剔整组帧
    ——截断放宽到 ±3.6 档只防病态解，同曝光连拍的估计仍自然落在 1 附近；
    估错的帧会被归一后的运动门控剔除，不会流进融合。
    输入是 gamma 域灰度（与对齐域一致），内部转线性做回归——线性域的
    倍率才是融合数据（线性域）需要的倍率，gamma 域倍率套到线性数据上
    误差是 2.2 次幂级的。
    回归窗口取 85%（旧 50%）：跨曝光时帧间只有亮度差、内容相同，宽窗口
    才能让回归覆盖足够的亮度动态（合成实测：50% 窗在中调主导的夜景里只剩
    一条窄亮度带，斜率被高光台残片带偏到 0.72 而真值 0.16）。原生裁切
    （线性 ≥0.95）的像素连同模糊核触及的整片邻域一起排除——裁切把帧侧
    压平而参考侧没压，过渡带全是假亮度对，混进来斜率能偏 2.5 倍。
    """
    x0, y0, fx0, fy0, cw, ch, _ix, _iy = _crop_window_pair(ref_gray.shape, 0.85,
                                                            d[0], d[1])
    a = np.clip(ref_gray[y0:y0 + ch, x0:x0 + cw], 0.0, 1.0) ** 2.2
    b = np.clip(frame_gray[fy0:fy0 + ch, fx0:fx0 + cw], 0.0, 1.0) ** 2.2
    # 裁切掩膜在模糊前取（模糊会把裁切边界抹进邻域），按 2.5σ 膨胀
    near_clip = cv2.dilate(((a > 0.95) | (b > 0.95)).astype(np.uint8),
                           np.ones((41, 41), np.uint8)) > 0
    # 先做大半径模糊: 残余错位(几像素)不会破坏低频光度关系
    a = cv2.GaussianBlur(a, (0, 0), 8).ravel()
    b = cv2.GaussianBlur(b, (0, 0), 8).ravel()
    near_clip = near_clip.ravel()
    step = max(1, a.size // 200000)
    a, b, near_clip = a[::step], b[::step], near_clip[::step]
    # 分位掩码取在自变量（本帧）上，避免用参考帧外推
    lo, hi = np.percentile(b, [2, 98])
    m = (b > lo) & (b < hi) & ~near_clip
    A = np.stack([b[m], np.ones(int(m.sum()))], axis=1)
    g, c = np.linalg.lstsq(A, a[m], rcond=None)[0]
    return float(np.clip(g, 1.0 / 12.0, 12.0)), float(np.clip(c, -0.1, 0.1))


def _apply_photometric_gamma(img_gamma, gain=1.0, bias=0.0):
    """把 gamma 域图像按线性域仿射系数（帧→参考域）做光度归一，返回 gamma 域

    增益/偏置在线性域估计与使用（融合数据是线性域），对齐统计的半尺寸图
    却是 gamma 域——这里做精确往返：γ→线性、仿射、再回 γ。恒等系数原样
    返回（省两次全图幂运算，同曝光组零开销）。remap 边界填充的 -1 会被
    clip 到 0，调用方的 valid 掩码不受影响。
    """
    if gain == 1.0 and bias == 0.0:
        return img_gamma
    lin = np.clip(np.asarray(img_gamma, np.float32), 0.0, 1.0)
    np.power(lin, 2.2, out=lin)
    lin *= np.float32(gain)
    lin += np.float32(bias)
    np.clip(lin, 0.0, 1.0, out=lin)
    np.power(lin, 1.0 / 2.2, out=lin)
    return lin


def _refine_euclidean(ref_half, frm_half, dx_full, dy_full, crop_ratio=0.55):
    """
    半尺寸 ECC 欧氏精修（平移+旋转）

    手持连拍帧间除了平移还有小幅旋转：0.2° 在 8288px 宽度上就是边缘 ~15px
    的错位，纯平移模型必然出重影。dx_full/dy_full 为全分辨率平移初值。
    返回 (E 2x3: ref半尺寸crop -> frame半尺寸crop 的仿射, fx0, fy0, x0h, y0h)。
    """
    dx, dy = dx_full / 2.0, dy_full / 2.0
    x0, y0, fx0, fy0, cw, cc, _ix, _iy = _crop_window_pair(ref_half.shape,
                                                            crop_ratio, dx, dy)
    ref_c = ref_half[y0:y0 + cc, x0:x0 + cw]
    frm_c = frm_half[fy0:fy0 + cc, fx0:fx0 + cw]
    warp = np.eye(2, 3, dtype=np.float32)
    _, warp = cv2.findTransformECC(ref_c, frm_c, warp, cv2.MOTION_EUCLIDEAN,
                                   (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-6),
                                   None, 3)
    return warp, fx0, fy0, x0, y0


def _affine_coords(A, SX, SY):
    """仿射 warp 的目标坐标（cv2.remap 口径：输出坐标 -> 输入坐标）"""
    return (A[0, 0] * SX + A[0, 1] * SY + A[0, 2],
            A[1, 0] * SX + A[1, 1] * SY + A[1, 2])


def _proj_coords(H, SX, SY):
    """射影 warp 的目标坐标：坐标除以齐次项（设计上与 _affine_coords 同方向）"""
    d = H[2, 0] * SX + H[2, 1] * SY + H[2, 2]
    return ((H[0, 0] * SX + H[0, 1] * SY + H[0, 2]) / d,
            (H[1, 0] * SX + H[1, 1] * SY + H[1, 2]) / d)


def _persp_disp(H, hw):
    """H 与去透视仿射对四角投影的最大位移（px，H 归一化 h22=1 后衡量）"""
    h, w = hw
    H = np.asarray(H, dtype=np.float64) / H[2, 2]
    corners = np.array([[0, 0, 1], [w, 0, 1], [0, h, 1], [w, h, 1]], dtype=np.float64).T
    p = H @ corners
    pa = np.vstack([H[:2], [0.0, 0.0, 1.0]]) @ corners
    return float(np.max(np.linalg.norm(p[:2] / p[2] - pa[:2] / pa[2], axis=0)))


def _homography_ok(H, hw):
    """全尺寸 3×3 warp 解析门控，返回 (ok, 原因)。

    ECC 只允许解出小残差：旋转/平移与欧氏门控同口径（换算全尺寸），
    透视项用四角投影位移衡量（去透视仿射作对照）。
    """
    h, w = hw
    H = H / H[2, 2]
    M = H[:2, :2]
    det = float(np.linalg.det(M))
    if det <= 0:
        return False, f'翻转(det={det:.3f})'
    rot = abs(np.degrees(np.arctan2(float(M[1, 0]), float(M[0, 0]))))
    if rot > 0.5:
        return False, f'旋转 {rot:.2f}°>0.5°'
    if abs(float(H[0, 2])) > 60 or abs(float(H[1, 2])) > 60:
        return False, f'平移 ({H[0, 2]:.1f},{H[1, 2]:.1f})>60px'
    s = np.linalg.svd(M, compute_uv=False)
    if not (0.97 <= float(s[0]) <= 1.03 and 0.97 <= float(s[1]) <= 1.03):
        return False, f'缩放异常(奇异值 {s[0]:.3f},{s[1]:.3f})'
    disp = _persp_disp(H, (h, w))
    if disp > 0.005 * min(w, h):
        return False, f'透视位移 {disp:.1f}px 超限'
    return True, f'透视 {disp:.2f}px'


def _refine_homography(ref_half, frm_half, dx_full, dy_full, crop_ratio=0.55):
    """半尺寸 ECC 单应精修（平移+旋转+透视）

    欧氏解留不住的透视项（手持绕非光心转动、连拍间 rolling shutter 差异）
    在同一窗口、同一预对齐口径下补齐。窗口提取与 _refine_euclidean 完全一致。
    返回 (H 3x3 float64: ref半尺寸crop -> frm半尺寸crop, fx0, fy0, x0h, y0h)。
    """
    dx, dy = dx_full / 2.0, dy_full / 2.0
    x0, y0, fx0, fy0, cw, cc, ix, iy = _crop_window_pair(ref_half.shape,
                                                          crop_ratio, dx, dy)
    ref_c = ref_half[y0:y0 + cc, x0:x0 + cw]
    frm_c = frm_half[fy0:fy0 + cc, fx0:fx0 + cw]
    warp = np.array([[1.0, 0.0, dx - ix],
                     [0.0, 1.0, dy - iy],
                     [0.0, 0.0, 1.0]], dtype=np.float32)
    _, warp = cv2.findTransformECC(ref_c, frm_c, warp, cv2.MOTION_HOMOGRAPHY,
                                   (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-6),
                                   None, 3)
    return warp.astype(np.float64), fx0, fy0, x0, y0


def _noise_sigma_gamma(g):
    """半尺寸 γ 图的噪声 σ 估计：高通残差的鲁棒 MAD。

    img − blur(σ=1.5) 对白噪声保留 ~0.66 方差，MAD×1.4826 后除 √0.66 回到
    σ；取中位数，纹理/结构占画面不过半时不敏感。供模糊门限做噪声感知：
    跨曝光组里高增益帧的归一噪声会把原始 RMS 抬到中位 1.2 倍线附近，
    按旧门限会被误判成抖糊。
    """
    hp = g - cv2.GaussianBlur(g, (0, 0), 1.5)
    return float(1.4826 * np.median(np.abs(hp - np.median(hp)))) / 0.81


def _noise_weights(blur_rms, usable, ref_idx):
    """实测残差定权：w = 1/(rms² + floor)，floor = usable 帧 rms² 的中位数。

    相对中位归一后截断到 [0.5, 2]：锐利帧不独大、模糊帧不丢剔（剔除由
    RMS 门限负责，加权只是软修正）。残差缺失的帧权重 1，参考帧取其余帧中位。
    返回 (usable 顺序的权重数组, 参考帧权重)。
    """
    rms = np.array([blur_rms[i] for i in usable], dtype=np.float64)
    fin = np.isfinite(rms)
    if not fin.any():
        return np.ones(len(usable), dtype=np.float32), 1.0
    r2 = rms[fin] ** 2
    floor = float(np.median(r2))
    w = np.ones(len(usable), dtype=np.float64)
    w[fin] = 1.0 / (r2 + floor)
    med = float(np.median(w[fin]))
    w[fin] = np.clip(w[fin] / med, 0.5, 2.0)
    w_ref = float(np.median(w))
    return w.astype(np.float32), w_ref


def _align_stats(ref_half, frm_half, P, gain=1.0, bias=0.0):
    """半尺寸对齐质量：内容运动占比 + 模糊残差 RMS（射影 P，ref->frame）。

    remap 边界填 -1 生成 valid 掩码；光度归一（线性域仿射）先于运动占比
    与 RMS——跨曝光序列的纯曝光差若不先除掉，会被当成内容移动把整组
    剔光（学校跨 ISO 组实测运动占比 25–85%，归一后同一素材 <3%）。
    运动占比再加两道噪声免疫：差异图先小半径模糊（逐像素噪声不相关，
    模糊后掉到阈下；内容移动是大面积事件，边缘保留），且只在参考帧有
    内容的区域统计——深影区 γ 域噪声随便越过 0.06（≈0.002 线性），高 ISO
    夜景实测纯噪声就能把占比顶到 11–15%，贴着剔帧线。
    仿射 P 的齐次项恒为 1.0，除法逐位无损。
    """
    h, w = ref_half.shape
    xs = np.arange(w, dtype=np.float32)
    ys = np.arange(h, dtype=np.float32)
    P32 = np.asarray(P, dtype=np.float32)
    d = P32[2, 0] * xs[None, :] + P32[2, 1] * ys[:, None] + P32[2, 2]
    map_x = (P32[0, 0] * xs[None, :] + P32[0, 1] * ys[:, None] + P32[0, 2]) / d
    map_y = (P32[1, 0] * xs[None, :] + P32[1, 1] * ys[:, None] + P32[1, 2]) / d
    aligned = cv2.remap(frm_half, map_x, map_y, interpolation=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
    valid = aligned >= 0
    corr = _apply_photometric_gamma(aligned, gain, bias)
    content = valid & (ref_half > 0.08)
    diff = cv2.GaussianBlur(np.abs(corr - ref_half), (0, 0), 2.0)
    mf = float(((diff > 0.06) & content).sum() / max(int(content.sum()), 1))
    rms = np.nan
    if valid.sum() > 100:
        resid = (corr - ref_half)[valid]
        rms = float(np.sqrt(np.mean(resid ** 2)))
    return mf, rms


def _local_field(ref_half, ali_half, tile=128, max_local=6.0, min_std=0.02, min_resp=0.10):
    """分块相位相关测局部残差场（视差校正：最近物体帧间分歧可达数像素）。

    ref_half/ali_half 同尺寸半图，ali 为按全局 warp 对齐后的帧（无效区=-1）。
    约定与帧间平移一致：特征在 ref 的 q 处 -> 在 ali 的 q+offset 处；
    融合采样时叠加 2*offset（半尺寸转全尺寸）。平坦块/低响应块/边界缺损块
    留零（退化为纯全局 warp）。
    返回 (offsets (J,K,2) float32 半尺寸单位, valid (J,K) bool)。
    """
    hh, hw = ref_half.shape
    J, K = hh // tile, hw // tile
    win = cv2.createHanningWindow((tile, tile), cv2.CV_32F)
    offsets = np.zeros((J, K, 2), dtype=np.float32)
    valid = np.zeros((J, K), dtype=bool)
    for j in range(J):
        for k in range(K):
            r = ref_half[j * tile:(j + 1) * tile, k * tile:(k + 1) * tile]
            if float(r.std()) < min_std:
                continue
            a = ali_half[j * tile:(j + 1) * tile, k * tile:(k + 1) * tile]
            good = a >= 0
            if int(good.sum()) < tile * tile * 0.6:
                continue
            a = np.where(good, a, 0.0).astype(np.float32)
            (dx, dy), resp = cv2.phaseCorrelate(r * win, a * win)
            if resp < min_resp:
                continue
            offsets[j, k] = (np.clip(dx, -max_local, max_local),
                             np.clip(dy, -max_local, max_local))
            valid[j, k] = True
    return offsets, valid


def _apply_field(off, SX, SY, tile_full=256):
    """融合采样坐标叠加局部偏移场（单元中心双线性，网格外常数外推）。

    off 为半尺寸单位控制格；SX/SY 为全尺寸场景坐标；返回全尺寸偏移 (dx, dy)。
    """
    J, K, _ = off.shape
    gx = SX / tile_full - 0.5
    gy = SY / tile_full - 0.5
    gxf = np.floor(gx)
    gyf = np.floor(gy)
    ix = np.clip(gxf.astype(np.int32), 0, K - 2)
    iy = np.clip(gyf.astype(np.int32), 0, J - 2)
    fx = np.clip(gx - gxf, 0.0, 1.0).astype(np.float32)[..., None]
    fy = np.clip(gy - gyf, 0.0, 1.0).astype(np.float32)[..., None]
    o00 = off[iy, ix]
    o01 = off[iy, ix + 1]
    o10 = off[iy + 1, ix]
    o11 = off[iy + 1, ix + 1]
    out = (o00 + (o01 - o00) * fx) * (1 - fy) + (o10 + (o11 - o10) * fx) * fy
    return (out[..., 0] * np.float32(2.0)).astype(np.float32), \
           (out[..., 1] * np.float32(2.0)).astype(np.float32)


# 主体 ROI 路径参数：裁窗余量、最多解码帧数（ROI 很小，多解几帧不贵）
SUBJECT_PAD = 1.35
SUBJECT_MAX_DECODE = 40
# 成品 JPG 的多尺度小波增益（从细到粗）与大尺度局部对比。
# 见 sr_moon.wavelet_sharpen：RL 只反卷积光学 PSF，中频局部对比靠这一步。
SUBJECT_WAVELET_GAINS = (0.6, 1.7, 1.4, 1.1)
SUBJECT_LOCAL_CONTRAST = 0.10
# 配准质量门：残差 RMS 超过盘内信号 std 的这个倍数，说明这帧没真正对齐
# （实测：对齐帧 0.13×，整机滚转 ~10° 后平移配准的帧 0.85×）
REG_RMS_RATIO = 0.5


def registration_outliers(rms_list, ref_std, max_ratio=REG_RMS_RATIO):
    """挑出配准残差过大的帧下标，返回 (下标列表, 阈值)。

    用"盘内信号 std"做归一：残差大但画面本来就更锐的帧也会残差大，
    所以不能只看绝对 RMS；超过信号起伏的一半就必然是真的没对齐。
    """
    thr = max_ratio * max(float(ref_std), 1e-6)
    return [i for i, r in enumerate(rms_list) if r > thr], thr


def process_subject_roi(raw_files, ref_idx, output_path, scale, use_dng, dng_meta,
                        as_shot_neutral, et, pad=SUBJECT_PAD, max_frames=16,
                        deconv_iters=24, sharpen_preview=True,
                        wavelet_gains=SUBJECT_WAVELET_GAINS, local_contrast=SUBJECT_LOCAL_CONTRAST,
                        workers=0, dng_compression='jpeg_lossless', write_jpg=True):
    """暗背景亮小主体（月亮/行星/日面）的 ROI 堆栈

    与通用管线的差别（为什么值得单开一条路）：
      1. 裁窗到主体：输出 860x860 而非 11330x7446（99.6% 是黑的画布没有意义）
      2. 配准只在主体上做：黑天空不参与相位相关/ECC/增益估计
      3. 平移 + 旋转模型：三脚架重新取景带来的 0.1~0.5° 画面滚转必须吃掉
         （0.3° 在 316px 月盘边缘就是 0.8px 错位）
      4. lucky 选帧：糊帧不参与平均，否则整堆被拉糊
      5. 按主体中位定标渲染：黑主导画面绝不能按全帧分位定白点（白饼根因）
      6. 去卷积 σ 由盘缘 ESF 实测（不是拍脑袋 1.0px）

    成功返回 {'jpg': 路径, 'master': 路径或 None}（成品路径表，供断点恢复
    验收登记）；检测/输入不满足时返回 False，由调用方回退通用管线。

    ref_idx 为保留参数：本路径内部按盘缘宽度自选最锐帧做参考，
    不使用外部传入的参考帧（别依赖它选中传入的那帧）。
    write_jpg=False 时只保留母版与其内嵌预览，跳过 JPG 专用增强和写入。
    """
    files = [Path(p) for p in raw_files]
    scale = float(scale)
    t0 = time.time()
    if not use_dng:
        # 非 RAW / 缺 ExifTool：母版域不确定，交回通用管线（预览的黑主导修复已覆盖）
        return False
    print("\n[主体] 暗背景亮小目标 ROI 堆栈")

    # [1] 半尺寸检测：主体心/半径 + 单帧锐度（用于超长组的预筛）
    dets, sharp = [], []
    for f in files:
        try:
            g = read_raw_as_gray(f, half_size=True)
        except Exception as exc:
            raise RuntimeError(f"读帧失败: {f}（主体检测半尺寸解码，原因: {exc}）") from exc
        d = sr_moon.detect_bright_subject(g)
        if d is None:
            print(f"  [回退] {f.name} 未检测到亮小主体")
            return False
        dets.append(d)
        sharp.append(float(cv2.Laplacian(g.astype(np.float64), cv2.CV_64F).var()))
    cap = max(8, min(SUBJECT_MAX_DECODE, int(max_frames) * 3))
    if len(files) > cap:
        order = sorted(range(len(files)), key=lambda i: -sharp[i])[:cap]
        keep = sorted(order)
        files = [files[i] for i in keep]
        dets = [dets[i] for i in keep]
        print(f"  [预筛] 组内 {len(sharp)} 帧，按半尺寸锐度取前 {len(files)} 帧")
    r_full = [d['r'] * 2.0 for d in dets]
    W = 2 * int(np.ceil(max(r_full) * pad))
    print(f"  主体直径 {2*max(r_full):.0f}px（占画面 {dets[0]['frac']*100:.2f}%），"
          f"ROI {W}x{W}")

    # [2] 全尺寸解码 + 逐帧以主体为中心裁窗
    rois = []
    for i, f in enumerate(files):
        try:
            img = read_raw_camera_linear(f)
        except Exception as exc:
            raise RuntimeError(f"读帧失败: {f}（主体 ROI 全尺寸解码，原因: {exc}）") from exc
        h, w = img.shape[:2]
        cx, cy = dets[i]['cx'] * 2.0, dets[i]['cy'] * 2.0
        x0, y0 = int(round(cx - W / 2.0)), int(round(cy - W / 2.0))
        if x0 < 0 or y0 < 0 or x0 + W > w or y0 + W > h:
            print(f"  [回退] {f.name} 主体太靠边，ROI 越界")
            return False
        roi = np.clip(img[y0:y0 + W, x0:x0 + W], 0.0, 1.0)
        del img
        rois.append((roi * 65535.0 + 0.5).astype(np.uint16))
        gc.collect()
    print(f"  [计时] 读帧 {time.time() - t0:.1f}s")

    # [3] 逐帧盘缘宽度（锐度代理），选最锐的做参考
    edges = []
    for i, r in enumerate(rois):
        g = r.astype(np.float32).mean(axis=2) / 65535.0
        _sig, edge, _q = sr_moon.estimate_psf_sigma(g, W / 2.0, W / 2.0, r_full[i])
        edges.append(edge)
    print("  盘缘 10-90%: " + ' '.join(f'{edges[i]:.2f}px' for i in range(len(files))))
    ref_i = int(np.argmin(edges))
    print(f"  参考帧: {files[ref_i].name}（最锐 {edges[ref_i]:.2f}px）")

    # [4] 配准（平移 + 受验收的旋转）
    ref = rois[ref_i].astype(np.float32) / 65535.0
    ref_g = ref.mean(axis=2)
    yy, xx = np.mgrid[0:W, 0:W]
    disk = ((xx - W / 2.0) ** 2 + (yy - W / 2.0) ** 2) <= (0.92 * r_full[ref_i]) ** 2
    sky = ((xx - W / 2.0) ** 2 + (yy - W / 2.0) ** 2) > (1.25 * r_full[ref_i]) ** 2
    M_list = []
    rms_list = []
    for i in range(len(rois)):
        if i == ref_i:
            M_list.append(np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]))
            rms_list.append(0.0)
            continue
        g = rois[i].astype(np.float32).mean(axis=2) / 65535.0
        M, rms, info = sr_moon.register_roi(ref_g, g, mask=disk)
        M_list.append(M)
        rms_list.append(rms)
        print(f"  {files[i].name}: 位移=({M[0,2]:+.3f},{M[1,2]:+.3f}) "
              f"旋转={info['rot_deg']:+.3f}° 残差RMS={rms:.5f}"
              f"{'' if info['rotated'] else '（旋转未采纳）'}")
    # 配准质量门：残留残差远大于盘内信号起伏，说明这帧根本没对齐（典型是
    # 重新取景时整机滚转 >2°，平移模型吃不掉）。这种帧混进平均会把整堆拉糊，
    # 而 lucky 选帧只看盘缘宽度、看不出错位，所以必须在这里剔。
    bad, rms_thr = registration_outliers(rms_list, ref_g[disk].std())
    if bad:
        print(f"  [剔除] {len(bad)} 帧配准残差过大（>{rms_thr:.4f}，"
              f"多半是整机转了较大角度）：" + ', '.join(files[i].stem for i in bad))
        badset = set(bad)
        good = [i for i in range(len(files)) if i not in badset]
        if len(good) < 4:
            print("  [回退] 可用帧不足 4 帧")
            return False
        files = [files[i] for i in good]
        rois = [rois[i] for i in good]
        M_list = [M_list[i] for i in good]
        edges = [edges[i] for i in good]
        r_full = [r_full[i] for i in good]
        if ref_i in bad:
            ref_i = 0
    print(f"  [计时] 配准 {time.time() - t0:.1f}s")

    # [5] 主体内光度归一（增益取盘内中位，偏置取天空——整帧估计会被黑背景拉平）
    ref_med = float(np.median(ref_g[disk]))
    ref_sky = float(np.median(ref_g[sky]))
    gains, biases = [], []
    for i, r in enumerate(rois):
        g = r.astype(np.float32).mean(axis=2) / 65535.0
        gains.append(ref_med / max(float(np.median(g[disk])), 1e-9))
        biases.append(float(np.median(g[sky])) - ref_sky * gains[-1])

    # [6] lucky 选帧 + 融合
    keep, wts = sr_moon.select_lucky(edges, min_keep=4, keep_ratio=1.25,
                                     weight_power=4.0)
    print(f"  选用 {len(keep)}/{len(rois)} 帧: " + ', '.join(
        f'{files[i].stem}×{w:.2f}' for i, w in zip(keep, wts)))
    fused = sr_moon.fuse_rois([rois[i] for i in keep], [M_list[i] for i in keep],
                              scale, (0, 0),
                              gains=[gains[i] for i in keep],
                              biases=[biases[i] for i in keep],
                              weights=wts)
    del rois
    gc.collect()
    out_h, out_w = fused.shape[:2]
    print(f"  融合 {out_w}x{out_h}（{time.time() - t0:.1f}s）")

    # [7] PSF 实测 + 去卷积（σ 在融合图上按盘缘 ESF 量，SR 尺度）
    cx_s, cy_s = out_w / 2.0, out_h / 2.0
    r_s = r_full[ref_i] * scale
    sig_s, edge_s, _q = sr_moon.estimate_psf_sigma(fused.mean(axis=2), cx_s, cy_s, r_s)
    sigma_sr = float(np.clip(sig_s, 0.8 * scale, 3.0 * scale)) if np.isfinite(sig_s) else scale
    print(f"  融合图盘缘 10-90%={edge_s:.2f}px = {edge_s/scale:.2f}px(原生)，"
          f"去卷积 σ={sigma_sr:.2f}px/{deconv_iters} iter")

    # [8] 输出：线性母版 + 成品预览
    # 母版只到"融合 + 反卷积"；成品 JPG 再加一步行星摄影式多尺度小波锐化
    # （中频局部对比度，是"看着锐"的另一半来源；RL 只处理光学 PSF 那一种模糊）。
    fused_u16 = (np.clip(fused, 0, 1) * 65535.0 + 0.5).astype(np.uint16)
    ref_frame = files[ref_i]
    transform = derive_camera_to_srgb(ref_frame) or (np.eye(3), np.zeros(3))
    A, b = transform

    yy, xx = np.mgrid[0:out_h, 0:out_w]
    rr = np.sqrt((xx - cx_s) ** 2 + (yy - cy_s) ** 2)
    # 羽化月盘掩膜：从 0.89r 到 0.94r 渐隐，**盘缘本身不锐化**。
    # 小波在"亮盘→黑天"的阶跃上必然产生内侧亮/外侧暗的振铃，把盘缘排除在
    # 锐化区外是行星摄影的通行做法（手动擦边）。
    wmask = np.clip((r_s * 0.94 - rr) / (r_s * 0.05), 0, 1).astype(np.float32)

    def _render(linear_u16, enhance=False):
        lin = np.clip(linear_u16.astype(np.float64) / 65535.0 @ np.asarray(A).T
                      + np.asarray(b), 0, 1).astype(np.float32)
        if enhance and wavelet_gains:
            lin = np.clip(sr_moon.wavelet_sharpen(
                lin, gains=wavelet_gains, local_contrast=local_contrast,
                mask=wmask), 0, 1)
        return sr_moon.subject_tonemap(lin, r_s * 0.95, center=(cx_s, cy_s))

    preview_master = _render(fused_u16)
    base = _output_base(output_path)
    jpg_path = None
    if write_jpg:
        if sharpen_preview and deconv_iters > 0:
            dec_u16 = rl_deconvolve_u16(fused_u16, iterations=deconv_iters, sigma=sigma_sr,
                                        workers=workers)
            final = _render(dec_u16, enhance=True)
        else:
            final = preview_master
        jpg_path = f"{base}_{scale:g}x.jpg"
        _write_jpg(jpg_path, (final * 255 + 0.5).astype(np.uint8), quality=95)
    dng_path = None
    if use_dng and et and dng_meta and as_shot_neutral is not None:
        dng_path = f"{base}_{scale:g}x.dng"
        if not write_linear_dng(dng_path, fused_u16, dng_meta['matrix'], as_shot_neutral,
                                dng_meta['model'], et,
                                preview_rgb=(preview_master * 255 + 0.5).astype(np.uint8),
                                orig_raw_name=ref_frame.name, compression=dng_compression):
            raise RuntimeError(f"DNG 写入失败: {dng_path}")
        copy_exif_from_frame(et, ref_frame, dng_path, width=out_w, height=out_h)
        print(f"  DNG:  {dng_path} ({Path(dng_path).stat().st_size/1e6:.1f}MB, "
              f"Linear DNG，主体 ROI {out_w}x{out_h})")
    if write_jpg:
        copy_exif_from_frame(et, ref_frame, jpg_path, width=out_w, height=out_h)
        print(f"  JPG:  {jpg_path} ({Path(jpg_path).stat().st_size/1e6:.2f}MB)")
    else:
        print("  JPG:  已关闭（只出 DNG 母版，调色交给 Lightroom）")
    print(f"\n{'=' * 60}")
    print(f"完成！ {len(keep)} 帧主体堆栈（x{scale:g}，{out_w}x{out_h}）")
    print(f"耗时: {time.time() - t0:.1f} 秒")
    print(f"{'=' * 60}")
    # 成品路径表（真值）：断点恢复的验收/登记直接用它，不靠命名式去猜
    return {'jpg': jpg_path, 'master': dng_path}


def _frame_read_workers(workers, n, frame_nbytes):
    """读帧并行量：内存闸 + 单帧尺寸封顶。

    45MP 一帧解码峰值约 1.8GB（float32 全图 + uint16 缓存 + libraw 临时），
    8 路并发加上帧缓存能把 32GB 机器打到 100%（2026-11-11 实测 22GB）；
    大图收到 4 路，仍比串行快 3 倍，峰值留在 ~7GB。
    """
    nw = _worker_count(workers, jobs=max(0, n - 1),
                       bytes_per_worker=max(int(frame_nbytes * 4), 1))
    nw = min(nw, 8)                       # 再多的并发只会抢内存带宽，收益趋平
    if frame_nbytes > 200 * 1024 ** 2:
        nw = min(nw, 4)
    return max(1, nw)


def _fusion_tile(tile, sr_w, sr_h):
    """大输出自动降块：2x 45MP 约 1.8 亿像素时 1024 块每路要缓存整帧栈
    （16 帧 ≈ 1.24GB/路）；512 块每路 0.31GB，同内存能开 3~4 倍线程。
    块间互相独立，换块大小不改变输出像素（有测试逐位比对）。"""
    if tile >= 1024 and sr_w * sr_h > 60_000_000:
        return 512
    return tile


def reconstruct(raw_files, shifts, ref_idx, scale, use_deghost, tile=1024, camera_linear=False,
              blur_gate=True, use_homography=True, use_noise_weight=True,
              use_local_align=True, use_exposure_weight=True, workers=0, metadata=None,
              bayer_direct=None, strict_gates=True):
    """
    超分辨率重建 v2/v3：支持拜耳 RAW 原生单通道核回归直融与三通道 SR 网格鲁棒融合
    """
    n = len(raw_files)
    scale = float(scale)
    if bayer_direct is None:
        use_bayer = bool(camera_linear) and n > 0 and all(sr_bayer.probe_bayer_raw(f) for f in raw_files)
    else:
        use_bayer = bool(bayer_direct)

    _tc = time.time()
    frames = None
    bayer_frames = None

    if use_bayer:
        print("  读入原生拜耳马赛克帧缓存 (单通道 uint16，读帧缓存省 67%，融合常驻省 ~54%)...")

        def _decode_bayer(f):
            try:
                return sr_bayer.read_bayer_frame(f)
            except MemoryError:
                raise _memory_shortage(0, n) from None
            except Exception as exc:
                raise RuntimeError(f"读帧失败: {f}（拜耳马赛克读取，原因: {exc}）") from exc

        first_b = _decode_bayer(raw_files[0])
        mh0, mw0 = first_b['mosaic'].shape[:2]
        note = _frame_cache_note(mw0, mh0, n, _available_memory_bytes(), channels=1)
        if note:
            print(note)
        bayer_frames = [first_b]
        nw = _frame_read_workers(workers, n, first_b['mosaic'].nbytes)
        if nw > 1:
            print(f"  读帧并行: 请求 {workers or '自动'}，实际 {nw}")
            with ThreadPoolExecutor(max_workers=nw) as ex:
                bayer_frames.extend(ex.map(_decode_bayer, raw_files[1:]))
        else:
            for f in raw_files[1:]:
                bayer_frames.append(_decode_bayer(f))
        print(f"  [计时] 拜耳读帧 {time.time() - _tc:.1f}s")
        h, w = bayer_frames[ref_idx]['mosaic'].shape[:2]
        ref_gray = sr_bayer.bayer_frame_to_gray(bayer_frames[ref_idx], half_size=False)
        ref_half = sr_bayer.bayer_frame_to_gray(bayer_frames[ref_idx], half_size=True)
    else:
        # 帧缓存：uint16（45MP 一帧 float32 要 540MB，16 帧装不下）
        print("  读入帧缓存 (uint16)...")

        def _decode_one(f):
            """解码 + 量化为 uint16；rawpy 的 postprocess 释放 GIL，可多线程并行。"""
            try:
                img = read_raw_full(f, camera_space=camera_linear)
            except MemoryError:
                raise _memory_shortage(0, n) from None
            except Exception as exc:
                raise RuntimeError(f"读帧失败: {f}（全尺寸解码，原因: {exc}）") from exc
            out = (np.clip(img, 0.0, 1.0) * 65535.0 + 0.5).astype(np.uint16)
            del img
            return out

        # 第一帧串行：先拿尺寸做内存提示，也用它给并行闸定预算（45MP 单路峰值约 0.8GB）
        first = _decode_one(raw_files[0])
        # 先量化再提醒：质量档 24 帧 45MP 约 6.6GB，不能等 OOM 才让用户知道
        note = _frame_cache_note(first.shape[1], first.shape[0], n, _available_memory_bytes())
        if note:
            print(note)
        frames = [first]
        nw = _frame_read_workers(workers, n, first.nbytes)
        if nw > 1:
            print(f"  读帧并行: 请求 {workers or '自动'}，实际 {nw}")
            with ThreadPoolExecutor(max_workers=nw) as ex:
                frames.extend(ex.map(_decode_one, raw_files[1:]))
        else:
            for f in raw_files[1:]:
                frames.append(_decode_one(f))
        print(f"  [计时] 读帧 {time.time() - _tc:.1f}s")

        # 位移精修（平移+旋转）+ 光度校正参数
        ref_u16 = frames[ref_idx]
        h, w = ref_u16.shape[:2]
        ref_gray = np.power(np.clip(np.mean(ref_u16, axis=2, dtype=np.float32) / 65535.0, 0, 1), 1 / 2.2)
        ref_half = cv2.resize(ref_gray, (ref_gray.shape[1] // 2, ref_gray.shape[0] // 2))

    def _frame_gray_pair(idx):
        if use_bayer:
            fg_full = sr_bayer.bayer_frame_to_gray(bayer_frames[idx], half_size=False)
            fg_h = sr_bayer.bayer_frame_to_gray(bayer_frames[idx], half_size=True)
            return fg_full, fg_h
        fg_full = np.power(np.clip(np.mean(frames[idx], axis=2, dtype=np.float32) / 65535.0, 0, 1), 1 / 2.2)
        fg_h = cv2.resize(fg_full, (fg_full.shape[1] // 2, fg_full.shape[0] // 2))
        return fg_full, fg_h

    gains = np.ones(n, dtype=np.float32)
    biases = np.zeros(n, dtype=np.float32)
    med_gamma = np.zeros(n, dtype=np.float32)   # 原生亮度中位数（曝光锚定用）
    med_gamma[ref_idx] = float(np.median(ref_half))
    sigma = np.full(n, np.nan, dtype=np.float32)  # 帧自身噪声 σ（模糊门限噪声感知）
    sigma[ref_idx] = _noise_sigma_gamma(ref_half)
    warps = [np.eye(3, dtype=np.float64) for _ in range(n)]   # ref->frame 全尺寸
    proj = [False] * n                                        # 该帧是否含透视项
    _ta = time.time()
    motion_frac = np.zeros(n, dtype=np.float32)
    blur_rms = np.full(n, np.nan, dtype=np.float32)
    max_rot = 0.0
    max_persp = 0.0
    S2 = np.diag([2.0, 2.0, 1.0])
    S2i = np.diag([0.5, 0.5, 1.0])
    def _refine_one(i):
        """单帧精修：平移+旋转+单应+光度+运动/模糊统计。

        帧与帧之间完全独立（只读 frames/ref_gray/ref_half），所以可以并行；
        每路峰值约 fg 一张半分辨率灰度的 1.2GB/8 量级，故按内存闸限流。
        """
        fg, fg_half = _frame_gray_pair(i)
        shift_i = _refine_shift(ref_gray, fg, shifts[i])
        gain_i, bias_i = _estimate_gain_bias(ref_gray, fg, shift_i)
        med_i = float(np.median(fg_half))
        sigma_i = _noise_sigma_gamma(fg_half)
        # ECC 欧氏精修（半尺寸）: 捕捉帧间旋转，纯平移模型下 0.2° = 边缘 ~15px 错位
        rot = 0.0
        homo_msg = ''
        proj_i = False
        persp_i = 0.0
        # 半尺寸 warp（ref半尺寸坐标 -> frame半尺寸坐标），ECC 失败时退回纯平移
        Ph = np.array([[1.0, 0.0, shift_i[0] / 2.0],
                       [0.0, 1.0, shift_i[1] / 2.0],
                       [0.0, 0.0, 1.0]], dtype=np.float64)
        try:
            E, fx0, fy0, x0h, y0h = _refine_euclidean(ref_half, fg_half, *shift_i)
            rot_raw = float(np.degrees(np.arctan2(E[1, 0], E[0, 0])))
            if abs(rot_raw) > 0.5 or abs(E[0, 2]) > 30 or abs(E[1, 2]) > 30:
                # 窗口已按整数平移预对齐，ECC 只应解出亚像素残差+微小旋转
                raise ValueError(f'ECC 解不合理(旋转 {rot_raw:+.2f}°, 平移 {E[0,2]:.1f},{E[1,2]:.1f})，退回纯平移')
            E3 = np.vstack([E, [0.0, 0.0, 1.0]])
            Th = np.array([[1, 0, fx0], [0, 1, fy0], [0, 0, 1]], dtype=np.float64)
            To = np.array([[1, 0, -x0h], [0, 1, -y0h], [0, 0, 1]], dtype=np.float64)
            candidate = Th @ E3 @ To                      # ref半尺寸坐标 -> frame半尺寸坐标
            # 角度合法不代表更准：噪声也可能被 ECC 拟合成小旋转。
            # 与后面的单应/局部精修保持同一口径，至少改善2%才接受。
            rms_translation = _align_stats(ref_half, fg_half, Ph, gain_i, bias_i)[1]
            rms_candidate = _align_stats(ref_half, fg_half, candidate, gain_i, bias_i)[1]
            if (np.isfinite(rms_candidate) and np.isfinite(rms_translation)
                    and rms_candidate <= 0.98 * rms_translation):
                Ph = candidate
            else:
                homo_msg = f'欧氏✗(rms {rms_translation:.4f}->{rms_candidate:.4f}，保留平移)'
            rot = float(np.degrees(np.arctan2(Ph[1, 0], Ph[0, 0])))
            # 单应精修: 欧氏解之上补透视项（绕非光心转动/rolling shutter 差异）。
            # 解析门控 + 残差验收双保险，任何分支都不差于欧氏解。
            if use_homography:
                try:
                    Hc, hfx0, hfy0, hx0, hy0 = _refine_homography(ref_half, fg_half, *shift_i)
                    PH = (np.array([[1, 0, hfx0], [0, 1, hfy0], [0, 0, 1]], dtype=np.float64)
                          @ Hc
                          @ np.array([[1, 0, -hx0], [0, 1, -hy0], [0, 0, 1]], dtype=np.float64))
                    okH, whyH = _homography_ok(S2 @ PH @ S2i, (h, w))
                    if not okH:
                        homo_msg = f'单应✗({whyH})'
                        raise ValueError(whyH)
                    PH = PH / PH[2, 2]
                    rms_e = _align_stats(ref_half, fg_half, Ph, gain_i, bias_i)[1]
                    rms_h = _align_stats(ref_half, fg_half, PH, gain_i, bias_i)[1]
                    if np.isfinite(rms_h) and rms_h <= 0.98 * rms_e:
                        Ph = PH
                        rot = float(np.degrees(np.arctan2(Ph[1, 0], Ph[0, 0])))
                        proj_i = abs(Ph[2, 0]) > 1e-7 or abs(Ph[2, 1]) > 1e-7
                        persp_i = _persp_disp(S2 @ Ph @ S2i, (h, w))
                        homo_msg = f'单应✓(rms {rms_e:.4f}->{rms_h:.4f})'
                    else:
                        homo_msg = f'单应✗(rms {rms_e:.4f}->{rms_h:.4f})'
                except (cv2.error, ValueError):
                    pass  # 单应不收敛/被拒：保留欧氏解
        except (cv2.error, ValueError):
            pass  # ECC 不收敛/解不合理时退回纯平移（单应随之跳过）
        warp_i = S2 @ Ph @ S2i                        # 半尺寸 -> 全尺寸
        # 内容运动检查 + 模糊残差 RMS：对齐(含透视)后仍大幅差异 = 内容移动/抖糊。
        # 无论各级 ECC 成败都必须执行（用最终 warp），否则坏帧会漏检。
        motion_i, blur_i = _align_stats(ref_half, fg_half, Ph, gain_i, bias_i)
        del fg, fg_half
        return dict(i=i, shift=shift_i, gain=gain_i, bias=bias_i, med=med_i, sigma=sigma_i,
                    warp=warp_i, proj=proj_i, motion=motion_i, blur=blur_i,
                    rot=rot, persp=persp_i, msg=homo_msg)

    todo = [i for i in range(n) if i != ref_idx]
    # 每路临时量约 0.55GB（全尺寸 fg + 半尺寸 fg_half + 局部窗口）
    nw_refine = min(_worker_count(workers, jobs=len(todo),
                                  bytes_per_worker=max(h * w * 3 * 4, 1)), 8)
    if nw_refine > 1:
        print(f"  精修并行: 请求 {workers or '自动'}，实际 {nw_refine}")
    if nw_refine > 1:
        with ThreadPoolExecutor(max_workers=nw_refine) as ex:
            refined = list(ex.map(_refine_one, todo))
    else:
        refined = [_refine_one(i) for i in todo]

    for r in refined:
        i = r['i']
        shifts[i] = r['shift']
        gains[i], biases[i] = r['gain'], r['bias']
        med_gamma[i], sigma[i] = r['med'], r['sigma']
        warps[i], proj[i] = r['warp'], r['proj']
        motion_frac[i], blur_rms[i] = r['motion'], r['blur']
        max_rot = max(max_rot, abs(r['rot']))
        max_persp = max(max_persp, r['persp'])
        extra = f" {r['msg']}" if r['msg'] else ''
        print(f"  精修 {raw_files[i].name}: dx={warps[i][0, 2]:+8.2f} dy={warps[i][1, 2]:+8.2f} "
              f"旋转={r['rot']:+7.3f}°{extra} 增益={gains[i]:.4f} 偏置={biases[i]:+.4f} "
              f"运动占比={motion_frac[i]:.1%} 模糊RMS={blur_rms[i]:.4f}")
    print(f"  [计时] 精修 {time.time() - _ta:.1f}s")
    del ref_gray          # ref_half 留给局部对齐阶段（~10MB）
    gc.collect()

    # 剔除运动帧: 对齐后差异区域超过 15% 的帧整帧不用（人物走动/动物等）。
    # 去鬼影依赖中位数锚定，四帧起才稳（与 sr_suggest.MIN_COMPOSE_FRAMES 一致）。
    usable = [i for i in range(n) if motion_frac[i] <= 0.15]
    for i in range(n):
        if motion_frac[i] > 0.15:
            print(f"  [剔除] {raw_files[i].name}: 运动占比 {motion_frac[i]:.1%}，内容大幅移动")
    # 模糊 RMS 门限: 中位数×1.2 以上的帧整帧剔除（手抖糊帧，对齐无法修复）。
    # 中位数在"运动剔除后的可用帧"上取（参考帧 RMS=0 会拉低中位数）；门限剔除后
    # 若不足 4 帧（合成门槛），按 RMS 从低到高回补至 4 帧。
    # 噪声感知：残差噪声随归一增益走（暗帧校亮、噪声同比放大），跨曝光组里
    # 固定"中位×1.2"会把噪声重的帧误判成抖糊（参考帧落在暗端时尤甚）——
    # 门限取"组内相对线"与"1.3×自身噪声底"的较大者；同曝光组噪声底低于
    # 相对线，行为与旧版一致。
    rms_pool = [i for i in usable if i != ref_idx and np.isfinite(blur_rms[i])
                and blur_rms[i] > 0]
    # 门控块内才赋值的统计量先给安全默认：这段逻辑日后被挪进其他条件分支时，
    # 不至于复刻 gset 那类"部分路径未赋值先用"的崩溃（4d658a1 的教训）
    rms_median, limits, gated, dropped = float('nan'), {}, [], []
    if blur_gate and len(rms_pool) >= 3:
        rms_median = float(np.median([blur_rms[i] for i in rms_pool]))
        limits = {}
        for i in rms_pool:
            floor_i = 0.0
            if np.isfinite(sigma[i]) and np.isfinite(sigma[ref_idx]):
                floor_i = 1.3 * float(np.hypot(sigma[i] * abs(gains[i]),
                                               sigma[ref_idx]))
            limits[i] = max(rms_median * 1.2, floor_i)
        gated = [i for i in usable if i not in limits or blur_rms[i] <= limits[i]]
        dropped = [i for i in usable if i in limits and blur_rms[i] > limits[i]]
        if len(gated) < 4:
            kept_sorted = sorted(rms_pool, key=lambda i: blur_rms[i])
            gset = set(gated)
            gated = gated + [i for i in kept_sorted if i not in gset][:4 - len(gated)]
            gated.sort()
        # 无需回补也要初始化；回补后更新集合，日志只报告最终真正剔除的帧。
        gset = set(gated)
        for i in dropped:
            if i not in gset:
                src = '噪声底' if limits[i] > rms_median * 1.2 else '中位×1.2'
                print(f"  [剔除] {raw_files[i].name}: 模糊RMS {blur_rms[i]:.4f} > "
                      f"门限 {limits[i]:.4f}（中位 {rms_median:.4f}，{src}），单帧抖糊")
        usable = sorted(set(gated))
    min_need = 4
    if len(usable) < min_need:
        if n < min_need:
            # 帧数本身不够：不是内容移动被剔，别拿运动话术误导排查方向
            raise ValueError(
                f'输入帧数不足：仅 {n} 帧（多帧融合至少 {min_need} 帧，'
                '对齐统计与中位数锚定在更少帧上不可用）。建议改用单张最佳帧。')
        if not strict_gates:
            order_by_motion = sorted(range(n), key=lambda idx: (idx != ref_idx, float(motion_frac[idx])))
            usable = sorted(order_by_motion[:min_need])
            print(f"  [强制合成] 静止帧不足 {min_need} 张，已保留差异最小的 {len(usable)} 帧交由像素级去鬼影处理")
        else:
            raise ValueError(
                f'画面内容大幅移动（人物/动物等）：有效帧仅 {len(usable)} 张（需≥{min_need}），无法合成。\n'
                '建议: 该场景改用单张最佳帧，或提高快门速度/缩小画面占比重拍。')
    if len(usable) < n:
        gc.collect()

    # 焦点主体持续运动拦截（即使调用方绕过 sr_suggest 直接调 process/reconstruct 亦保护；手动强制合成时仅提示不阻断）
    if use_deghost and ref_half.shape[0] >= 96 and ref_half.shape[1] >= 128:
        from sr_suggest import check_focus_subject_motion
        hh_m, hw_m = ref_half.shape
        xs_m = np.arange(hw_m, dtype=np.float32)
        ys_m = np.arange(hh_m, dtype=np.float32)
        ali_halves = []
        for i in usable:
            if i == ref_idx:
                continue
            fh_i = (sr_bayer.bayer_frame_to_gray(bayer_frames[i], half_size=True)
                    if use_bayer else
                    cv2.resize(np.power(np.clip(np.mean(frames[i], axis=2, dtype=np.float32) / 65535.0, 0, 1), 1 / 2.2),
                               (hw_m, hh_m)))
            P32_m = (S2i @ warps[i] @ S2).astype(np.float32)
            den_m = P32_m[2, 0] * xs_m[None, :] + P32_m[2, 1] * ys_m[:, None] + P32_m[2, 2]
            ali_m = cv2.remap(fh_i,
                              (P32_m[0, 0] * xs_m[None, :] + P32_m[0, 1] * ys_m[:, None] + P32_m[0, 2]) / den_m,
                              (P32_m[1, 0] * xs_m[None, :] + P32_m[1, 1] * ys_m[:, None] + P32_m[1, 2]) / den_m,
                              interpolation=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
            ali_halves.append(ali_m)
        is_subj_mv, persist_mv, _ = check_focus_subject_motion(ref_half, ali_halves)
        del ali_halves
        if is_subj_mv:
            if strict_gates:
                raise ValueError(
                    f'焦点主体持续运动（局部连续变化 {persist_mv:.0%}，如动物/飞鸟活动），无法合成清晰母版。\n'
                    '建议: 该场景保留单张最佳帧。')
            print(f"  [强制合成] 检测到局部连续变化 {persist_mv:.0%}，已跳过主体门禁拦截，启用像素级防鬼影")

    # 局部对齐（视差校正）：全局 warp 后分块相位相关精修残差平移。
    # 最近物体的帧间分歧全局模型吃不掉（实测可达数像素），场修正残差
    # 半尺寸全图 RMS 须优于全局（≤0.98×）才采纳；不保证每个局部或真值误差都改善。
    fields = {}
    _tl = time.time()
    if use_local_align:
        hh, hw = ref_half.shape
        for i in usable:
            if i == ref_idx:
                continue
            if use_bayer:
                fh = sr_bayer.bayer_frame_to_gray(bayer_frames[i], half_size=True)
                fg = None
            else:
                fg = np.power(np.clip(np.mean(frames[i], axis=2, dtype=np.float32) / 65535.0, 0, 1), 1 / 2.2)
                fh = cv2.resize(fg, (fg.shape[1] // 2, fg.shape[0] // 2))
            P32 = (S2i @ warps[i] @ S2).astype(np.float32)
            xs = np.arange(hw, dtype=np.float32)
            ys = np.arange(hh, dtype=np.float32)
            den = P32[2, 0] * xs[None, :] + P32[2, 1] * ys[:, None] + P32[2, 2]
            ali = cv2.remap(fh,
                            (P32[0, 0] * xs[None, :] + P32[0, 1] * ys[:, None] + P32[0, 2]) / den,
                            (P32[1, 0] * xs[None, :] + P32[1, 1] * ys[:, None] + P32[1, 2]) / den,
                            interpolation=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
            off, vld = _local_field(ref_half, ali)
            rms_local = np.nan
            if vld.any():
                U, V = np.meshgrid(np.arange(hw, dtype=np.float32), np.arange(hh, dtype=np.float32))
                dxf, dyf = _apply_field(off, U * 2, V * 2)
                corr = cv2.remap(ali, U + dxf / 2, V + dyf / 2, interpolation=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
                good = corr >= 0
                if int(good.sum()) > 100:
                    cc = _apply_photometric_gamma(corr, gains[i], biases[i])
                    rms_local = float(np.sqrt(np.mean(((cc - ref_half)[good]) ** 2)))
            del fg, fh, ali
            if (not vld.any() or not np.isfinite(rms_local)
                    or not np.isfinite(blur_rms[i]) or rms_local > 0.98 * blur_rms[i]):
                continue
            fields[i] = off
            print(f"  局部对齐 {raw_files[i].name}: {int(vld.sum())}块有效, "
                  f"中位|F|={float(np.median(np.abs(off[vld]))):.2f}px(半), "
                  f"rms {blur_rms[i]:.4f}->{rms_local:.4f}")
            blur_rms[i] = rms_local
        if fields:
            print(f"  局部对齐生效帧: {','.join(raw_files[i].stem for i in fields)}")
            gc.collect()
        print(f"  [计时] 局部对齐 {time.time() - _tl:.1f}s")

    gains_u = gains[usable]
    biases_u = biases[usable]
    # 跨曝光组的曝光锚点：母版域以可用帧中最暗者为准。锚在较亮的参考帧时，
    # 比它更暗的帧校亮后原生高光会越过 1.0，在 16bit 母版里被削顶——动态
    # 范围装不下；锚在最暗帧则所有校正都是除法（亮度只降不升），组内最大
    # 的原生高光原样保留，tone mapping 留给 LR/渲染。同曝光连拍帧间漂移
    # <0.1 档（旧增益截断 ±10% 的量级），远够不到 0.3 档触发线，行为不变。
    med_u = np.array([med_gamma[i] for i in usable], dtype=np.float64)
    m_lo = max(float(med_u.min()), 1e-6)
    m_hi = float(med_u.max())
    cross_exposure = m_hi > 1.25 * m_lo
    if cross_exposure:
        r_lin = (float(np.median(ref_half)) / m_lo) ** 2.2
        gains_u = gains_u / np.float32(r_lin)
        biases_u = biases_u / np.float32(r_lin)
        darkest = raw_files[usable[int(np.argmin(med_u))]]
        print(f"  曝光锚定: 跨度 {np.log2(m_hi / m_lo):.2f} 档，母版以最暗帧 "
              f"{darkest.name} 的曝光域为准（全部为除法校正，高光余量最大）")
    # 良曝度权重只在跨曝光组启用：同曝光组各帧权重本应相等，剩下的只有
    # 噪声让权重闪烁——实测把 ISO3200 同曝光组的亮部压暗 ~4%、暗中间调
    # 提亮 ~2%（向 γ=0.5 收缩的 Mertens 偏置），纯劣化。
    wexp_active = use_exposure_weight and cross_exposure
    # 噪声感知加权：实测残差定权（不需要机型噪声表）
    w_us = None
    if use_noise_weight and len(usable) >= 2:
        w_arr, w_ref = _noise_weights(blur_rms, usable, ref_idx)
        if np.any(w_arr != np.float32(1.0)) or w_ref != 1.0:
            w_arr[list(usable).index(ref_idx)] = w_ref
            w_us = w_arr
            wtxt = ' '.join(f'{raw_files[i].stem}×{w:.2f}' for i, w in zip(usable, w_arr))
            print(f"  噪声加权: {wtxt}")

    # 重叠画布：场景点 s 需对每帧都满足 s + d ∈ [0, w)；旋转按内切矩形收缩画布，
    # 透视帧按角点位移留保守余量（上限 50px）
    min_dx, max_dx = min(s[0] for s in shifts), max(s[0] for s in shifts)
    min_dy, max_dy = min(s[1] for s in shifts), max(s[1] for s in shifts)
    rot_mx = int(np.ceil(np.tan(np.radians(max_rot)) * h / 2)) if max_rot > 0.05 else 0
    rot_my = int(np.ceil(np.tan(np.radians(max_rot)) * w / 2)) if max_rot > 0.05 else 0
    if max_persp > 0.01:
        per_m = min(int(np.ceil(max_persp)), 50)
        rot_mx += per_m
        rot_my += per_m
    if fields:
        max_f = max(float(np.max(np.abs(o))) for o in fields.values())
        loc_m = min(int(np.ceil(max_f * 2)), 30)   # 偏移场最大位移（半->全尺寸）
        rot_mx += loc_m
        rot_my += loc_m
    crop_x0 = max(0, int(np.ceil(-min_dx))) + rot_mx
    crop_x1 = min(w, int(np.floor(w - max_dx))) - rot_mx
    crop_y0 = max(0, int(np.ceil(-min_dy))) + rot_my
    crop_y1 = min(h, int(np.floor(h - max_dy))) - rot_my
    crop_w, crop_h = crop_x1 - crop_x0, crop_y1 - crop_y0
    if crop_w < 100 or crop_h < 100:
        print(f"  警告: 重叠区域太小 ({crop_w}x{crop_h})，使用全图")
        crop_x0 = crop_y0 = 0
        crop_w, crop_h = w, h

    sr_h = max(1, int(round(crop_h * scale)))
    sr_w = max(1, int(round(crop_w * scale)))
    if metadata is not None:
        # 与融合使用同一份几何信息，验收不再按尺寸比例猜裁切偏移。
        metadata.update(
            crop_xywh=[crop_x0, crop_y0, crop_w, crop_h],
            source_size=[w, h], output_size=[sr_w, sr_h],
            reference_frame=str(Path(raw_files[ref_idx]).resolve()),
            used_frames=[str(Path(raw_files[i]).resolve()) for i in usable],
            frame_transforms={str(Path(raw_files[i]).resolve()): warps[i].tolist() for i in usable},
            photometric={str(Path(raw_files[i]).resolve()):
                         [float(g), float(b)] for i, g, b in zip(usable, gains_u, biases_u)},
            local_fields={str(Path(raw_files[i]).resolve()): field.tolist() for i, field in fields.items()})
    print(f"  原始: {w}x{h}")
    print(f"  重叠区域: ({crop_x0},{crop_y0}) {crop_w}x{crop_h}")
    print(f"  超分输出: {sr_w}x{sr_h}")

    if use_bayer:
        _tf = time.time()
        usable_set = set(usable)
        for idx_bf in range(len(bayer_frames)):
            if idx_bf not in usable_set:
                bayer_frames[idx_bf] = None
        any_proj = any(proj[i] for i in usable)
        if any_proj:
            names = ','.join(raw_files[i].stem for i in usable if proj[i])
            print(f"  透视warp生效帧: {names}")
        bayer_tile = 512 if tile >= 512 else int(tile)
        out_bayer = sr_bayer.reconstruct_bayer(
            raw_files=raw_files,
            warps=warps,
            proj=proj,
            fields=fields,
            usable=usable,
            ref_idx=ref_idx,
            gains_u=gains_u,
            biases_u=biases_u,
            w_us=w_us,
            wexp_active=wexp_active,
            crop_xywh=(crop_x0, crop_y0, crop_w, crop_h),
            scale=scale,
            use_deghost=use_deghost,
            tile=bayer_tile,
            workers=workers,
            bayer_frames=bayer_frames,
            release_input=True,
        )
        print(f"  [计时] 拜耳核回归直融 {time.time() - _tf:.1f}s")
        del bayer_frames
        gc.collect()
        return out_bayer, (w, h)

    # 分块鲁棒融合（块间独立——多线程并行；remap/GaussianBlur 释放 GIL）
    out = np.zeros((sr_h, sr_w, 3), dtype=np.uint16)
    sx_base = (np.arange(sr_w, dtype=np.float32) + 0.5) / scale - 0.5 + crop_x0
    sy_base = (np.arange(sr_h, dtype=np.float32) + 0.5) / scale - 0.5 + crop_y0
    robust = use_deghost and n >= 3
    any_proj = any(proj[i] for i in usable)
    _tf = time.time()
    if any_proj:
        names = ','.join(raw_files[i].stem for i in usable if proj[i])
        print(f"  透视warp生效帧: {names}")
    # 大图自动降块：2x 45MP 输出约 1.8 亿像素，1024 块每路要缓存整帧栈
    # （16 帧 ≈ 1.24GB/路，8 路就吃掉 10GB）；512 块每路约 0.31GB，
    # 同样内存能开到 20+ 路，块间独立所以输出逐位不变。
    tile_used = _fusion_tile(tile, sr_w, sr_h)
    if tile_used != tile:
        print(f"  融合块 {tile} -> {tile_used}（输出 {sr_w}x{sr_h}，换更高并行度）")
    tile_jobs = [(ty, tx) for ty in range(0, sr_h, tile_used)
                 for tx in range(0, sr_w, tile_used)]
    # 帧栈、鲁棒中位数/残差、权重及坐标临时量均纳入估计；已载入帧缓存
    # 不再重复扣除，因为此时查询的是剩余可用内存。
    per_worker = min(tile_used, sr_h) * min(tile_used, sr_w) * (len(usable) * 68 + 96)
    nw = _worker_count(workers, jobs=len(tile_jobs), bytes_per_worker=per_worker)
    print(f"  融合并行: 请求 {workers or '自动'}，实际 {nw}（按任务数及可用内存分配）")

    def fuse_tile(ty, tx):
        th = min(tile_used, sr_h - ty)
        tw = min(tile_used, sr_w - tx)
        SX, SY = np.meshgrid(sx_base[tx:tx + tw], sy_base[ty:ty + th])
        S = np.empty((len(usable), th, tw, 3), dtype=np.float32)
        for j, i in enumerate(usable):
            if any_proj:
                mx, my = _proj_coords(warps[i], SX, SY)
            else:
                # 纯平移/旋转组：仿射快路径，与局部对齐引入前的输出逐位一致
                A = warps[i][:2].astype(np.float32)
                mx = (A[0, 0] * SX + A[0, 1] * SY + A[0, 2]).astype(np.float32)
                my = (A[1, 0] * SX + A[1, 1] * SY + A[1, 2]).astype(np.float32)
            if i in fields:
                dxf, dyf = _apply_field(fields[i], SX, SY)
                mx = mx + dxf
                my = my + dyf
            S[j] = cv2.remap(frames[i], mx.astype(np.float32), my.astype(np.float32),
                             interpolation=cv2.INTER_CUBIC,
                             borderMode=cv2.BORDER_REPLICATE)
        if wexp_active:
            # 像素级良曝度权重（Mertens 式，跨曝光融合的核心）。必须在光度
            # 归一"之前"的原生亮度上取——归一会把帧间曝光差抹平，权重就
            # 看不出该信谁了。γ 域 0.5 中心 / 0.2 宽的高斯、逐通道求积：
            # 亮像素信不裁切的帧、暗像素信高增益帧；原生裁切（γ→1）再
            # 硬衰减到 0。高斯项在轻微模糊的 γ 上取（σ=2px/SR 网格）——
            # 逐像素原始噪声会让权重高频闪烁，反而把噪声打进融合结果。
            wexp = np.ones(S.shape[:3], dtype=np.float32)
            for j in range(S.shape[0]):
                g8 = np.clip(S[j], 0.0, 65535.0)
                g8 *= np.float32(1.0 / 65535.0)
                np.power(g8, np.float32(1.0 / 2.2), out=g8)
                gb = cv2.GaussianBlur(g8, (0, 0), 2.0)
                wj = np.exp(-0.5 * ((gb - np.float32(0.5))
                                    / np.float32(0.2)) ** 2).prod(axis=2)
                wj *= np.clip((np.float32(1.0) - g8.max(axis=2)) * np.float32(50.0),
                              0.0, 1.0) ** 2
                wexp[j] = wj
        else:
            wexp = None
        S *= gains_u[:, None, None, None]
        S += biases_u[:, None, None, None]
        if robust:
            med = np.median(S, axis=0)
            rel = np.abs(S - med[None]).mean(axis=3) / (1310.0 + med.mean(axis=2))
            wmat = 1.0 / (1.0 + (rel / 0.25) ** 2)
        else:
            wmat = np.ones(S.shape[:3], dtype=np.float32)
        if wexp is not None:
            wmat = wmat * wexp
        if w_us is not None:
            wmat = wmat * w_us[:, None, None]
        # 兜底：某像素所有帧都被原生裁切时良曝度权重全 0，没有这份底权重
        # 会输出黑斑（该用的值是 65535 本身）；权重非 0 时底值在求和比里约掉
        wmat = wmat + np.float32(1e-4)
        # 帧栈在此之后不再使用，原位乘权避免再分配一整份帧栈；求和顺序不变。
        S *= wmat[..., None]
        val = S.sum(axis=0) / wmat.sum(axis=0)[..., None]
        return ty, tx, np.clip(val + 0.5, 0, 65535).astype(np.uint16)

    cv_prev = cv2.getNumThreads()
    done = 0
    cv2.setNumThreads(1)       # 单块内部也遵守并行预算，避免线程层层叠加
    try:
        with (ThreadPoolExecutor(max_workers=nw) if nw > 1 else nullcontext()) as ex:
            function = lambda t: fuse_tile(t[0], t[1])
            results = (_bounded_map(ex, function, tile_jobs, nw) if ex is not None
                       else map(function, tile_jobs))
            for ty, tx, blk in results:
                out[ty:ty + min(tile_used, sr_h - ty), tx:tx + min(tile_used, sr_w - tx)] = blk
                done += 1
                print(f"\r  融合: {done}/{len(tile_jobs)} 块", end="", flush=True)
    finally:
        cv2.setNumThreads(cv_prev)
    print()
    print(f"  [计时] 融合 {time.time() - _tf:.1f}s")
    del frames
    gc.collect()

    return out.astype(np.float32) / 65535.0, (w, h)


def reconstruct_legacy(raw_files, shifts, ref_idx, scale, use_deghost):
    """
    旧版重建：先对齐回参考帧网格再统一放大（保留用于 A/B 对比）

    已知缺陷：对齐插值抹掉亚像素相位信息，融合只降噪不加细节。
    """
    n = len(raw_files)

    # 读参考帧获取尺寸
    ref_img = read_raw_full(raw_files[ref_idx])
    h, w = ref_img.shape[:2]

    # 计算重叠区域（位移的交集）
    min_dx = min(s[0] for s in shifts)
    max_dx = max(s[0] for s in shifts)
    min_dy = min(s[1] for s in shifts)
    max_dy = max(s[1] for s in shifts)

    crop_x0 = max(0, int(np.ceil(max_dx)))
    crop_y0 = max(0, int(np.ceil(max_dy)))
    crop_x1 = min(w, w + int(np.floor(min_dx)))
    crop_y1 = min(h, h + int(np.floor(min_dy)))

    crop_w = crop_x1 - crop_x0
    crop_h = crop_y1 - crop_y0

    if crop_w < 100 or crop_h < 100:
        print(f"  警告: 重叠区域太小 ({crop_w}x{crop_h})，使用全图")
        crop_x0, crop_y0 = 0, 0
        crop_w, crop_h = w, h

    print(f"  原始: {w}x{h}")
    print(f"  重叠区域: ({crop_x0},{crop_y0}) {crop_w}x{crop_h}")

    sr_h = max(1, int(round(crop_h * float(scale))))
    sr_w = max(1, int(round(crop_w * float(scale))))
    print(f"  超分输出: {sr_w}x{sr_h}")

    sr_sum = np.zeros((sr_h, sr_w, 3), dtype=np.float64)
    sr_weight = np.zeros((sr_h, sr_w), dtype=np.float64)

    # 参考帧在超分网格上的投影（去鬼影比对基准），循环外只算一次
    ref_sr = None
    if use_deghost:
        ref_cropped = ref_img[crop_y0:crop_y0+crop_h, crop_x0:crop_x0+crop_w]
        ref_sr = cv2.resize(ref_cropped, (sr_w, sr_h), interpolation=cv2.INTER_CUBIC)
        del ref_cropped

    for i, f in enumerate(raw_files):
        print(f"\r  融合: {i+1}/{n} {f.name}", end="", flush=True)

        dx, dy = shifts[i]

        if i == ref_idx:
            frame = ref_img
        else:
            frame = read_raw_full(f)

        # 对齐到参考帧
        aligned = align_frame(ref_img, frame, dx, dy)

        if i != ref_idx:
            del frame

        # 裁切到重叠区域
        cropped = aligned[crop_y0:crop_y0+crop_h, crop_x0:crop_x0+crop_w]
        del aligned

        # 上采样到超分网格
        sr_frame = cv2.resize(cropped, (sr_w, sr_h), interpolation=cv2.INTER_CUBIC)
        del cropped

        # 去鬼影
        if use_deghost and i != ref_idx:
            diff = np.mean(np.abs(sr_frame - ref_sr), axis=2)
            motion = (diff > 30 / 255.0).astype(np.float32)
            motion = cv2.GaussianBlur(motion, (11, 11), 3)
            weight = 1.0 - motion * 0.8
        else:
            weight = np.ones((sr_h, sr_w), dtype=np.float32)

        for c in range(3):
            sr_sum[:, :, c] += sr_frame[:, :, c] * weight
        sr_weight += weight

        del sr_frame, weight
        gc.collect()

    print()

    del ref_img
    if ref_sr is not None:
        del ref_sr
    gc.collect()

    sr_weight = np.maximum(sr_weight, 1e-8)
    sr_result = (sr_sum / sr_weight[:, :, np.newaxis]).astype(np.float32)

    del sr_sum, sr_weight
    gc.collect()

    return sr_result, (w, h)


def load_subifd_rgb(dng_path):
    """读 Adobe 结构 DNG 的 SubIFD（LinearRaw）为 RGB u16（tifffile 官方通道，
    兼容无损 JPEG 压缩的 SubIFD——手写瓦片解析器不支持压缩）

    LinearRaw 是最大的一块 uint16 序列；小图（<1000px，如月亮 ROI 母版）时
    预览与 raw 同尺寸，不能再用"行数>1000"判别，改为按像素数取最大。
    """
    import tifffile
    with tifffile.TiffFile(str(dng_path)) as tf:
        best, best_n = None, -1
        for s in tf.series:
            if s.dtype != np.uint16 or len(s.shape) < 2:
                continue
            n = int(np.prod(s.shape))
            if n > best_n:
                best, best_n = s, n
        if best is not None:
            return best.asarray()
        for s in tf.series:
            if s.shape[0] > 1000 and s.dtype == np.uint16:   # 主 raw 序列
                return s.asarray()
    raise ValueError(f'{dng_path} 未找到 LinearRaw 序列')


def _gamma_autostretch(img01):
    """JPG 组预览口径：gamma 2.2 + 亮度 P0.5–P99.9 拉伸（含 v4 白点锚定）+ 软肩

    render_srgb_preview 的拉伸段同源（三通道共用一组 lo/hi，逐通道会掰歪
    色度）；成品路径与自动对比的单帧面板必须走同一函数，否则两面板白点
    口径不一致、色调不可比。"""
    out = np.power(np.clip(np.asarray(img01), 0, 1), 1.0 / 2.2)
    luma = (out[:, :, 0] * 0.2126 + out[:, :, 1] * 0.7152
            + out[:, :, 2] * 0.0722)
    lo = float(np.percentile(luma, 0.5))
    hi = float(np.percentile(luma, 99.9))
    if hi > 0:
        hi = max(hi, min(0.97 * float(luma.max()), 1.3 * hi))
    return _stretch_soft_shoulder(out, lo, hi)


def _master_output_size(w, h, scale, master_scale):
    """母版输出尺寸与倍率：master_scale < scale 时按比例缩小，否则等于输出。

    2x 融合再降到 1.5x 是一次超采样下采样（比直接在 1.5x 网格融合更干净），
    6×9 档体积约为 8×12 的 56%。
    """
    ms = (float(master_scale) if master_scale and float(master_scale) < float(scale)
          else float(scale))
    if ms == float(scale):
        return int(w), int(h), float(scale)
    k = ms / float(scale)
    return max(1, int(round(w * k))), max(1, int(round(h * k))), ms


def _median_sharp_frame(sharp_scores, raw_files, ref_idx):
    """中位锐度帧：比最锐帧更代表"随手一拍"的水平（最锐帧对单帧不公平地偏强）。
    锐度分缺失或长度对不上（参考帧重对齐后）时退回参考帧。"""
    if sharp_scores and len(sharp_scores) == len(raw_files):
        order = sorted(range(len(raw_files)), key=lambda i: sharp_scores[i])
        return raw_files[order[len(order) // 2]]
    return raw_files[ref_idx]


def _compare_output_path(jpg_path):
    """对比图输出路径：SR输出 下的成品 → 同级 SR对比图/ 镜像目录。

    SR输出 会被 LR 整目录扫描，对比图/预览图不能放进去（约定见
    devdocs/2026-10-26 交接）。两种布局都要接住：
    - GUI/CLI 实际产出的平铺布局  <SR输出>/组01_..._2x.jpg
      → <SR输出 同级>/SR对比图/<成品名>/<成品名>_对比.png
    - 手工归档的批次子目录布局    <SR输出>/<批次>/xxx_2x.jpg
      → <SR输出 同级>/SR对比图/<批次>/xxx_2x_对比.png
    不在 SR输出 结构下时退到与 JPG 同目录。"""
    p = Path(jpg_path)
    if p.parent.name == 'SR输出':
        return p.parent.parent / 'SR对比图' / p.stem / f'{p.stem}_对比.png'
    if p.parent.parent.name == 'SR输出':
        return p.parent.parent.parent / 'SR对比图' / p.parent.name / f'{p.stem}_对比.png'
    return p.parent / f'{p.stem}_对比.png'


def _render_compare(single_rgb, composite_rgb, labels, out_png, long_side=2200):
    """双图对比画布：单帧（同管线渲染）与合成成品整幅并排。

    两面板各自缩到 long_side 宽——内容尺度一致，可直接比噪声/锐度；
    定点细节裁切对比用 quad_compare 模块的 CLI（--ref/--panel/--spot），
    这里要的是免操作。single_rgb/composite_rgb 均 RGB u8，尺寸可以不同（各自缩放）。"""
    import quad_compare
    h, w = composite_rgb.shape[:2]
    cw = min(long_side, w)
    ch = max(1, round(h * cw / w))
    panels = []
    for img in (single_rgb, composite_rgb):
        p = cv2.resize(img, (cw, ch), interpolation=cv2.INTER_AREA)
        panels.append(cv2.cvtColor(p, cv2.COLOR_RGB2BGR))
    canvas = quad_compare.compose_grid(list(zip(labels[:2], panels)), title=labels[2])
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(out_png, canvas.save)
    return out_png


def _tolerate_console_encoding():
    """放宽标准流的编码错误处理。

    控制台/重定向若是 GBK，'单应✓' 里的 U+2713 无法编码，print 会抛
    UnicodeEncodeError 把整组判成失败（2026-11-11 批量实测：5 组因此失败）。
    只改 errors，不改编码，任何符号都不会中断合成。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors='replace')
        except (AttributeError, ValueError):
            pass


def process(input_folder=None, output_path=None, scale=2, max_frames=16, max_shift=0.0,
            use_deghost=True, sharpen=0.3, use_denoise=False, denoise_strength=5,
            use_legacy=False, tile=1024, threads=0, master_scale=None, output_dng=None,
            rl_sharpen=True, blur_gate=True, sharp_gate=True,
            use_homography=True, use_noise_weight=True, use_local_align=True,
            exposure_weight=True,
            files=None, use_subject_roi=True, subject_deconv_iters=24,
            subject_enhance=True, compare_out=False, compare_long_side=2200,
            archive_ratio=None, keep_raw_count=1, dng_compression='jpeg_lossless',
            write_jpg=True, strict_gates=True):
    """output_dng：True/False 显式控制；None=自动（全 RAW 组 + ExifTool 可用则 DNG）。

    DNG 模式：线性相机域融合，输出 Linear DNG 母版 + sRGB JPG 预览，
    不做锐化/降噪/gamma/自动拉伸（调色全部留给 LR，白平衡可调 Kelvin）。
    JPG 组或 ExifTool 缺失时回退 sRGB TIF+JPG。

    files：显式文件清单（Path/str 列表）。给出时跳过 input_folder 扫描——
    GUI 按组直接传清单，不再拷贝临时文件夹。
    compare_out：成品之外再出一张双图对比（中位锐度单帧 vs 合成，同一渲染
    管线），写到 SR对比图/<批次>/ 镜像目录（SR输出 会被 LR 整目录扫描，
    对比图不能放进去；不在该结构下时退到与 JPG 同目录）。
    主体 ROI（月亮）路径不生成整幅对比图。
    archive_ratio：归档体积参考（GUI/CLI 为 0.5），不强制缩小母版或阻止输出。
    keep_raw_count：归档清单标记保留最好的 1 或 2 张 RAW；永不自动删片。
    write_jpg：False 时只出 Linear DNG 母版，跳过 RL 锐化 + 全尺寸渲染 +
    JPEG 编码（45MP 组约省 50s），JPG 交付物由用户在 Lightroom 里自己出。
    """
    _tolerate_console_encoding()
    if threads and threads > 0:
        # 限制计算线程数（如只用 P 核 8 线程，控制功耗温度；0 = 全部核心）
        cv2.setNumThreads(int(threads))
    print("=" * 60)
    print("手持多帧超分辨率合成")
    print("=" * 60)

    t0 = time.time()

    if files:
        raw_files = [Path(p) for p in files]
    else:
        if input_folder is None:
            # files 为空且没给目录：直接说清楚，别让 Path(None) 抛莫名 TypeError
            raise ValueError("未提供输入：files 为空且未指定 input_folder")
        raw_files = find_input_files(input_folder)
    n = len(raw_files)
    if output_path is None and n:
        from sr_archive import burst_name
        parents = {p.resolve().parent for p in raw_files}
        if len(parents) != 1:
            raise ValueError('照片来自多个文件夹，请明确指定输出位置')
        output_path = str(next(iter(parents)) / (burst_name(raw_files) + '.tif'))
    if output_path is not None:
        Path(output_path).resolve().parent.mkdir(parents=True, exist_ok=True)
    ranking_rows, ranking_path = [], None
    archive_sources = list(raw_files)
    archive_best = None
    archive_kept = []
    geometry = {}

    def finish(outputs):
        """归档清单只登记预算与结构状态，永不自动授权删除。"""
        outputs = dict(outputs, ranking=str(ranking_path), quality_ranking=ranking_rows)
        if archive_ratio is None:
            return outputs
        import json
        from sr_archive import archive_report
        report = archive_report(archive_sources, archive_best,
                                outputs['master'], outputs.get('jpg'), ratio=archive_ratio,
                                verify=verify_sr_output, retained_raws=archive_kept,
                                base_dir=Path(_output_base(output_path)).parent)
        _ref = Path(raw_files[ref_idx]).resolve()
        try:
            _ref_rel = _ref.relative_to(Path(report['base_dir'])).as_posix()
        except ValueError:
            _ref_rel = None
        report.update(reference_frame=str(_ref), reference_frame_rel=_ref_rel,
                      quality_ranking=ranking_rows,
                      geometry=geometry,
                      parameters={'scale': scale, 'master_scale_requested': master_scale,
                                  'max_frames': max_frames, 'archive_ratio': archive_ratio,
                                  'keep_raw_count': keep_raw_count, 'dng_compression': dng_compression,
                                  'use_homography': use_homography, 'use_local_align': use_local_align,
                                  'use_noise_weight': use_noise_weight, 'rl_sharpen': rl_sharpen})
        report_path = Path(_output_base(output_path) + '_归档清单.json')
        _atomic_write(report_path, lambda tmp: Path(tmp).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8'))
        print(f"  归档清单: {report_path}（含{len(archive_kept)}张保留RAW {report['total_ratio']:.1%}，{report['size_note']}；待人工复核）")
        if report['status'] == 'blocked':
            raise ValueError('归档验收未通过：成品结构不合格，原片全部保留')
        return dict(outputs, archive=str(report_path), best_raw=str(archive_best),
                    retained_raws=[str(p) for p in archive_kept])

    if archive_ratio is not None:
        if keep_raw_count not in (1, 2):
            raise ValueError('保留RAW数量只能选择1或2张')
        from sr_archive import _ratio
        archive_ratio = _ratio(archive_ratio)
        if (output_dng is False or use_legacy
                or any(p.suffix.lower() not in RAW_EXTS for p in raw_files)):
            raise ValueError('归档模式需要 RAW 素材和内置 DNG 底片管线')
    if n == 0:
        raise ValueError("输入文件数为 0：没有可合成的帧")
    if n < 4:
        # 与各管线的合成门槛一致（去鬼影/中位数锚定至少 4 帧），提前报错
        # 好过跑到重建期报一句误导性的"画面内容大幅移动"
        raise ValueError(
            f"输入仅 {n} 帧：多帧合成至少需要 4 帧，请补充连拍或改用单张最佳帧")
    scale = float(scale)
    print(f"  文件数: {n}")
    est_full_w = 0
    if not max_shift:
        try:
            import rawpy
            with rawpy.imread(str(raw_files[0])) as _r:
                _sz = _r.sizes
            est_full_w = max(_sz.width, _sz.height)
            max_shift = max(150, int(0.08 * est_full_w))
        except Exception:
            try:
                from PIL import Image
                with Image.open(raw_files[0]) as _im:
                    est_full_w = max(_im.size)
            except Exception:
                est_full_w = 0
            max_shift = float(max(150, int(0.08 * est_full_w))) if est_full_w > 0 else 150.0
    elif est_full_w <= 0:
        try:
            from PIL import Image
            with Image.open(raw_files[0]) as _im:
                est_full_w = max(_im.size)
        except Exception:
            est_full_w = 0
    print(f"  位移剔除上限: {max_shift}px（0=自动：画面最大边 8%，保底 150）")

    # 找最佳参考帧 + 对齐
    print("\n[1/4] 找最佳参考帧并对齐...")
    _t1 = time.time()
    ref_idx = find_best_ref_frame(raw_files, half_size=True, workers=threads)
    try:
        _align_ret = align_all_frames(
            raw_files, ref_idx, half_size=True, workers=threads, return_responses=True
        )
    except TypeError:
        _align_ret = align_all_frames(raw_files, ref_idx, half_size=True, workers=threads)
    if len(_align_ret) == 3:
        shifts, sharp_scores, phase_resps = _align_ret
    else:
        shifts, sharp_scores = _align_ret
        phase_resps = [1.0] * len(raw_files)
    from sr_archive import quality_ranking, ranking_text
    ranking_rows = quality_ranking(archive_sources, sharp_scores)
    ranking_path = Path(_output_base(output_path) + '_质量排序.txt')
    ranking_body = ranking_text(ranking_rows)
    _atomic_write(ranking_path, lambda tmp: Path(tmp).write_text(ranking_body, encoding='utf-8-sig'))
    print(ranking_body)
    print(f'  完整质量排序: {ranking_path}')
    if archive_ratio is not None:
        ranked = sorted(range(len(archive_sources)), key=lambda i: (-sharp_scores[i], str(archive_sources[i])))
        archive_kept = [archive_sources[i].resolve() for i in ranked[:keep_raw_count]]
        archive_best = archive_kept[0]
        print(f'  建议保留原片: {", ".join(p.name for p in archive_kept)}（独立于对齐参考帧；不移动、不删除）')
    ref_score = sharp_scores[ref_idx] if sharp_scores else None
    print(f"  [计时] 预对齐 {time.time() - _t1:.1f}s")

    # 打印位移统计
    dxs = [s[0] for s in shifts]
    dys = [s[1] for s in shifts]
    dists = [(s[0]**2+s[1]**2)**0.5 for s in shifts]
    print(f"  位移范围: dx [{min(dxs):.2f}, {max(dxs):.2f}], dy [{min(dys):.2f}, {max(dys):.2f}]")
    print(f"  距离范围: {min(dists):.2f} ~ {max(dists):.2f} px")
    print(f"  亚像素分布:")
    for i, (f, (dx, dy)) in enumerate(zip(raw_files, shifts)):
        frac_x = abs(dx) % 1
        frac_y = abs(dy) % 1
        dist = (dx**2+dy**2)**0.5
        print(f"    {f.name}: dx={dx:+.2f} dy={dy:+.2f} dist={dist:.2f}px  "
              f"亚像素=({frac_x:.3f},{frac_y:.3f})")

    # 前置防误合保护（复用 sr_suggest 组内自适应相位门限与单向接片判据；手动强制合成时仅告警不阻断）
    if not use_legacy:
        from sr_suggest import check_panorama_sweep_shifts, phase_response_threshold
        resp_thr = phase_response_threshold(
            [phase_resps[i] for i in range(len(raw_files)) if i != ref_idx]
        )
        valid_resp_idx = [i for i in range(len(raw_files))
                          if i == ref_idx or phase_resps[i] >= resp_thr]
        if len(valid_resp_idx) < 4:
            if strict_gates:
                raise ValueError(
                    f"画面变动或换构图过大（相位相关性过低，门限 {resp_thr:.3f}），"
                    f"同景有效帧仅 {len(valid_resp_idx)} 张（需≥4）"
                )
            ranked_resp = sorted(range(len(raw_files)),
                                 key=lambda idx: (idx != ref_idx, -float(phase_resps[idx])))
            valid_resp_idx = sorted(ranked_resp[:min(len(raw_files), max(4, len(valid_resp_idx)))])
            print(f"  [强制合成] 相位相关有效帧不足 4 张，已保留响应最高的 {len(valid_resp_idx)} 帧继续尝试")
        if len(valid_resp_idx) >= 4:
            span_ref = float(est_full_w) if est_full_w > 0 else max(float(max_shift) / 0.08, 320.0)
            v_steps = [
                (shifts[valid_resp_idx[k + 1]][0] - shifts[valid_resp_idx[k]][0],
                 shifts[valid_resp_idx[k + 1]][1] - shifts[valid_resp_idx[k]][1])
                for k in range(len(valid_resp_idx) - 1)
            ]
            is_sweep, net_frac, _ = check_panorama_sweep_shifts(v_steps, span_ref)
            if is_sweep:
                if strict_gates:
                    raise ValueError(
                        f"疑似接片或单向摇摄扫景（单向平移占画幅 {net_frac:.0%}），不适合超分合成"
                    )
                print(f"  [强制合成] 检测到疑似单向摇摄（占画幅 {net_frac:.0%}），已按手动选择跳过接片拦截")
        if len(valid_resp_idx) < len(raw_files):
            dropped_low = [raw_files[i].name for i in range(len(raw_files)) if i not in set(valid_resp_idx)]
            print(f"  [剔除] 相位相关性过低 (<{resp_thr:.3f}, {len(dropped_low)} 帧): {', '.join(dropped_low)}")
            raw_files = [raw_files[i] for i in valid_resp_idx]
            shifts = [shifts[i] for i in valid_resp_idx]
            sharp_scores = [sharp_scores[i] for i in valid_resp_idx] if sharp_scores else sharp_scores
            ref_idx = valid_resp_idx.index(ref_idx)

    # 选择最佳帧（平面 2x2 拜耳 RAW 采用周期 2.0 同步覆盖色彩晶胞与亚像素；探测结果复用于后续重建避免二次打开文件）
    is_bayer_candidate = (not use_legacy and output_dng is not False
                          and all(sr_bayer.probe_bayer_raw(f) for f in raw_files))
    print(f"\n[2/4] 选择最佳 {max_frames} 帧...")
    all_frames = list(raw_files)          # 主体 ROI 路径保留全组候选
    selected_indices, raw_files, shifts, ref_idx = select_best_frames(
        raw_files, shifts, ref_idx, max_frames, max_shift,
        sharp=sharp_scores, sharp_gate=sharp_gate,
        phase_period=(2.0 if is_bayer_candidate else 1.0),
    )
    # select_best_frames 会缩短 raw_files 但不回传筛选后的锐度分——
    # selected_indices 是原始清单口径，按它映射回全量分数才能逐帧对应
    # （此前索引错位，自动对比的"中位锐度帧"可能选到实际是糊片的帧）
    if sharp_scores is not None and len(sharp_scores) != len(raw_files):
        sharp_scores = [sharp_scores[i] for i in selected_indices]
    # 门控豁免参考帧，但重建不能锚在糊帧上（糊参考让所有帧的残差失真）：
    # 参考帧得分低于门限时，在保留帧里重选参考并重新预对齐。
    if (sharp_gate and sharp_scores is not None and ref_score is not None
            and ref_score < SHARP_GATE_RATIO * max(sharp_scores)):
        print(f"  [锐度门控] 参考帧锐度 {ref_score:.3f} 低于门限，保留帧中重选参考帧")
        ref_idx = find_best_ref_frame(raw_files, half_size=True, workers=threads)
        shifts, sharp_scores = align_all_frames(raw_files, ref_idx, half_size=True, workers=threads)
    print(f"  使用 {len(raw_files)} 帧, 参考帧: {raw_files[ref_idx].name}")

    # DNG 可用性判定（需在重建前定：决定解码色彩域）
    et = None
    try:
        from exif_reader import find_exiftool
        et = find_exiftool()
    except Exception:
        et = None
    dng_meta = None
    as_shot_neutral = None
    use_dng = False
    use_bayer_direct = False
    if output_dng is not False and et and not use_legacy:
        if all(Path(str(f)).suffix.lower() in RAW_EXTS for f in raw_files):
            dng_meta = extract_dng_metadata(raw_files[ref_idx])
            if dng_meta:
                # 筛选后的 raw_files 是上方已探测集合的子集，直接复用结果免去每个文件重复 rawpy.imread
                use_bayer_direct = bool(is_bayer_candidate)
                if use_bayer_direct:
                    as_shot_neutral = sr_bayer.extract_bayer_wb_neutral(raw_files[ref_idx])
                if as_shot_neutral is None:
                    # 非拜耳 RAW 兜底：实测比值优先，回退 1/cam_mul
                    as_shot_neutral = measure_as_shot_neutral(raw_files[ref_idx])
                if as_shot_neutral is None:
                    import rawpy as _rp
                    with _rp.imread(str(raw_files[ref_idx])) as _raw:
                        as_shot_neutral = neutral_from_cam_mul(_raw.camera_whitebalance)
                use_dng = as_shot_neutral is not None
    if archive_ratio is not None and not use_dng:
        raise ValueError('归档模式的 DNG 母版不可用：请检查 ExifTool 和 RAW 元数据，不回退 TIFF')
    # ===== 小主体 ROI 路径（月亮/行星：暗背景上的亮小目标）=====
    # 通用链路是为"整帧都有内容"的手持风景连拍设计的：对齐/光度/去鬼影/预览
    # 拉伸全部按整帧统计。月亮这类画面 99% 是黑天空、主体只有几百像素时，
    # 这些统计全部失真（预览被拉成白饼、输出是 99.6% 黑的巨幅画布）。
    # 检测到该形态就切 ROI 路径：以主体为中心裁窗、平移+旋转亚像素配准、
    # 主体内光度归一、细网格融合、按主体中位定标渲染。
    if use_subject_roi and not use_legacy:
        try:
            # 注意 ref_idx 是筛选后清单的下标：all_frames 是全组清单，
            # 混用会检测到别的帧上（锐度门控剔过中间帧时必然错位）
            _g = read_raw_as_gray(raw_files[ref_idx], half_size=True)
            _subj = sr_moon.detect_bright_subject(_g)
        except Exception:
            _subj = None
        if _subj is not None:
            print(f"\n[检测] 暗背景亮小主体：直径 {_subj['r']*4:.0f}px "
                  f"（占画面 {_subj['frac']*100:.2f}%，对比度 {_subj['contrast']:.0f}x）"
                  f" → 走主体 ROI 堆栈路径")
            # ROI 路径是通用管线的增强旁路：与"返回 False 回退"同一契约，
            # 执行中抛异常（解码失败等）也不得炸掉整组，带原因回退；
            # 成品文件名两边一致，回退重写即覆盖，不会残留半成品。
            try:
                _roi = process_subject_roi(
                    all_frames, ref_idx, output_path, scale,
                    use_dng, dng_meta, as_shot_neutral, et,
                    pad=SUBJECT_PAD, max_frames=max_frames,
                    deconv_iters=subject_deconv_iters,
                    sharpen_preview=rl_sharpen,
                    wavelet_gains=(SUBJECT_WAVELET_GAINS
                                   if subject_enhance else ()),
                    local_contrast=(SUBJECT_LOCAL_CONTRAST
                                    if subject_enhance else 0.0),
                    workers=threads, dng_compression=dng_compression, write_jpg=write_jpg)
            except Exception as _exc:                     # noqa: BLE001
                print(f"  [回退] 主体 ROI 路径异常（{_exc or type(_exc).__name__}），"
                      "改用通用管线")
            else:
                if _roi:
                    return finish(_roi)
                print("  [回退] 主体 ROI 路径未完成，改用通用管线")

    if output_dng and not use_dng and not use_legacy:
        print("  提示: DNG 母版不可用（JPG 组 / 缺 ExifTool / 元数据异常），输出 sRGB TIF")

    # 超分重建
    mode_desc = ('旧版对齐融合' if use_legacy
                 else ('引导式拜耳核回归直融' if (use_dng and use_bayer_direct) else 'SR网格鲁棒融合'))
    print(f"\n[3/4] 超分辨率重建 (x{scale:g}, {mode_desc}"
          f"{', 线性相机域' if use_dng else ''})...")
    _t3 = time.time()
    if use_legacy:
        sr_result, (orig_w, orig_h) = reconstruct_legacy(raw_files, shifts, ref_idx, scale, use_deghost)
    else:
        sr_result, (orig_w, orig_h) = reconstruct(raw_files, shifts, ref_idx, scale, use_deghost,
                                                  tile, camera_linear=use_dng, blur_gate=blur_gate,
                                                  use_homography=use_homography,
                                                  use_noise_weight=use_noise_weight,
                                                  use_local_align=use_local_align,
                                                  use_exposure_weight=exposure_weight,
                                                  workers=threads,
                                                  metadata=geometry,
                                                  bayer_direct=(use_dng and use_bayer_direct),
                                                  strict_gates=strict_gates)
    print(f"  [计时] 重建合计 {time.time() - _t3:.1f}s")

    base = _output_base(output_path)
    ref_frame = raw_files[ref_idx]

    if use_dng:
        # [4/4] Linear DNG 母版：不做锐化/降噪/gamma/自动拉伸，白平衡与调色留给 LR
        print("\n[4/4] 输出 Linear DNG 母版（线性数据，调色/降噪/锐化全部留给 LR）...")
        out_h, out_w = sr_result.shape[:2]
        _tout = time.time()
        arr_u16 = (np.clip(sr_result, 0, 1) * 65535.0 + 0.5).astype(np.uint16)
        print(f"  [计时] 量化 {time.time() - _tout:.1f}s")
        # 拜耳直融数据处于严格无烙印传感器原生域，直接采用 Bradford DNG 标准色彩矩阵渲染预览；
        # 非拜耳回退分支仍兼容实测仿射变换。
        if use_bayer_direct:
            transform = dng_camera_to_srgb(dng_meta['matrix'], as_shot_neutral)
        else:
            transform = derive_camera_to_srgb(ref_frame)
        if transform is None:
            transform = dng_camera_to_srgb(dng_meta['matrix'], as_shot_neutral) or (np.eye(3), np.zeros(3))
        jpg_path = base + f'_{scale:g}x.jpg' if write_jpg else None
        preview = None
        if write_jpg:
            if rl_sharpen:
                print("  JPG:  RL 反卷积锐化（12 iter, σ=1.0）...")
                _tr = time.time()
                preview_jpg_src = rl_deconvolve_u16(arr_u16, workers=threads
                                                    ).astype(np.float32) / 65535.0
                print(f"  [计时] 锐化 {time.time() - _tr:.1f}s")
            else:
                preview_jpg_src = sr_result
            _tp = time.time()
            preview = render_srgb_preview(preview_jpg_src, transform, stretch=True)
            _write_jpg(jpg_path, preview)
            print(f"  [计时] 预览渲染+JPG 编码 {time.time() - _tp:.1f}s")
            copy_exif_from_frame(et, ref_frame, jpg_path, width=out_w, height=out_h)
            jpg_mb = Path(jpg_path).stat().st_size / (1024*1024)
            print(f"  JPG:  {jpg_path} ({jpg_mb:.0f}MB, sRGB 预览)")
        else:
            print("  JPG:  已关闭（只出 DNG 母版，调色交给 Lightroom）")
        mw, mh, ms = _master_output_size(out_w, out_h, scale, master_scale)
        if (mw, mh) == (out_w, out_h):
            master_u16 = arr_u16
            master_label = f'{scale:g}x'
        else:
            master_u16 = cv2.resize(arr_u16, (mw, mh), interpolation=cv2.INTER_AREA)
            master_label = f'{ms:g}x'
            print(f"  母版降采样: {out_w}x{out_h} -> {mw}x{mh}"
                  f"（{master_label}，线性域 INTER_AREA）")
        # 内嵌预览用"相机口径"渲染（rawpy + 相机白平衡 + sRGB），而不是再用
        # 我们的 camera->sRGB 实测仿射：那个仿射是用一张参考帧拟合的，夜景这种
        # 暗、颜色单一的画面拟合会跑偏——2026-11-11 实测内嵌预览天空
        # [24.7,24.4,26.4]（洗白），而同一 DNG 按标签渲染是 [12.4,10.3,17.1]。
        # 缩略图/网格里看到的偏色主要就是它。
        preview_master = _camera_look_preview(ref_frame, out_w, out_h,
                                              geometry_crop=geometry.get('crop_xywh'),
                                              max_side=4096)
        if preview_master is None:      # 解码失败就退回旧的渲染口径
            _pm = master_u16
            _pm_side = max(_pm.shape[:2])
            if _pm_side > 4096:
                _s = 4096 / _pm_side
                _pm = cv2.resize(_pm, (max(1, round(_pm.shape[1] * _s)),
                                       max(1, round(_pm.shape[0] * _s))),
                                 interpolation=cv2.INTER_AREA)
            preview_master = render_srgb_preview(
                _pm.astype(np.float32) / 65535.0, transform, stretch=False)
        dng_path = base + f'_{master_label}.dng'
        _td = time.time()
        if not write_linear_dng(dng_path, master_u16, dng_meta['matrix'], as_shot_neutral,
                                dng_meta['model'], et,
                                preview_rgb=preview_master, orig_raw_name=ref_frame.name,
                                compression=dng_compression, workers=threads):
            raise RuntimeError(f"DNG 写入失败: {dng_path}")
        print(f"  [计时] DNG 写入 {time.time() - _td:.1f}s")
        dng_mb = Path(dng_path).stat().st_size / (1024*1024)
        if copy_exif_from_frame(et, ref_frame, dng_path, width=mw, height=mh):
            print(f"  DNG:  {dng_path} ({mw}x{mh}, {dng_mb:.0f}MB, "
                  f"Linear DNG 母版, 完整EXIF已继承)")
        else:
            print(f"  DNG:  {dng_path} ({mw}x{mh}, {dng_mb:.0f}MB, Linear DNG 母版)")

        if compare_out and write_jpg:
            _tc = time.time()
            try:
                med = archive_best or _median_sharp_frame(sharp_scores, raw_files, ref_idx)
                quality_label = '最佳保留帧' if archive_ratio is not None else '中位锐度'
                print(f"  对比: 单帧取 {med.name}（{quality_label}，同管线渲染）...")
                # 放大到合成尺寸再渲染会造 ~900MB 的 float32 中间图；改为原生解码、
                # 同一色彩变换与渲染口径，交由 _render_compare 统一缩放（内容尺度一致）
                if use_bayer_direct:
                    single = sr_bayer.build_reference_guide(med).astype(np.float32) / 65535.0
                    c_xywh = geometry.get('crop_xywh')
                    if c_xywh:
                        cx0, cy0, cw, ch = [int(v) for v in c_xywh]
                        single = single[cy0:cy0 + ch, cx0:cx0 + cw]
                else:
                    single = read_raw_camera_linear(med).astype(np.float32)
                single_prev = render_srgb_preview(single, transform, stretch=True)
                del single
                cmp_png = _render_compare(
                    single_prev, preview,
                    (f'单帧（{quality_label} {Path(med).stem}）', f'{len(raw_files)} 帧合成',
                     f'{Path(base).name} —— 左：单帧；右：{len(raw_files)} 帧合成（同一渲染管线）'),
                    _compare_output_path(jpg_path), compare_long_side)
                print(f"  对比: {cmp_png}（{time.time() - _tc:.1f}s）")
            except Exception as exc:                      # noqa: BLE001
                # 成品已落盘，对比图失败不该让整组被判失败
                print(f"  对比: 生成失败（成品不受影响）: {exc}")

        elapsed = time.time() - t0
        print(f"\n{'=' * 60}")
        if write_jpg:
            print(f"完成！ {orig_w}x{orig_h} → {out_w}x{out_h} ({scale:g}x JPG) / "
                  f"{mw}x{mh} (DNG 母版)")
        else:
            print(f"完成！ {orig_w}x{orig_h} → {mw}x{mh} (DNG 母版，未出 JPG)")
        print(f"耗时: {elapsed:.1f} 秒")
        print(f"{'=' * 60}")
        outputs = {'master': dng_path}
        if write_jpg:
            outputs['jpg'] = jpg_path
        return finish(outputs)

    # 后处理
    print("\n[4/4] 后处理...")
    if sharpen > 0:
        sr_result = enhance_sharpness(sr_result, strength=sharpen)
    if use_denoise:
        sr_result = denoise(sr_result, strength=denoise_strength)

    # gamma + 自动亮度：与 render_srgb_preview 同口径（亮度分位拉伸 + 白点
    # 锚定 + 软肩），抽成 _gamma_autostretch 供自动对比单帧共用
    sr_result = _gamma_autostretch(sr_result)

    # 从参考帧读取 EXIF
    exif_data = {}
    try:
        import exifread
        ref_path = str(raw_files[ref_idx])
        with open(ref_path, 'rb') as f:
            tags = exifread.process_file(f, details=False)
            for key, val in tags.items():
                exif_data[key] = str(val)
    except Exception:
        pass

    # 构造 JPG 的 EXIF（piexif 只支持 JPEG；快门/ISO/镜头等完整信息保留在 JPG）
    exif_bytes = None
    try:
        import piexif

        def to_int(s):
            try:
                return int(float(str(s).split(',')[0].split('/')[0]))
            except (ValueError, TypeError):
                return None

        zeroth = {
            piexif.ImageIFD.Make: exif_data.get("Image Make", "").encode(),
            piexif.ImageIFD.Model: exif_data.get("Image Model", "").encode(),
            piexif.ImageIFD.Software: b"SuperRes Tool",
        }
        exif = {}
        if "EXIF DateTimeOriginal" in exif_data:
            exif[piexif.ExifIFD.DateTimeOriginal] = exif_data["EXIF DateTimeOriginal"].encode()
        if "EXIF ExposureTime" in exif_data:
            r = _parse_rational(exif_data["EXIF ExposureTime"])
            if r:
                exif[piexif.ExifIFD.ExposureTime] = r
        iso = to_int(exif_data.get("EXIF ISOSpeedRatings"))
        if iso is not None:
            exif[piexif.ExifIFD.ISOSpeedRatings] = iso
        if "EXIF FocalLength" in exif_data:
            r = _parse_rational(exif_data["EXIF FocalLength"])
            if r:
                exif[piexif.ExifIFD.FocalLength] = r
        f35 = to_int(exif_data.get("EXIF FocalLengthIn35mmFilm"))
        if f35 is not None:
            exif[piexif.ExifIFD.FocalLengthIn35mmFilm] = f35
        if "EXIF LensModel" in exif_data:
            exif[piexif.ExifIFD.LensModel] = exif_data["EXIF LensModel"].encode()
        if "EXIF LensMake" in exif_data:
            exif[piexif.ExifIFD.LensMake] = exif_data["EXIF LensMake"].encode()

        exif_bytes = piexif.dump({"0th": zeroth, "Exif": exif})
    except Exception as e:
        print(f"  JPG EXIF 构造失败: {e}")

    # 完整 EXIF 继承：优先用 ExifTool 把参考帧 EXIF 整体拷到输出（含镜头型号，
    # Lightroom 据此自动挂镜头矫正配置；连拍各帧 EXIF 一致，取参考帧即可）。
    # ExifTool 不可用/失败时回退：JPG 走 piexif 基础字段，TIFF 保持 tifffile extratags。
    # （et / ref_frame 已在 DNG 判定阶段就绪）
    out_h, out_w = sr_result.shape[:2]

    # 保存调色母版与 JPG（母版可选缩放 TIF，LR/PS 可完整调色；JPG 全尺寸分享用）
    exif_tags = build_tiff_exif_tags(exif_data)
    master_path = tiff_path = None   # 二选一：缩母版 TIF 或全尺寸 TIF（返回值用）
    if master_scale and float(master_scale) < float(scale):
        k = float(master_scale) / float(scale)
        mh, mw = round(sr_result.shape[0] * k), round(sr_result.shape[1] * k)
        master = cv2.resize(sr_result, (mw, mh), interpolation=cv2.INTER_AREA)
        master = (np.clip(master, 0, 1) * 65535.0 + 0.5).astype(np.uint16)
        master_path = f'{base}_{master_scale}x.tif'
        # zlib 无损压缩: 1.5x 母版约 250-350MB（全尺寸 2x 无压缩要 1GB）
        _atomic_write(master_path, lambda tmp: tifffile.imwrite(
            tmp, master, extratags=exif_tags, compression='zlib'))
        if et and copy_exif_from_frame(et, ref_frame, master_path, width=mw, height=mh):
            print(f"  调色母版 TIF: {master_path} ({mw}x{mh}, "
                  f"{Path(master_path).stat().st_size/(1024*1024):.0f}MB, 完整EXIF已继承)")
        else:
            print(f"  调色母版 TIF: {master_path} ({mw}x{mh}, "
                  f"{Path(master_path).stat().st_size/(1024*1024):.0f}MB)")
    else:
        # tifffile 按数组通道顺序原样写入，必须保持 RGB（不能转 BGR，否则红蓝互换）
        # zlib 无损压缩（与 1.5x 母版一致）：2x 无压缩 16bit 动辄数百 MB~1GB，
        # 默认产物不该这么占磁盘（2026-10-26 用户定调：默认要适合大多数人）
        tiff_path = base + '.tif'
        img_tiff = (np.clip(sr_result, 0, 1) * 65535.0 + 0.5).astype(np.uint16)
        _atomic_write(tiff_path, lambda tmp: tifffile.imwrite(
            tmp, img_tiff, extratags=exif_tags, compression='zlib'))
        del img_tiff
        tiff_size = Path(tiff_path).stat().st_size / (1024*1024)
        if et and copy_exif_from_frame(et, ref_frame, tiff_path, width=out_w, height=out_h):
            print(f"  TIFF: {tiff_path} ({tiff_size:.0f}MB, 完整EXIF已继承)")
        else:
            print(f"  TIFF: {tiff_path} ({tiff_size:.0f}MB)")

    # 保存 JPG（预览用；imencode+直写，中文路径安全，失败即抛清晰错误）
    jpg_path = base + f'_{scale:g}x.jpg'
    _write_jpg(jpg_path, (np.clip(sr_result, 0, 1) * 255 + 0.5).astype(np.uint8))

    # 复制 EXIF 到 JPG：优先参考帧完整字段，回退 piexif 基础字段
    if et and copy_exif_from_frame(et, ref_frame, jpg_path, width=out_w, height=out_h):
        pass
    elif exif_bytes:
        try:
            piexif.insert(exif_bytes, jpg_path)
        except Exception as e:
            print(f"  JPG EXIF 写入失败: {e}")

    jpg_size = Path(jpg_path).stat().st_size / (1024*1024)
    print(f"  JPG:  {jpg_path} ({jpg_size:.0f}MB)")

    if compare_out:
        _tc = time.time()
        try:
            med = _median_sharp_frame(sharp_scores, raw_files, ref_idx)
            print(f"  对比: 单帧取 {med.name}（中位锐度，同管线渲染）...")
            # 与重建输入同一解码 + _gamma_autostretch 同一拉伸口径（不锐化——
            # 对比的是"没有 SR 时你手上有什么"）
            single_u8 = (np.clip(_gamma_autostretch(read_raw_full(med)), 0, 1)
                         * 255 + 0.5).astype(np.uint8)
            cmp_png = _render_compare(
                single_u8, (np.clip(sr_result, 0, 1) * 255 + 0.5).astype(np.uint8),
                (f'单帧（中位锐度 {Path(med).stem}）', f'{len(raw_files)} 帧合成',
                 f'{Path(base).name} —— 左：单帧；右：{len(raw_files)} 帧合成（同一渲染管线）'),
                _compare_output_path(jpg_path), compare_long_side)
            print(f"  对比: {cmp_png}（{time.time() - _tc:.1f}s）")
        except Exception as exc:                          # noqa: BLE001
            # 成品已落盘，对比图失败不该让整组被判失败
            print(f"  对比: 生成失败（成品不受影响）: {exc}")

    elapsed = time.time() - t0
    sr_h, sr_w = sr_result.shape[:2]
    print(f"\n{'=' * 60}")
    print(f"完成！ {orig_w}x{orig_h} → {sr_w}x{sr_h}")
    print(f"耗时: {elapsed:.1f} 秒")
    print(f"{'=' * 60}")
    return finish({'jpg': jpg_path, 'master': master_path or tiff_path})


def run_batch(groups, out_dir=None, process_kwargs=None, *, compare_out=False,
              log=None, progress=None, stop_requested=None, group_started=None,
              portrait_gate=False, group_kwargs=None):
    """断点可恢复的逐组批量合成：GUI 与外部编排共用的主线入口。

    groups: [(标签, [帧文件路径...]), ...]。标签即成品文件名前缀（如 "组01_153833"），
    **必须跨次运行稳定**——恢复靠它和登记表对上号；不含路径分隔符、不以
    其他组的标签为前缀（组号用两位数字保证）。
    process_kwargs: 透传 process() 的公共参数（scale/max_frames/use_deghost/...）；
    threads 不参与参数指纹（只影响快慢，不影响输出内容）。
    compare_out: 是否生成同管线对比图，默认关闭（不参与指纹与验收）。
    log: 逐行日志回调（默认 print）；progress: 每组结束回调(已完成组数)。
    stop_requested: 组间停止回调；当前组输出及登记完成后才响应。
    group_started: 开始处理当前组时回调(序号, 总数, 标签)，用于界面计时。

    恢复规则（每组独立判定，详见 devdocs/批量恢复.md）：
      - 登记表 .sr_done.json 中 status=ok、参数指纹一致、且全部成品通过
        verify_sr_output 验收（尺寸/位深与登记时一致）→ 跳过；
      - 参数指纹不同 → 明确提示后重新处理；
      - 成品缺失/损坏/与登记不符 → 明确提示后重新处理；
      - 旧格式登记（无参数指纹）→ 无法证明参数一致，重新处理。
    成品全部经临时文件+原子替换落盘（_write_jpg/_atomic_write/write_linear_dng），
    中断最多留 .part 垃圾，不会出现半成品顶着成品名被登记表误判成功。
    每组结束立即把结果写入登记表（原子替换），单组失败/不适用不中断整批。
    返回汇总 dict：{ok, skipped, failed, unsuitable, seconds, failures}。
    """
    from sr_suggest import (group_fingerprint, load_done_registry,
                            params_fingerprint, record_group)
    from sr_archive import restore_ranking
    say = log or print
    if out_dir is None:
        parents = {Path(p).resolve().parent for _, files in groups for p in files}
        if len(parents) != 1:
            raise ValueError('照片来自多个目录或没有输入，请明确指定输出文件夹')
        out_dir = next(iter(parents))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base_kwargs = dict(process_kwargs or {})
    per_group_map = dict(group_kwargs or {})
    summary = {'ok': 0, 'skipped': 0, 'failed': 0, 'unsuitable': 0,
               'seconds': 0.0, 'failures': [], 'stopped': False, 'remaining': 0}
    n = len(groups)
    t_batch = time.time()
    say(f"批量合成 {n} 组 → {out_dir}")

    for k, (label, files) in enumerate(groups, 1):
        if stop_requested and stop_requested():
            summary.update(stopped=True, remaining=n - k + 1)
            say(f"已停止，剩余 {summary['remaining']} 组未处理；已完成组已登记。")
            break
        if not label or '/' in label or '\\' in label:
            raise ValueError(f"组标签不合法（须为不含路径分隔符的文件名前缀）：{label!r}")
        kwargs = dict(base_kwargs)
        if label in per_group_map and per_group_map[label]:
            kwargs.update(per_group_map[label])
        pfp = params_fingerprint({ key: val for key, val in kwargs.items() if key != 'threads' })
        fp = group_fingerprint([Path(p) for p in files])
        reg = load_done_registry(out_dir)      # 每组重读：上一组刚原子改写过
        entry = reg.get(fp) or {}
        base = out_dir / label

        # ---- 恢复判定：输入指纹已含文件名+大小，这里再核对参数与成品 ----
        if entry.get('status') == 'ok':
            if entry.get('params_fp') != pfp:
                say(f"[{k}/{n}] {label}: 参数与上次不同，重新处理")
            else:
                paths = [Path(entry[key]) for key in ('jpg', 'tif') if entry.get(key)]
                saved = entry.get('verify') or {}
                bad = []
                if kwargs.get('archive_ratio') is not None:
                    archive_path = entry.get('archive')
                    if not archive_path or not Path(archive_path).is_file():
                        bad.append('归档清单缺失')
                for p in paths:
                    ok, info = verify_sr_output(p)
                    if not ok:
                        bad.append(f"{p.name}: {info}")
                        continue
                    rec = saved.get(p.name) or {}
                    if (rec.get('width'), rec.get('height'), rec.get('bits')) != \
                            (info['width'], info['height'], info['bits']):
                        bad.append(f"{p.name}: 尺寸/位深与登记时不符（{info}）")
                if not paths:
                    bad.append("登记表里没有成品路径")
                if not bad:
                    last = entry.get('seconds')
                    say(f"[{k}/{n}] {label}: 已完成且输出验收通过，跳过"
                        + (f"（上次 {last:.0f}s）" if last else ""))
                    # 跳过不等于什么都不做：TXT 被删时用登记表排名补回，
                    # 绝不为补一张文本重跑整批 RAW（排名数据登记时已存档）
                    restore_ranking(entry, say)
                    summary['skipped'] += 1
                    if progress:
                        progress(k)
                    continue
                say(f"[{k}/{n}] {label}: 输出验收未通过，重新处理（{'；'.join(bad)}）")
        elif entry.get('status') in ('failed', 'skipped'):
            say(f"[{k}/{n}] {label}: 上次未完成（{entry.get('error', '原因不明')}），重试")

        # ---- 人像闸：人像连拍（漫展/合影）合成没有意义，先跳过（手动强制勾选组除外） ----
        if portrait_gate and kwargs.get('strict_gates', True):
            try:
                from sr_portrait import group_is_portrait
                is_port, pinfo = group_is_portrait(files)
            except Exception:                      # noqa: BLE001
                is_port, pinfo = False, {}
            if is_port:
                reason = (f"人像组（肤色 {pinfo.get('skin_pct', 0)}%、"
                          f"人脸高 {pinfo.get('face_h_pct', 0)}%、"
                          f"行人框 {pinfo.get('hog_boxes', 0)} 个；"
                          f"样例帧 {pinfo.get('frame', '')}），已按人像跳过")
                summary['unsuitable'] += 1
                summary['failures'].append((label, f"不适用：{reason}"))
                say(f"[{k}/{n}] {label}: {reason}")
                record_group(out_dir, fp, status='skipped', params_fp=pfp,
                             seconds=0.0, error=reason, label=label,
                             sources=[p.name for p in files])
                if progress:
                    progress(k)
                continue

        # ---- 处理单组 ----
        if group_started:
            group_started(k, n, label)
        say(f"[{k}/{n}] {label}: 合成中…（{len(files)} 帧）")
        t0 = time.time()
        try:
            outputs = process(files=[Path(p) for p in files],
                              output_path=str(base) + '.tif',
                              compare_out=compare_out, **kwargs)
        except ValueError as e:
            # 不适用（内容在动/帧数不足等）：不是故障，登记原因后不再反复重试
            summary['unsuitable'] += 1
            summary['failures'].append((label, f"不适用：{e}"))
            say(f"  [跳过] {e}")
            record_group(out_dir, fp, status='skipped', params_fp=pfp,
                         seconds=time.time() - t0, error=str(e), label=label,
                         sources=[p.name for p in files])
            if progress:
                progress(k)
            continue
        except Exception as e:                                # noqa: BLE001
            summary['failed'] += 1
            reason = str(e) or type(e).__name__
            summary['failures'].append((label, f"失败：{reason}"))
            say(f"  [失败] {reason}")
            record_group(out_dir, fp, status='failed', params_fp=pfp,
                         seconds=time.time() - t0, error=reason, label=label,
                         sources=[p.name for p in files])
            if progress:
                progress(k)
            continue
        secs = time.time() - t0

        # ---- 收集成品路径：process 的真值返回优先，认不出再按命名式兜底 ----
        outs = {}
        if isinstance(outputs, dict) and (outputs.get('jpg') or outputs.get('master')):
            if outputs.get('jpg'):
                outs['jpg'] = Path(outputs['jpg'])
            if outputs.get('master'):
                outs['master'] = Path(outputs['master'])
        else:
            # 旧返回值分支：按成品命名式匹配（标签前缀须唯一）
            say("  [提示] process 未返回成品路径，按命名式匹配成品")
            cands = sorted(out_dir.glob(f'{label}*.jpg'))
            masters = sorted(out_dir.glob(f'{label}*.tif')) + \
                sorted(out_dir.glob(f'{label}*.dng'))
            if cands:
                outs['jpg'] = cands[0]
            if masters:
                outs['master'] = masters[0]

        # ---- 输出验收：可读 + 尺寸 + 位深，通过才记成功 ----
        verify, bad = {}, []
        for role, p in outs.items():
            ok, info = verify_sr_output(p)
            verify[p.name] = info if ok else {'error': str(info)}
            if not ok:
                bad.append(f"{p.name}: {info}")
        if not outs:
            bad.append("找不到任何成品（JPG/DNG）")
        archive_path = outputs.get('archive') if isinstance(outputs, dict) else None
        if kwargs.get('archive_ratio') is not None and (
                not archive_path or not Path(archive_path).is_file()):
            bad.append('找不到归档清单')
        if bad:
            reason = "输出验收未通过：" + "；".join(bad)
            summary['failed'] += 1
            summary['failures'].append((label, reason))
            say(f"  [失败] {reason}")
            record_group(out_dir, fp, status='failed', params_fp=pfp,
                         seconds=secs, error=reason, verify=verify, label=label,
                         sources=[p.name for p in files])
            if progress:
                progress(k)
            continue

        record_group(out_dir, fp, status='ok', jpg=outs.get('jpg'),
                     tif=outs.get('master'), params_fp=pfp, seconds=secs,
                     verify=verify, label=label,
                     archive=archive_path,
                     best_raw=(outputs.get('best_raw') if isinstance(outputs, dict) else None),
                     retained_raws=(outputs.get('retained_raws') if isinstance(outputs, dict) else None),
                     ranking=(outputs.get('ranking') if isinstance(outputs, dict) else None),
                     quality_ranking=(outputs.get('quality_ranking') if isinstance(outputs, dict) else None),
                     sources=[p.name for p in files])
        summary['ok'] += 1
        done_names = [p.name for p in outs.values()]
        say(f"  完成 {secs:.0f}s -> {' / '.join(done_names)}")
        if progress:
            progress(k)

    summary['seconds'] = time.time() - t_batch
    say("\n==== 批量收尾 ====")
    say(f"成功 {summary['ok']} / 跳过(已完成) {summary['skipped']} / "
        f"失败 {summary['failed']} / 不适用 {summary['unsuitable']}"
        f"，总耗时 {summary['seconds']:.0f}s")
    if summary['failures']:
        say("未完成清单：")
        for lbl, why in summary['failures']:
            say(f"  {lbl}: {why}")
    elif not summary['stopped']:
        say("全部组完成。")
    return summary


def main():
    parser = argparse.ArgumentParser(description="手持多帧超分辨率合成")
    parser.add_argument("--input", "-i", required=True, help="RAW 文件夹")
    parser.add_argument("--output", "-o", default=None, help="输出路径，默认在原图旁按文件名范围命名")
    parser.add_argument("--scale", "-s", type=float, default=2.0, help="目标倍率（如 1.0 / 1.5 / 2.0）")
    parser.add_argument("--mode", choices=('auto', '1x', '1.5x', '2x'), default=None,
                        help="合成模式：auto / 1x(净彩) / 1.5x(折中) / 2x(满血)")
    parser.add_argument("--max-frames", "-n", type=int, default=None, help="最大使用帧数，默认随档位设置")
    parser.add_argument("--profile", choices=('performance', 'balanced', 'quality'), default='balanced',
                        help="性能/均衡/质量档位，默认均衡；不改变母版尺寸")
    parser.add_argument("--max-shift", type=float, default=0.0,
                        help="最大允许位移(像素)，0=自动（画面最大边 8%%，保底 150）")
    parser.add_argument("--master", type=float, default=None,
                        help="调色母版倍率（如 1.5 = 4×6→6×9；默认与 --scale 相同）")
    parser.add_argument("--no-dng", action="store_true",
                        help="不输出 Linear DNG 母版，回退 sRGB 16bit TIF")
    parser.add_argument("--archive", action="store_true",
                        help="归档模式：标记最佳RAW并生成复核清单，50%%只作体积参考，不缩图、不删除原片")
    parser.add_argument("--keep-raw", type=int, choices=(1, 2), default=1, help="归档建议保留的RAW数量")
    parser.add_argument("--dng-compression", choices=('lossless', 'none'), default='lossless',
                        help="DNG母版压缩：默认16位无损JPEG，none为无压缩兼容模式")
    parser.add_argument("--no-deghost", action="store_true", help="禁用去鬼影")
    parser.add_argument("--sharpen", type=float, default=0.3, help="锐化强度")
    parser.add_argument("--denoise", action="store_true", help="启用降噪")
    parser.add_argument("--legacy", action="store_true", help="使用旧版算法（对齐回参考帧再放大）")
    parser.add_argument("--tile", type=int, default=1024, help="融合分块大小（像素）")
    parser.add_argument("--no-rl-sharpen", action="store_true", help="关闭 JPG 的 RL 反卷积锐化")
    parser.add_argument("--no-jpg", action="store_true",
                        help="只出 DNG 母版，不出 JPG 预览（调色留给 Lightroom，整组快约 1/4）")
    parser.add_argument("--no-blur-gate", action="store_true", help="关闭模糊 RMS 选帧门限")
    parser.add_argument("--no-sharp-gate", action="store_true", help="关闭单帧锐度门控（糊片剔除）")
    parser.add_argument("--no-homography", action="store_true", help="关闭单应精修（退回欧氏对齐）")
    parser.add_argument("--no-noise-weight", action="store_true", help="关闭噪声感知融合加权")
    parser.add_argument("--no-local-align", action="store_true", help="关闭局部对齐（视差校正）")
    parser.add_argument("--no-exposure-weight", action="store_true",
                        help="关闭像素级良曝度融合权重（跨曝光/跨 ISO 融合用）")
    parser.add_argument("--no-subject-roi", action="store_true",
                        help="关闭暗背景亮小主体（月亮/行星）ROI 堆栈路径")
    parser.add_argument("--subject-deconv-iters", type=int, default=24,
                        help="主体 ROI 路径的 RL 去卷积迭代数（默认 24）")
    parser.add_argument("--no-subject-enhance", action="store_true",
                        help="关闭主体成品的小波锐化/局部对比（只留去卷积）")

    args = parser.parse_args()
    from sr_profiles import mode_kwargs, profile_kwargs
    profile = profile_kwargs(args.profile)
    scale_val = args.scale
    default_max_frames = profile['max_frames']
    if args.mode is not None:
        mk = mode_kwargs(args.mode)
        scale_val = mk['scale']
        default_max_frames = mk['max_frames']
    process(
        args.input, args.output, scale_val,
        args.max_frames if args.max_frames is not None else default_max_frames, args.max_shift,
        not args.no_deghost, args.sharpen, args.denoise, 5, args.legacy, args.tile,
        master_scale=args.master,
        output_dng=(False if args.no_dng else None),
        rl_sharpen=not args.no_rl_sharpen and profile['rl_sharpen'], blur_gate=not args.no_blur_gate,
        sharp_gate=not args.no_sharp_gate,
        use_homography=not args.no_homography and profile['use_homography'],
        use_noise_weight=not args.no_noise_weight,
        use_local_align=not args.no_local_align and profile['use_local_align'],
        exposure_weight=not args.no_exposure_weight,
        use_subject_roi=not args.no_subject_roi,
        subject_deconv_iters=args.subject_deconv_iters,
        subject_enhance=not args.no_subject_enhance,
        archive_ratio=(0.5 if args.archive else None),
        keep_raw_count=args.keep_raw,
        dng_compression=('jpeg_lossless' if args.dng_compression == 'lossless' else None),
        write_jpg=not args.no_jpg,
    )


if __name__ == "__main__":
    main()
