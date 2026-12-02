# -*- coding: utf-8 -*-
"""主水印编辑器的单张 RAW 显影。"""
import math
from functools import lru_cache
from pathlib import Path


RAW_FORMATS = frozenset({
    '.nef', '.nrw', '.dng', '.arw', '.cr2', '.cr3',
    '.raf', '.orf', '.rw2', '.pef', '.srw',
})


def is_raw(path):
    return Path(path).suffix.lower() in RAW_FORMATS


def raw_dimensions(path):
    """只读取文件头，返回 LibRaw 转正后的照片尺寸。"""
    import rawpy

    with Path(path).open('rb') as stream, rawpy.imread(stream) as raw:
        size = raw.sizes
        if size.flip in (5, 6):
            return size.height, size.width
        return size.width, size.height


def _positive_values(cam_mul):
    """白平衡系数里的有效项：能转成有限正数的那些；输入不是序列时返回空列表。"""
    try:
        items = list(cam_mul)
    except TypeError:
        return []
    values = []
    for value in items:
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            values.append(value)
    return values


def highlight_compensation(cam_mul):
    """高光恢复的亮度补偿系数：最大非零白平衡系数 / 最小非零系数。

    LibRaw 在 highlight=0（原管线）时按最小的白平衡系数归一化；highlight
    不为 0 时按最大系数归一化，整张图变暗为原来的 min/max，需用 bright=max/min
    补回（结论见 devdocs/2026-12-02_安卓0.8.0调色交接.md「已验证的 LibRaw 行为」）。
    松下等机型的 cam_mul[3] 是 0，只取非零项；有效系数不足两个（含全 0/空/
    非法输入）时归一化差异无法判断，系数取 1。任何输入都不抛异常。
    """
    values = _positive_values(cam_mul)
    if len(values) < 2:
        return 1.0
    return max(values) / min(values)


def usable_whitebalance(cam_mul):
    """相机白平衡至少要有两个有效的正系数，才能据此做高光恢复的亮度补偿。"""
    return len(_positive_values(cam_mul)) >= 2


_fallback_warned = False


def _warn_fallback(error):
    """退回原管线时在控制台提示一次，避免高光恢复悄悄失效却无人知晓。"""
    global _fallback_warned
    if not _fallback_warned:
        _fallback_warned = True
        print(f'  [警告] RAW 高光恢复不可用，已退回原管线：{type(error).__name__}: {error}')


def develop_raw(path, max_edge=0, *, preview=False, recover_highlights=True, exposure_ev=0.0):
    """使用相机白平衡显影到 16 位 sRGB；预览缓存有限尺寸的像素。

    高光恢复时，将曝光乘在补偿亮度上，在生成 sRGB 时一并生效。
    普通显影使用 LibRaw 的曝光偏移；两个显影参数均记入预览缓存键。
    """
    ev = float(exposure_ev)
    exposure = 2.0 ** max(-2.0, min(2.0, ev)) if math.isfinite(ev) else 1.0
    if preview:
        path = Path(path).resolve()
        stat = path.stat()
        return _cached_preview(path, stat.st_mtime_ns, stat.st_size, max_edge,
                               recover_highlights, exposure)
    return _develop(path, max_edge, recover_highlights, exposure)


@lru_cache(maxsize=2)
def _cached_preview(path, modified, file_size, max_edge, recover_highlights, exposure):
    return _develop(path, max_edge, recover_highlights, exposure)


def _develop(path, max_edge, recover_highlights, exposure):
    import rawpy

    with Path(path).open('rb') as stream, rawpy.imread(stream) as raw:
        size = raw.sizes
        half_size = bool(max_edge and max_edge <= max(size.width, size.height) // 2)
        # 高光恢复与普通显影使用同一组解码参数，曝光分别在各自环节应用。
        common = dict(use_camera_wb=True, no_auto_bright=True,
                      output_color=rawpy.ColorSpace.sRGB, output_bps=16,
                      half_size=half_size, gamma=(2.4, 12.92))
        pixels = None
        if recover_highlights:
            try:
                cam_mul = raw.camera_whitebalance
                # 相机白平衡无效时 LibRaw 会另择白平衡，补偿系数无从得知，保持原管线。
                if usable_whitebalance(cam_mul):
                    # rawpy 的参数名是 highlight_mode（不是 highlight），对应 LibRaw 的 highlight。
                    bright = highlight_compensation(cam_mul) * exposure
                    pixels = raw.postprocess(highlight_mode=3, bright=bright, **common)
            except Exception as e:  # noqa: BLE001 白平衡读不到或参数不被支持：退回原管线
                _warn_fallback(e)
                pixels = None
        if pixels is None:
            if exposure != 1.0:
                common['exp_shift'] = exposure
            pixels = raw.postprocess(**common)
    height, width = pixels.shape[:2]
    if max_edge and max(width, height) > max_edge:
        import cv2

        scale = max_edge / max(width, height)
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        pixels = cv2.resize(pixels, size, interpolation=cv2.INTER_AREA)
    return pixels
