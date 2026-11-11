#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""连拍超分候选扫描与判定（设计：docs/superpowers/specs/2026-10-16-sr-suggest-design.md）

扫描 RAW+JPG 混合文件夹（几千张规模）：
  1) 快筛：线程池只读 EXIF 拍摄时间 → 按 gap 分组 → RAW/JPG 同名去重（RAW 优先）
  2) 深判：候选组时间均匀抽 K 帧、选最锐为参考做相位相关对齐，
     量三个指标（位移范围 / 对齐后内容运动 / 亚像素多样性）→ 四档判定
  3) 防重复：输出文件夹 .sr_done.json 清单（组指纹=文件名+大小哈希）

判定档位：ok 可超分 / denoise_only 仅降噪（三脚架近零位移）/
          no 不可（帧数不足、抖动过大、内容在动）/ done 已合成过
"""
import datetime
import hashlib
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from align import estimate_shift, read_raw_as_gray
from exif_reader import parse_exif_subsecond

RAW_EXTS = ('.nef', '.nrw', '.arw', '.cr2', '.cr3', '.orf', '.raf', '.dng', '.rw2')
JPG_EXTS = ('.jpg', '.jpeg')
SCAN_EXTS = RAW_EXTS + JPG_EXTS

DONE_FILENAME = '.sr_done.json'

# 内容运动判定阈值（与 sr_process.reconstruct 一致：gamma 灰度差 >0.06 视为差异区，
# 差异区占比 >15% 的帧视为"内容在动"）
MOTION_DIFF = 0.06
MOTION_LIMIT = 0.15
# 亚像素多样性：可用帧小数位移两两最大欧氏距离低于该值视为近零位移（仅降噪）
SUBPIXEL_SPREAD = 0.1
# 合成门槛：不足 4 张不合成（中位数锚定也更稳）
MIN_COMPOSE_FRAMES = 4


@dataclass
class Verdict:
    """一组的判定结果

    status: 'ok' | 'denoise_only' | 'no' | 'done'
    """
    files: list
    start_time: float
    status: str
    reason: str
    suggested_frames: int = 0
    metrics: dict = field(default_factory=dict)



def _exif_datetime(path, exifread_mod):
    """读取 EXIF 拍摄时间，返回秒级 float 时间戳；失败返回 None

    （2026-10-26 自 burst_tools.py 并入：那是唯一 importer，整文件已删）"""
    try:
        with open(str(path), 'rb') as f:
            tags = exifread_mod.process_file(f, details=False, stop_tag='EXIF DateTimeOriginal')
        for key in ('EXIF DateTimeOriginal', 'EXIF DateTimeDigitized', 'Image DateTime'):
            if key in tags:
                s = str(tags[key])
                m = re.match(r'(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})', s)
                if m:
                    import datetime
                    dt = datetime.datetime(*map(int, m.groups()))
                    return dt.timestamp()
    except Exception:
        return None
    return None


def _exif_subsecond(path, exifread_mod):
    """读取亚秒字段（部分机身有 SubSecTime），按实际位数解析小数部分"""
    try:
        with open(str(path), 'rb') as f:
            tags = exifread_mod.process_file(f, details=False, stop_tag='EXIF SubSecTime')
        for key in ('EXIF SubSecTimeOriginal', 'EXIF SubSecTime', 'EXIF SubSecTimeDigitized'):
            if key in tags:
                v = str(tags[key]).strip()
                if v.isdigit():
                    return parse_exif_subsecond(v)
    except Exception:
        pass
    return 0.0

def dedup_raw_jpg(files):
    """同主文件名（stem）同时有 RAW 与 JPG 时只留 RAW（双格式拍摄的影子 JPG 去掉）"""
    by_stem = {}
    for f in files:
        by_stem.setdefault(f.stem.lower(), []).append(f)
    out = []
    for group in by_stem.values():
        raws = [f for f in group if f.suffix.lower() in RAW_EXTS]
        out.extend(sorted(raws) if raws else sorted(group))
    return sorted(out, key=lambda f: f.name)


def group_fingerprint(files):
    """组指纹：文件名+大小排序后哈希。与组号/扫描顺序/输出文件名无关"""
    names = sorted(f"{f.name}:{f.stat().st_size}" for f in files)
    return hashlib.sha1("\n".join(names).encode("utf-8")).hexdigest()


def params_fingerprint(params):
    """参数指纹：process 关键字的稳定序列化哈希。

    与组指纹配合构成断点恢复的跳过依据——输入一致且参数一致才允许跳过，
    任何影响输出的参数变了都必须重跑（threads 等不影响输出的项由调用方剔除）。"""
    blob = json.dumps(params, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


_DONE_PATH_FIELDS = ('jpg', 'tif', 'archive', 'ranking', 'best_raw', 'reference_frame')


def _registry_entry_paths(entry, output_dir, *, relocate=True):
    """统一完成登记的路径；改名和复制后以当前登记表目录为准，不扫描或写盘。

    新记录用相对字段定位；旧记录以原成品父目录推导基目录，只迁移该目录树内
    的路径，输出目录外的独立原片保持原址。即使旧成品仍存在，也不拿它冒充
    当前副本的成品；文件是否可用仍交由恢复流程逐一验收。
    """
    base = Path(output_dir).resolve()
    old_base = entry.get('base_dir') if relocate else None
    if relocate and not old_base:
        old_base = next((str(Path(entry[k]).parent) for k in ('tif', 'jpg', 'archive')
                         if entry.get(k) and Path(entry[k]).is_absolute()), None)
    old_base = Path(old_base) if old_base else base

    def resolve(value, relative=None):
        if not value:
            return None
        if relocate and relative is not None:
            candidate = (base / relative).resolve()
            if candidate.is_relative_to(base):
                return str(candidate)
        path = Path(value)
        if path.is_absolute():
            if relocate and path.is_relative_to(old_base):
                path = base / path.relative_to(old_base)
        else:
            # 兼容调用方传入“输出目录/成品名”及单独成品名两种相对写法。
            path = path.resolve() if path.resolve().is_relative_to(base) else base / path
        return str(path.resolve())

    def relative(value):
        if value and Path(value).is_relative_to(base):
            return Path(value).relative_to(base).as_posix()
        return None

    result = dict(entry, base_dir=str(base))
    for key in _DONE_PATH_FIELDS:
        if key not in entry:
            continue
        result[key] = resolve(entry[key], entry.get(key + '_rel'))
        result[key + '_rel'] = relative(result[key])
    if entry.get('retained_raws') is not None:
        rels = entry.get('retained_raws_rel') or []
        result['retained_raws'] = [resolve(p, rels[i] if i < len(rels) else None)
                                   for i, p in enumerate(entry['retained_raws'])]
        result['retained_raws_rel'] = [relative(p) for p in result['retained_raws']]
    if entry.get('quality_ranking') is not None:
        rows = []
        for row in entry['quality_ranking']:
            if isinstance(row, dict) and row.get('path'):
                row = dict(row, path=resolve(row['path'], row.get('rel')))
                row['rel'] = relative(row['path'])
            rows.append(row)
        result['quality_ranking'] = rows
    return result


def load_done_registry(output_dir):
    """读完成清单并在内存中兼容目录改名；不存在或损坏返回空 dict。"""
    p = Path(output_dir) / DONE_FILENAME
    if not p.exists():
        return {}
    try:
        registry = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(registry, dict):
            return {}
        return {fp: _registry_entry_paths(entry, output_dir)
                for fp, entry in registry.items() if isinstance(entry, dict)}
    except (OSError, ValueError):
        return {}


def record_done(output_dir, fingerprint, jpg, tif=None):
    """合成成功后写入清单（临时文件+原子替换）

    tif=None 会**明确清空**母版字段（新结果没有母版时不许残留旧路径，
    否则断点恢复会拿着失效路径误判——2026-10-28 修）。"""
    record_group(output_dir, fingerprint, status="ok", jpg=jpg, tif=tif)


# "未提供"哨兵：与 None（明确清空）区分。tif 传 None 是"这次结果没有母版"，
# 必须清掉旧值；不传（保持哨兵）才是"这个字段这次不更新"。
_UNSET = object()


def record_group(output_dir, fingerprint, *, status, jpg=_UNSET, tif=_UNSET,
                 params_fp=None, seconds=None, verify=None, error=None, **extra):
    """登记一组的处理结果到 .sr_done.json（临时文件+原子替换，逐组即时落盘）。

    断点恢复的数据源：status='ok' 且参数指纹一致且输出验收通过的组，下次
    批量运行才允许跳过；failed/skipped 也登记（含原因），中断重跑时能分清
    "没跑到的"和"跑过但失败的"。旧格式条目（无 status 字段）保持兼容：
    judge_group 仍按 jpg 存在判 done，批量恢复则视为"参数不明"重新处理。

    jpg/tif 是两态参数：传 None = **明确清空**该字段（参数变了重跑后新结果
    没有母版，旧 DNG 路径必须清掉）；不传（哨兵）= 保留旧值。
    extra 接收 label 等描述字段；路径同时保存当前基目录与相对值，支持改名后恢复。
    """
    output_dir = Path(output_dir)
    reg = load_done_registry(output_dir)
    entry = reg.get(fingerprint, {})
    entry.update({
        "status": status,
        "time": datetime.datetime.now().isoformat(timespec="seconds"),
    })
    if jpg is not _UNSET:
        entry["jpg"] = str(jpg) if jpg else None
    if tif is not _UNSET:
        entry["tif"] = str(tif) if tif else None
    if params_fp:
        entry["params_fp"] = params_fp
    if seconds is not None:
        entry["seconds"] = round(float(seconds), 1)
    if verify is not None:
        entry["verify"] = verify
    if error:
        entry["error"] = str(error)
    entry.update(extra)
    # 先清除旧相对字段的影响，再按这次实际路径登记，避免重跑后仍指向旧成品。
    reg[fingerprint] = _registry_entry_paths(entry, output_dir, relocate=False)
    tmp = output_dir / (DONE_FILENAME + '.tmp')
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(output_dir / DONE_FILENAME)


def _read_timestamp(path):
    """读一张图的拍摄时间（含亚秒）；失败返回 None"""
    import exifread
    ts = _exif_datetime(path, exifread)
    if ts is None:
        return None
    return ts + _exif_subsecond(path, exifread), path


def scan_photos(folder, gap=2.0, min_frames=4, progress_cb=None, cancel_cb=None):
    """第一层·快筛：EXIF 拍摄时间分组（线程池并行，不解码像素）

    返回 (groups, singles_count)：groups = [(开始时间戳, [帧路径...]), ...] 按时间排序，
    只含去重后仍 ≥ min_frames 的组；不足的组计入 singles_count。
    """
    folder = Path(folder)
    generated = generated_output_paths(folder)
    files = sorted(p for p in folder.iterdir()
                   if p.is_file() and p.suffix.lower() in SCAN_EXTS
                   and not is_generated_output(p, generated))
    total = len(files)
    items = []
    pool = ThreadPoolExecutor(max_workers=8)
    try:
        futures = [pool.submit(_read_timestamp, p) for p in files]
        done = 0
        for fut in as_completed(futures):
            done += 1
            if cancel_cb and done % 64 == 0 and cancel_cb():
                break
            if progress_cb and (done % 50 == 0 or done == total):
                progress_cb(f"EXIF 扫描 {done}/{total}")
            r = fut.result()
            if r is not None:
                items.append(r)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    items.sort(key=lambda x: x[0])
    groups, singles = [], 0
    cur = [items[0]] if items else []
    for it in items[1:]:
        if it[0] - cur[-1][0] <= gap:
            cur.append(it)
        else:
            files_g = dedup_raw_jpg([p for _, p in cur])
            if len(files_g) >= min_frames:
                groups.append((cur[0][0], files_g))
            else:
                singles += len(files_g)
            cur = [it]
    if cur:
        files_g = dedup_raw_jpg([p for _, p in cur])
        if len(files_g) >= min_frames:
            groups.append((cur[0][0], files_g))
        else:
            singles += len(files_g)
    return groups, singles


def generated_output_paths(folder):
    """扫描原图旁输出时，排除登记表中已知的成品文件。"""
    entries = load_done_registry(folder).values()
    return {Path(entry[key]).resolve() for entry in entries for key in ('jpg', 'tif') if entry.get(key)}


def is_generated_output(path, registered=()):
    """保留 RAW 原片；自动目录扫描跳过范围命名的成品，显式选文件不受限。"""
    path = Path(path)
    return path.resolve() in registered or bool(re.fullmatch(
        r'.+-.+_\d+(?:\.\d+)?x\.(?:dng|jpe?g|tiff?|png)', path.name, re.IGNORECASE))


def auto_shift_limit(half_shape):
    """位移剔除上限（全尺寸 px）：画面最大边 8%，保底 150px。

    位移本身对齐可解，不构成剔除理由；上限只防两件事——重叠不足导致
    相关失效、画幅按交集缩水过多。8% 时画幅最坏损失 ~16%，可接受。
    """
    return max(150, int(0.08 * 2 * max(half_shape)))


def _judge_sample(files, sample, start_time, max_shift, allow_extend):
    """对给定帧子集做三指标判定；返回 Verdict。

    allow_extend=True 且位移/运动剔除后可用帧不足门槛时返回 None——
    说明抽样不足以定论，调用方应换全组帧重估（组内其余帧可能够用），
    与合成管线"剔除超限帧继续合成"的行为保持一致。
    """
    # 抽样子集里选最锐者为参考；半尺寸灰度解码 + 高频能量
    grays, scored = {}, []
    for p in sample:
        g = read_raw_as_gray(p, half_size=True)
        grays[p] = g
        scored.append((float((g - cv2.GaussianBlur(g, (0, 0), 2.0)).std()), p))
    scored.sort(key=lambda x: -x[0])
    ref = scored[0][1]
    ref_g = grays[ref]
    if not max_shift:
        max_shift = auto_shift_limit(next(iter(grays.values())).shape)

    # 指标一：位移范围（半尺寸相位相关 → 全尺寸 ×2），超限帧剔除
    shift_full = {ref: (0.0, 0.0)}
    for p in sample:
        if p == ref:
            continue
        dx, dy, _ = estimate_shift(ref_g, grays[p])
        shift_full[p] = (dx * 2.0, dy * 2.0)
    dists = {p: math.hypot(*shift_full[p]) for p in sample}
    max_dist = max(dists.values())
    usable = [p for p in sample if dists[p] <= max_shift]
    if len(usable) < MIN_COMPOSE_FRAMES:
        if allow_extend:
            return None
        return Verdict(files, start_time, "no",
                       f"抖动过大：已剔除位移>{max_shift:.0f}px 的帧，可用仅 {len(usable)} 张"
                       f"（需≥{MIN_COMPOSE_FRAMES}）",
                       metrics={"max_shift_px": max_dist})

    # 指标二：内容运动（按位移 warp 回参考帧后比差异区占比），超限帧剔除
    h, w = ref_g.shape
    motion = {ref: 0.0}
    for p in usable:
        if p == ref:
            continue
        M = np.float32([[1, 0, -shift_full[p][0] / 2.0],
                        [0, 1, -shift_full[p][1] / 2.0]])
        aligned = cv2.warpAffine(grays[p], M, (w, h), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
        valid = aligned >= 0
        diff = np.abs(aligned - ref_g)
        motion[p] = float(((diff > MOTION_DIFF) & valid).sum() / max(valid.sum(), 1))
    still = [p for p in usable if motion[p] <= MOTION_LIMIT]
    if len(still) < MIN_COMPOSE_FRAMES:
        if allow_extend:
            return None
        worst = max(motion.values())
        return Verdict(files, start_time, "no",
                       f"画面内容在动：剔除后可用仅 {len(still)} 张（需≥{MIN_COMPOSE_FRAMES}，"
                       f"差异区最大 {worst:.0%}）",
                       metrics={"motion_frac": worst})

    # 指标三：亚像素多样性（小数位移两两最大欧氏距离）
    fracs = []
    for p in still:
        dx, dy = shift_full[p]
        fracs.append((dx - round(dx), dy - round(dy)))
    spread = max(math.hypot(ax - bx, ay - by)
                 for ax, ay in fracs for bx, by in fracs)
    if spread < SUBPIXEL_SPREAD:
        return Verdict(files, start_time, "denoise_only",
                       "三脚架近零位移：合成只降噪、不增加细节",
                       metrics={"subpixel_spread_px": spread})

    estimated = len(sample) < len(files)
    suggested = min(16, round(len(files) * len(still) / len(sample)))
    dropped = len(sample) - len(still)
    extra = f"，已剔除 {dropped} 帧" if dropped else ""
    sampling_note = f'抽查 {len(sample)}/{len(files)} 帧，估计' if estimated else ''
    return Verdict(files, start_time, "ok",
                   f"{sampling_note}建议用 {suggested} 帧{extra}（画面移动 {max_dist:.1f}px，帧间抖动差异 {spread:.2f}px）",
                   suggested_frames=suggested,
                   metrics={"max_shift_px": max_dist, "subpixel_spread_px": spread,
                            "sampled_frames": len(sample), "suggested_is_estimate": estimated})


def judge_group(files, done_registry=None, sample_frames=8, max_shift=0.0, start_time=0.0):
    """第二层·深判：一组连拍可否超分

    时间均匀抽 sample_frames 帧（不整组解码，控耗时）判定；位移/内容超限的帧
    按剔除制处理（与合成管线一致）——若抽样剔除后可用帧不足门槛，自动换全组
    帧重估一次再下结论，只有确实凑不齐 MIN_COMPOSE_FRAMES 张才判不可。
    """
    files = sorted(files)
    n = len(files)
    if n < MIN_COMPOSE_FRAMES:
        return Verdict(files, start_time, "no",
                       f"帧数不足（只有 {n} 张，需 ≥{MIN_COMPOSE_FRAMES}）")

    if done_registry:
        hit = done_registry.get(group_fingerprint(files))
        if hit and hit.get('status', 'ok') == 'ok':
            products = [Path(hit[key]) for key in ('jpg', 'tif') if hit.get(key)]
            if products and all(p.is_file() for p in products):
                return Verdict(files, start_time, "done", f"已合成过：{products[0].name}")

    # 抽样：时间均匀取 K 帧
    k = min(sample_frames, n)
    idxs = sorted(set(np.linspace(0, n - 1, k).round().astype(int).tolist()))
    sample = [files[i] for i in idxs]
    v = _judge_sample(files, sample, start_time, max_shift, allow_extend=(len(sample) < n))
    if v is None:
        # 抽样不足以下结论：全组重估（约 0.5-1s/帧，仅疑难组走到这里）
        v = _judge_sample(files, files, start_time, max_shift, allow_extend=False)
    return v


def scan_and_judge(input_folder=None, output_dir=None, gap=2.0, min_frames=4,
                   sample_frames=8, max_shift=0.0, progress_cb=None, cancel_cb=None,
                   files=None):
    """入口：快筛 + 逐组深判。返回 (verdicts, singles_count)。

    cancel_cb() 为 True 时停止（已判定的结果保留）；progress_cb(str) 收进度消息。
    """
    registry = load_done_registry(output_dir) if output_dir else {}
    if progress_cb:
        progress_cb('只分析所选文件…' if files is not None else '第一层·EXIF 快筛…')
    if files is not None:
        # 用户多选的文件明确组成一个批次，不枚举父文件夹或夹带其他照片。
        selected = selected_input_files(files)
        if len(selected) < MIN_COMPOSE_FRAMES:
            raise ValueError(f'请选择至少 {MIN_COMPOSE_FRAMES} 张连拍照片')
        first = _read_timestamp(selected[0])
        groups, singles = [(first[0] if first else 0.0, selected)], 0
    else:
        groups, singles = scan_photos(input_folder, gap=gap, min_frames=min_frames,
                                      progress_cb=progress_cb, cancel_cb=cancel_cb)
    if progress_cb and groups:
        progress_cb(f"快筛完成：{len(groups)} 组候选，{singles} 张散照/小组")
    verdicts = []
    for i, (ts, files) in enumerate(groups, 1):
        if cancel_cb and cancel_cb():
            break
        if progress_cb:
            progress_cb(f"判定组 {i}/{len(groups)}：{len(files)} 帧")
        verdicts.append(judge_group(files, done_registry=registry,
                                    sample_frames=sample_frames, max_shift=max_shift,
                                    start_time=ts))
    return verdicts, singles


def selected_input_files(files):
    """验证并去重用户明确选中的路径，取消或输入无效时不能退回目录扫描。"""
    selected = sorted({Path(p).resolve() for p in files})
    if not selected:
        raise ValueError('请先选择要处理的照片')
    for path in selected:
        if not path.is_file():
            raise ValueError(f'所选照片不存在：{path}')
        if path.suffix.lower() not in SCAN_EXTS + ('.png', '.tif', '.tiff'):
            raise ValueError(f'不支持的照片格式：{path.name}')
    return dedup_raw_jpg(selected)
