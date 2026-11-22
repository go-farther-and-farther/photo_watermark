# -*- coding: utf-8 -*-
"""sr_acceptance 画质验收工具的合成数据回归（全部合成数据，不碰任何用户素材）

覆盖：
1. compare_arrays 风景口径：输出生成、JSON 口径说明、指标方向（清晰版细节指数更高、
   噪声σ更低）、输入数组不被修改；
2. 月亮口径：黑底合成月盘 kind 自动判'月亮'，σ 有限且 result σ < ref σ；
3. 裁切同位：传入 crops，坐标原样、成品侧按 scale 换算，标记点相对位置一致；
4. compare_paths 集成：ref 存 PNG、result 用 tifffile 写 uint16 TIFF（load_subifd_rgb
   能读的序列），再测 result=.jpg 分支；中文临时目录；输入文件字节只读校验；
5. CLI main([...]) 函数式冒烟（不 subprocess）。
"""
import json
import sys
from pathlib import Path

import numpy as np
import cv2
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))
pytest.importorskip('cv2')
pytest.importorskip('tifffile')

import sr_acceptance as sa
import tifffile


# ================================================================ 合成数据

def _scene(h=240, w=320):
    """合成场景（线性域 0..1 RGB）：渐变 + 左上棋盘纹理块 + 右下平坦区"""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    base = 0.25 + 0.20 * (xx / max(w - 1, 1)) + 0.10 * (yy / max(h - 1, 1))
    img = np.repeat(base[:, :, None], 3, axis=2)
    t = 8
    checker = (((xx // t + yy // t) % 2).astype(np.float32) * 0.4 + 0.2)
    mask = (xx < w // 3) & (yy < h // 3)
    img[mask] = np.repeat(checker[:, :, None], 3, axis=2)[mask]
    return np.clip(img, 0.0, 1.0).astype(np.float32)


def _moon_scene(h=480, w=480, r=30.0, k=0.4, bright=0.5, bg=0.002, blur=0.0):
    """黑底合成月盘：高斯亮斑圆盘 + sigmoid 软边缘（blur 给参考帧加糊）"""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt((xx - w / 2) ** 2 + (yy - h / 2) ** 2)
    disk = (bright / (1.0 + np.exp(np.clip((d - r) / k, -50.0, 50.0)))).astype(np.float32)
    img = np.full((h, w, 3), bg, np.float32) + disk[:, :, None]
    if blur > 0:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    return np.clip(img, 0.0, 1.0).astype(np.float32)


def _make_inputs(d, h=120, w=160):
    """造 ref.png（显示域）与 res_2x.tif（线性 16bit，tifffile 写，load_subifd_rgb 可读）"""
    d.mkdir(parents=True, exist_ok=True)
    scene = _scene(h, w)
    u8 = ((np.clip(scene, 0, 1) ** (1 / 2.2)) * 255.0 + 0.5).astype(np.uint8)
    ok, buf = cv2.imencode('.png', cv2.cvtColor(u8, cv2.COLOR_RGB2BGR))
    assert ok
    ref_png = d / '参考.png'
    ref_png.write_bytes(buf.tobytes())
    lin = np.clip(scene, 0, 1) ** 2.2
    lin2x = cv2.resize(lin, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC)
    tif = d / '成品_2x.tif'
    tifffile.imwrite(str(tif), (np.clip(lin2x, 0, 1) * 65535.0 + 0.5).astype(np.uint16))
    return scene, ref_png, tif, u8


# ================================================================ 1. 内核风景口径

def test_compare_arrays_landscape(tmp_path):
    """清晰+无噪 vs 轻糊+加噪：输出齐全、口径说明在 JSON 里、指标方向正确、输入不被改"""
    rng = np.random.default_rng(11)
    scene = _scene()
    ref = np.clip(cv2.GaussianBlur(scene, (0, 0), 1.2)
                  + rng.normal(0, 0.01, scene.shape).astype(np.float32), 0, 1).astype(np.float32)
    res = scene.copy()
    ref_before, res_before = ref.copy(), res.copy()
    out = tmp_path / '输出目录'

    rep = sa.compare_arrays(ref, res, out, kind='auto')

    # auto 判风景：亮度场景不会被误判成月亮
    assert rep['判定口径'] == '风景'
    # 输出物齐全
    assert (out / '整幅对比.png').is_file()
    assert (out / '指标.json').is_file()
    assert len(rep['裁切']) == 3
    for c in rep['裁切']:
        assert Path(c['对比图']).is_file()
    # JSON 顶部带口径说明与声明（硬性要求）
    data = json.loads((out / '指标.json').read_text(encoding='utf-8'))
    assert isinstance(data['口径说明'], list) and data['口径说明']
    assert data['声明'] == sa.声明
    # 指标方向：清晰版细节指数更高、噪声σ更低
    assert (rep['整幅指标']['成品']['细节指数_拉普拉斯方差']
            > rep['整幅指标']['参考帧']['细节指数_拉普拉斯方差'])
    assert (rep['整幅指标']['成品']['噪声σ_最平25%分块中位']
            < rep['整幅指标']['参考帧']['噪声σ_最平25%分块中位'])
    # 逐裁切同尺度比值：细节最丰富裁切（编号1）成品细节指数更高（锐化也会抬高，
    # 口径说明里写明不代表分辨率提升）；噪声σ必须在"最平坦裁切"（编号2）上看——
    # 纹理裁切的 5×5 高通残差被结构主导，这正是口径说明里写明的局限
    assert rep['裁切'][0]['比值_成品除以参考_同尺度']['细节指数'] > 1.0
    assert rep['裁切'][1]['比值_成品除以参考_同尺度']['噪声σ'] < 1.0
    # 输入数组未被修改（只读契约）
    assert np.array_equal(ref, ref_before)
    assert np.array_equal(res, res_before)


# ================================================================ 2. 月亮口径

def test_moon_auto_kind_sigma(tmp_path):
    """黑底月盘：kind 自动判'月亮'，σ 有限且清晰版 σ 更小，σ/r 与角秒自洽"""
    res = _moon_scene()
    ref = _moon_scene(blur=1.5)
    rep = sa.compare_arrays(ref, res, tmp_path / '月亮输出', kind='auto')

    assert rep['判定口径'] == '月亮'
    m_res, m_ref = rep['月亮']['成品'], rep['月亮']['参考帧']
    assert np.isfinite(m_res['PSFσ_px']) and np.isfinite(m_ref['PSFσ_px'])
    assert m_res['PSFσ_px'] < m_ref['PSFσ_px']
    # 同尺寸数组 → 实际倍率 1，原生等效就是 σ 本身；角秒 = σ/r × 930
    assert rep['成品']['实际倍率'] == 1
    assert m_res['σ_原生等效px'] == pytest.approx(m_res['PSFσ_px'])
    assert m_res['角秒'] == pytest.approx(m_res['σ/r'] * 930.0)
    assert np.isfinite(m_res['盘内高频RMS_带限σ3px@1x'])
    assert np.isfinite(m_res['天空噪声σ'])
    # 月亮口径的局限说明必须写进报告
    assert any('1.3px' in s for s in rep['月亮']['局限'])
    assert len(rep['裁切']) == 3


# ================================================================ 3. 裁切同位换算

def test_crop_same_position_scaling(tmp_path):
    """传入 crops：报告坐标原样、成品侧按 scale 换算、标记点相对位置一致（同视野）"""
    rng = np.random.default_rng(3)
    ref = np.clip(_scene(120, 160)
                  + rng.normal(0, 0.005, (120, 160, 3)).astype(np.float32),
                  0, 1).astype(np.float32)
    cv2.circle(ref, (60, 45), 2, (0.95, 0.95, 0.95), -1)   # 裁切(40,30,40,30) 的正中放标记
    res = cv2.resize(ref, (320, 240), interpolation=cv2.INTER_NEAREST)

    rep = sa.compare_arrays(ref, res, tmp_path / '裁切输出', crops=[(40, 30, 40, 30)])

    assert rep['成品']['实际倍率'] == 2
    c = rep['裁切'][0]
    assert c['坐标_ref1x'] == [40, 30, 40, 30]          # 用户坐标原样
    assert c['坐标_成品网格'] == [80, 60, 80, 60]        # 成品侧 ×scale
    # 同位置同视野：标记点在两个裁切内的相对位置一致（最近邻放大不挪位置）
    def _centroid(g, x, y, w, h):
        sub = g[y:y + h, x:x + w]
        ys, xs = np.nonzero(sub > sub.max() - 0.05)
        return xs.mean() / w, ys.mean() / h
    rel_ref = _centroid(ref.mean(axis=2), 40, 30, 40, 30)
    rel_res = _centroid(res.mean(axis=2), 80, 60, 80, 60)
    assert rel_ref == pytest.approx(rel_res, abs=0.02)
    assert Path(c['对比图']).is_file()


def test_fractional_master_crop_map(tmp_path):
    """1.5x 母版：裁切按 1.5 换算（回归：倍率曾 int(round) 成 2，坐标错到 [40,40,20,20]）"""
    ref = _scene(100, 100)
    res = cv2.resize(ref, (150, 150), interpolation=cv2.INTER_NEAREST)

    rep = sa.compare_arrays(ref, res, tmp_path / '一五母版输出',
                            crops=[(20, 20, 10, 10)], kind='landscape')

    assert rep['成品']['实际倍率'] == pytest.approx(1.5)
    c = rep['裁切'][0]
    assert c['坐标_ref1x'] == [20, 20, 10, 10]
    assert c['坐标_成品网格'] == [30, 30, 15, 15]        # 1.5 倍网格，不是 2 倍


def test_axis_ratio_mismatch_warns(tmp_path):
    """宽/高比例不一致（成品另行裁切过）：报告提示，裁切按各自轴比例换算"""
    ref = _scene(100, 100)
    res = cv2.resize(ref, (160, 150), interpolation=cv2.INTER_NEAREST)  # 宽1.6 高1.5

    rep = sa.compare_arrays(ref, res, tmp_path / '比例输出',
                            crops=[(10, 10, 10, 10)], kind='landscape')

    assert '比例提示' in rep and '1.6' in rep['比例提示'] and '1.5' in rep['比例提示']
    assert rep['裁切'][0]['坐标_成品网格'] == [16, 15, 16, 15]


# ================================================================ 4. compare_paths 集成

def test_compare_paths_tiff_and_jpg_readonly(tmp_path):
    """ref=PNG / result=uint16 TIFF 与 result=JPG 两条路径；中文目录；输入文件字节不变"""
    d = tmp_path / '中文 目录_验收'
    scene, ref_png, tif, ref_u8 = _make_inputs(d)
    ref_bytes, tif_bytes = ref_png.read_bytes(), tif.read_bytes()

    # 成品是线性 16bit TIFF：走线性域、同一渲染管线
    rep = sa.compare_paths(ref_png, tif, d / '验收输出TIF', kind='auto')
    out = d / '验收输出TIF'
    assert (out / '整幅对比.png').is_file()
    assert (out / '指标.json').is_file()
    assert len(rep['裁切']) == 3
    data = json.loads((out / '指标.json').read_text(encoding='utf-8'))
    assert data['参考帧']['路径'].endswith('参考.png')
    assert data['成品']['实际倍率'] == 2
    assert data['成品']['读取方式'].startswith('load_subifd_rgb')
    c = data['裁切'][0]
    assert c['坐标_成品网格'] == [v * 2 for v in c['坐标_ref1x']]
    # 只读契约：输入文件字节未变
    assert ref_png.read_bytes() == ref_bytes
    assert tif.read_bytes() == tif_bytes

    # 成品是显示域 JPG（2x）：走显示域分支
    jpg = d / '成品_2x.jpg'
    res_u8 = cv2.resize(ref_u8, (320, 240), interpolation=cv2.INTER_CUBIC)
    ok, buf = cv2.imencode('.jpg', cv2.cvtColor(res_u8, cv2.COLOR_RGB2BGR),
                           [cv2.IMWRITE_JPEG_QUALITY, 92])
    assert ok
    jpg.write_bytes(buf.tobytes())
    jpg_bytes = jpg.read_bytes()

    rep2 = sa.compare_paths(ref_png, jpg, d / '验收输出JPG', kind='auto')
    out2 = d / '验收输出JPG'
    assert (out2 / '指标.json').is_file()
    assert rep2['成品']['数据域'] == '显示(sRGB)'
    assert rep2['参考帧']['数据域'] == '显示(sRGB)'
    # 只读契约再验一遍
    assert jpg.read_bytes() == jpg_bytes
    assert ref_png.read_bytes() == ref_bytes


# ================================================================ 5. CLI 冒烟

def test_main_cli_smoke(tmp_path):
    """main([...]) 函数式调用（不 subprocess）：退出码 0、输出物齐全"""
    d = tmp_path / '中文 CLI'
    _, ref_png, tif, _ = _make_inputs(d, h=96, w=128)
    out = d / '验收输出'
    rc = sa.main(['--ref', str(ref_png), '--result', str(tif), '--out', str(out),
                  '--kind', 'landscape', '--zoom', '2'])
    assert rc == 0
    assert (out / '指标.json').is_file()
    assert (out / '整幅对比.png').is_file()
    data = json.loads((out / '指标.json').read_text(encoding='utf-8'))
    assert data['声明'] == sa.声明
    assert data['口径说明']
