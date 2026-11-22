# -*- coding: utf-8 -*-
"""原图旁输出、质量排序和档位只使用合成路径与数据。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))


def test_burst_name_is_a_stable_filename_range():
    from sr_archive import burst_name
    assert burst_name([Path('DSC_0965.NEF'), Path('DSC_0950.NEF')]) == 'DSC_0950-DSC_0965'


def test_ranking_lists_every_frame_and_warns_against_automatic_deletion():
    from sr_archive import quality_ranking, ranking_text
    files = [Path(f'frame{i}.nef') for i in range(4)]
    rows = quality_ranking(files, [0.4, 1.0, 0.999, 0.5])
    assert [r['name'] for r in rows] == ['frame1.nef', 'frame2.nef', 'frame3.nef', 'frame0.nef']
    assert rows[1]['relative_percent'] == pytest.approx(99.9)
    text = ranking_text(rows)
    assert all(p.name in text for p in files)
    assert '不作为自动删片依据' in text and '接近' in text


def test_profiles_keep_output_size_and_basic_safety_independent():
    from sr_profiles import profile_kwargs
    fast, balanced, quality = [profile_kwargs(n) for n in ('性能', '均衡', '质量')]
    assert fast['max_frames'] < balanced['max_frames'] < quality['max_frames']
    assert not fast['use_homography'] and not fast['use_local_align']
    assert quality['use_homography'] and quality['use_local_align']
    assert not balanced['use_local_align']
    for profile in (fast, balanced, quality):
        assert profile['use_deghost'] and profile['sharp_gate'] and profile['blur_gate']
        assert 'scale' not in profile and 'master_scale' not in profile
    fast['max_frames'] = 0
    assert profile_kwargs('性能')['max_frames'] > 0


def test_folder_input_excludes_its_own_outputs(tmp_path):
    import sr_process
    for name in ['DSC_0950.NEF', 'DSC_0965.NEF', 'DSC_0950-DSC_0965_2x.dng', 'DSC_0950-DSC_0965_2x.jpg']:
        (tmp_path / name).write_bytes(b'synthetic')
    assert [p.name for p in sr_process.find_input_files(tmp_path)] == ['DSC_0950.NEF', 'DSC_0965.NEF']


def test_frame_cache_note_warns_without_changing_user_settings():
    """内存提示只提醒，不减少帧数也不改母版尺寸。"""
    import sr_process as sp
    need = sp._frame_cache_bytes(7976, 5320, 24)
    assert need == 7976 * 5320 * 3 * 2 * 24
    assert sp._frame_cache_note(7976, 5320, 24, need * 4) is None
    tight = sp._frame_cache_note(7976, 5320, 24, int(need * 1.5))
    assert '注意' in tight and '不会自动改你的设置' in tight
    short = sp._frame_cache_note(7976, 5320, 24, need // 2)
    assert '警告' in short and '可能内存不足' in short
    assert sp._frame_cache_note(100, 100, 4, None) is None


def test_reconstruct_warns_when_frame_cache_exceeds_available(monkeypatch, capsys):
    """读帧前就提示缓存与可用内存的差距（用合成小图与假内存值，不读真实照片）。"""
    import sr_process as sp
    from test_sr_blur_gate import _reconstruct_with_rms
    monkeypatch.setattr(sp, '_available_memory_bytes', lambda: 1)
    _reconstruct_with_rms(monkeypatch, [0.01, 0.01, 0.01, 0.01])
    text = capsys.readouterr().out
    assert '当前可用' in text and '减少帧数' in text


def test_reconstruct_memory_error_tells_user_what_to_change(monkeypatch):
    """解码中途内存不足：明确提示减少帧数/换档，而不是一句空泛的读帧失败。"""
    import numpy as np
    import sr_process as sp
    calls = []

    def read(path, **kwargs):
        calls.append(path)
        if len(calls) >= 2:
            raise MemoryError('模拟')
        return np.full((32, 32, 3), 0.2, np.float32)

    monkeypatch.setattr(sp, 'read_raw_full', read)
    files = [Path(f'f{i}.nef') for i in range(4)]
    with pytest.raises(RuntimeError, match='内存不足') as err:
        sp.reconstruct(files, [(0.0, 0.0)] * 4, 0, 2, True, workers=1)
    assert '减少帧数' in str(err.value)


def test_euclidean_refinement_must_improve_on_translation(tmp_path, monkeypatch):
    """合法范围内的假旋转仍会模糊静态细节，不能只按角度幅度验收。"""
    import cv2
    import numpy as np
    import sr_process as sp
    from test_sr import _base_image
    image = (_base_image() * 65535).astype(np.uint16)
    files = []
    for i in range(4):
        p = tmp_path / f'still{i}.png'
        cv2.imencode('.png', cv2.cvtColor(image, cv2.COLOR_RGB2BGR))[1].tofile(p)
        files.append(p)
    monkeypatch.setattr(sp, '_refine_shift', lambda *a, **k: (0.0, 0.0))
    def wrong_rotation(ref, frame, dx, dy):
        x, y, fx, fy, *_ = sp._crop_window_pair(ref.shape, 0.55, dx / 2, dy / 2)
        angle = np.radians(0.25)
        matrix = np.float32([[np.cos(angle), -np.sin(angle), 0],
                             [np.sin(angle), np.cos(angle), 0]])
        return matrix, fx, fy, x, y
    monkeypatch.setattr(sp, '_refine_euclidean', wrong_rotation)
    geometry = {}
    sp.reconstruct(files, [(0., 0.)] * 4, 0, 2, True, workers=1,
                   use_homography=False, use_local_align=False, metadata=geometry)
    assert all(np.allclose(matrix, np.eye(3), atol=1e-6)
               for matrix in geometry['frame_transforms'].values())
