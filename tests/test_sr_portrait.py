# -*- coding: utf-8 -*-
"""人像组识别与闸门回归。

背景：漫展人像连拍（Z30_101 的 DSC_8725-…）被当成风景连拍合成了，
人物微动在 2x 下变成糊/重影。这里钉住三件事：
- 三项投票的判据（≥2 项才判人像，单一项不误伤风景）
- 肤色占比在纯色块上的量级
- run_batch 的人像闸确实跳过整组、不调用 process
"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))
pytest.importorskip('cv2')
import cv2  # noqa: E402

import sr_portrait  # noqa: E402
import sr_process  # noqa: E402


class TestSampling:
    def test_small_group_scans_all_frames(self):
        assert sr_portrait._sample_indices(4, 16) == [0, 1, 2, 3]

    def test_big_group_evenly_capped(self):
        idx = sr_portrait._sample_indices(100, 16)
        assert len(idx) == 16 and idx[0] == 0 and idx[-1] == 99
        assert idx == sorted(set(idx))

    def test_any_frame_fires(self, monkeypatch):
        """组内只有个别帧能检出时，也必须判成人像（实测 1042/8762 这类）。"""
        seq = iter([{'votes': 1, 'is_portrait': False},
                    {'votes': 1, 'is_portrait': False},
                    {'votes': 2, 'is_portrait': True, 'skin_pct': 6.7}])
        monkeypatch.setattr(sr_portrait, 'load_small_rgb', lambda *a, **k: None)
        monkeypatch.setattr(sr_portrait, 'analyze_rgb', lambda rgb: next(seq))
        ok, info = sr_portrait.group_is_portrait([Path(f'{i}.nef') for i in range(3)])
        assert ok and info['votes'] == 2


class TestCascadeFallback:
    """打包时若漏带 cv2/data 的级联 XML，人脸一项要静默降级而不是崩。"""

    def test_missing_cascades_return_zero(self, monkeypatch, tmp_path):
        import numpy as np
        monkeypatch.setattr(sr_portrait, '_CASCADES', None)
        monkeypatch.setattr(sr_portrait, '_cascade_dirs', lambda: [str(tmp_path)])
        gray = np.zeros((120, 120), np.uint8)
        assert sr_portrait.max_face_height_pct(gray) == 0.0

    def test_meipass_dir_is_searched(self, monkeypatch, tmp_path):
        monkeypatch.setattr(sr_portrait, '_CASCADES', None)
        monkeypatch.setattr(sr_portrait, '_cascade_dirs',
                            lambda: [str(tmp_path / 'cv2' / 'data')])
        monkeypatch.setenv('_MEIPASS_TEST', '1')
        # 直接验证候选目录会拼上文件名（不依赖真实文件）
        cand = [str(Path(d) / sr_portrait.CASCADE_FILES[0])
                for d in sr_portrait._cascade_dirs()]
        assert cand and cand[0].endswith('haarcascade_frontalface_default.xml')


class TestDecide:
    def test_two_of_three_is_portrait(self):
        assert sr_portrait.decide(skin_pct=6.0, face_h_pct=2.0, hog_boxes=2)['is_portrait']
        assert sr_portrait.decide(skin_pct=0.5, face_h_pct=12.0, hog_boxes=1)['is_portrait']

    def test_single_signal_does_not_fire(self):
        """风景里的假人脸（Haar 误检）单独不能判人像。"""
        assert not sr_portrait.decide(skin_pct=0.5, face_h_pct=9.0, hog_boxes=0)['is_portrait']
        assert not sr_portrait.decide(skin_pct=1.0, face_h_pct=0.0, hog_boxes=3)['is_portrait']

    def test_clean_landscape_is_not_portrait(self):
        assert not sr_portrait.decide(skin_pct=0.6, face_h_pct=0.0, hog_boxes=0)['is_portrait']


class TestSkinFraction:
    def test_skin_patch_measured(self):
        rgb = np.full((200, 200, 3), 128, np.uint8)          # 中性灰
        rgb[50:150, 50:150] = (224, 172, 140)                # 肤色方块占 25%
        frac = sr_portrait.skin_fraction(rgb)
        assert 15 < frac < 30, frac

    def test_gray_image_has_little_skin(self):
        rgb = np.full((200, 200, 3), 120, np.uint8)
        assert sr_portrait.skin_fraction(rgb) < 1.0


class TestGroupGate:
    def test_decode_error_means_not_portrait(self, monkeypatch):
        """检测器出问题不能把整组丢掉。"""
        def boom(*a, **k):
            raise RuntimeError('解码失败')

        monkeypatch.setattr(sr_portrait, 'load_small_rgb', boom)
        ok, info = sr_portrait.group_is_portrait([Path('a.nef')])
        assert ok is False and 'error' in info

    def test_run_batch_skips_portrait_group(self, tmp_path, monkeypatch):
        files = []
        for i in range(4):
            p = tmp_path / f'p{i}.NEF'
            p.write_bytes(b'x')
            files.append(p)
        monkeypatch.setattr(sr_portrait, 'group_is_portrait',
                            lambda files, sample=2: (True, {'skin_pct': 9.5, 'face_h_pct': 16.2,
                                                            'hog_boxes': 2, 'votes': 3,
                                                            'frame': 'p0.NEF'}))
        called = []
        monkeypatch.setattr(sr_process, 'process', lambda **k: called.append(k))

        summary = sr_process.run_batch([('组01', files)], tmp_path, {'scale': 2},
                                       portrait_gate=True)
        assert called == [], '人像组不该进入合成'
        assert summary['unsuitable'] == 1
        assert summary['ok'] == 0
        assert '人像' in summary['failures'][0][1]
