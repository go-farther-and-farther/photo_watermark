# -*- coding: utf-8 -*-
"""只出 DNG（write_jpg=False）的回归：不出 JPG、清单 jpg 为 null、原片照旧保留。

用户在 Lightroom 里看到成品 JPG 天空偏品红（预览走的是我们自测的
camera->sRGB 矩阵，没有相机配置文件），要求 JPG 可选、调色自己做。
"""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))
pytest.importorskip('cv2')
pytest.importorskip('tifffile')
import sr_process


def test_archive_report_allows_master_only(tmp_path):
    """只出母版时归档清单不因缺 JPG 报错，jpg 字段为 null。"""
    from sr_archive import archive_report

    src = tmp_path / 'a.nef'
    src.write_bytes(b'x' * 100)
    master = tmp_path / 'a_2x.dng'
    master.write_bytes(b'y' * 200)
    rep = archive_report([src], src, master, None, ratio=0.5,
                         verify=lambda p: (True, {}), retained_raws=[src])
    assert rep['jpg'] is None
    assert rep['output_valid'] is True
    assert [Path(o['path']).name for o in rep['outputs']] == ['a_2x.dng']
    assert set(rep['output_checks']) == {str(master.resolve())}


def test_write_jpg_false_skips_jpg_and_records_null(tmp_path, monkeypatch):
    """DNG 分支下 write_jpg=False：只写母版，不调 _write_jpg。"""
    # 合成 4 帧 RAW（内容由 read_raw_full 提供，不真解码）
    files = []
    for i in range(4):
        p = tmp_path / f'frame_{i}.NEF'
        p.write_bytes(b'raw')
        files.append(p)
    base = np.random.default_rng(5).uniform(0.1, 0.6, (120, 160, 3)).astype(np.float32)
    monkeypatch.setattr(sr_process, 'read_raw_full', lambda *a, **k: base.copy())
    monkeypatch.setattr(sr_process, 'find_best_ref_frame', lambda *a, **k: 0)
    monkeypatch.setattr(sr_process, 'align_all_frames',
                        lambda raw, ref, **k: ([(0.0, 0.0)] * len(raw), [1.0] * len(raw)))
    monkeypatch.setattr(sr_process, '_refine_shift', lambda r, f, s: s)
    monkeypatch.setattr(sr_process, '_estimate_gain_bias', lambda *a: (1.0, 0.0))
    monkeypatch.setattr(sr_process, '_noise_sigma_gamma', lambda *a: 0.0)
    monkeypatch.setattr(sr_process, '_align_stats', lambda *a: (0.0, 0.005))

    def no_rotation(*a, **k):
        raise ValueError('合成数据零位移')

    monkeypatch.setattr(sr_process, '_refine_euclidean', no_rotation)
    monkeypatch.setattr(sr_process.sr_moon, 'detect_bright_subject', lambda *a, **k: None)
    monkeypatch.setattr(sr_process, 'derive_camera_to_srgb',
                        lambda *a, **k: (np.eye(3), np.zeros(3)))
    monkeypatch.setattr(sr_process, 'extract_dng_metadata',
                        lambda *a, **k: {'matrix': np.eye(3, dtype=np.float32),
                                         'model': '合成相机'})
    monkeypatch.setattr(sr_process, 'measure_as_shot_neutral',
                        lambda *a, **k: np.array([0.5, 1.0, 0.8], dtype=np.float32))
    monkeypatch.setattr(sr_process, 'copy_exif_from_frame', lambda *a, **k: True)
    monkeypatch.setattr(sr_process, 'verify_sr_output', lambda p: (True, {}))

    def fake_dng(path, arr, *a, **k):
        Path(path).write_bytes(b'dng')
        return True

    monkeypatch.setattr(sr_process, 'write_linear_dng', fake_dng)

    wrote_jpg = []
    monkeypatch.setattr(sr_process, '_write_jpg',
                        lambda *a, **k: wrote_jpg.append(a[0]))

    out = tmp_path / 'out' / '合并'
    sr_process.process(files=files, output_path=str(out) + '.tif', scale=2, max_frames=4,
                       max_shift=50.0, sharpen=0.0, threads=1, output_dng=True,
                       archive_ratio=0.5, keep_raw_count=1, write_jpg=False,
                       compare_out=False)

    assert wrote_jpg == [], 'write_jpg=False 时不应写 JPG'
    assert not list(tmp_path.glob('**/*.jpg')), '不应留下任何 JPG'
    assert Path(str(out) + '_2x.dng').exists()
    report = json.loads(Path(str(out) + '_归档清单.json').read_text(encoding='utf-8'))
    assert report['jpg'] is None
    assert report['master'].endswith('_2x.dng')


@pytest.mark.parametrize('write_jpg', [False, True])
def test_subject_roi_respects_jpg_switch(tmp_path, monkeypatch, write_jpg):
    """真实 ROI 配准与融合也遵守 JPG 开关，关闭后不做专用锐化或复制其 EXIF。"""
    import cv2

    yy, xx = np.mgrid[:256, :256]
    disk = cv2.GaussianBlur((np.hypot(xx - 128, yy - 128) < 20).astype(np.float32),
                            (0, 0), 1.2)
    image = np.repeat((0.01 + 0.35 * disk)[..., None], 3, axis=2)
    files = [tmp_path / f'frame{i}.nef' for i in range(4)]
    for p in files:
        p.write_bytes('合成输入'.encode('utf-8'))
    monkeypatch.setattr(sr_process, 'find_best_ref_frame', lambda *a, **k: 0)
    monkeypatch.setattr(sr_process, 'align_all_frames',
                        lambda *a, **k: ([(0., 0.)] * 4, [1.] * 4))
    monkeypatch.setattr('exif_reader.find_exiftool', lambda: 'synthetic')
    monkeypatch.setattr(sr_process, 'extract_dng_metadata',
                        lambda p: {'matrix': np.eye(3), 'model': '合成相机'})
    monkeypatch.setattr(sr_process, 'measure_as_shot_neutral', lambda p: [1., 1., 1.])
    monkeypatch.setattr(sr_process, 'derive_camera_to_srgb',
                        lambda p: (np.eye(3), np.zeros(3)))
    monkeypatch.setattr(sr_process, 'read_raw_as_gray',
                        lambda *a, **k: image[::2, ::2].mean(axis=2))
    monkeypatch.setattr(sr_process, 'read_raw_camera_linear', lambda *a, **k: image.copy())
    monkeypatch.setattr(sr_process.sr_moon, 'detect_bright_subject',
                        lambda g: {'r': 10., 'cx': 64., 'cy': 64.,
                                   'frac': 0.02, 'contrast': 36.})
    monkeypatch.setattr(sr_process, 'write_linear_dng',
                        lambda p, *a, **k: Path(p).write_bytes(b'dng') or True)
    monkeypatch.setattr(sr_process, 'verify_sr_output', lambda p: (True, {}))
    sharp_calls, exif_calls = [], []
    monkeypatch.setattr(sr_process, 'rl_deconvolve_u16',
                        lambda arr, **k: sharp_calls.append(1) or arr.copy())
    monkeypatch.setattr(sr_process, 'copy_exif_from_frame',
                        lambda et, ref, out, **k: exif_calls.append(str(out)))

    result = sr_process.process(
        files=files, output_path=str(tmp_path / 'result.tif'), scale=2, max_frames=4,
        max_shift=50, output_dng=True, write_jpg=write_jpg, use_subject_roi=True,
        sharp_gate=False, subject_deconv_iters=2, subject_enhance=False,
        archive_ratio=0.5)

    assert Path(result['master']).is_file()
    assert bool(list(tmp_path.glob('*.jpg'))) is write_jpg
    assert bool(sharp_calls) is write_jpg
    assert any(p.endswith('.jpg') for p in exif_calls) is write_jpg
    report = json.loads(Path(result['archive']).read_text(encoding='utf-8'))
    assert bool(report['jpg']) is write_jpg
    if not write_jpg:
        assert result['jpg'] is None
        assert len(report['outputs']) == 1
