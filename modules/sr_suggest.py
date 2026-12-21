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

# 相位相关组内自适应最低响应：仅剔除接近零相关的纯噪声/异景失配帧，避免误杀低纹理场景
PHASE_RESP_FLOOR = 0.03
PHASE_RESP_REL_CAP = 0.06
PHASE_RESP_REL_RATIO = 0.12
PHASE_RESP_MIN = PHASE_RESP_FLOOR  # 向下兼容常量别名
# 单向接片/摇摄扫景拦截阈值：净位移占画幅宽 >5% 且轨迹单向度 >0.80
PANO_NET_FRAC_LIMIT = 0.05
PANO_MONO_LIMIT = 0.80
# 焦点主体持续运动（如拍动物/飞鸟）：8x6 网格单块跨帧持续变化 >35% 且前25%焦点块中位变化 >10%
FOCUS_PERSIST_TILE_LIMIT = 0.35
FOCUS_MED_MOTION_LIMIT = 0.10
# 内容运动判定阈值（与 sr_process.reconstruct 一致：gamma 灰度差 >0.06 视为差异区，
# 差异区占比 >15% 的帧视为"内容在动"）
MOTION_DIFF = 0.06
MOTION_LIMIT = 0.15
# 亚像素多样性：可用帧小数位移两两最大欧氏距离低于该值视为近零位移（1x 净彩降噪）
SUBPIXEL_SPREAD = 0.1
# 快门感知默认同组最大间隔保底（秒）：含亚秒 EXIF 时取 max(0.65, 2.5*曝光秒)
AUTO_GAP_SUBSEC_FLOOR = 0.65
AUTO_GAP_INTSEC_FLOOR = 1.05
# 合成门槛：不足 4 张不合成（中位数锚定也更稳）
MIN_COMPOSE_FRAMES = 4


@dataclass
class Verdict:
    """一组的判定结果

    status: 'ok' | 'denoise_only' | 'no' | 'done'
    recommended_scale: 自动推荐倍率（1.0 / 1.5 / 2.0；不可合成组为 0.0）
    """
    files: list
    start_time: float
    status: str
    reason: str
    suggested_frames: int = 0
    metrics: dict = field(default_factory=dict)
    recommended_scale: float = 2.0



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


def _parse_exposure_seconds(tag_val):
    """解析 EXIF ExposureTime 标签值为曝光秒数（float），失败返回 None。"""
    if tag_val is None:
        return None
    s = str(tag_val).strip()
    if not s:
        return None
    if '/' in s:
        a, b = s.split('/', 1)
        try:
            den = float(b)
            return float(a) / den if den > 0 else None
        except ValueError:
            return None
    try:
        val = float(s)
        return val if val > 0 else None
    except ValueError:
        return None


def _read_timestamp(path):
    """读一张图的拍摄时间（含亚秒）；失败返回 None"""
    import exifread
    ts = _exif_datetime(path, exifread)
    if ts is None:
        return None
    return ts + _exif_subsecond(path, exifread), path


def _read_timing_info(path):
    """单次文件头解析读取 (时间戳, 路径, 曝光秒数或None, 是否含亚秒标签)。"""
    import exifread
    try:
        with open(str(path), 'rb') as f:
            tags = exifread.process_file(f, details=False, stop_tag='EXIF SubSecTimeDigitized')
    except Exception:
        return None
    base_ts = None
    for key in ('EXIF DateTimeOriginal', 'EXIF DateTimeDigitized', 'Image DateTime'):
        if key in tags:
            m = re.match(r'(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})',
                         str(tags[key]))
            if m:
                base_ts = datetime.datetime(*map(int, m.groups())).timestamp()
                break
    if base_ts is None:
        return None
    subsec = 0.0
    has_subsec = False
    for key in ('EXIF SubSecTimeOriginal', 'EXIF SubSecTime', 'EXIF SubSecTimeDigitized'):
        if key in tags:
            v = str(tags[key]).strip()
            if v.isdigit():
                subsec = parse_exif_subsecond(v)
                has_subsec = True
                break
    exp_sec = _parse_exposure_seconds(tags.get('EXIF ExposureTime'))
    return base_ts + subsec, path, exp_sec, has_subsec


def _pair_max_gap(prev_item, cur_item, explicit_gap):
    """计算相邻两张照片同组允许的最大时间间隔（秒）。"""
    if explicit_gap is not None and float(explicit_gap) > 0:
        return float(explicit_gap)
    exp_candidates = [x for x in (prev_item[2], cur_item[2]) if x is not None and x > 0]
    exp_sec = max(exp_candidates) if exp_candidates else 0.0
    floor = AUTO_GAP_SUBSEC_FLOOR if (prev_item[3] or cur_item[3]) else AUTO_GAP_INTSEC_FLOOR
    return max(floor, 2.5 * exp_sec)


def scan_photos(folder, gap=None, min_frames=4, progress_cb=None, cancel_cb=None):
    """第一层·快筛：EXIF 拍摄时间分组（线程池并行，不解码像素）

    gap=None 或 <=0 时启用快门感知自适应间隔 max(0.65s, 2.5*ExposureTime)
    （无亚秒标签的旧式整数秒 EXIF 自动放宽保底至 1.05s）；显式传入正数 gap 时按固定秒数切组。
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
        futures = [pool.submit(_read_timing_info, p) for p in files]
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
        limit = _pair_max_gap(cur[-1], it, gap)
        if it[0] - cur[-1][0] <= limit:
            cur.append(it)
        else:
            files_g = dedup_raw_jpg([p for _, p, *_ in cur])
            if len(files_g) >= min_frames:
                groups.append((cur[0][0], files_g))
            else:
                singles += len(files_g)
            cur = [it]
    if cur:
        files_g = dedup_raw_jpg([p for _, p, *_ in cur])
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


def phase_response_threshold(nonref_resps) -> float:
    """计算组内自适应相位相关最低响应门限。

    相位相关峰值天然随场景高频纹理对比度缩放（雾景/暗夜/柔和长焦整组可低至 0.06~0.16，
    而真正的零相关异景/失焦帧多在 <=0.02）。按组内最高非参考帧响应的 12%（夹在 [0.03, 0.06]）
    做粗筛，其余细粒度失配交由对齐后的内容差异与 ECC/模糊门控裁决。
    """
    vals = [float(r) for r in nonref_resps]
    if not vals:
        return PHASE_RESP_FLOOR
    return max(PHASE_RESP_FLOOR, min(PHASE_RESP_REL_CAP, PHASE_RESP_REL_RATIO * max(vals)))


def check_panorama_sweep_shifts(step_shifts, full_w: float):
    """基于按时间序相邻帧全尺寸位移步进列表 [(dx, dy), ...] 检测单向接片或摇摄扫景。

    与“前几张静止、最后1张手滑甩开”区分：真正的接片/摇摄要求至少 3 个步进
    沿主方向持续推进（单步 >1% 画幅宽），且不能由单次偶然剧烈跳变独占总路程。
    返回 (is_sweep, net_frac, mono_ratio)。
    """
    full_w = float(max(full_w, 1.0))
    if len(step_shifts) < 3:
        return False, 0.0, 0.0
    step_lens = [math.hypot(dx, dy) for dx, dy in step_shifts]
    path_len = sum(step_lens)
    sum_dx = sum(dx for dx, _ in step_shifts)
    sum_dy = sum(dy for _, dy in step_shifts)
    net_len = math.hypot(sum_dx, sum_dy)
    net_frac = net_len / full_w
    mono_ratio = net_len / max(path_len, 1e-6)
    if net_len <= 1e-6 or path_len <= 1e-6:
        return False, 0.0, 0.0
    ux, uy = sum_dx / net_len, sum_dy / net_len
    forward_steps = sum(
        1 for (dx, dy), sl in zip(step_shifts, step_lens)
        if sl > 0.01 * full_w and (dx * ux + dy * uy) > 0.5 * sl
    )
    single_jump_dominated = max(step_lens) > 0.65 * path_len
    is_sweep = (
        net_frac > PANO_NET_FRAC_LIMIT
        and mono_ratio > PANO_MONO_LIMIT
        and forward_steps >= 3
        and not single_jump_dominated
    )
    return is_sweep, net_frac, mono_ratio


def check_panorama_sweep(grays_ordered):
    """检测按时间排列的半尺寸灰度序列是否属于单向接片或摇摄扫景。"""
    if len(grays_ordered) < 4:
        return False, 0.0, 0.0
    _h, w = grays_ordered[0].shape[:2]
    full_w = float(max(w * 2, 1))
    steps = []
    for idx in range(len(grays_ordered) - 1):
        dx, dy, resp = estimate_shift(grays_ordered[idx], grays_ordered[idx + 1])
        if resp >= 0.08:
            steps.append((dx * 2.0, dy * 2.0))
    return check_panorama_sweep_shifts(steps, full_w)


def _match_exposure(ref_g, aligned, valid):
    """在有效重叠区估计亮度比，先扣掉整体曝光变化再检查画面运动。"""
    # 大图只抽样估计中位数，运动检测仍逐像素执行。
    step = max(1, int(math.sqrt(ref_g.size / 250_000)))
    sample = np.s_[::step, ::step]
    mask = valid[sample]
    if not mask.any():
        return aligned
    ref_med = float(np.median(ref_g[sample][mask]))
    frame_med = float(np.median(aligned[sample][mask]))
    if min(ref_med, frame_med) <= 1e-6:
        return aligned
    result = aligned * np.float32(ref_med / frame_med)
    np.minimum(result, 1.0, out=result)
    return result


def check_focus_subject_motion(ref_g, aligned_others, *, exposure_matched=False):
    """检测对焦清晰主体是否跨多帧持续变形移动（如长焦拍动物/飞鸟，背景静止但主体动）。

    aligned_others: 已对齐到 ref_g 的半尺寸灰度图迭代序列（越界区填 <0）。
    返回 (is_moving_subject, persist_max, focus_med)。
    """
    h, w = ref_g.shape[:2]
    ny, nx = 6, 8
    bh, bw = h // ny, w // nx
    if bh < 8 or bw < 8 or not aligned_others:
        return False, 0.0, 0.0

    hp_ref = np.abs(ref_g - cv2.GaussianBlur(ref_g, (0, 0), 2.0))
    tile_sharp = np.zeros((ny, nx), dtype=np.float64)
    for r in range(ny):
        for c in range(nx):
            tile_sharp[r, c] = float(hp_ref[r * bh:(r + 1) * bh, c * bw:(c + 1) * bw].mean())
    focus_tiles = tile_sharp >= np.percentile(tile_sharp, 75)

    persistent_tile_map = np.zeros((ny, nx), dtype=np.float64)
    focus_motions = []
    valid_count = 0
    for ali in aligned_others:
        valid = ali >= 0
        if int(valid.sum()) < 100:
            continue
        ali_norm = ali if exposure_matched else _match_exposure(ref_g, ali, valid)
        diff = cv2.absdiff(ali_norm, ref_g)
        diff[~valid] = 0
        diff_s = cv2.GaussianBlur(diff, (0, 0), 1.5)
        changed = (diff_s > 0.055) & valid

        tm = np.zeros((ny, nx), dtype=np.float64)
        for r in range(ny):
            for c in range(nx):
                v_sub = valid[r * bh:(r + 1) * bh, c * bw:(c + 1) * bw]
                if int(v_sub.sum()) < bh * bw * 0.5:
                    continue
                c_sub = changed[r * bh:(r + 1) * bh, c * bw:(c + 1) * bw]
                tm[r, c] = float(c_sub.sum() / v_sub.sum())
        focus_motions.append(float(tm[focus_tiles].mean()))
        persistent_tile_map += tm
        valid_count += 1

    if valid_count == 0:
        return False, 0.0, 0.0
    persistent_tile_map /= valid_count
    persist_max = float(persistent_tile_map.max())
    focus_med = float(np.median(focus_motions))
    is_moving = (persist_max > FOCUS_PERSIST_TILE_LIMIT) and (focus_med > FOCUS_MED_MOTION_LIMIT)
    return is_moving, persist_max, focus_med


def _circular_anchor_1d(vals):
    """计算 [0, 1) 周期相位的一维圆均值锚点；对径对称抵消时退回首元素。"""
    if not vals:
        return 0.0
    sc = sum(math.cos(2.0 * math.pi * v) for v in vals)
    ss = sum(math.sin(2.0 * math.pi * v) for v in vals)
    if math.hypot(sc, ss) < 1e-6:
        return vals[0] % 1.0
    return (math.atan2(ss, sc) / (2.0 * math.pi)) % 1.0


def _recommend_scale_and_cap(n_still_est, fracs):
    """按可用静止帧数与单位环面 T^2 上的亚像素跨度及平移不变 2x2 象限覆盖推荐档位。"""
    if not fracs:
        return 1.0, 12, '推荐 1x 净彩', 0, 0.0
    # 1) 单位环面 T^2 = (R/Z)^2 最短回绕距离（解决 0.49 与 -0.49 真实间距 0.02 却被算成 0.98 的问题）
    spread = 0.0
    for i in range(len(fracs)):
        ax, ay = fracs[i]
        for j in range(i + 1, len(fracs)):
            bx, by = fracs[j]
            dx = (ax - bx + 0.5) % 1.0 - 0.5
            dy = (ay - by + 0.5) % 1.0 - 0.5
            d = math.hypot(dx, dy)
            if d > spread:
                spread = d

    # 2) 以圆均值置于 (0.25, 0.25) 象限中心统计平移不变 2x2 象限覆盖（紧致簇不会因跨 0/0.5 边界虚增象限）
    anc_x = _circular_anchor_1d([fx % 1.0 for fx, _ in fracs])
    anc_y = _circular_anchor_1d([fy % 1.0 for _, fy in fracs])
    quads = {
        (1 if ((fy - anc_y + 0.25) % 1.0) >= 0.5 else 0,
         1 if ((fx - anc_x + 0.25) % 1.0) >= 0.5 else 0)
        for fx, fy in fracs
    }
    q_count = len(quads)

    if n_still_est >= 10 and spread >= 0.45 and q_count >= 3:
        return 2.0, 16, '推荐 2x 超分', q_count, spread
    if n_still_est >= 8 and spread >= 0.35 and q_count >= 2:
        return 1.5, 14, '推荐 1.5x 超分', q_count, spread
    return 1.0, 12, '推荐 1x 净彩', q_count, spread


def _is_unsupported_raw_error(exc):
    """仅识别 LibRaw 明确不支持的文件/压缩格式异常（如尼康 HE/HE*），放行损坏/IO/内存异常。"""
    try:
        import rawpy
        if isinstance(exc, rawpy.LibRawFileUnsupportedError):
            return True
    except Exception:
        pass
    name = type(exc).__name__
    msg = str(exc).lower()
    if name == 'LibRawFileUnsupportedError' or 'unsupported' in name.lower():
        return True
    if 'unsupported' in msg and ('libraw' in name.lower() or 'raw' in msg or 'compression' in msg or 'file' in msg):
        return True
    cause = getattr(exc, '__cause__', None)
    if cause is not None and cause is not exc:
        return _is_unsupported_raw_error(cause)
    return False


def _judge_sample(files, sample, start_time, max_shift, allow_extend):
    """对给定帧子集做防误合闸门与三指标判定；返回 Verdict。

    allow_extend=True 且位移/运动剔除后可用帧不足门槛时返回 None——
    说明抽样不足以定论，调用方应换全组帧重估（组内其余帧可能够用），
    与合成管线"剔除超限帧继续合成"的行为保持一致。
    """
    # 抽样子集里选最锐者为参考；半尺寸灰度解码 + 高频能量
    grays, scored = {}, []
    for p in sample:
        try:
            g = read_raw_as_gray(p, half_size=True)
        except Exception as exc:
            if _is_unsupported_raw_error(exc):
                return Verdict(
                    files, start_time, "no",
                    "RAW 压缩格式暂不支持（如高效率 HE/HE* 编码，需无损压缩或未压缩 RAW）",
                    recommended_scale=0.0,
                )
            raise
        grays[p] = g
        scored.append((float((g - cv2.GaussianBlur(g, (0, 0), 2.0)).std()), p))

    # 前置闸门 1：单向接片 / 摇摄扫景检测（按时间序相邻帧轨迹判定）
    ordered_grays = [grays[p] for p in sample]
    is_sweep, net_frac, mono_ratio = check_panorama_sweep(ordered_grays)
    if is_sweep:
        return Verdict(
            files, start_time, "no",
            f"疑似接片或单向摇摄扫景（单向平移占画幅 {net_frac:.0%}），不适合超分合成",
            metrics={"net_shift_frac": net_frac, "mono_ratio": mono_ratio},
            recommended_scale=0.0,
        )

    scored.sort(key=lambda x: -x[0])
    ref = scored[0][1]
    ref_g = grays[ref]
    if not max_shift:
        max_shift = auto_shift_limit(next(iter(grays.values())).shape)

    # 指标一：相位相关置信度 + 位移范围（半尺寸相位相关 → 全尺寸 ×2），超限/失配帧剔除
    shift_full = {ref: (0.0, 0.0)}
    resps = {ref: 1.0}
    for p in sample:
        if p == ref:
            continue
        dx, dy, resp = estimate_shift(ref_g, grays[p])
        shift_full[p] = (dx * 2.0, dy * 2.0)
        resps[p] = float(resp)
    dists = {p: math.hypot(*shift_full[p]) for p in sample}
    max_dist = max(dists.values())
    resp_thr = phase_response_threshold([resps[p] for p in sample if p != ref])
    usable = [p for p in sample if (p == ref or resps[p] >= resp_thr) and dists[p] <= max_shift]
    if len(usable) < MIN_COMPOSE_FRAMES:
        if allow_extend:
            return None
        low_resp_cnt = sum(1 for p in sample if p != ref and resps[p] < resp_thr)
        within_shift_cnt = sum(1 for p in sample if dists[p] <= max_shift)
        if low_resp_cnt > 0 and within_shift_cnt >= MIN_COMPOSE_FRAMES:
            return Verdict(
                files, start_time, "no",
                f"画面变动或换构图过大（相关性过低 {low_resp_cnt} 张），同景可用仅 {len(usable)} 张"
                f"（需≥{MIN_COMPOSE_FRAMES}）",
                metrics={"min_phase_resp": min(resps.values()), "phase_resp_thr": resp_thr,
                         "max_shift_px": max_dist},
                recommended_scale=0.0,
            )
        return Verdict(files, start_time, "no",
                       f"抖动过大：已剔除位移>{max_shift:.0f}px 的帧，可用仅 {len(usable)} 张"
                       f"（需≥{MIN_COMPOSE_FRAMES}）",
                       metrics={"max_shift_px": max_dist},
                       recommended_scale=0.0)

    # 指标二：全图内容运动（按位移 warp 回参考帧后比差异区占比），超限帧剔除
    h, w = ref_g.shape
    motion = {ref: 0.0}
    aligned_map = {}
    for p in usable:
        if p == ref:
            continue
        M = np.float32([[1, 0, -shift_full[p][0] / 2.0],
                        [0, 1, -shift_full[p][1] / 2.0]])
        aligned = cv2.warpAffine(grays[p], M, (w, h), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=-1.0)
        valid = aligned >= 0
        aligned = _match_exposure(ref_g, aligned, valid)
        aligned_map[p] = aligned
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
                       metrics={"motion_frac": worst},
                       recommended_scale=0.0)

    # 前置闸门 2：焦点主体持续运动检测（拦截长焦拍动物/飞鸟等背景静但主体动的连拍）
    still_aligned = [aligned_map[p] for p in still if p != ref and p in aligned_map]
    is_subj_moving, persist_max, focus_med = check_focus_subject_motion(
        ref_g, still_aligned, exposure_matched=True)
    if is_subj_moving:
        return Verdict(
            files, start_time, "no",
            f"焦点主体持续运动（局部连续变化 {persist_max:.0%}，如动物/飞鸟活动），建议保留单张",
            metrics={"persist_tile_max": persist_max, "focus_motion_med": focus_med},
            recommended_scale=0.0,
        )

    # 指标三：亚像素多样性与推荐合成档位（1x / 1.5x / 2x）
    fracs = []
    for p in still:
        dx, dy = shift_full[p]
        fracs.append((dx - round(dx), dy - round(dy)))
    estimated = len(sample) < len(files)
    n_still_est = round(len(files) * len(still) / len(sample))
    rec_scale, _cap_frames, rec_label, q_count, spread = _recommend_scale_and_cap(n_still_est, fracs)
    suggested = min(16, n_still_est)

    if spread < SUBPIXEL_SPREAD:
        return Verdict(files, start_time, "denoise_only",
                       f"三脚架/近零位移：推荐 1x 原像素净彩（消除伪色与噪点，建议用 {suggested} 帧）",
                       suggested_frames=suggested,
                       metrics={"subpixel_spread_px": spread, "quadrants": q_count},
                       recommended_scale=1.0)

    dropped = len(sample) - len(still)
    extra = f"，已剔除 {dropped} 帧" if dropped else ""
    sampling_note = f'抽查 {len(sample)}/{len(files)} 帧，估计' if estimated else ''
    return Verdict(
        files, start_time, "ok",
        f"{rec_label} · {sampling_note}建议用 {suggested} 帧{extra}"
        f"（画面移动 {max_dist:.1f}px，亚像素跨度 {spread:.2f}px）",
        suggested_frames=suggested,
        metrics={"max_shift_px": max_dist, "subpixel_spread_px": spread,
                 "quadrants": q_count, "sampled_frames": len(sample),
                 "suggested_is_estimate": estimated},
        recommended_scale=rec_scale,
    )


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
                       f"帧数不足（只有 {n} 张，需 ≥{MIN_COMPOSE_FRAMES}）",
                       recommended_scale=0.0)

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


def scan_and_judge(input_folder=None, output_dir=None, gap=None, min_frames=4,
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
