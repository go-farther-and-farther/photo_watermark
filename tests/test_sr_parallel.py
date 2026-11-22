# -*- coding: utf-8 -*-
"""并行资源约束、锐化像素一致性及线程池复用的合成回归。"""
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))
import sr_process as sp


def test_manual_workers_above_eight_are_respected(monkeypatch):
    """有资源且有任务时，手填 24 不应暗中变成 8。"""
    monkeypatch.setattr(sp.os, 'cpu_count', lambda: 24)
    assert sp._worker_count(24, jobs=48, bytes_per_worker=1024,
                            available_bytes=32 * 1024**3) == 24


def test_worker_budget_limits_memory_jobs_and_cpu(monkeypatch):
    """按实际剩余内存分配，给其他阶段留出空间，任务少时不空开线程。"""
    monkeypatch.setattr(sp.os, 'cpu_count', lambda: 24)
    gib = 1024**3
    assert sp._worker_count(24, jobs=48, bytes_per_worker=gib,
                            available_bytes=10 * gib) == 6
    assert sp._worker_count(0, jobs=3, bytes_per_worker=1,
                            available_bytes=gib) == 3
    assert sp._worker_count(100, jobs=120, bytes_per_worker=1,
                            available_bytes=gib) == 24


def test_rl_reuses_one_pool_and_matches_serial(monkeypatch):
    """多轮锐化只建一个池，输出与单线程逐像素一致。"""
    arr = np.random.default_rng(61).integers(0, 65536, (128, 160, 3), dtype=np.uint16)
    expected = sp.rl_deconvolve_u16(arr, iterations=3, tile=32, workers=1)
    created = []

    def pool(*args, **kwargs):
        created.append(kwargs['max_workers'])
        return ThreadPoolExecutor(*args, **kwargs)

    monkeypatch.setattr(sp, 'ThreadPoolExecutor', pool)
    original = arr.copy()
    actual = sp.rl_deconvolve_u16(arr, iterations=3, tile=32, workers=4)
    assert np.array_equal(actual, expected)
    assert np.array_equal(arr, original)
    assert len(created) == 1


def test_rl_exception_restores_opencv_threads(monkeypatch):
    """分块失败后仍恢复 OpenCV 线程设置，不污染下一次计算。"""
    previous = sp.cv2.getNumThreads()
    monkeypatch.setattr(sp.cv2, 'GaussianBlur',
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError('模拟失败')))
    with pytest.raises(RuntimeError, match='模拟失败'):
        sp.rl_deconvolve_u16(np.zeros((64, 64, 3), np.uint16), tile=32, workers=2)
    assert sp.cv2.getNumThreads() == previous


def test_block_queue_does_not_eagerly_consume_all_jobs():
    """大批分块不会像无界 map 那样一次提交，结果仍按原次序消费。"""
    consumed = []

    def jobs():
        for i in range(100):
            consumed.append(i)
            yield i

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sp._bounded_map(pool, lambda n: n * 2, jobs(), 2)
        assert next(results) == 0
        assert len(consumed) == 2
        assert list(results) == list(range(2, 200, 2))


def test_fusion_pixels_match_between_one_and_24_workers(monkeypatch):
    """多块鲁棒融合改变并行量后，16bit 输出与单线程逐像素一致。"""
    base = np.random.default_rng(62).uniform(0.1, 0.7, (128, 160, 3)).astype(np.float32)
    files = [Path(f'f{i}.jpg') for i in range(5)]
    monkeypatch.setattr(sp, 'read_raw_full', lambda *a, **k: base.copy())
    monkeypatch.setattr(sp, '_refine_shift', lambda r, f, s: s)
    monkeypatch.setattr(sp, '_estimate_gain_bias', lambda *a: (1.0, 0.0))
    monkeypatch.setattr(sp, '_noise_sigma_gamma', lambda *a: 0.0)
    monkeypatch.setattr(sp, '_align_stats', lambda *a: (0.0, 0.01))

    def no_rotation(*a, **k):
        raise ValueError('合成数据使用已知零位移')

    monkeypatch.setattr(sp, '_refine_euclidean', no_rotation)
    kwargs = dict(tile=32, use_homography=False, use_local_align=False,
                  use_noise_weight=False, use_exposure_weight=False)
    serial, _ = sp.reconstruct(files, [(0., 0.)] * 5, 0, 2, True, workers=1, **kwargs)
    parallel, _ = sp.reconstruct(files, [(0., 0.)] * 5, 0, 2, True, workers=24, **kwargs)
    assert np.array_equal(serial, parallel)


def test_subject_path_receives_selected_workers(monkeypatch, tmp_path):
    """主体旁路不能遗漏界面传来的并行设置。"""
    from test_sr_reconstruct_branches import _make_burst
    files, _ = _make_burst(tmp_path)
    monkeypatch.setattr(sp.sr_moon, 'detect_bright_subject',
                        lambda *a, **k: dict(r=8., frac=.01, contrast=50.))
    received = []

    def roi(*a, **kwargs):
        received.append(kwargs.get('workers'))
        return {'jpg': '合成测试.jpg', 'master': None}

    monkeypatch.setattr(sp, 'process_subject_roi', roi)
    sp.process(files=files, output_path=str(tmp_path / '测试.tif'), threads=12,
               use_subject_roi=True, output_dng=False, max_shift=50.)
    assert received == [12]
