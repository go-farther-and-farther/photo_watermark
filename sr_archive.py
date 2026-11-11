# -*- coding: utf-8 -*-
"""连拍归档的体积预算与本机复核清单；不执行移动、删除或上传。"""
import hashlib
import math
from pathlib import Path


def burst_name(files):
    """以文件名范围命名，使成品在名称排序时紧邻对应原片。"""
    names = sorted({Path(p).stem for p in files}, key=str.casefold)
    if not names:
        raise ValueError('没有输入照片，无法确定文件名范围')
    return names[0] if len(names) == 1 else f'{names[0]}-{names[-1]}'


def quality_ranking(files, scores):
    """仅排列同组的锐度参考分，不把接近的微小分差当成绝对画质优劣。"""
    rows = []
    for i, path in enumerate(files):
        value = float(scores[i]) if scores is not None else float('nan')
        value = value if math.isfinite(value) and value >= 0 else None
        rows.append({'name': Path(path).name, 'path': str(Path(path).resolve()), 'score': value})
    rows.sort(key=lambda row: (-(row['score'] or 0), row['name'].casefold()))
    best = rows[0]['score'] if rows else 0
    for i, row in enumerate(rows, 1):
        row.update(rank=i, relative_percent=(100 * row['score'] / best
                                            if best and row['score'] is not None else None))
    return rows


def ranking_text(rows):
    """供 TXT 与控制台共用，输出全部帧供用户自主保留。"""
    lines = ['连拍清晰度参考排序',
             '自动指标不作为自动删片依据；原片不移动、不删除，由用户自行决定保留数量。',
             '分数接近时视为同档候选；噪声、曝光和局部运动会影响全帧评分，请检查主体。',
             '排名  文件名  相对最佳  锐度参考分']
    for row in rows:
        relative = f"{row['relative_percent']:.2f}%" if row['relative_percent'] is not None else '未评分'
        score = f"{row['score']:.6f}" if row['score'] is not None else '—'
        lines.append(f"{row['rank']:>3}  {row['name']}  {relative}  {score}")
    return '\n'.join(lines) + '\n'


def restore_ranking(entry, log=None):
    """已登记组的质量排序 TXT 被删时，用登记表里的排名数据补写。

    断点恢复跳过已完成组时调用：登记表已有 quality_ranking，补 TXT 不需要
    重新解码 RAW。已有非空 TXT 时不覆盖（用户可能手工改过）；没有排名数据
    或写不进去时返回 None，由调用方保持原流程。
    """
    rows = entry.get('quality_ranking') if isinstance(entry, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    path = entry.get('ranking')
    if not path:
        # 早期条目没登记 TXT 路径：按组标签还原到成品同目录（与 process 同名式）
        label, product = entry.get('label'), entry.get('jpg') or entry.get('tif')
        if not label or not product:
            return None
        path = Path(product).parent / f'{label}_质量排序.txt'
    path = Path(path)
    if path.is_file() and path.stat().st_size > 0:
        return None
    clean = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not row.get('name'):
            continue
        clean.append({'name': row['name'], 'rank': row.get('rank', i),
                      'score': row.get('score'),
                      'relative_percent': row.get('relative_percent')})
    if not clean:
        return None
    body = ranking_text(clean) + '（本文件由已完成批次的登记表排名数据恢复，未重新合成。）\n'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.part')
        tmp.write_text(body, encoding='utf-8-sig')
        tmp.replace(path)
    except OSError:
        return None
    if log:
        log(f'  质量排序已从登记表补写: {path.name}')
    return path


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
    """记录实际占用及复核候选；文件可读不代表画质或软件兼容性已人工验收。

    jpg=None 表示这次只出 DNG 母版（用户自己进 Lightroom 调色），
    此时成品只统计母版，`jpg` 字段写 None、`outputs` 只含母版。
    """
    ratio = _ratio(ratio)
    sources = [Path(p).resolve(strict=True) for p in sources]
    best_raw = Path(best_raw).resolve(strict=True)
    if best_raw not in sources:
        raise ValueError('最佳保留帧必须属于本组输入')
    retained = list(dict.fromkeys(Path(p).resolve(strict=True) for p in (retained_raws or [best_raw])))
    if best_raw not in retained or any(p not in sources for p in retained):
        raise ValueError('保留原片必须属于本组，且包含最佳帧')
    master = Path(master).resolve(strict=True)
    products = [master]
    if jpg is not None:
        jpg = Path(jpg).resolve(strict=True)
        products.append(jpg)
    if verify is None:
        from sr_process import verify_sr_output
        verify = verify_sr_output
    checks = {str(p): verify(p) for p in products}
    source_bytes = sum(p.stat().st_size for p in sources)
    product_bytes = sum(p.stat().st_size for p in products)
    total = product_bytes + sum(p.stat().st_size for p in retained)
    budget_ok = total <= math.floor(source_bytes * ratio)
    valid = all(check[0] for check in checks.values())
    return {'schema': 2, 'status': 'pending_review' if valid else 'blocked',
            'cleanup_allowed': False, 'budget_ok': budget_ok, 'output_valid': valid,
            'ratio_limit': ratio, 'source_bytes': source_bytes,
            'limit_bytes': math.floor(source_bytes * ratio), 'product_bytes': product_bytes,
            'total_bytes': total, 'total_ratio': total / max(1, source_bytes),
            'best_raw': str(best_raw), 'master': str(master),
            'jpg': None if jpg is None else str(jpg),
            'retained_raws': [str(p) for p in retained],
            'size_note': ('已达到省空间参考' if budget_ok else '超过省空间参考，保留所选像素和无损数据，不阻止输出'),
            'output_checks': checks,
            'sources': [{'path': str(p), 'bytes': p.stat().st_size,
                         'mtime_ns': p.stat().st_mtime_ns, 'sha256': _sha256(p)} for p in sources],
            'outputs': [{'path': str(p), 'bytes': p.stat().st_size,
                         'sha256': _sha256(p)} for p in products],
            'review_candidates': [str(p) for p in sources if p not in retained],
            'required_review': ['同位置最佳单帧与合成画质对照', '运动区和高光检查',
                                'Lightroom 实际打开及调色验证', '人工决定后另走回收站清理']}
