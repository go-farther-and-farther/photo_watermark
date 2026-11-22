# -*- coding: utf-8 -*-
"""reconstruct 与主体 ROI 旁路的关键分支回归：按条件组合覆盖，不堆用例数。

背景：gset 崩溃（4d658a1，该变量只在回补分支赋值）暴露的风险模式是
"变量/路径只在某个条件组合下成立"。这组测试把门控开/关、残差池深浅、
运动剔除、回补、有效帧不足、主体 ROI 旁路失败回退逐一定住；
配准统计用 monkeypatch 钉死，图像融合仍走生产代码（复用 test_sr_blur_gate 的 harness）。"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
pytest.importorskip('cv2')
pytest.importorskip('tifffile')
import sr_process
from test_sr_blur_gate import _reconstruct_with_rms


def test_gate_active_culls_nothing_when_all_frames_tight(monkeypatch, capsys):
    """(a) 门控激活但无人超限：零剔除，输出即基准图（此前只有端到端隐式经过）。"""
    out, base = _reconstruct_with_rms(monkeypatch, [0.01, 0.01, 0.01, 0.01, 0.01])
    assert np.allclose(out, base, atol=2 / 65535)
    assert '[剔除]' not in capsys.readouterr().out


def test_under_four_input_frames_raises_clearly(monkeypatch):
    """(d1) 直调 reconstruct 且帧数不足 4：明确报"输入帧数不足"，话术不误导。"""
    with pytest.raises(ValueError, match='输入帧数不足'):
        _reconstruct_with_rms(monkeypatch, [0.01, 0.01])   # 共 3 帧


def test_motion_cull_with_gate_off_leaves_too_few_frames(monkeypatch):
    """(d2) 运动剔除后可用帧不足：报"画面内容大幅移动"，不是莫名崩溃。

    blur_gate=False 直接跳过门控块——该块内赋值的中位/门限变量不得外泄引用。"""
    base = np.random.default_rng(31).uniform(0.1, 0.7, (128, 160, 3)).astype(np.float32)
    files = [Path(f'f{i}.nef') for i in range(5)]
    monkeypatch.setattr(sr_process, 'read_raw_full', lambda p, **kw: base.copy())
    monkeypatch.setattr(sr_process, '_refine_shift', lambda ref, frame, shift: shift)
    monkeypatch.setattr(sr_process, '_align_stats', lambda *a: (0.5, 0.01))
    with pytest.raises(ValueError, match='画面内容大幅移动'):
        sr_process.reconstruct(files, [(0.0, 0.0)] * 5, 0, 1, True, tile=64, workers=1,
                               blur_gate=False, use_homography=False,
                               use_local_align=False, use_noise_weight=False,
                               use_exposure_weight=False)


def test_nan_residuals_shrink_pool_and_gate_stays_off(monkeypatch, capsys):
    """(e2/g) NaN 残差被排出池、池深 <3 时门控静默不启用：不能崩，融合照常。"""
    out, base = _reconstruct_with_rms(
        monkeypatch, [float('nan'), float('nan'), 0.01, 0.01])
    assert np.allclose(out, base, atol=2 / 65535)
    assert '[剔除]' not in capsys.readouterr().out


def test_gate_activates_exactly_at_pool_depth_three(monkeypatch, capsys):
    """(g) 池深恰好 3（NaN 占掉一个名额的边界）：门控正常激活并剔除糊帧。"""
    out, base = _reconstruct_with_rms(monkeypatch, [float('nan'), 0.01, 0.01, 0.1])
    assert np.allclose(out, base, atol=2 / 65535)
    assert '[剔除] f4.nef' in capsys.readouterr().out


def test_backfill_refills_exactly_one_frame(monkeypatch, capsys):
    """(g) 门限剔 2 帧后仅剩 3：恰好回补 RMS 最低的一帧，日志不把它报成剔除。"""
    out, _ = _reconstruct_with_rms(monkeypatch, [0.01, 0.01, 0.5, 0.5])
    assert np.isfinite(out).all()
    text = capsys.readouterr().out
    assert '[剔除] f4.nef' in text
    assert '[剔除] f3.nef' not in text


def _make_burst(tmp_path, count=4):
    """合成 JPG 连拍（密纹理保证相位相关可用），返回 (文件清单, 基准图)"""
    import cv2
    from test_sr import _base_image, _warp
    img = _base_image(160, 120, seed=11)
    shifts = [(0.0, 0.0), (0.35, 0.6), (0.7, 0.1), (1.2, 1.5), (-0.5, 0.8), (0.2, -0.7)][:count]
    files = []
    for i, (dx, dy) in enumerate(shifts):
        frame = (np.clip(_warp(img, dx, dy), 0, 1) * 255).astype(np.uint8)
        ok, buf = cv2.imencode('.jpg', cv2.cvtColor(frame, cv2.COLOR_RGB2BGR),
                               [cv2.IMWRITE_JPEG_QUALITY, 95])
        assert ok
        p = tmp_path / f'frame_{i:02d}.jpg'
        p.write_bytes(buf.tobytes())
        files.append(p)
    return files, img


def _run_small_burst(files, tmp_path):
    out_base = tmp_path / 'result'
    sr_process.process(files=files, output_path=str(out_base) + '.tif', scale=2,
                       max_frames=4, max_shift=50.0, sharpen=0.0,
                       use_subject_roi=True, compare_out=False)
    return Path(str(out_base) + '.tif')


@pytest.mark.parametrize('mode', ['none', 'raise'])
def test_subject_detection_failure_falls_back_to_generic(monkeypatch, tmp_path, capsys, mode):
    """(f) 主体检测失败（返回 None / 内部抛异常）都回退通用管线，整组不报废。"""
    if mode == 'none':
        monkeypatch.setattr(sr_process.sr_moon, 'detect_bright_subject',
                            lambda *a, **k: None)
    else:
        def boom(*a, **k):
            raise RuntimeError('半尺寸灰度解码失败')
        monkeypatch.setattr(sr_process.sr_moon, 'detect_bright_subject', boom)
    files, _ = _make_burst(tmp_path)
    tif = _run_small_burst(files, tmp_path)
    assert tif.exists()
    assert '[检测]' not in capsys.readouterr().out


def test_roi_path_crash_falls_back_to_generic(monkeypatch, tmp_path, capsys):
    """ROI 旁路中途崩溃不得炸掉整组：应带原因回退通用管线。

    与 gset 同类的条件组合脆弱点——"检测失败"有 try 兜底，"检测成功但
    ROI 路径执行中抛异常"此前会直接把整个 process() 炸掉。"""
    fake = {'r': 8.0, 'frac': 0.01, 'contrast': 50.0}
    monkeypatch.setattr(sr_process.sr_moon, 'detect_bright_subject',
                        lambda *a, **k: fake)

    def crash(*a, **k):
        raise RuntimeError('ROI 融合中途失败')
    monkeypatch.setattr(sr_process, 'process_subject_roi', crash)
    files, _ = _make_burst(tmp_path)
    tif = _run_small_burst(files, tmp_path)
    text = capsys.readouterr().out
    assert '[回退]' in text and 'ROI 融合中途失败' in text
    assert tif.exists()
