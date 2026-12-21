# -*- coding: utf-8 -*-
"""并行加速改造的回归：并行结果必须与串行逐位一致，块大小不改像素。

覆盖 2026-11-11 的三处提速：
- 融合块自适应（_fusion_tile）：大输出自动 1024→512，块间独立故像素不变
- 对齐 / 参考帧选取并行解码：结果与串行一致
- DNG 并行压缩（tifffile maxworkers）：像素与串行一致
"""
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

cv2 = pytest.importorskip("cv2")
import align  # noqa: E402
import sr_process  # noqa: E402


def _texture(size=256, seed=3):
    rng = np.random.default_rng(seed)
    n = rng.uniform(0.0, 1.0, (size, size)).astype(np.float32)
    return cv2.GaussianBlur(n, (0, 0), 2.0)


def _shifted(base, dx, dy):
    M = np.array([[1.0, 0.0, dx], [0.0, 1.0, dy]], dtype=np.float32)
    return cv2.warpAffine(base, M, (base.shape[1], base.shape[0]),
                          flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)


def test_gbk_console_does_not_kill_the_group(monkeypatch):
    """GBK 控制台打印 '✓' 曾抛 UnicodeEncodeError，整组被误判失败。

    _tolerate_console_encoding 只放宽 errors，让这类符号降级成 '?' 而不中断。
    """
    import io

    buf = io.BytesIO()
    stream = io.TextIOWrapper(buf, encoding='gbk', errors='strict')
    monkeypatch.setattr(sr_process.sys, 'stdout', stream)
    sr_process._tolerate_console_encoding()
    print('单应✓(rms 0.0059->0.0055)', file=stream)   # 不应抛异常
    stream.flush()
    assert buf.getvalue().decode('gbk').startswith('单应')


class TestFrameReadWorkers:
    """读帧并行：45MP 封顶 4 路（实测 8 路会把 32GB 机器打到 100%）。"""

    def test_large_frames_cap_at_four(self, monkeypatch):
        monkeypatch.setattr(sr_process.os, 'cpu_count', lambda: 24)
        monkeypatch.setattr(sr_process, '_available_memory_bytes', lambda: 16 * 1024 ** 3)
        nbytes = 272 * 1024 ** 2          # 45MP uint16
        assert sr_process._frame_read_workers(16, 16, nbytes) == 4

    def test_small_frames_use_more(self, monkeypatch):
        monkeypatch.setattr(sr_process.os, 'cpu_count', lambda: 24)
        monkeypatch.setattr(sr_process, '_available_memory_bytes', lambda: 16 * 1024 ** 3)
        nbytes = 30 * 1024 ** 2           # 约 5MP uint16
        assert sr_process._frame_read_workers(16, 16, nbytes) >= 8

    @pytest.mark.parametrize(('gib', 'expected'), [(1, 1), (4, 2)])
    def test_large_frames_reduce_parallelism_when_memory_is_low(self, monkeypatch, gib, expected):
        """四路是上限，内存紧张时必须继续降低，而非为了测试硬开四路。"""
        monkeypatch.setattr(sr_process.os, 'cpu_count', lambda: 24)
        monkeypatch.setattr(sr_process, '_available_memory_bytes', lambda: gib * 1024 ** 3)
        assert sr_process._frame_read_workers(16, 16, 272 * 1024 ** 2) == expected

    def test_single_frame_never_spawns_pool(self):
        assert sr_process._frame_read_workers(16, 2, 1024) == 1


class TestFusionTile:
    def test_large_output_shrinks_to_512(self):
        """2x 45MP（约 1.8 亿像素）落到 512 块，省内存换并行度。"""
        assert sr_process._fusion_tile(1024, 16572, 11034) == 512

    def test_small_output_keeps_requested_tile(self):
        assert sr_process._fusion_tile(1024, 4000, 3000) == 1024

    def test_explicit_small_tile_is_respected(self):
        """用户手填 512/256 时不要被反推到别的值。"""
        assert sr_process._fusion_tile(512, 16572, 11034) == 512
        assert sr_process._fusion_tile(256, 16572, 11034) == 256


class TestAlignParallel:
    """并行解码 + 相位相关：结果必须与串行逐位一致。"""

    @pytest.fixture()
    def frames(self, monkeypatch):
        base = _texture()
        offsets = [(0.0, 0.0), (1.5, -2.0), (3.0, 1.0), (-1.0, 4.0), (2.0, 2.5)]
        images = [_shifted(base, dx, dy) for dx, dy in offsets]
        files = [Path(f'f{i}.nef') for i in range(len(images))]
        mapping = {str(f): img for f, img in zip(files, images)}
        monkeypatch.setattr(align, 'read_raw_as_gray',
                            lambda p, half_size=False: mapping[str(p)].copy())
        return files

    def test_align_all_frames_parallel_matches_serial(self, frames):
        serial = align.align_all_frames(frames, 0, half_size=False, workers=1)
        parallel = align.align_all_frames(frames, 0, half_size=False, workers=4)
        assert serial == parallel

    def test_find_best_ref_parallel_matches_serial(self, frames):
        assert (align.find_best_ref_frame(frames, half_size=False, workers=1)
                == align.find_best_ref_frame(frames, half_size=False, workers=4))

    @pytest.mark.parametrize('slots', [0, 2, 5])
    def test_burst_reuses_only_gray_frames_that_fit(self, frames, monkeypatch, slots):
        """控制缓存大小，核对解码次数以及参考帧、位移、锐度、相关性的一致性。"""
        read = align.read_raw_as_gray
        frame_bytes = read(frames[0]).nbytes
        ref = align.find_best_ref_frame(frames, workers=1)
        expected = align.align_all_frames(frames, ref, workers=1, return_responses=True)
        decoded = []

        def count_read(path, half_size):
            decoded.append(path)
            return read(path, half_size)

        monkeypatch.setattr(align, 'read_raw_as_gray', count_read)
        monkeypatch.setattr(sr_process, '_available_memory_bytes', lambda: slots * frame_bytes * 8)
        assert sr_process._align_burst(frames, 4) == (ref, *expected)
        assert len(decoded) == 2 * len(frames) - slots


class TestDngWorkers:
    """tifffile 并行压缩不改变像素（Blocks 仅影响压缩线程，不改数据）。"""

    def test_parallel_and_serial_dng_pixels_match(self, tmp_path):
        pytest.importorskip('tifffile')
        from exif_reader import find_exiftool

        et = find_exiftool()
        if not et:
            pytest.skip('exiftool 不可用')
        arr = np.random.default_rng(11).integers(0, 65536, (600, 800, 3), dtype=np.uint16)
        matrix = np.array([[0.6, 0.3, 0.1], [0.2, 0.7, 0.1], [0.1, 0.2, 0.7]], dtype=np.float32)
        neutral = np.array([0.5, 1.0, 0.8], dtype=np.float32)
        outs = []
        for workers in (1, 4):
            p = tmp_path / f'w{workers}.dng'
            ok = sr_process.write_linear_dng(
                str(p), arr, matrix, neutral, '合成相机', et, workers=workers)
            assert ok, 'DNG 写入失败'
            outs.append(p)
        import tifffile

        def _raw_page(tf):
            """raw 在 SubIFD（NewSubfileType=0），IFD0 是预览。"""
            for pg in tf.pages:
                if pg.subfiletype == 0:
                    return pg
                for sub in getattr(pg, 'pages', None) or []:
                    if sub.subfiletype == 0:
                        return sub
            raise AssertionError('找不到 raw 页')

        px = []
        for p in outs:
            with tifffile.TiffFile(str(p)) as tf:
                px.append(_raw_page(tf).asarray())
        assert px[0].shape == px[1].shape
        assert np.array_equal(px[0], px[1])
        assert np.array_equal(px[0], arr)
