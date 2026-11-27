# -*- coding: utf-8 -*-
"""blur_cull 糊片清理的纯逻辑与落盘测试

覆盖：
- 编号解析与 --after/--first/--last 筛选
- 按时间分组（含无 EXIF 时间的兜底）
- 组内相对锐度与三档判定（单帧组永不判糊）
- 拉普拉斯方差对模糊的单调性、对噪声的鲁棒性
- 同名 JPG 侧车联动删除、CSV/联系表落盘
"""
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

cv2 = pytest.importorskip("cv2")

import blur_cull as bc  # noqa: E402


# ---------- 工具 ----------

def _frame(name, ts, score):
    return bc.Frame(path=Path(name), ts=ts, score=score, scored=True)


def _unscored(name, ts):
    """解码失败的帧：score 留在 0，判定时必须原地保留。"""
    return bc.Frame(path=Path(name), ts=ts, score=0.0, scored=False)


def _texture(h=160, w=160, seed=0):
    """带细节的合成图：斜条纹 + 方块，模拟真实场景的高频结构。"""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    img = 128 + 60 * np.sin((xx + 2 * yy) / 3.0)
    img[h // 4:h // 2, w // 4:w // 2] = 220
    img += rng.normal(0, 6, img.shape)
    return np.clip(img, 0, 255)


# ---------- 编号与筛选 ----------

def test_frame_index_reads_trailing_number():
    assert bc.frame_index(Path("P1093278.RW2")) == 1093278
    assert bc.frame_index(Path("DSC_0178.NEF")) == 178
    assert bc.frame_index(Path("no_number.RW2")) is None


def test_filter_files_after_is_exclusive():
    paths = [Path(f"P1093{n:03d}.RW2") for n in (276, 278, 279, 305)]
    got = bc.filter_files(paths, after="P1093278.RW2")
    assert [p.name for p in got] == ["P1093279.RW2", "P1093305.RW2"]


def test_filter_files_first_last_inclusive():
    paths = [Path(f"P1093{n:03d}.RW2") for n in (276, 278, 279, 305)]
    got = bc.filter_files(paths, first="1093278", last="1093279")
    assert [p.name for p in got] == ["P1093278.RW2", "P1093279.RW2"]


def test_filter_files_without_filter_keeps_unnumbered():
    paths = [Path("a.RW2"), Path("b_01.RW2")]
    assert bc.filter_files(paths) == paths
    # 有筛选时无编号文件无法定位，直接排除
    assert bc.filter_files(paths, first=1) == [Path("b_01.RW2")]


# ---------- 分组 ----------

def test_group_by_time_splits_on_gap():
    fs = [_frame("a.RW2", 0.0, 100), _frame("b.RW2", 1.0, 90),
          _frame("c.RW2", 40.0, 80)]
    groups = bc.group_by_time(fs, gap=30)
    assert [len(g) for g in groups] == [2, 1]


def test_group_by_time_merges_slow_burst_within_gap():
    # 1/10s → 1/20s 这种同场景慢连拍，间隔 20 秒也要并到一组
    fs = [_frame(f"{i}.RW2", i * 20.0, 100 - i) for i in range(3)]
    assert [len(g) for g in bc.group_by_time(fs, gap=30)] == [3]


def test_group_by_time_missing_exif_is_singleton():
    fs = [_frame("a.RW2", 0.0, 100), _frame("b.RW2", None, 1.0), _frame("c.RW2", 1.0, 90)]
    groups = bc.group_by_time(fs, gap=30)
    assert any(len(g) == 1 and g[0].path.name == "b.RW2" for g in groups)
    assert sum(len(g) for g in groups) == 3


# ---------- 判定 ----------

def test_assign_relative_and_decide_three_levels():
    fs = [_frame("a.RW2", 0.0, 1000), _frame("b.RW2", 1.0, 850),
          _frame("c.RW2", 2.0, 750), _frame("d.RW2", 3.0, 500)]
    groups = bc.group_by_time(fs, gap=30)
    bc.assign_relative(groups)
    bc.decide(groups, ratio=0.80, review=0.90)
    assert [f.decision for f in fs] == [bc.DEC_KEEP, bc.DEC_SOFT, bc.DEC_BLUR, bc.DEC_BLUR]
    assert fs[0].rel == pytest.approx(1.0)


def test_single_frame_group_never_deleted():
    fs = [_frame("solo.RW2", 0.0, 12.0)]
    bc.assign_relative(bc.group_by_time(fs, gap=30))
    bc.decide(bc.group_by_time(fs, gap=30), ratio=0.80)
    assert bc.group_by_time(fs, gap=30)[0][0].decision == bc.DEC_KEEP


def test_unscored_frame_is_kept_and_excluded_from_best():
    """解码失败的帧不能因为 score=0 被判成最糊，也不能当组内基准。"""
    fs = [_frame("a.RW2", 0.0, 1000), _unscored("bad.RW2", 1.0), _frame("c.RW2", 2.0, 950)]
    groups = bc.group_by_time(fs, gap=30)
    bc.assign_relative(groups)
    bc.decide(groups, ratio=0.80)
    assert [f.decision for f in fs] == [bc.DEC_KEEP, bc.DEC_KEEP, bc.DEC_KEEP]
    assert fs[0].rel == pytest.approx(1.0)
    assert fs[1].rel == 0.0


def test_decide_threshold_is_configurable():
    fs = [_frame("a.RW2", 0.0, 1000), _frame("b.RW2", 1.0, 790)]
    groups = bc.group_by_time(fs, gap=30)
    bc.assign_relative(groups)
    bc.decide(groups, ratio=0.80, review=0.90)
    assert fs[1].decision == bc.DEC_BLUR
    bc.decide(groups, ratio=0.70, review=0.90)
    assert fs[1].decision == bc.DEC_SOFT


def test_exposure_conflict_detects_mixed_shutter():
    fs = [_frame("a.RW2", 0.0, 1), _frame("b.RW2", 1.0, 1)]
    fs[0].shutter, fs[1].shutter = "1/10", "1/20"
    assert bc.exposure_conflicts(fs)
    fs[1].shutter = "1/10"
    assert bc.exposure_conflicts(fs) == []


# ---------- 锐度指标 ----------

def test_sharpness_drops_with_blur():
    tex = _texture()
    blur = cv2.GaussianBlur(tex, (0, 0), 3.0)
    assert bc.sharpness(tex) > bc.sharpness(blur) * 1.5


def test_sharpness_survives_noise_added_to_both():
    """同一噪声水平下，糊帧必须仍然判得更低（不能靠噪点取胜）。"""
    rng = np.random.default_rng(7)
    tex = _texture()
    blur = cv2.GaussianBlur(tex, (0, 0), 3.0)
    noisy_sharp = tex + rng.normal(0, 8, tex.shape)
    noisy_blur = blur + rng.normal(0, 8, blur.shape)
    assert bc.sharpness(noisy_sharp) > bc.sharpness(noisy_blur)


# ---------- 侧车与删除 ----------

def test_sidecar_for_matches_case(tmp_path):
    raw = tmp_path / "P1093305.RW2"
    raw.write_bytes(b"x")
    assert bc.sidecar_for(raw) is None
    (tmp_path / "P1093305.JPG").write_bytes(b"x")
    assert bc.sidecar_for(raw).name == "P1093305.JPG"


def test_thumb_falls_back_to_raw_when_sidecar_broken(tmp_path, monkeypatch):
    """同名 JPG 侧车损坏时，缩略图要退回解 RAW，不能整块报废成黑图。"""
    raw = tmp_path / "P1093305.RW2"
    raw.write_bytes(b"x")                                   # 真解码走 monkeypatch
    (tmp_path / "P1093305.JPG").write_bytes(b"not a jpg")   # 侧车是坏的
    monkeypatch.setattr(bc, "decode_gray", lambda p: np.full((100, 150), 128.0))
    t = bc._thumb(raw, 50)
    assert t.shape[1] == 50 and t.shape[2] == 3             # 压到 tile 宽，说明走了回退


def test_collect_deletions_includes_sidecar(tmp_path):
    raw = tmp_path / "P1093305.RW2"
    jpg = tmp_path / "P1093305.JPG"
    raw.write_bytes(b"x")
    jpg.write_bytes(b"x")
    f = bc.Frame(path=raw, decision=bc.DEC_BLUR)
    assert {p.name for p in bc.collect_deletions([f])} == {"P1093305.RW2", "P1093305.JPG"}
    assert [p.name for p in bc.collect_deletions([f], with_sidecar=False)] == ["P1093305.RW2"]


def test_delete_files_hard_removes(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("1")
    b.write_text("2")
    done, failed = bc.delete_files([a, b], recycle=False)
    assert len(done) == 2 and not failed
    assert not a.exists() and not b.exists()


# ---------- 进度回调（GUI 用） ----------

def test_score_frames_reports_progress(monkeypatch):
    """GUI 靠 on_progress 回填进度条；回调必须逐帧触发且顺序正确。"""
    monkeypatch.setattr(bc, "decode_gray", lambda p: np.zeros((8, 8), np.float32))
    monkeypatch.setattr(bc, "read_meta", lambda p, m=None: {"ts": 0.0, "shutter": "1/250"})
    monkeypatch.setattr(bc, "sharpness", lambda g: 123.0)
    frames = [bc.Frame(path=Path(f"a{i}.RW2")) for i in range(3)]
    seen = []
    bc.score_frames(frames, verbose=False,
                    on_progress=lambda i, t, f: seen.append((i, t, f.name)))
    assert seen == [(1, 3, "a0.RW2"), (2, 3, "a1.RW2"), (3, 3, "a2.RW2")]
    assert all(f.scored and f.score == 123.0 for f in frames)


def test_blur_gui_exposes_window_entry():
    """主程序按 `from blur_gui import open_blur_window` 懒加载，入口不能被改名。"""
    pytest.importorskip("tkinter")
    import blur_gui
    assert callable(blur_gui.open_blur_window)
    assert hasattr(blur_gui, "App")


def test_build_review_survives_tagged_rows():
    """回归：确认栏行是（帧, 勾选, 标签）三元组，缩略图线程的帧列表不能再按二元解包。

    首版修复前 `[f for f, _ in rows]` 对三元组抛 ValueError，导致出报告后
    缩略图线程起不来、删除按钮停在禁用态。
    """
    pytest.importorskip("tkinter")
    import tkinter as tk
    try:
        root = tk.Tk()
    except Exception:                                     # 无桌面会话的环境跳过
        pytest.skip("本环境开不了 Tk 窗口")
    import blur_gui
    root.withdraw()
    app = blur_gui.App(root)
    try:
        blur = [bc.Frame(path=Path(f"P10900{i}.RW2"), decision=bc.DEC_BLUR)
                for i in range(2)]
        soft = [bc.Frame(path=Path("P1090002.RW2"), decision=bc.DEC_SOFT)]
        extra = [bc.Frame(path=Path("P1090003.RW2"), decision=bc.DEC_EXTRA)]
        app._build_review(blur, soft, extra)              # 修复前这里抛 ValueError
        assert len(app._rows) == 4
        assert len(app._checked_frames()) == 3            # 糊 2 + 多余 1 默认勾选
    finally:
        root.destroy()


# ---------- 报告落盘 ----------

def test_write_csv_and_sheet(tmp_path):
    # 用 JPG 侧车供联系表取缩略图，避免解码真实 RAW
    raw = tmp_path / "P1093305.RW2"
    raw.write_bytes(b"x")
    img = _texture(120, 160).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_GRAY2BGR))
    (tmp_path / "P1093305.JPG").write_bytes(buf.tobytes())

    frames = [bc.Frame(path=raw, ts=0.0, score=100, rel=0.5, group=1,
                       decision=bc.DEC_BLUR, shutter="1/10")]
    csv_path = bc.write_csv(frames, tmp_path / "out" / "r.csv")
    sheet_path = bc.write_contact_sheet(frames, tmp_path / "out" / "r.jpg")
    assert csv_path.exists() and sheet_path.exists()
    head = csv_path.read_text(encoding="utf-8-sig").splitlines()[0]
    assert "相对锐度%" in head and "判定" in head
    assert cv2.imread(str(sheet_path)) is not None


# ---------- 每组最大保留（配额） ----------

def _ladder(ratio=0.80, review=0.90, max_keep=0):
    """四帧 1000/900/700/400：阈值 0.80/0.90 下为 保留/保留/糊/糊。"""
    fs = [_frame("a.RW2", 0.0, 1000), _frame("b.RW2", 1.0, 900),
          _frame("c.RW2", 2.0, 700), _frame("d.RW2", 3.0, 400)]
    groups = bc.group_by_time(fs, gap=30)
    bc.assign_relative(groups)
    bc.decide(groups, ratio=ratio, review=review, max_keep=max_keep)
    return fs


def test_quota_marks_lowest_beyond_limit():
    """保留档超出每组保留数的、锐度最低的帧改判多余；糊的照旧。"""
    fs = _ladder(max_keep=1)
    got = {f.name: f.decision for f in fs}
    assert got == {"a.RW2": bc.DEC_KEEP, "b.RW2": bc.DEC_EXTRA,
                   "c.RW2": bc.DEC_BLUR, "d.RW2": bc.DEC_BLUR}


def test_quota_zero_is_noop():
    fs = _ladder(max_keep=0)
    assert all(f.decision != bc.DEC_EXTRA for f in fs)


def test_quota_does_not_count_blur_or_soft():
    """糊/软已各归各类，不占配额，也不会被二次改判成多余。"""
    # 850 → 软（0.85 在 0.80–0.90 之间），配额=1 时保留档只有 a 一帧
    fs = [_frame("a.RW2", 0.0, 1000), _frame("s.RW2", 1.0, 850),
          _frame("c.RW2", 2.0, 700), _frame("d.RW2", 3.0, 400)]
    groups = bc.group_by_time(fs, gap=30)
    bc.assign_relative(groups)
    bc.decide(groups, ratio=0.80, review=0.90, max_keep=1)
    got = {f.name: f.decision for f in fs}
    assert got == {"a.RW2": bc.DEC_KEEP, "s.RW2": bc.DEC_SOFT,
                   "c.RW2": bc.DEC_BLUR, "d.RW2": bc.DEC_BLUR}


def test_quota_smaller_group_untouched():
    fs = [_frame(f"g{n}.RW2", float(n), 100.0 + n) for n in range(4)]
    groups = bc.group_by_time(fs, gap=30)
    bc.assign_relative(groups)
    bc.decide(groups, ratio=0.80, review=0.90, max_keep=16)
    assert all(f.decision == bc.DEC_KEEP for f in fs)


def test_quota_never_marks_unscored():
    """解码失败的帧 score=0 按锐度必然垫底，但绝不判多余、也不占配额。"""
    fs = [_frame("a.RW2", 0.0, 1000), _frame("b.RW2", 1.0, 950),
          _unscored("bad.RW2", 2.0), _frame("c.RW2", 3.0, 900)]
    groups = bc.group_by_time(fs, gap=30)
    bc.assign_relative(groups)
    bc.decide(groups, ratio=0.80, review=0.90, max_keep=2)
    got = {f.name: f.decision for f in fs}
    assert got["bad.RW2"] == bc.DEC_KEEP          # 永不删
    assert got["c.RW2"] == bc.DEC_EXTRA           # 锐度最低的保留档让位
    assert got["a.RW2"] == got["b.RW2"] == bc.DEC_KEEP


# ---------- 并行打分 ----------

def test_score_frames_cancels_pending_decodes(monkeypatch):
    frames = [bc.Frame(Path(f'照片_{index}.jpg')) for index in range(5)]
    decoded = []
    cancelled = False

    def decode(path):
        decoded.append(path)
        return _texture()

    def stop_after_first(*_args):
        nonlocal cancelled
        cancelled = True

    monkeypatch.setattr(bc, 'read_meta', lambda *_args: {})
    monkeypatch.setattr(bc, 'decode_gray', decode)
    bc.score_frames(frames, verbose=False, workers=2, on_progress=stop_after_first,
                    cancel_cb=lambda: cancelled)
    assert decoded == [frames[0].path]
    assert [frame.scored for frame in frames] == [True, False, False, False, False]


def test_score_frames_parallel_matches_serial(monkeypatch):
    """并行与串行的最终结果逐帧一致：分数、scored、EXIF 字段、进度顺序。

    monkeypatch 的 decode_gray 用 time.sleep 放大解码耗时（真释放 GIL 的
    语义），确保并行分支真的在跑而不是退化成串行。
    """
    import time as _time

    def fake_decode(path):
        _time.sleep(0.03)
        return float(path.stem.replace('f', ''))  # 可从路径推出的确定性"图像"

    def fake_sharpness(gray):
        return gray * 10.0                        # score = 编号*10

    def fake_meta(path, m=None):
        return {'ts': float(path.stem.replace('f', '')), 'shutter': '1/250',
                'iso': '100', 'fnum': '5.6', 'focal': '50.0 mm'}

    monkeypatch.setattr(bc, "decode_gray", fake_decode)
    monkeypatch.setattr(bc, "sharpness", fake_sharpness)
    monkeypatch.setattr(bc, "read_meta", fake_meta)
    frames = [bc.Frame(path=Path(f"f{i}.RW2")) for i in range(1, 9)]

    bc.score_frames(frames, verbose=False, workers=1)
    serial = [(f.ts, f.shutter, f.iso, f.fnum, f.focal, f.score, f.scored) for f in frames]

    for f in frames:                              # 复位再并行跑一遍
        f.ts, f.shutter, f.iso, f.fnum, f.focal = None, '-', '-', '-', '-'
        f.score, f.scored = 0.0, False
    seen = []
    bc.score_frames(frames, verbose=False, workers=0,
                    on_progress=lambda i, t, f: seen.append((i, f.name)))
    parallel = [(f.ts, f.shutter, f.iso, f.fnum, f.focal, f.score, f.scored) for f in frames]

    assert parallel == serial
    assert seen == [(i, f"f{i}.RW2") for i in range(1, 9)]   # 进度顺序不变
    assert [f.score for f in frames] == [i * 10.0 for i in range(1, 9)]


def test_score_frames_actually_runs_parallel(monkeypatch):
    """防假并行回归：计数器记录同时在解码的线程数，必须 ≥2。

    若某天改动让并行分支退化（比如误在持锁状态下解码），此测试会失败。
    """
    import threading
    import time as _time

    lock = threading.Lock()
    state = {'active': 0, 'max': 0}

    def fake_decode(path):
        with lock:
            state['active'] += 1
            state['max'] = max(state['max'], state['active'])
        _time.sleep(0.05)
        with lock:
            state['active'] -= 1
        return np.zeros((4, 4))

    monkeypatch.setattr(bc, "decode_gray", fake_decode)
    monkeypatch.setattr(bc, "sharpness", lambda g: 1.0)
    monkeypatch.setattr(bc, "read_meta", lambda p, m=None: {'ts': None})
    frames = [bc.Frame(path=Path(f"f{i}.RW2")) for i in range(6)]
    bc.score_frames(frames, verbose=False, workers=0)
    assert state['max'] >= 2, f"解码从未并发（峰值 {state['max']}）"
    assert all(f.scored for f in frames)


def test_score_frames_parallel_survives_decode_failure(monkeypatch):
    """批量并行中某帧解码失败：该帧 scored=False 但 EXIF 仍回填（分组靠 ts），
    其余帧不受影响；首帧失败时内存闸退回估算值，不影响后续帧。"""
    def fake_decode(path):
        if path.stem == 'bad':
            raise IOError('模拟损坏文件')
        return np.zeros((4, 4))

    monkeypatch.setattr(bc, "decode_gray", fake_decode)
    monkeypatch.setattr(bc, "sharpness", lambda g: 42.0)
    monkeypatch.setattr(bc, "read_meta", lambda p, m=None: {'ts': 1.0, 'shutter': '1/60'})
    frames = [bc.Frame(path=Path(n)) for n in ('bad', 'a1.RW2', 'a2.RW2')]
    bc.score_frames(frames, verbose=False, workers=0)
    assert [f.scored for f in frames] == [False, True, True]
    assert all(f.ts == 1.0 and f.shutter == '1/60' for f in frames)  # 坏帧也有 ts
    assert frames[0].score == 0.0


def test_score_workers_negative_rejected():
    """负并行数直接报错，与 sr_process._worker_count 口径一致。"""
    with pytest.raises(ValueError):
        bc._score_workers(-1, 4, 1024)


def test_score_workers_caps_by_frame_size():
    """超大帧（中画幅级别灰度 >200MB）并行收到 4 路，不把内存打满。"""
    big = 300 * 1024 ** 2
    assert bc._score_workers(0, 100, big) <= 4
    assert bc._score_workers(0, 100, 1024) <= 8   # 小帧最多 8 路
    assert bc._score_workers(0, 2, 1024) == 1     # 只有 1 个待并行任务
