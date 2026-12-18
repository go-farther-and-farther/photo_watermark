# -*- coding: utf-8 -*-
"""调色模板测试：线性光数学、模板读写、导出链路（只作用于照片本体）"""
import configparser
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

import color_grade as cg  # noqa: E402
import tone_curves as tc  # noqa: E402


def test_master_then_channels_and_strength():
    curves = tc.decode('0,0;64,128;255,255|0,0;128,40;255,255||0,255;255,0')
    rgb = np.full((1, 1, 3), 64, np.uint8)
    result = cg.grade_array(rgb, dict(curves=curves))
    np.testing.assert_allclose(result * 255, [[[40, 128, 127]]], atol=1e-4)
    half = cg.grade_array(rgb, dict(curves=curves), strength=.5)
    np.testing.assert_allclose(half * 255, [[[52, 96, 95.5]]], atol=1e-4)
    np.testing.assert_allclose(cg.grade_array(rgb, dict(curves=curves), 0) * 255, rgb)
    # 半级按安卓查表方式向上取整，通道互不污染。
    ramp = np.full((1, 1, 3), 1, np.uint8)
    rounded = cg.grade_array(ramp, dict(curves=tc.decode('||0,0;2,1;255,255|')))
    np.testing.assert_allclose(rounded * 255, [[[1, 1, 1]]], atol=1e-4)


@pytest.mark.parametrize('name', ['黑白', '高反差黑白'])
def test_monochrome_removes_tint_in_near_gray_shadows(name):
    rgb = np.array([[[12, 15, 14], [65, 72, 60], [176, 174, 173]]], np.uint8)
    result = cg.grade_array(rgb, cg.BUILTIN_TEMPLATES[name])
    assert np.all(result[..., 0] == result[..., 1])
    assert np.all(result[..., 1] == result[..., 2])


def test_identity_preserves_raw_precision_and_curves_work_in_bands():
    rgb = np.arange(45 * 64 * 3, dtype=np.uint16).reshape(45, 64, 3) * 7
    np.testing.assert_array_equal(cg.grade_array(rgb, {}), cg.grade_array(rgb, {'curves': tc.decode('0,0;94,94;255,255|||')}))
    params = dict(cg.BUILTIN_TEMPLATES['电影冷调'], blue_hue=.2)
    assert cg.grade_rgb_to_image(rgb, params, band_rows=8).tobytes() == cg.grade_rgb_to_image(rgb, params).tobytes()


@pytest.mark.parametrize('bad', ['0,0;10,25;10,26;255,255', '0,4;18,2', '0,-2;255,0', 'a,b', '0,1;2;255,2',
                                ';'.join(f'{i},0' for i in range(16)) + ';255,255'])
def test_invalid_curve_resets_only_affected_channel(bad):
    assert tc.encode(tc.decode(bad + '|0,0;255,180||')) == '|0,0;255,180||'


def test_curves_template_roundtrip_and_reset(tmp_path):
    def reload():
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(tmp_path / '用户设置.ini', encoding='utf-8')
        return cg.load_templates(cp)['自定义曲线']

    params = dict(cg.BUILTIN_TEMPLATES['复古暖调'], red_sat=.17)
    cg.save_template(tmp_path, '自定义曲线', params)
    loaded = reload()
    assert loaded['curves'] == params['curves']
    assert loaded['red_sat'] == .17
    cg.save_template(tmp_path, '自定义曲线', dict(loaded, curves=tc.EMPTY))
    assert 'curves' not in reload()
    assert '曲线 =' not in (tmp_path / '用户设置.ini').read_text(encoding='utf-8')


def _grad(h=32, w=32):
    x = np.linspace(0, 1, w, dtype=np.float32)
    return np.repeat(np.repeat(x[None, :, None], h, axis=0), 3, axis=2)


class TestGradeMath:
    def test_selective_color_changes_orange_and_preserves_green(self):
        """橙红带减饱和；绿像素与灰像素不动。

        2026-12-03 换八色带引擎：引擎定义在 8 位 sRGB 域，非灰像素输出量化
        到 0..255 整数（floor(v×255+.5)），不再保留浮点精度，容差从 1e-5 放宽
        到 1.5/255；纯灰像素（max==min）仍逐位原样返回。
        """
        sample = np.array([[[.82, .43, .20], [.23, .77, .31], [.5, .5, .5]]], np.float32)
        out = cg.grade_array(sample, {'orange_sat': -.65, 'orange_hue': .25, 'orange_light': .2})
        assert np.ptp(out[0, 0]) < .4
        assert np.allclose(out[0, 1:], sample[0, 1:], atol=1.5 / 255)
        assert np.array_equal(out[0, 2], sample[0, 2])   # 纯灰像素逐位不变

    def test_midtone_brightens_gray_without_moving_endpoints(self):
        a = _grad(w=33)
        result = cg.grade_array(a, {'midtones': .8})
        assert np.allclose(result[:, [0, -1]], a[:, [0, -1]])
        assert result[0, 16, 0] > a[0, 16, 0] + .04

    def test_vibrance_prefers_weakly_saturated_colors(self):
        rgb = np.array([[[.52, .44, .41], [.82, .36, .21]]], np.float32)
        edited = cg.grade_array(rgb, {'vibrance': 1})
        delta = np.ptp(edited, axis=2) - np.ptp(rgb, axis=2)
        assert delta[0, 0] > .01
        assert delta[0, 0] > delta[0, 1]

    def test_strength_zero_is_identity(self):
        a = np.random.default_rng(0).random((16, 16, 3)).astype(np.float32)
        out = cg.grade_array(a, cg.BUILTIN_TEMPLATES['视频感'], 0.0)
        assert np.allclose(out, a, atol=1 / 255)

    def test_identity_params_is_identity(self):
        a = np.random.default_rng(1).random((16, 16, 3)).astype(np.float32)
        out = cg.grade_array(a, cg.IDENTITY, 1.0)
        assert np.allclose(out, a, atol=2 / 255)

    def test_exposure_brightens(self):
        a = np.full((8, 8, 3), 0.4, np.float32)
        out = cg.grade_array(a, dict(cg.IDENTITY, exposure=1.0))
        assert float(out.mean()) > float(a.mean()) + 0.1

    def test_contrast_increases_std(self):
        a = _grad()
        out = cg.grade_array(a, dict(cg.IDENTITY, contrast=1.4))
        assert out.std() > a.std() * 1.1

    def test_saturation_zero_makes_gray(self):
        a = np.zeros((8, 8, 3), np.float32)
        a[..., 0] = 0.8
        a[..., 1] = 0.3
        a[..., 2] = 0.1
        out = cg.grade_array(a, dict(cg.IDENTITY, saturation=0.0))
        assert np.allclose(out[..., 0], out[..., 1], atol=2 / 255)
        assert np.allclose(out[..., 0], out[..., 2], atol=2 / 255)

    def test_saturation_boosts_chroma(self):
        a = np.full((8, 8, 3), 0.45, np.float32)
        a[..., 0] += 0.1
        a[..., 2] -= 0.1
        out = cg.grade_array(a, dict(cg.IDENTITY, saturation=1.5))
        def chroma(x):
            return float((x.max(axis=2) - x.min(axis=2)).mean())
        assert chroma(out) > chroma(a)

    def test_black_point_keeps_white(self):
        a = np.full((8, 8, 3), 1.0, np.float32)
        a[:4] = 0.5
        out = cg.grade_array(a, dict(cg.IDENTITY, black=0.02))
        assert float(out[:4].mean()) < 0.5
        assert abs(float(out[4:].mean()) - 1.0) < 2 / 255

    def test_highlight_shoulder_pulls_down_highlights(self):
        a = np.full((8, 8, 3), 0.95, np.float32)
        out = cg.grade_array(a, dict(cg.IDENTITY, highlights=0.20))
        assert float(out.mean()) < 0.95 * 255 / 255

    def test_output_range_and_no_nan(self):
        for name, p in cg.BUILTIN_TEMPLATES.items():
            out = cg.grade_array(_grad(24, 24), p, 1.0)
            assert np.isfinite(out).all(), name
            assert out.min() >= 0.0 and out.max() <= 1.0, name

    def test_auto_black_clips_little(self):
        # 有暗部纹理的"照片"：auto 黑点只应切掉极少像素
        rng = np.random.default_rng(3)
        a = np.clip(0.02 + 0.7 * rng.random((64, 64, 3)).astype(np.float32) ** 2, 0, 1)
        out = cg.grade_array(a, dict(cg.IDENTITY, black_auto=True))
        assert float((out.max(axis=2) < 1 / 255).mean()) < 0.02

    def test_black_auto_actually_applies(self):
        """回归（2026-10-27）：black_auto 曾被 'k in IDENTITY' 过滤器静默丢掉，
        设置界面勾了"自动黑点"、内置模板写着 black_auto=True，渲染时却从不生效。
        有暗部的渐变图：开 auto 后最暗一端应被压到 0，恒等参数则原样保留。"""
        a = np.tile(np.linspace(0.02, 0.4, 4096, dtype=np.float32)[:, None, None], (1, 1, 3))
        off = cg.grade_array(a, dict(cg.IDENTITY))
        on = cg.grade_array(a, dict(cg.IDENTITY, black_auto=True))
        assert float(off.min()) > 0.015          # 恒等参数：最小值原样（sRGB 往返误差内）
        assert float(on.min()) < 0.005           # auto 黑点把最暗 ~0.5% 像素切到 0


class TestLightSliders:
    """白色色阶 / 黑色色阶 / 亮度（2026-12-03 新增，语义对齐安卓版）"""

    def test_three_zero_params_bit_identical(self):
        """三滑杆为 0 时必须与旧代码路径逐位相同"""
        a = np.random.default_rng(7).random((24, 24, 3)).astype(np.float32)
        base = cg.grade_array(a, {'exposure': 0.4, 'highlights': 0.2, 'shadows': 0.03,
                                  'contrast': 1.2, 'midtones': 0.5})
        out = cg.grade_array(a, {'exposure': 0.4, 'highlights': 0.2, 'shadows': 0.03,
                                 'contrast': 1.2, 'midtones': 0.5,
                                 'whites': 0.0, 'blacks': 0.0, 'brightness': 0.0})
        assert np.array_equal(out, base)

    def test_whites_positive_brightens_highlights_only(self):
        a = _grad(h=8, w=64)
        out = cg.grade_array(a, dict(cg.IDENTITY, whites=1.0))
        assert float(out[:, 56:, 0].mean()) > float(a[:, 56:, 0].mean()) + 0.02  # 亮端更亮
        assert np.allclose(out[:, :8], a[:, :8], atol=1 / 255)                   # 暗端几乎不动

    def test_whites_negative_pulls_highlights_down(self):
        a = _grad(h=8, w=64)
        out = cg.grade_array(a, dict(cg.IDENTITY, whites=-1.0))
        assert float(out[:, 56:, 0].mean()) < float(a[:, 56:, 0].mean()) - 0.02

    def test_whites_keeps_pure_black(self):
        a = np.zeros((4, 4, 3), np.float32)
        out = cg.grade_array(a, dict(cg.IDENTITY, whites=1.0))
        assert np.array_equal(out, np.zeros_like(out))

    def test_blacks_positive_lifts_shadows_keeps_white(self):
        a = _grad(h=8, w=64)
        out = cg.grade_array(a, dict(cg.IDENTITY, blacks=1.0))
        # 黑点抬到 sRGB ≈0.16（BLACK_LIFT 0.022 的线性抬升换算）
        assert float(out[:, :4, 0].mean()) > float(a[:, :4, 0].mean()) + 0.10
        assert np.allclose(out[:, -1:], 1.0, atol=1 / 255)      # 纯白端不动
        assert np.allclose(out[:, -4:], a[:, -4:], atol=2e-3)   # 近白端几乎不动

    def test_blacks_negative_presses_shadows_down(self):
        a = _grad(h=8, w=64)
        out = cg.grade_array(a, dict(cg.IDENTITY, blacks=-1.0))
        assert float(out[:, :16, 0].mean()) < float(a[:, :16, 0].mean())

    def test_brightness_shifts_everything_and_clips(self):
        gain = cg.BRIGHTNESS_GAIN
        mid = cg.grade_array(np.full((8, 8, 3), 0.4, np.float32), dict(cg.IDENTITY, brightness=1.0))
        assert abs(float(mid.mean()) - (0.4 + gain)) < 2 / 255
        up = cg.grade_array(np.zeros((8, 8, 3), np.float32), dict(cg.IDENTITY, brightness=1.0))
        assert abs(float(up.mean()) - gain) < 2 / 255          # 纯黑整体提亮
        white = cg.grade_array(np.ones((8, 8, 3), np.float32), dict(cg.IDENTITY, brightness=1.0))
        assert np.allclose(white, 1.0, atol=1 / 255)           # 纯白截到 1
        down = cg.grade_array(np.full((8, 8, 3), 0.4, np.float32), dict(cg.IDENTITY, brightness=-1.0))
        assert abs(float(down.mean()) - (0.4 - gain)) < 2 / 255

    def test_stacked_extremes_finite_and_in_range(self):
        """与现有高光/阴影/对比等滑杆叠加：无 NaN、不越界"""
        rng = np.random.default_rng(11)
        a = rng.random((32, 32, 3)).astype(np.float32)
        out = cg.grade_array(a, dict(cg.IDENTITY, exposure=2.0, contrast=1.5,
                                     highlights=0.30, shadows=0.05, whites=1.0,
                                     blacks=-1.0, brightness=1.0, midtones=1.0,
                                     saturation=1.6, vibrance=1.0,
                                     orange_sat=-1.0, blue_light=1.0))
        assert np.isfinite(out).all()
        assert out.min() >= 0.0 and out.max() <= 1.0
        for seed in range(6):
            r = np.random.default_rng(seed)
            params = dict(cg.IDENTITY, whites=r.uniform(-1, 1), blacks=r.uniform(-1, 1),
                          brightness=r.uniform(-1, 1), highlights=r.uniform(0, 0.3),
                          shadows=r.uniform(0, 0.05))
            out = cg.grade_array(a, params)
            assert np.isfinite(out).all() and out.min() >= 0.0 and out.max() <= 1.0, seed


def _hsl_sliders(**bands):
    """按色带内部名造 (8,3) 滑杆表（−100..100），缺省 (0,0,0)"""
    table = np.zeros((8, 3), np.float32)
    names = [b[0] for b in cg.COLOR_BANDS]
    for name, vals in bands.items():
        table[names.index(name)] = vals
    return table


class TestHslMix8:
    """八色带引擎：交接文档「颜色混合」测试向量逐位断言（2026-12-02 定稿）"""

    TYPICAL = dict(orange=(-15, -10, 10), green=(-25, -15, 0),
                   aqua=(10, 0, 0), blue=(0, 20, 0))
    ALL_BANDS = ('red', 'orange', 'yellow', 'green', 'aqua', 'blue', 'purple', 'magenta')
    VECTORS = [
        ((230, 180, 150), {}, (230, 180, 150)),
        ((128, 128, 128), TYPICAL, (128, 128, 128)),
        ((230, 180, 150), TYPICAL, (239, 190, 167)),
        ((250, 210, 180), dict(orange=(0, 0, 30)), (255, 238, 225)),
        ((69, 184, 46), TYPICAL, (87, 174, 51)),
        ((135, 180, 230), TYPICAL, (128, 182, 242)),
        ((135, 180, 230), dict(blue=(0, -100, 0)), (172, 172, 172)),
        ((135, 180, 230), dict(blue=(0, 0, -40)), (91, 136, 186)),
        ((215, 60, 50), dict(red=(100, 0, 0)), (172, 92, 0)),
        ((215, 103, 66), dict(red=(100, 0, 0)), (199, 116, 41)),
        ((60, 200, 180), dict(aqua=(0, 100, 0)), (0, 228, 195)),
        ((230, 210, 90), dict(yellow=(0, 0, -100)), (135, 116, 0)),
        ((230, 180, 150), dict.fromkeys(ALL_BANDS, (100, 100, 100)), (255, 243, 188)),
        ((215, 66, 165), dict(magenta=(-100, 0, 0)), (186, 71, 218)),
    ]

    def test_vectors_bit_exact(self):
        for rgb, bands, want in self.VECTORS:
            sliders = _hsl_sliders(**bands)
            from_u8 = cg.hsl_mix8(np.array([[rgb]], np.uint8), sliders)
            from_f32 = cg.hsl_mix8(np.array([[rgb]], np.float32), sliders)
            assert np.array_equal(from_u8, from_f32), (rgb, bands)
            got = [float(v) for v in from_u8[0, 0]]
            assert got == [float(v) for v in want], (rgb, bands, got)

    def test_all_zero_sliders_passthrough(self):
        rng = np.random.default_rng(5)
        a = (rng.random((16, 16, 3)) * 255).astype(np.float32)
        assert np.array_equal(cg.hsl_mix8(a, np.zeros((8, 3), np.float32)), a)
        u8 = np.arange(48, dtype=np.uint8).reshape(4, 4, 3)
        assert np.array_equal(cg.hsl_mix8(u8, np.zeros((8, 3), np.float32)),
                              u8.astype(np.float32))

    def test_gray_pixels_passthrough_exact(self):
        a = np.full((4, 4, 3), 127.5, np.float32)
        out = cg.hsl_mix8(a, _hsl_sliders(orange=(50, 50, 50)))
        assert np.array_equal(out, a)

    def test_full_desaturate_is_exact_gray(self):
        """饱和度 −100 且满保护区（span≥21）的像素精确变灰（r==g==b）"""
        rng = np.random.default_rng(6)
        lo = rng.integers(0, 100, (64, 64, 1))
        hi = lo + 21 + rng.integers(0, 135, (64, 64, 1))
        mid = rng.integers(0, 256, (64, 64, 1))
        a = np.concatenate([np.clip(lo, 0, 255), np.clip(mid, 0, 255),
                            np.clip(hi, 0, 255)], axis=2).astype(np.uint8)
        out = cg.hsl_mix8(a, np.full((8, 3), -100.0, np.float32))
        assert (out[..., 0] == out[..., 1]).all()
        assert (out[..., 1] == out[..., 2]).all()

    def test_grade_array_routes_to_new_engine(self):
        """八色带参数从 grade_array 生效：蓝色像素减饱和变灰、绿带提明度"""
        blue = np.array([[[135, 180, 230]]], np.uint8)
        out = cg.grade_array(blue.astype(np.float32) / 255.0, {'blue_sat': -1.0})
        gray = (out[0, 0] * 255).round()
        assert abs(gray[0] - 172) <= 1 and abs(gray[1] - 172) <= 1 and abs(gray[2] - 172) <= 1
        green = np.array([[[69, 184, 46]]], np.uint8)
        lifted = cg.grade_array(green.astype(np.float32) / 255.0, {'green_light': 1.0})
        assert float(lifted.mean()) > float(green.mean()) / 255.0


class TestBandCompat:
    """旧三色带模板的键名兼容（2026-12-03 换八色带引擎）"""

    def test_old_ini_keys_map_to_new_bands(self):
        p = cg.parse_template_section([('橙红色相', '0.25'), ('绿叶饱和度', '-0.65'),
                                       ('蓝天明度', '0.2')])
        assert abs(p['orange_hue'] - 0.25) < 1e-9
        assert abs(p['green_sat'] + 0.65) < 1e-9
        assert abs(p['blue_light'] - 0.2) < 1e-9

    def test_legacy_ini_section_loads(self, tmp_path):
        path = tmp_path / '用户设置.ini'
        path.write_text('[调色模板:旧版]\n橙红色相=0.25\n绿叶饱和度=-0.65\n蓝天明度=0.2\n',
                        encoding='utf-8')
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(path, encoding='utf-8')
        p = cg.load_templates(cp)['旧版']
        assert abs(p['orange_hue'] - 0.25) < 1e-9
        assert abs(p['green_sat'] + 0.65) < 1e-9
        assert abs(p['blue_light'] - 0.2) < 1e-9

    def test_old_internal_names_still_drive_engine(self):
        """orange_/green_/blue_ 内部名继续可用，对应新的 橙/绿/蓝 色带"""
        sample = np.array([[[.82, .43, .20]]], np.float32)
        out = cg.grade_array(sample, {'orange_sat': -.65})
        chroma = lambda x: float((x.max(axis=2) - x.min(axis=2)).mean())
        assert chroma(out) < chroma(sample)      # 减饱和方向不变

    def test_param_defs_covers_eight_bands(self):
        names = [name for _k, name, _i, _lo, _hi in cg.PARAM_DEFS]
        for band, _label, _c, _w in cg.COLOR_BANDS:
            for axis, _a in cg.COLOR_AXES:
                assert f'{band}_{axis}' in names
        assert len(cg.COLOR_BANDS) == 8


class TestTemplateIO:
    def test_parse_auto_and_clamp(self):
        p = cg.parse_template_section([('曝光', '9.0'), ('黑点', 'auto'), ('饱和', '-1')])
        assert p['black_auto'] is True and p['black'] == 0.0
        assert abs(p['exposure'] - 2.0) < 1e-9      # 上限夹紧
        assert p['saturation'] == 0.0               # 下限夹紧

    def test_parse_unknown_keys_ignored(self):
        p = cg.parse_template_section([('不存在', '1'), ('对比', '1.2')])
        assert abs(p['contrast'] - 1.2) < 1e-9

    def test_save_load_delete_roundtrip(self, tmp_path):
        cg.save_template(tmp_path, '我的', dict(cg.IDENTITY, contrast=1.2,
                                                saturation=0.8, black_auto=True))
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(tmp_path / '用户设置.ini', encoding='utf-8')
        t = cg.load_templates(cp)
        assert '我的' in t
        assert abs(t['我的']['contrast'] - 1.2) < 1e-3
        assert abs(t['我的']['saturation'] - 0.8) < 1e-3
        assert t['我的']['black_auto'] is True

        cg.delete_template(tmp_path, '我的')
        cp2 = configparser.ConfigParser(interpolation=None)
        cp2.read(tmp_path / '用户设置.ini', encoding='utf-8')
        assert '我的' not in cg.load_templates(cp2)

    def test_save_load_new_light_and_band_fields(self, tmp_path):
        """三个新光线滑杆和八色带键随模板存取"""
        cg.save_template(tmp_path, '八带', dict(cg.IDENTITY, whites=0.6, blacks=-0.4,
                                                brightness=0.2, red_hue=0.5,
                                                aqua_sat=-1.0, magenta_light=0.8))
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(tmp_path / '用户设置.ini', encoding='utf-8')
        p = cg.load_templates(cp)['八带']
        assert abs(p['whites'] - 0.6) < 1e-3
        assert abs(p['blacks'] + 0.4) < 1e-3
        assert abs(p['brightness'] - 0.2) < 1e-3
        assert abs(p['red_hue'] - 0.5) < 1e-3
        assert abs(p['aqua_sat'] + 1.0) < 1e-3
        assert abs(p['magenta_light'] - 0.8) < 1e-3

    def test_reserved_off_name_rejected(self, tmp_path):
        with pytest.raises(ValueError):
            cg.save_template(tmp_path, '原图', cg.IDENTITY)

    def test_template_names_hide_internal(self):
        names = cg.template_names({'原图': {}, '标准': {}, '__编辑中__': {}, '我的': {}})
        assert names[0] == '原图'
        assert '__编辑中__' not in names
        assert '标准' in names and '我的' in names

    def test_builtin_names(self):
        for n in ('标准', '视频感', '清新', '暖调', '黑白'):
            assert cg.is_builtin(n)


@pytest.fixture
def wm(monkeypatch):
    """把配置目录指到仓库内临时目录，避免污染真实 用户设置.ini"""
    import photo_watermark as pw
    tmp_path = Path(pw.__file__).parent / f"_test_grade_tmp_{os.getpid()}"
    tmp_path.mkdir(exist_ok=True)
    src_ini = Path(pw.__file__).parent / "水印设置.ini"
    if src_ini.exists():
        shutil.copy(src_ini, tmp_path / "水印设置.ini")
    monkeypatch.setattr(pw, "get_base_dir", lambda: tmp_path)
    yield pw, tmp_path
    shutil.rmtree(tmp_path, ignore_errors=True)


class TestPipeline:
    def test_raw_exposure_is_applied_once_at_template_strength(self, wm, monkeypatch):
        pw, _ = wm
        params = dict(cg.IDENTITY, exposure=-1.6, brightness=.2)
        monkeypatch.setattr(pw, 'GRADE_TEMPLATES', {'实测': params})
        monkeypatch.setattr(pw, 'GRADE_TEMPLATE', '实测')
        monkeypatch.setattr(pw, 'GRADE_STRENGTH', 50)
        monkeypatch.setattr(pw, 'RAW_RECOVER_HIGHLIGHTS', True, raising=False)
        passed = []
        pixels = np.zeros((2, 2, 3), np.uint16)

        def develop(path, edge, **kwargs):
            passed.append(('显影', kwargs))
            return pixels

        def grade(source, grading, strength):
            assert source is pixels
            passed.append(('调色', dict(grading), strength))
            return pixels

        monkeypatch.setattr(pw, 'develop_raw', develop)
        monkeypatch.setattr(cg, 'grade_rgb_to_image', grade)
        for preview in (False, True):
            pw._render_raw('示例.RW2', 1440, preview=preview)
            assert passed[-2] == ('显影', dict(preview=preview, recover_highlights=True, exposure_ev=-.8))
            assert passed[-1] == ('调色', dict(params, exposure=0), .5)

        pw._render_raw('示例.RW2', 1440, preview=True, original=True)
        assert passed[-2] == ('显影', dict(preview=True, recover_highlights=False, exposure_ev=0))
        assert passed[-1] == ('调色', {}, 0)
        assert params['exposure'] == -1.6

    def test_raw_main_editor_in_place_source_safe(self, wm, monkeypatch):
        import tifffile
        from PIL import Image
        pw, tmp_path = wm
        source = tmp_path / '相机原片.DNG'
        # 生成无 JPEG 预览的 Bayer DNG，验证从传感器像素解码。
        raw = np.full((256, 320), 7600, np.uint16)
        raw[:, :160] = 3600
        tifffile.imwrite(source, raw, photometric=32803, metadata=None, extratags=[
            (271, 's', 0, 'Synthetic', False),
            (272, 's', 0, 'Bayer test', False),
            (33421, 'H', 2, (2, 2), False),
            (33422, 'B', 4, (0, 1, 1, 2), False),
            (50706, 'B', 4, (1, 4, 0, 0), False),
            (50707, 'B', 4, (1, 1, 0, 0), False),
            (50708, 's', 0, 'Synthetic Bayer test', False),
            (50717, 'I', 1, 16383, False),
        ])
        original = source.read_bytes()
        monkeypatch.setattr(pw, 'SMART_STYLE', 'off')
        monkeypatch.setattr(pw, 'COMPRESS_MAX_EDGE', 0)
        monkeypatch.setattr(pw, 'OVERWRITE_EXISTING', True)
        assert pw.process_multiple_files([source], 'transparent', explicit_style=True)[:2] == (1, 1)
        developed = next(tmp_path.glob('相机原片*.jpg'))
        with Image.open(developed) as result:
            assert result.size == (320, 256)
            assert result.getpixel((270, 80))[1] > result.getpixel((60, 80))[1] + 20
        developed_bytes = developed.read_bytes()
        sibling = source.with_suffix('.jpg')
        Image.new('RGB', (320, 256), 'red').save(sibling)
        assert pw.process_multiple_files([sibling], 'transparent', explicit_style=True)[:2] == (1, 1)
        assert developed.read_bytes() == developed_bytes
        assert pw.render_preview(str(source), ['transparent'], max_size=200).width == 200
        assert pw.process_single_image(str(source), str(source), 'transparent', explicit_style=True) == 'failed'
        assert source.read_bytes() == original

    def test_grade_applies_to_photo_not_border(self, wm, monkeypatch):
        pw, tmp_path = wm
        from PIL import Image
        src = tmp_path / 'color.png'
        arr = np.zeros((600, 800, 3), np.uint8)
        arr[..., 0] = 200
        arr[..., 1] = 90
        arr[..., 2] = 40
        Image.fromarray(arr, 'RGB').save(src)

        monkeypatch.setattr(pw, 'SMART_STYLE', 'off')
        monkeypatch.setattr(pw, 'GRADE_TEMPLATE', '黑白')
        monkeypatch.setattr(pw, 'GRADE_STRENGTH', 100)
        out = tmp_path / 'out.jpg'
        assert pw.process_single_image(str(src), str(out), 'strip',
                                       explicit_style=True) == 'ok'
        with Image.open(out) as im:
            rgb = im.convert('RGB')
            photo_px = rgb.getpixel((rgb.width // 2, int(rgb.height * 0.2)))
            border_px = rgb.getpixel((rgb.width // 2, rgb.height - 3))
        # 照片本体：红绿蓝应一致（黑白模板）
        assert max(photo_px) - min(photo_px) <= 3, f'照片没去色: {photo_px}'
        # 白条边框：仍是白色，没被调色污染
        assert min(border_px) > 235, f'边框被染色: {border_px}'

    def test_off_template_keeps_original(self, wm, monkeypatch):
        pw, tmp_path = wm
        from PIL import Image
        src = tmp_path / 'color.png'
        arr = np.zeros((600, 800, 3), np.uint8)
        arr[..., 0] = 200
        arr[..., 1] = 90
        arr[..., 2] = 40
        Image.fromarray(arr, 'RGB').save(src)
        monkeypatch.setattr(pw, 'SMART_STYLE', 'off')
        monkeypatch.setattr(pw, 'GRADE_TEMPLATE', '原图')
        out = tmp_path / 'out.jpg'
        assert pw.process_single_image(str(src), str(out), 'strip',
                                       explicit_style=True) == 'ok'
        with Image.open(out) as im:
            rgb = im.convert('RGB')
            px = rgb.getpixel((rgb.width // 2, int(rgb.height * 0.2)))
        assert px[0] > px[1] > px[2], f'原图被改动: {px}'

    def test_unknown_template_falls_back(self, wm, monkeypatch):
        pw, tmp_path = wm
        from PIL import Image
        src = tmp_path / 'c.png'
        Image.new('RGB', (400, 300), (120, 120, 120)).save(src)
        monkeypatch.setattr(pw, 'SMART_STYLE', 'off')
        monkeypatch.setattr(pw, 'GRADE_TEMPLATE', '不存在的模板')
        out = tmp_path / 'o.jpg'
        assert pw.process_single_image(str(src), str(out), 'strip',
                                       explicit_style=True) == 'ok'
