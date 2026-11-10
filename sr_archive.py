# -*- coding: utf-8 -*-
"""连拍归档的体积预算与本机复核清单；不执行移动、删除或上传。"""
import hashlib
import math
from pathlib import Path


def _ratio(value):
    """体积比例必须是有限的 0~1 正数。"""
    value = float(value)
    if not math.isfinite(value) or not 0 < value <= 1:
        raise ValueError('归档比例须大于 0 且不超过 1')
    return value


def estimate_dng_bytes(width, height, preview_max_side=4096):
    """无压缩三通道母版：计入完整瓦片、预览和 256KiB 元数据余量。"""
    tile = min(512, math.ceil(max(width, height) / 16) * 16)
    raw = math.ceil(width / tile) * math.ceil(height / tile) * tile * tile * 6
    pw = min(width, preview_max_side)
    ph = max(1, round(height * pw / width))
    return raw + pw * ph * 3 + 256 * 1024


def plan_master(out_width, out_height, scale, requested_scale, *, source_bytes,
                best_raw_bytes, jpg_bytes, ratio=0.5):
    """保留用户选择的母版尺寸；未压缩大小只作上界参考，不执行体积裁决。"""
    ratio = _ratio(ratio)
    limit = math.floor(source_bytes * ratio)
    ceiling = min(float(scale), float(requested_scale or scale))
    if ceiling < 1 or not math.isfinite(ceiling):
        raise ValueError('归档母版倍率至少为 1')
    width = max(1, round(out_width * ceiling / scale))
    height = max(1, round(out_height * ceiling / scale))
    return {'width': width, 'height': height, 'scale': ceiling, 'limit_bytes': limit,
            'estimated_total_bytes': estimate_dng_bytes(width, height) + best_raw_bytes + jpg_bytes}


def _sha256(path):
    """流式校验，不把整份 RAW 载入内存。"""
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def archive_report(sources, best_raw, master, jpg, *, ratio=0.5, verify=None, retained_raws=None):
    """记录实际占用及复核候选；文件可读不代表画质或软件兼容性已人工验收。"""
    ratio = _ratio(ratio)
    sources = [Path(p).resolve(strict=True) for p in sources]
    best_raw = Path(best_raw).resolve(strict=True)
    if best_raw not in sources:
        raise ValueError('最佳保留帧必须属于本组输入')
    retained = list(dict.fromkeys(Path(p).resolve(strict=True) for p in (retained_raws or [best_raw])))
    if best_raw not in retained or any(p not in sources for p in retained):
        raise ValueError('保留原片必须属于本组，且包含最佳帧')
    master, jpg = Path(master).resolve(strict=True), Path(jpg).resolve(strict=True)
    if verify is None:
        from sr_process import verify_sr_output
        verify = verify_sr_output
    checks = {str(p): verify(p) for p in (master, jpg)}
    source_bytes = sum(p.stat().st_size for p in sources)
    product_bytes = master.stat().st_size + jpg.stat().st_size
    total = product_bytes + sum(p.stat().st_size for p in retained)
    budget_ok = total <= math.floor(source_bytes * ratio)
    valid = all(check[0] for check in checks.values())
    return {'schema': 2, 'status': 'pending_review' if valid else 'blocked',
            'cleanup_allowed': False, 'budget_ok': budget_ok, 'output_valid': valid,
            'ratio_limit': ratio, 'source_bytes': source_bytes,
            'limit_bytes': math.floor(source_bytes * ratio), 'product_bytes': product_bytes,
            'total_bytes': total, 'total_ratio': total / max(1, source_bytes),
            'best_raw': str(best_raw), 'master': str(master), 'jpg': str(jpg),
            'retained_raws': [str(p) for p in retained],
            'size_note': ('已达到省空间参考' if budget_ok else '超过省空间参考，保留所选像素和无损数据，不阻止输出'),
            'output_checks': checks,
            'sources': [{'path': str(p), 'bytes': p.stat().st_size,
                         'mtime_ns': p.stat().st_mtime_ns, 'sha256': _sha256(p)} for p in sources],
            'outputs': [{'path': str(p), 'bytes': p.stat().st_size,
                         'sha256': _sha256(p)} for p in (master, jpg)],
            'review_candidates': [str(p) for p in sources if p not in retained],
            'required_review': ['同位置最佳单帧与合成画质对照', '运动区和高光检查',
                                'Lightroom 实际打开及调色验证', '人工决定后另走回收站清理']}
