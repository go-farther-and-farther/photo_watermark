# -*- coding: utf-8 -*-
"""跨曝光/跨 ISO 融合：增益归一先于门控 + 像素级良曝度权重

背景见 devdocs/2026-10-26_交接_渲染v4与v2.2.0.md 待办 0：跨曝光序列曾因
"运动占比在增益归一之前测" 被整组剔光（学校 ISO 8000–51200 阶梯实测运动
占比 25–85%，其实全是曝光差）。合成数据覆盖：
1) _estimate_gain_bias 的线性域仿射口径（帧→参考，宽截断）；
2) _align_stats 在光度归一之后测运动占比——纯曝光差不得算成内容移动；
3) reconstruct 端到端：跨曝光 4 帧全部参与融合、曝光锚定最暗帧、
   原生裁切帧被良曝度权重排除（母版动态范围不塌）。
"""
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

cv2 = pytest.importorskip("cv2")

import sr_process  # noqa: E402


def _linear_to_gamma(img):
    return np.clip(img, 0.0, 1.0) ** (1.0 / 2.2)


def _texture_scene(w=480, h=360, seed=11):
    """中调纹理 + 高光台 + 深影角：相位相关有高频可用，良曝度有结构可用"""
    rng = np.random.default_rng(seed)
    x, y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    lin = 0.1 + 0.03 * np.sin(x * 0.21 + y * 0.13) + 0.02 * np.sin(x * 0.57 - y * 0.41)
    lin += rng.normal(0, 0.004, lin.shape).astype(np.float32)
    lin[40:120, 320:440] = 0.55          # 高光台：亮帧（e=2）原生裁切区
    lin[h - 80:, :w // 3] = 0.02         # 深影角
    return np.clip(lin, 0.0, 1.0).astype(np.float32)


class TestGainNormalizedGating:
    """门控顺序：线性域增益归一必须在运动占比/残差之前"""

    def test_motion_frac_uses_gain_normalization(self):
        lin = _texture_scene()
        ref_gamma = _linear_to_gamma(lin)
        # 本帧线性亮度 1/6.4（≈2.7 档 ISO 差），内容零移动
        frm_gamma = _linear_to_gamma(lin / 6.4)
        mf_raw, _ = sr_process._align_stats(ref_gamma, frm_gamma,
                                            np.eye(3, dtype=np.float64))
        assert mf_raw > 0.15, "未归一的纯曝光差必须被检出为大幅差异（否则旧管线不会剔错帧）"
        mf_norm, rms = sr_process._align_stats(ref_gamma, frm_gamma,
                                               np.eye(3, dtype=np.float64),
                                               gain=6.4, bias=0.0)
        assert mf_norm < 0.02, "归一后同一素材运动占比应归零"
        assert rms < 0.02

    def test_estimate_gain_bias_iso_ladder(self):
        lin = _texture_scene()
        ref_gamma = _linear_to_gamma(lin)
        d = (0.0, 0.0)
        for ratio in (6.4, 1.0 / 6.4, 2.24, 1.0 / 2.24):
            frm_gamma = _linear_to_gamma(lin * ratio)
            g, b = sr_process._estimate_gain_bias(ref_gamma, frm_gamma, d)
            expect = 1.0 / ratio          # 帧→参考：亮帧除暗、暗帧乘亮
            assert abs(g - expect) < 0.05 * expect, f"ratio={ratio}: G={g}"
            assert abs(b) < 0.01

    def test_estimate_gain_bias_affine_with_offset(self):
        lin = _texture_scene()
        ref_gamma = _linear_to_gamma(lin)
        frm_gamma = _linear_to_gamma(lin * 0.5 + 0.02)
        # ref = 2·frame − 0.04（系数方向：帧→参考）
        g, b = sr_process._estimate_gain_bias(ref_gamma, frm_gamma, (0.0, 0.0))
        assert abs(g - 2.0) < 0.1
        assert abs(b + 0.04) < 0.01

    def test_large_frame_regression_preserves_exposure_and_rejects_clipping(self):
        """大图走分块降采样，过曝区及其邻域不能参与光度回归。"""
        lin = _texture_scene(w=962, h=724)
        lin[160:430, 480:710] = 0.85
        a = _linear_to_gamma(lin)
        b = _linear_to_gamma(3 * lin + 0.03)
        g, offset = sr_process._estimate_gain_bias(a, b, (0, 0))
        assert g == pytest.approx(1 / 3, abs=0.008)
        assert offset == pytest.approx(-0.01, abs=0.003)

    @pytest.mark.parametrize('value', [0.0, 0.3, 1.0])
    def test_constant_image_has_identity_gain(self, value):
        """没有可拟合的亮度变化时，不能把同一画面压到原亮度的十二分之一。"""
        frame = np.full((192, 256), value, np.float32)
        assert sr_process._estimate_gain_bias(frame, frame, (0, 0)) == pytest.approx((1, 0))

    def test_group_scan_does_not_treat_exposure_changes_as_motion(self, monkeypatch):
        """扫描和重建都应保留只有曝光变化的静止连拍。"""
        import sr_suggest

        scene = _texture_scene()
        paths = [Path(f'img{i}.nef') for i in range(4)]
        images = {p: _linear_to_gamma(scene * e)
                  for p, e in zip(paths, (1.0, 0.5, 0.25, 0.125))}
        monkeypatch.setattr(sr_suggest, 'read_raw_as_gray', lambda p, half_size: images[p])
        verdict = sr_suggest.judge_group(paths)
        assert verdict.status == 'denoise_only', verdict.reason


class TestApplyPhotometricGamma:
    """线性域仿射系数套到 gamma 域图上的精确往返"""

    def test_identity_passthrough(self):
        rng = np.random.default_rng(0)
        img = rng.random((8, 8), dtype=np.float32)
        out = sr_process._apply_photometric_gamma(img, 1.0, 0.0)
        assert np.array_equal(out, img)

    def test_gain_roundtrip_value(self):
        img = np.full((4, 4), 0.5, dtype=np.float32)
        out = sr_process._apply_photometric_gamma(img, 2.0, 0.0)
        expect = (0.5 ** 2.2 * 2.0) ** (1.0 / 2.2)
        assert np.allclose(out, expect, atol=1e-6)

    def test_negative_border_clamped(self):
        # remap 边界 -1 不得产生 NaN，且被压到 0
        img = np.full((4, 4), -1.0, dtype=np.float32)
        out = sr_process._apply_photometric_gamma(img, 6.4, 0.0)
        assert np.isfinite(out).all() and out.max() == 0.0


class TestCrossExposureReconstruct:
    def test_bayer_bracket_uses_darkest_domain_from_registration_to_fusion(self, monkeypatch):
        """只替换传感器读入，实跑对齐、光度估计、运动筛选和拜耳直融。"""
        from test_sr_bayer import _make_bayer_frame_dict

        lin = _texture_scene()
        rgb = np.repeat(lin[..., None], 3, axis=2)
        files = [Path(f'bracket_{i}.nef') for i in range(4)]
        frames = {p: _make_bayer_frame_dict(rgb * e)
                  for p, e in zip(files, (2.0, 1.0, 0.5, 0.25))}
        monkeypatch.setattr(sr_process.sr_bayer, 'read_bayer_frame', frames.__getitem__)
        geometry = {}
        out, _ = sr_process.reconstruct(
            files, [(0, 0)] * 4, 0, 1, True, camera_linear=True, bayer_direct=True,
            use_local_align=False, workers=1, metadata=geometry)
        assert len(geometry['used_frames']) == 4
        assert np.isfinite(out).all()
        assert float(out[60:100, 340:420].mean()) == pytest.approx(0.1375, abs=0.002)
        assert float(out[200:260, 40:200].mean()) == pytest.approx(0.025, abs=0.001)

    def test_four_frame_ladder_fused_in_darkest_domain(self, tmp_path):
        """e=2..0.25 四帧合成：全帧参与、输出锚最暗域、裁切帧不混入高光"""
        lin = _texture_scene()
        h, w = lin.shape
        shifts = [(0.0, 0.0), (0.7, 0.4), (-0.9, 1.3), (1.6, -0.8)]
        exposures = [2.0, 1.0, 0.5, 0.25]   # ref=2.0（高光裁切），最暗 0.25
        files = []
        for k, ((dx, dy), e) in enumerate(zip(shifts, exposures)):
            img = np.clip(lin * e, 0.0, 1.0)
            # 16bit PNG：8bit 的量化噪声会吃掉跨曝光增益估计 ~10% 精度
            frame = (np.stack([img] * 3, axis=2) * 65535.0 + 0.5).astype(np.uint16)
            ok, buf = cv2.imencode('.png', cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
            assert ok
            p = tmp_path / f"f_{k}.png"
            p.write_bytes(buf.tobytes())
            files.append(p)

        out, (ow, oh) = sr_process.reconstruct(
            files, shifts, 0, 1, True, tile=64, camera_linear=False,
            use_local_align=False)
        assert (oh, ow) == (h, w)

        # 高光台：亮帧（e=2）原生裁切为 1.0，最暗帧（e=0.25）完整。
        # 融合值必须落在最暗域的 0.55×0.25≈0.1375：若裁切帧混入会被拉向
        # 1.0，若锚在参考帧域则被 16bit 削顶。
        lamp = float(out[60:100, 340:420, :].mean())
        assert 0.130 < lamp < 0.145, f"高光台融合值 {lamp:.4f}"
        # 中调：所有帧归一后一致，值 = 0.1×0.25
        mid = float(out[200:260, 40:200, :].mean())
        assert 0.023 < mid < 0.027, f"中调融合值 {mid:.4f}"
