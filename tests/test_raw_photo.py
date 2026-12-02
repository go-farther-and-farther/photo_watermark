# -*- coding: utf-8 -*-
"""RAW 显影测试（合成桩，不打真实 RAW）：

- highlight_compensation：白平衡补偿系数的向量测试
  （松下 [505, 256, 591, 0] -> 约 2.309；全相等/全 0 -> 1.0）；
- develop_raw：用假的 rawpy 对象记录 postprocess 关键字参数，
  断言高光恢复开关两种情况下传给 LibRaw 的 highlight 与 bright，
  以及白平衡读不到、参数不被支持时退回原管线；
- 预览缓存把 recover_highlights 记入缓存键，不串缓存。
"""
import inspect
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

rawpy = pytest.importorskip('rawpy')

import raw_photo  # noqa: E402

PANASONIC_WB = [505.0, 256.0, 591.0, 0.0]     # 交接文档实测：cam_mul[3] 为 0
PANASONIC_COMP = 591.0 / 256.0                # 约 2.309


# ---------- highlight_compensation 纯函数 ----------

def test_compensation_panasonic_vector():
    assert raw_photo.highlight_compensation(PANASONIC_WB) == pytest.approx(PANASONIC_COMP)
    assert raw_photo.highlight_compensation(PANASONIC_WB) == pytest.approx(2.309, abs=5e-4)


def test_compensation_equal_is_one():
    assert raw_photo.highlight_compensation([2.0, 2.0, 2.0, 2.0]) == 1.0
    assert raw_photo.highlight_compensation([1.0, 0.0, 1.0, 0.0]) == 1.0


def test_compensation_all_zero_or_invalid_is_one():
    assert raw_photo.highlight_compensation([0.0, 0.0, 0.0, 0.0]) == 1.0
    assert raw_photo.highlight_compensation([]) == 1.0
    assert raw_photo.highlight_compensation(None) == 1.0
    assert raw_photo.highlight_compensation(42) == 1.0          # 非序列


def test_compensation_ignores_invalid_values():
    # NaN/inf/负数/None 不参与，剩两个有效项照常求比值
    assert raw_photo.highlight_compensation(
        [505.0, float('nan'), 591.0, float('inf'), -3.0, None]) == pytest.approx(591.0 / 505.0)


# ---------- develop_raw 的 postprocess 参数（桩对象） ----------

class StubRaw:
    """假的 rawpy.Raw：记录 postprocess 关键字参数，可按需模拟极端情况。"""

    def __init__(self, wb=PANASONIC_WB, raise_wb=False, fail_highlight=False):
        self.sizes = SimpleNamespace(width=400, height=300, flip=0)
        self._wb = wb
        self._raise_wb = raise_wb
        self._fail_highlight = fail_highlight
        self.calls = []

    @property
    def camera_whitebalance(self):
        if self._raise_wb:
            raise RuntimeError('白平衡读不到')
        return self._wb

    def postprocess(self, **kwargs):
        if self._fail_highlight and kwargs.get('highlight_mode') == 3:
            raise ValueError('highlight_mode 参数不被支持')
        self.calls.append(kwargs)
        if kwargs.get('half_size'):
            return np.zeros((150, 200, 3), dtype=np.uint16)
        return np.zeros((300, 400, 3), dtype=np.uint16)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def stub_imread(monkeypatch, tmp_path):
    """monkeypatch rawpy.imread；返回 install(stub)（附带建一个可打开的空 RAW 文件）。"""
    installed = {}

    def install(stub):
        installed['stub'] = stub
        monkeypatch.setattr(rawpy, 'imread', lambda stream: stub)
        return stub

    fake = tmp_path / 'sample.nef'
    fake.write_bytes(b'')
    install.fake_path = fake
    installed['path'] = fake
    return install


def test_develop_highlight_on(stub_imread):
    stub = stub_imread(StubRaw())
    raw_photo.develop_raw(stub_imread.fake_path, 0, recover_highlights=True)
    assert len(stub.calls) == 1
    kwargs = stub.calls[0]
    assert kwargs['highlight_mode'] == 3
    assert kwargs['bright'] == pytest.approx(PANASONIC_COMP)
    # 传给 rawpy 的每个关键字都必须是真实 rawpy.Params 认识的参数：
    # 之前把 highlight_mode 写成 highlight，桩照单全收，真实库却直接抛 TypeError。
    accepted = set(inspect.signature(rawpy.Params.__init__).parameters)
    assert set(kwargs) <= accepted
    # 其余参数与原管线一致
    assert kwargs['use_camera_wb'] is True
    assert kwargs['no_auto_bright'] is True
    assert kwargs['output_color'] == rawpy.ColorSpace.sRGB
    assert kwargs['output_bps'] == 16
    assert kwargs['half_size'] is False
    assert kwargs['gamma'] == (2.4, 12.92)


def test_develop_highlight_on_by_default(stub_imread):
    stub = stub_imread(StubRaw())
    raw_photo.develop_raw(stub_imread.fake_path, 0)
    assert stub.calls[0]['highlight_mode'] == 3
    assert stub.calls[0]['bright'] == pytest.approx(PANASONIC_COMP)


def test_develop_highlight_off(stub_imread):
    stub = stub_imread(StubRaw())
    raw_photo.develop_raw(stub_imread.fake_path, 0, recover_highlights=False)
    assert len(stub.calls) == 1
    kwargs = stub.calls[0]
    assert 'highlight_mode' not in kwargs   # 原管线：不传 highlight
    assert 'bright' not in kwargs             # 也不传 bright
    assert kwargs['use_camera_wb'] is True
    assert kwargs['output_bps'] == 16


def test_exposure_multiplies_recovery_compensation_before_output_clips(stub_imread):
    stub = stub_imread(StubRaw())
    raw_photo.develop_raw(stub_imread.fake_path, recover_highlights=True, exposure_ev=-1)
    assert len(stub.calls) == 1
    kwargs = stub.calls[0]
    assert kwargs['highlight_mode'] == 3
    assert kwargs['bright'] == pytest.approx(PANASONIC_COMP / 2)
    assert 'exp_shift' not in kwargs


@pytest.mark.parametrize('recover, fail_highlight', [(False, False), (True, True)])
def test_exposure_still_applies_without_highlight_recovery(stub_imread, recover, fail_highlight):
    stub = stub_imread(StubRaw(fail_highlight=fail_highlight))
    raw_photo.develop_raw(stub_imread.fake_path, recover_highlights=recover, exposure_ev=-1)
    assert stub.calls[0]['exp_shift'] == pytest.approx(.5)
    assert 'bright' not in stub.calls[0]


def test_preview_cache_separates_exposure_values(stub_imread):
    raw_photo._cached_preview.cache_clear()
    try:
        stub = stub_imread(StubRaw())
        for exposure in (-1, -.5, -.5):
            raw_photo.develop_raw(stub_imread.fake_path, preview=True, exposure_ev=exposure,
                                  recover_highlights=False)
        assert [kwargs['exp_shift'] for kwargs in stub.calls] == pytest.approx([.5, 2 ** -.5])
    finally:
        raw_photo._cached_preview.cache_clear()


def test_develop_original_pipeline_when_wb_unusable(stub_imread, capsys):
    """相机白平衡全是 0：补偿系数无从得知，保持原管线，且不算失败、不告警。"""
    stub = stub_imread(StubRaw(wb=[0.0, 0.0, 0.0, 0.0]))
    raw_photo.develop_raw(stub_imread.fake_path, 0)
    assert len(stub.calls) == 1
    assert 'highlight_mode' not in stub.calls[0]
    assert '警告' not in capsys.readouterr().out


def test_develop_fallback_when_wb_unreadable(stub_imread, capsys):
    """白平衡读不到：不抛异常，退回原管线，并在控制台提示一次。"""
    raw_photo._fallback_warned = False
    stub = stub_imread(StubRaw(raise_wb=True))
    raw_photo.develop_raw(stub_imread.fake_path, 0)   # 默认开高光恢复
    raw_photo.develop_raw(stub_imread.fake_path, 0)   # 第二张不再重复提示
    assert len(stub.calls) == 2
    assert all('highlight_mode' not in call for call in stub.calls)
    assert capsys.readouterr().out.count('RAW 高光恢复不可用') == 1


def test_develop_fallback_when_highlight_unsupported(stub_imread):
    """highlight_mode=3 被库拒绝：不抛异常，退回原管线。"""
    raw_photo._fallback_warned = False
    stub = stub_imread(StubRaw(fail_highlight=True))
    raw_photo.develop_raw(stub_imread.fake_path, 0)
    assert len(stub.calls) == 1
    assert 'highlight_mode' not in stub.calls[0]
    assert 'bright' not in stub.calls[0]


def test_preview_cache_respects_flag(stub_imread):
    """显影参数记入预览缓存键：同参数命中缓存，换参数重新显影。"""
    raw_photo._cached_preview.cache_clear()
    try:
        stub = stub_imread(StubRaw())
        raw_photo.develop_raw(stub_imread.fake_path, 0, preview=True,
                              recover_highlights=True)
        raw_photo.develop_raw(stub_imread.fake_path, 0, preview=True,
                              recover_highlights=True)
        assert len(stub.calls) == 1              # 同参数第二次命中缓存

        stub2 = stub_imread(StubRaw())
        raw_photo.develop_raw(stub_imread.fake_path, 0, preview=True,
                              recover_highlights=False)
        assert len(stub2.calls) == 1             # 关开关重新显影，不串缓存
        assert 'highlight_mode' not in stub2.calls[0]
    finally:
        raw_photo._cached_preview.cache_clear()
