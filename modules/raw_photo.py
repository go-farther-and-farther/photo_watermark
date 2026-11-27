# -*- coding: utf-8 -*-
"""主水印编辑器的单张 RAW 显影。"""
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


def develop_raw(path, max_edge=0, *, preview=False):
    """使用相机白平衡显影到 16 位 sRGB；预览缓存有限尺寸的像素。"""
    if preview:
        path = Path(path).resolve()
        stat = path.stat()
        return _cached_preview(path, stat.st_mtime_ns, stat.st_size, max_edge)
    return _develop(path, max_edge)


@lru_cache(maxsize=2)
def _cached_preview(path, modified, file_size, max_edge):
    return _develop(path, max_edge)


def _develop(path, max_edge):
    import rawpy

    with Path(path).open('rb') as stream, rawpy.imread(stream) as raw:
        size = raw.sizes
        half_size = bool(max_edge and max_edge <= max(size.width, size.height) // 2)
        pixels = raw.postprocess(use_camera_wb=True, no_auto_bright=True,
                                 output_color=rawpy.ColorSpace.sRGB, output_bps=16,
                                 half_size=half_size, gamma=(2.4, 12.92))
    height, width = pixels.shape[:2]
    if max_edge and max(width, height) > max_edge:
        import cv2

        scale = max_edge / max(width, height)
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        pixels = cv2.resize(pixels, size, interpolation=cv2.INTER_AREA)
    return pixels
