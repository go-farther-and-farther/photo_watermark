# -*- coding: utf-8 -*-
"""
压缩/转换核心模块（「无水印(仅压缩)」样式的后端）

只依赖 Pillow，不依赖 Tkinter，可独立单测。
多数逻辑移植自 image_compress 项目（encode_jpeg/write_atomic/RGBA白底合成/元数据sidecar）。
"""

import json
import os
from io import BytesIO
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image

# 「最大边长」设置的可选档位（显示名 -> 像素；0=保持原尺寸）
MAX_EDGE_PRESETS = [
    (0, '保持原尺寸'),
    (7680, '8K (7680)'),
    (3840, '4K (3840)'),
    (2560, '2K (2560)'),
]

# 目标体积模式的质量搜索范围
TARGET_QUALITY_MIN = 30
TARGET_QUALITY_MAX = 95


def resize_image(img: Image.Image, max_edge: int) -> Image.Image:
    """等比缩放到最大边长不超过 max_edge；只缩不放，max_edge<=0 原样返回"""
    if not max_edge or max_edge <= 0:
        return img
    w, h = img.size
    edge = max(w, h)
    if edge <= max_edge:
        return img
    scale = max_edge / edge
    new_size = (max(1, round(w * scale)), max(1, round(h * scale)))
    return img.resize(new_size, Image.LANCZOS)


def flatten_to_rgb(img: Image.Image) -> Image.Image:
    """
    转成 RGB 模式；带透明的模式（RGBA/LA/带透明表的 P）先合成白底，
    避免 JPEG 丢弃 alpha 后透明区域变黑。其余模式直接 convert。
    """
    if img.mode == 'RGB':
        return img
    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
        rgba = img.convert('RGBA')
        bg = Image.new('RGB', rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel('A'))
        return bg
    return img.convert('RGB')


def normalize_output_exif(data: bytes, size: Tuple[int, int]) -> bytes:
    """像素已旋转、缩放后同步 EXIF，保留拍摄参数及其他标签。"""
    if not data:
        return b''
    exif = Image.Exif()
    exif.load(data)
    exif[274] = 1                  # 方向已应用到像素，查看器无需再次变换
    exif[256], exif[257] = size    # 主图宽高
    if 34665 in exif:
        photo_ifd = exif.get_ifd(34665)
        photo_ifd[40962], photo_ifd[40963] = size
    return exif.tobytes()


def _compression_stems(source, supported_formats):
    """给同目录的来源分配互不冲突的输出文件名。"""
    # 用目录中全部来源分配名称，避免只选中其中一张或反序重跑时串图。
    sources = {
        p.name.casefold(): p for p in source.parent.iterdir()
        if p.suffix.lower() in supported_formats and p.is_file()
    }
    sources.setdefault(source.name.casefold(), source)
    stems = {k: p.stem for k, p in sources.items()}
    while True:
        groups = {}
        for k, stem in stems.items():
            groups.setdefault(stem.casefold(), []).append(k)
        conflicts = [k for group in groups.values() if len(group) > 1 for k in group]
        if not conflicts:
            break
        # 已加扩展名的名称保持不变；若与自然文件名冲突，再扩展后者。
        # 来源的完整文件名各不相同，因此最多扩展全部来源即可消除冲突。
        for k in conflicts:
            stems[k] = sources[k].name
    return stems


def compression_output_path(source, out_dir, supported_formats, *, directory_stems=None) -> Path:
    """普通文件保持原名；同一批次可按源目录复用重名分配。"""
    source = Path(source)
    key = source.name.casefold()
    if directory_stems is None:
        stems = _compression_stems(source, supported_formats)
    else:
        folder_key = source.parent.resolve()
        stems = directory_stems.get(folder_key)
        if stems is None or key not in stems:
            stems = _compression_stems(source, supported_formats)
            directory_stems[folder_key] = stems
    return Path(out_dir) / f'{stems[key]}.jpg'


def encode_jpeg_bytes(img: Image.Image, quality: int,
                      exif: bytes = b'', icc=None) -> bytes:
    """编码 JPEG 到内存：先知道大小再决定落盘，避免越压越大还覆盖"""
    buf = BytesIO()
    kwargs = {'quality': quality, 'optimize': True}
    if exif:
        kwargs['exif'] = exif
    if icc:
        kwargs['icc_profile'] = icc
    img.save(buf, 'JPEG', **kwargs)
    return buf.getvalue()


def encode_to_target_size(img: Image.Image, target_mb: float,
                          exif: bytes = b'', icc=None) -> Tuple[bytes, int, bool]:
    """
    目标体积模式：二分搜索质量使文件不超过 target_mb。

    Returns:
        (JPEG 数据, 实际使用的质量, 是否达标)；达标取满足目标的最高质量，
        质量下限仍超标时按该下限输出并返回 False（由调用方提示）。
    """
    limit = target_mb * 1024 * 1024
    if limit <= 0:
        return encode_jpeg_bytes(img, TARGET_QUALITY_MAX, exif, icc), TARGET_QUALITY_MAX, True

    def enc(q):
        return encode_jpeg_bytes(img, q, exif, icc)

    data = enc(TARGET_QUALITY_MAX)
    if len(data) <= limit:
        return data, TARGET_QUALITY_MAX, True

    best = None
    floor = None          # 质量下限那次的编码结果：不可达标时直接复用，避免再全量编码一遍
    lo, hi = TARGET_QUALITY_MIN, TARGET_QUALITY_MAX - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        d = enc(mid)
        if len(d) <= limit:
            best = (d, mid, True)
            lo = mid + 1
        else:
            if mid == TARGET_QUALITY_MIN:
                floor = d
            hi = mid - 1
    if best:
        return best
    # lo 从下限出发、全超标时二分必已试过下限，floor 理论上必有值，兜底再编一次
    data = floor if floor is not None else enc(TARGET_QUALITY_MIN)
    return data, TARGET_QUALITY_MIN, False


def write_atomic(data: bytes, out_path) -> None:
    """先写同目录临时文件、成功后原子替换；中途失败不损坏目标文件"""
    tmp_path = Path(str(out_path) + '.tmp')
    try:
        with open(tmp_path, 'wb') as tf:
            tf.write(data)
        os.replace(str(tmp_path), str(out_path))
    finally:
        tmp_path.unlink(missing_ok=True)


_ILLEGAL_CHARS = set('\\/:*?"<>|')


def sanitize_subfolder(name: str) -> str:
    """清洗子文件夹名：去 Windows 非法字符与首尾空白/点号；空或非法回退 JPEG"""
    cleaned = ''.join(ch for ch in str(name or '') if ch not in _ILLEGAL_CHARS)
    cleaned = cleaned.strip().strip('.').strip()
    return cleaned or 'JPEG'


def save_metadata_sidecar(info: dict, out_dir, stem: str) -> Optional[Path]:
    """
    把源 PNG 的字符串元数据（ComfyUI/SD 工作流等）保存为输出目录下的 <stem>.json。
    已存在时不覆盖。返回写入的路径，无需保存时返回 None。
    """
    metadata = {}
    for k, v in (info or {}).items():
        if isinstance(v, str):
            try:
                metadata[k] = json.loads(v)
            except (json.JSONDecodeError, ValueError):
                metadata[k] = v
    if not metadata:
        return None
    json_path = Path(out_dir) / f"{stem}.json"
    if json_path.exists():
        return None
    with open(json_path, 'w', encoding='utf-8') as jf:
        json.dump(metadata, jf, ensure_ascii=False, indent=2)
    return json_path
