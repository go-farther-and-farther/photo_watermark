# -*- coding: utf-8 -*-
"""模糊 RMS 门控的真实融合回归：正常剔除与不足四帧时的回补。"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))
pytest.importorskip('cv2')
pytest.importorskip('tifffile')
import sr_process


def _reconstruct_with_rms(monkeypatch, residuals):
    """固定配准统计来稳定触发门控，图像融合仍走生产流程。"""
    base = np.random.default_rng(27).uniform(0.1, 0.7, (128, 160, 3)).astype(np.float32)
    frames = [base.copy() for _ in range(len(residuals) + 1)]
    for i, rms in enumerate(residuals, 1):
        if rms >= 0.1:
            frames[i] = np.full_like(base, 0.9)
    files = [Path(f'f{i}.nef') for i in range(len(frames))]
    monkeypatch.setattr(sr_process, 'read_raw_full',
                        lambda p, **kw: frames[int(p.stem[1:])].copy())
    monkeypatch.setattr(sr_process, '_refine_shift', lambda ref, frame, shift: shift)
    monkeypatch.setattr(sr_process, '_estimate_gain_bias', lambda *a: (1.0, 0.0))
    monkeypatch.setattr(sr_process, '_noise_sigma_gamma', lambda gray: 0.0)
    stats = iter(residuals)
    monkeypatch.setattr(sr_process, '_align_stats', lambda *a: (0.0, next(stats)))

    def no_rotation(*args, **kwargs):
        raise ValueError('合成测试使用已知的零位移，不需要 ECC')

    monkeypatch.setattr(sr_process, '_refine_euclidean', no_rotation)
    out, _ = sr_process.reconstruct(
        files, [(0.0, 0.0)] * len(files), 0, 1, True, tile=64, workers=1,
        use_homography=False, use_local_align=False,
        use_noise_weight=False, use_exposure_weight=False)
    return out, base


def test_blur_gate_drops_outlier_when_four_good_frames_remain(monkeypatch, capsys):
    """无需回补时也能正常剔除糊帧，不能引用只在回补分支赋值的变量。"""
    out, base = _reconstruct_with_rms(monkeypatch, [0.01, 0.01, 0.01, 0.01, 0.1])
    assert np.allclose(out, base, atol=2 / 65535)
    assert '[剔除] f5.nef' in capsys.readouterr().out


def test_blur_gate_log_does_not_mark_refilled_frame_as_dropped(monkeypatch, capsys):
    """回补到四帧后，日志只列出最终真正移出融合的帧。"""
    out, _ = _reconstruct_with_rms(monkeypatch, [0.01, 0.01, 0.1, 0.2])
    assert np.isfinite(out).all()
    text = capsys.readouterr().out
    assert '[剔除] f4.nef' in text
    assert '[剔除] f3.nef' not in text
