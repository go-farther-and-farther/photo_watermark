# -*- coding: utf-8 -*-
"""拜耳重设计新增的筛片防误合闸门、快门感知分组与档位推荐单元测试（纯合成数据）。"""
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))
sys.path.insert(0, str(PROJECT_ROOT / 'tests'))

cv2 = pytest.importorskip('cv2')
piexif = pytest.importorskip('piexif')
rawpy = pytest.importorskip('rawpy')

from test_sr import _base_image, _warp  # noqa: E402
import sr_profiles  # noqa: E402
import sr_suggest  # noqa: E402


def _write_jpg_subsec(path, img, sec_float, exposure=(1, 250)):
    """写带亚秒时间戳与快门速度 EXIF 的合成 JPG。"""
    frame = (np.clip(img, 0, 1) * 255).astype(np.uint8)
    bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    ok, buf = cv2.imencode('.jpg', bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    assert ok
    Path(path).write_bytes(buf.tobytes())
    whole = int(sec_float)
    centi = int(round((sec_float - whole) * 100))
    if centi >= 100:
        whole += 1
        centi -= 100
    mm, ss = divmod(whole, 60)
    dt = f"2026:12:07 10:{mm:02d}:{ss:02d}"
    subsec = f"{centi:02d}"
    exif = piexif.dump({
        "Exif": {
            piexif.ExifIFD.DateTimeOriginal: dt.encode(),
            piexif.ExifIFD.SubSecTimeOriginal: subsec.encode(),
            piexif.ExifIFD.ExposureTime: exposure,
        }
    })
    piexif.insert(exif, str(path))


class TestSynthModesProfile:
    def test_mode_kwargs_and_auto_routing(self):
        assert sr_profiles.mode_kwargs('1x') == {'scale': 1.0, 'max_frames': 12}
        assert sr_profiles.mode_kwargs('1.5x') == {'scale': 1.5, 'max_frames': 14}
        assert sr_profiles.mode_kwargs('2x') == {'scale': 2.0, 'max_frames': 16}
        assert sr_profiles.mode_kwargs('自动推荐', recommended_scale=1.0)['scale'] == 1.0
        assert sr_profiles.mode_kwargs('自动推荐', recommended_scale=1.5)['scale'] == 1.5
        assert sr_profiles.mode_kwargs('自动推荐', recommended_scale=2.0)['scale'] == 2.0
        with pytest.raises(ValueError):
            sr_profiles.mode_kwargs('3x')


class TestShutterAdaptiveGrouping:
    def test_fast_shutter_splits_1_5s_pause_while_slow_shutter_keeps_0_5s_burst(self, tmp_path):
        """高速快门下 0.12s 连拍成组、1.5s 停顿拆开；1/2s 慢门下 0.9s 间隔仍归为同组。"""
        base = _base_image(160, 120)
        # 第一组：1/250s 快门，0.12s 间隔 4 张
        for i in range(4):
            _write_jpg_subsec(tmp_path / f"fast_a_{i:02d}.jpg", base, i * 0.12, exposure=(1, 250))
        # 相隔 1.50s 后重拍 4 张（旧 gap=2.0s 会误拼成 8 张，快门自适应应拆成 2 组）
        for i in range(4):
            _write_jpg_subsec(tmp_path / f"fast_b_{i:02d}.jpg", base, 2.0 + i * 0.12, exposure=(1, 250))
        # 第三组：1/2s 慢门夜景（2.5 * 0.5 = 1.25s），帧间隔 0.95s 仍应归为同组
        for i in range(4):
            _write_jpg_subsec(tmp_path / f"slow_{i:02d}.jpg", base, 10.0 + i * 0.95, exposure=(1, 2))

        groups, singles = sr_suggest.scan_photos(tmp_path, gap=None, min_frames=4)
        assert singles == 0
        assert len(groups) == 3
        assert [len(files) for _, files in groups] == [4, 4, 4]


class TestPanoramaAndConfidenceGates:
    def test_monotonic_panorama_sweep_rejected(self, tmp_path):
        """单向递增平移（净位移 > 5% 画幅且单向度 > 0.80）应作为疑似接片扫景直接拦截。"""
        # 构造宽画幅场景并裁取单向推进视窗（每步右移 10px，5 帧共平移 40px / 320px = 12.5%）
        big = _base_image(w=480, h=240, seed=19)
        files = []
        for i in range(6):
            x0 = i * 8  # 共平移 40px，单帧 8px 未超 auto_shift_limit(150px)，旧逻辑会放行！
            crop = big[:, x0:x0 + 320]
            p = tmp_path / f"pano_{i:02d}.jpg"
            _write_jpg_subsec(p, crop, i * 0.20)
            files.append(p)
        v = sr_suggest.judge_group(files)
        assert v.status == 'no'
        assert '接片' in v.reason or '扫景' in v.reason

    def test_low_phase_correlation_mismatched_frames_rejected(self, tmp_path):
        """换构图产生的异景帧（phaseCorrelate response < 0.22）必须剔除，不能靠假峰值混入。"""
        ref = _base_image(w=320, h=240, seed=101)
        files = []
        # 仅 2 张同景，其余 4 张完全不同场景（随机低相关图案）
        for i in range(2):
            p = tmp_path / f"mix_{i:02d}.jpg"
            _write_jpg_subsec(p, _warp(ref, i * 0.4, 0.2), i * 0.15)
            files.append(p)
        rng = np.random.default_rng(2026)
        for i in range(2, 6):
            other = rng.uniform(0.1, 0.9, (240, 320, 3)).astype(np.float32)
            other = cv2.GaussianBlur(other, (0, 0), 3.0)
            p = tmp_path / f"mix_{i:02d}.jpg"
            _write_jpg_subsec(p, other, i * 0.15)
            files.append(p)
        v = sr_suggest.judge_group(files)
        assert v.status == 'no'


class TestFocusSubjectMotionGate:
    def test_moving_sharp_foreground_subject_rejected_even_when_global_motion_under_15pct(self, tmp_path):
        """模拟长焦拍动物：94% 背景静止（全图平均变化 < 6%，旧阈值 15% 会漏放），但焦点主体跨帧持续变形，必须拦截。"""
        h, w = 360, 480
        rng = np.random.default_rng(42)
        # 静态自然背景（中频树林散景，让相位相关稳稳锁定背景 0 位移，同时锐度低于对焦主体）
        bg = cv2.GaussianBlur(_base_image(w=w, h=h, seed=33), (0, 0), 1.8)

        files = []
        # 中心约 72x72 区域（仅占全图 3.0%！）放置高锐度纹理“动物”，每帧在原地扭头变形
        for i in range(6):
            frame = bg.copy()
            sy, sx = 144, 204
            patch_x, patch_y = np.meshgrid(np.arange(72, dtype=np.float32), np.arange(72, dtype=np.float32))
            fur = 0.5 + 0.40 * np.sign(np.sin(patch_x * 1.1 + i * 1.5) * np.cos(patch_y * 1.1 - i * 1.1))
            frame[sy:sy + 72, sx:sx + 72] = np.stack([fur] * 3, axis=2)
            frame = np.clip(frame + rng.normal(0, 0.003, frame.shape).astype(np.float32), 0, 1)
            p = tmp_path / f"animal_{i:02d}.jpg"
            _write_jpg_subsec(p, frame, i * 0.12)
            files.append(p)

        v = sr_suggest.judge_group(files)
        assert v.status == 'no'
        assert '焦点' in v.reason or '主体' in v.reason or '动物' in v.reason

    def test_minor_corner_sway_still_passes(self, tmp_path):
        """静态清晰建筑风景中角落极小幅树叶晃动，不应误杀整组。"""
        base = _base_image(w=360, h=270, seed=77)
        shifts = [(0.0, 0.0), (0.4, 0.3), (-0.3, 0.5), (0.5, -0.4), (-0.4, -0.3), (0.2, 0.6)]
        files = []
        for i, (dx, dy) in enumerate(shifts):
            frm = _warp(base, dx, dy)
            # 右下角单个小区域轻微亮度扰动（非主焦点满幅持续剧烈变形）
            if i % 2 == 1:
                frm[-20:, -20:] = np.clip(frm[-20:, -20:] + 0.12, 0, 1)
            p = tmp_path / f"wind_{i:02d}.jpg"
            _write_jpg_subsec(p, frm, i * 0.12)
            files.append(p)
        v = sr_suggest.judge_group(files)
        assert v.status == 'ok'


class TestUnsupportedRawAndScaleRecommendation:
    def test_libraw_unsupported_error_gracefully_returns_no(self, tmp_path, monkeypatch):
        """遇到尼康 HE/HE* 等 LibRaw 不支持的压缩 RAW 时，返回 status='no' 而非崩溃。"""
        files = []
        for i in range(4):
            p = tmp_path / f"DSC_{i:04d}.NEF"
            p.write_bytes(b"fake_he_nef")
            files.append(p)

        def raise_unsupported(*args, **kwargs):
            raise rawpy.LibRawFileUnsupportedError("Unsupported compression")

        monkeypatch.setattr(sr_suggest, 'read_raw_as_gray', raise_unsupported)
        v = sr_suggest.judge_group(files)
        assert v.status == 'no'
        assert '暂不支持' in v.reason or '压缩格式' in v.reason

    def test_recommended_scale_tiers_1x_15x_2x(self, tmp_path):
        """按有效静止帧数与 2x2 亚像素象限覆盖推荐 1.0 / 1.5 / 2.0 倍率。"""
        base = _base_image(w=320, h=240, seed=55)

        # 1) 5 帧短连拍 -> 推荐 1.0x
        f_short = []
        for i, (dx, dy) in enumerate([(0, 0), (0.4, 0.3), (-0.3, 0.4), (0.3, -0.4), (-0.4, -0.3)]):
            p = tmp_path / f"s1x_{i:02d}.jpg"
            _write_jpg_subsec(p, _warp(base, dx, dy), i * 0.12)
            f_short.append(p)
        v1 = sr_suggest.judge_group(f_short)
        assert v1.status == 'ok'
        assert v1.recommended_scale == 1.0

        # 2) 三脚架零位移 6 帧 -> status='denoise_only' 且 recommended_scale == 1.0
        f_tri = []
        for i in range(6):
            p = tmp_path / f"tri_{i:02d}.jpg"
            _write_jpg_subsec(p, base, i * 0.12)
            f_tri.append(p)
        v_tri = sr_suggest.judge_group(f_tri)
        assert v_tri.status == 'denoise_only'
        assert v_tri.recommended_scale == 1.0

        # 3) 8 帧良好亚像素分布 -> 推荐 1.5x
        shifts_8 = [(0.0, 0.0), (0.42, 0.10), (0.12, 0.44), (-0.38, 0.35),
                    (0.35, -0.36), (-0.41, -0.32), (0.22, 0.28), (-0.18, 0.40)]
        f_mid = []
        for i, (dx, dy) in enumerate(shifts_8):
            p = tmp_path / f"s15x_{i:02d}.jpg"
            _write_jpg_subsec(p, _warp(base, dx, dy), i * 0.12)
            f_mid.append(p)
        v15 = sr_suggest.judge_group(f_mid)
        assert v15.status == 'ok'
        assert v15.recommended_scale == 1.5

        # 4) 12 帧覆盖全部 4 个亚像素象限 -> 推荐 2.0x
        shifts_12 = [
            (0.0, 0.0), (0.42, 0.38), (-0.41, 0.36), (0.39, -0.40), (-0.38, -0.39),
            (0.25, 0.15), (-0.22, 0.28), (0.28, -0.24), (-0.26, -0.21),
            (0.45, -0.12), (-0.15, 0.44), (0.14, -0.43),
        ]
        f_2x = []
        for i, (dx, dy) in enumerate(shifts_12):
            p = tmp_path / f"s2x_{i:02d}.jpg"
            _write_jpg_subsec(p, _warp(base, dx, dy), i * 0.12)
            f_2x.append(p)
        v2 = sr_suggest.judge_group(f_2x)
        assert v2.status == 'ok'
        assert v2.recommended_scale == 2.0
