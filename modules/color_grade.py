# -*- coding: utf-8 -*-
"""照片调色模板：线性光调色与模板读写。

设计见 docs/superpowers/specs/2026-10-18-color-grade-presets-design.md

为什么不用 `_lut` 里那条 .cube：它是「N-Log 进、Rec.709 出」的视频技术转换，
照片是 sRGB，直接套是双重编码（实测中灰 0.18 → 0.05，暗 1.8 档）。这里把它的
stage-2 look（黑点/曝光/高光肩/门控色度）搬到线性光上，黑点按照片自适应。

管线（8 位或 16 位 sRGB 输入，分块计算后输出 8 位）：
    sRGB 解码 -> 白平衡 -> 曝光 -> 黑点 -> 对比 -> 高光肩 -> 阴影 -> 中间调
    -> 白/黑色阶 -> 门控饱和 -> 编码 -> 亮度 -> 八色带分颜色 -> 总曲线与 RGB 曲线
强度 = 参数朝恒等值缩放后只跑一遍（不做两次重采样）。
"""
from __future__ import annotations

import configparser
from pathlib import Path

import numpy as np

import tone_curves

LUM = np.array([0.2126, 0.7152, 0.0722], np.float32)
# 八色带：内部名、中文标签、色相中心（度）——定稿值见
# devdocs/2026-12-02_安卓0.8.0调色交接.md「颜色混合：定稿的算法」。
# 内部名与安卓 ToneControl 的键一致；旧三色带的 orange/green/blue 原样保留，
# 对应新的 橙/绿/蓝 三个色带（数值沿用，引擎已换、观感略有变化）。第 4 列
# （旧色带半宽）不再参与混合，仅为设置页按 4 元组解包兼容而保留。
COLOR_BANDS = (('red', '红', 0., 0.), ('orange', '橙', 30., 0.),
               ('yellow', '黄', 55., 0.), ('green', '绿', 110., 0.),
               ('aqua', '浅绿', 165., 0.), ('blue', '蓝', 215., 0.),
               ('purple', '紫', 275., 0.), ('magenta', '洋红', 320., 0.))
COLOR_AXES = (('hue', '色相'), ('sat', '饱和度'), ('light', '明度'))
# 旧模板 ini 键前缀 -> 新色带 ini 键前缀（load/parse 时改写，旧键继续可用）
OLD_BAND_KEYS = {'橙红': '橙', '绿叶': '绿', '蓝天': '蓝'}

# 参数定义：(ini 键, 内部名, 恒等值, 下限, 上限)
PARAM_DEFS = (
    ('曝光', 'exposure', 0.0, -2.0, 2.0),
    ('对比', 'contrast', 1.0, 0.5, 1.5),
    ('高光', 'highlights', 0.0, 0.0, 0.30),
    ('阴影', 'shadows', 0.0, 0.0, 0.05),
    ('饱和', 'saturation', 1.0, 0.0, 1.6),
    ('色温', 'temp', 0.0, -1.0, 1.0),
    ('色调', 'tint', 0.0, -1.0, 1.0),
    ('黑点', 'black', 0.0, 0.0, 0.02),
    ('中间调', 'midtones', 0.0, -1.0, 1.0),
    ('白色色阶', 'whites', 0.0, -1.0, 1.0),
    ('黑色色阶', 'blacks', 0.0, -1.0, 1.0),
    ('亮度', 'brightness', 0.0, -1.0, 1.0),
    ('自然饱和度', 'vibrance', 0.0, -1.0, 1.0),
) + tuple((label + axis_label, f'{band}_{axis}', 0., -1., 1.)
          for band, label, _, _ in COLOR_BANDS for axis, axis_label in COLOR_AXES)
IDENTITY = {name: ident for _k, name, ident, _lo, _hi in PARAM_DEFS}
NAME_OF = {name: key for key, name, _i, _lo, _hi in PARAM_DEFS}   # 内部名 -> ini 键


def _merge_params(params):
    """IDENTITY 兜底合并用户参数。

    black_auto 是开关不是数值，不在 IDENTITY 里，必须单独放行——此前三处
    各自按 'k in IDENTITY' 过滤把它静默丢掉，"自动黑点"从设置界面到渲染
    全链路从未生效（内置模板的 black_auto=True 同样被吞）。
    """
    p = dict(IDENTITY)
    p.update({k: v for k, v in params.items() if k in IDENTITY or k in ('black_auto', 'curves')})
    return p

SECTION_PREFIX = '调色模板:'
OFF_TEMPLATE = '原图'
BLACK_AUTO_MAX = 0.012      # auto 黑点上限（视频那条 look 是 0.012，照片通常更小）
HIGHLIGHT_KNEE = 0.75
HIGHLIGHT_Q = 3.0
CHROMA_GATE = 0.06          # 低色度区不参与饱和，保护肤色/灰面

# 白色色阶 / 黑色色阶 / 亮度（滑杆 −100..100，内部 −1..1，语义对齐安卓版）：
#   白色色阶 w：x <- clip(x·(1 + WHITE_GAIN·w·x²), 0, 1)   —— 线性域，越白越强，
#       纯黑不动；正值提白点，负值压白点。对应安卓 toneCurve 里
#       value = base·(1+(whiteGain−1)·base²)（WHITE_STRENGTH 0.35）的线性移植。
#   黑色色阶 b：x <- clip(x + BLACK_LIFT·b·(1−x)², 0, 1)   —— 线性域，纯白不动；
#       正值抬黑，负值压黑。BLACK_LIFT 0.022 是安卓 BLACK_STRENGTH 0.16 在
#       sRGB 域的黑点抬升换算到线性光（sRGB 0.16 ↔ 线性 0.0220）。
#   亮度 br：sRGB 编码后 srgb <- clip(srgb + br·BRIGHTNESS_GAIN, 0, 1)
#       —— 显示域整体增减，±100 = ±42/255，对齐安卓 brightness 的偏移 0.42。
WHITE_GAIN = 0.6
BLACK_LIFT = 0.022
BRIGHTNESS_GAIN = 42.0 / 255.0

# 内置模板（随包分发，用户段同名可覆盖）
BUILTIN_TEMPLATES = {
    '标准': dict(exposure=0.00, contrast=1.10, highlights=0.04, shadows=0.0,
               saturation=1.08, temp=0.0, tint=0.0, black=0.0, black_auto=True),
    # 视频感 = _lut/N-Log_to_Rec709_Standard.cube 的 look 移植（黑点自适应）
    '视频感': dict(exposure=-0.15, contrast=1.00, highlights=0.12, shadows=0.0,
                saturation=1.30, temp=0.0, tint=0.0, black=0.0, black_auto=True),
    '清新': dict(exposure=0.15, contrast=1.05, highlights=0.02, shadows=0.010,
               saturation=1.10, temp=-0.30, tint=0.0, black=0.0, black_auto=True),
    '暖调': dict(exposure=0.05, contrast=1.12, highlights=0.06, shadows=0.0,
               saturation=1.15, temp=0.35, tint=0.0, black=0.0, black_auto=True),
    '黑白': dict(exposure=0.0, contrast=1.15, highlights=0.03, shadows=0.0,
               saturation=0.0, temp=0.0, tint=0.0, black=0.0, black_auto=False),
    # 采用手机版的主题，按桌面线性调色引擎的参数范围调校。
    '冷色': dict(temp=-.44, contrast=1.05, saturation=1.04, tint=.05),
    '柔和': dict(contrast=.86, highlights=.13, shadows=.008, saturation=.92),
    '鲜艳': dict(contrast=1.12, vibrance=.34, saturation=1.14, highlights=.05),
    '人像柔调': dict(exposure=.12, contrast=.93, temp=.15, tint=.08, highlights=.12,
                 shadows=.006, orange_light=.12, red_sat=-.07),
    '复古暖调': dict(contrast=.95, saturation=.82, temp=.38, blacks=.08, highlights=.1,
                 curves=tone_curves.decode('0,14;110,118;255,242|||0,9;180,163;255,232')),
    '电影冷调': dict(contrast=1.12, temp=-.24, saturation=.87, highlights=.09,
                 curves=tone_curves.decode('0,7;64,55;192,201;255,249|0,0;80,68;255,255||0,19;150,154;255,238')),
    '高反差黑白': dict(contrast=1.36, saturation=0., black_auto=True, highlights=.04),
    '低饱和': dict(saturation=.54, contrast=.96, shadows=.004),
    '清透': dict(exposure=.14, contrast=1.08, temp=-.12, whites=.09, vibrance=.16, shadows=.005),
}


# ---------- 颜色数学 ----------

def srgb_to_linear(v):
    v = np.asarray(v, np.float32)
    return np.where(v <= 0.04045, v / 12.92,
                    np.power((np.maximum(v, 0.0) + 0.055) / 1.055, 2.4)).astype(np.float32)


def linear_to_srgb(v):
    v = np.clip(np.asarray(v, np.float32), 0.0, 1.0)
    return np.where(v <= 0.0031308, 12.92 * v,
                    np.float32(1.055) * np.power(v, 1.0 / 2.4) - np.float32(0.055))


def _smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def auto_black(linear):
    """按照片线性亮度的 P0.5 定黑点（夹 0..BLACK_AUTO_MAX）"""
    y = linear @ LUM
    b = float(np.percentile(y, 0.5))
    return float(np.clip(b, 0.0, BLACK_AUTO_MAX))


def _prelinear(a01, params, t):
    """sRGB 0..1 -> 线性光，做完白平衡 + 曝光（黑点之前的步骤）

    抽出来是为了"按图定黑点"可以在降采样图上算一次、整图复用，而不必为
    每一块重算。
    """
    x = srgb_to_linear(a01)
    temp = params.get('temp', 0.0) * t
    tint = params.get('tint', 0.0) * t
    if temp or tint:
        g = np.array([2.0 ** (0.30 * temp), 2.0 ** (0.15 * tint),
                      2.0 ** (-0.30 * temp)], np.float32)
        x = x * g
    ev = params.get('exposure', 0.0) * t
    if ev:
        x = x * np.float32(2.0 ** ev)
    return x


def grade_array(rgb01, params, strength=1.0, black_auto_value=None):
    """输入 HxWx3 的 sRGB 浮点 0..1、uint8 或 uint16。返回 float32 sRGB。

    black_auto_value 给定时用它当"按图自动黑点"（整图算一次，分块时复用）。
    三个光线滑杆（内部 −1..1，滑杆 −100..100 ÷100，语义对齐安卓版）：
      白色色阶 w：x <- clip(x·(1 + WHITE_GAIN·w·x²), 0, 1)——线性域掩膜，纯黑不动
      黑色色阶 b：x <- clip(x + BLACK_LIFT·b·(1−x)², 0, 1)——线性域掩膜，纯白不动
      亮度 br：编码后 srgb <- clip(srgb + br·BRIGHTNESS_GAIN, 0, 1)——显示域整体增减
    三个都为 0 时走原有代码路径，输出与旧版逐位相同。
    """
    a = np.asarray(rgb01)
    if a.dtype in (np.uint8, np.uint16):
        a = a.astype(np.float32) / np.iinfo(a.dtype).max
    else:
        a = a.astype(np.float32)
    t = float(np.clip(strength, 0.0, 1.0))
    p = _merge_params(params)
    if t <= 0.0:
        return np.clip(a, 0, 1)
    c = 1.0 + (p['contrast'] - 1.0) * t
    hi = p['highlights'] * t
    sh = p['shadows'] * t
    sat = 1.0 + (p['saturation'] - 1.0) * t

    x = _prelinear(a, p, t)
    # 3) 黑点（auto 按本图定，切掉暗部底噪；白点保持 1）
    black = p['black'] * t
    if p.get('black_auto'):
        b = black_auto_value if black_auto_value is not None else auto_black(x)
        black = max(black, b * t)
    if black > 0:
        x = np.maximum(x - black, 0.0) / np.float32(max(1.0 - black, 1e-6))
    # 4) 对比：绕 0.18 的幂曲线
    if c != 1.0:
        x = np.power(np.maximum(x, 0.0), c) * np.float32(0.18 ** (1.0 - c))
    # 5) 高光肩
    if hi > 0:
        over = x > HIGHLIGHT_KNEE
        if over.any():
            d = x[over] - HIGHLIGHT_KNEE
            x[over] = HIGHLIGHT_KNEE + hi * d / (d + HIGHLIGHT_Q)
    x = np.clip(x, 0.0, 1.0)
    # 6) 阴影提亮（越暗提得越多）
    if sh > 0:
        x = x + sh * (1.0 - x) ** 2
    midtones = p['midtones'] * t
    if midtones:
        x = x + midtones * x * (1.0 - x)
    # 6b) 白色色阶 / 黑色色阶（与阴影同一套"掩膜 + 缩放"手法；安卓顺序里
    # whites/blacks 排在高光、阴影之后，这里同样放在阴影/中间调之后）
    whites = p['whites'] * t
    if whites:
        x = np.clip(x * (1.0 + WHITE_GAIN * whites * x * x), 0.0, 1.0)
    blacks = p['blacks'] * t
    if blacks:
        x = np.clip(x + BLACK_LIFT * blacks * (1.0 - x) ** 2, 0.0, 1.0)
    # 7) 门控饱和：低色度区不动（肤色/灰面不泛色）
    vibrance = p['vibrance'] * t
    if sat != 1.0 or vibrance:
        y = x @ LUM
        mx = x.max(axis=2)
        mn = x.min(axis=2)
        # 降至零饱和度时也要去掉近灰区域的残色，避免黑白预设的暗部偏色。
        weight = 1.0 if p['saturation'] == 0 else _smoothstep((mx - mn) / CHROMA_GATE)
        k = 1.0 + (sat - 1.0) * weight
        if vibrance:
            relative_chroma = (mx - mn) / np.maximum(mx, 1e-6)
            k += vibrance * (1.0 - _smoothstep(relative_chroma))
        x = y[..., None] + np.asarray(k, dtype=np.float32)[..., None] * (x - y[..., None])
    srgb = linear_to_srgb(x).astype(np.float32)
    # 8) 亮度：编码后在显示域整体增减（安卓 brightness 的 0.42/255 偏移）
    brightness = p['brightness'] * t
    if brightness:
        srgb = np.clip(srgb + brightness * BRIGHTNESS_GAIN, 0.0, 1.0)
    return tone_curves.apply(_mix_colors(srgb, p, t), p.get('curves'), t)


# ---------- 八色带分颜色（sRGB 8 位域） ----------
#
# 引擎逐位对齐安卓 HslMixer（公式与舍入顺序定稿见
# devdocs/2026-12-02_安卓0.8.0调色交接.md「颜色混合：定稿的算法」，
# 测试向量在 tests/test_color_grade.py 逐位断言）。色相权重是相邻色带中心
# 之间的五次 smoothstep 插值，无缝也不叠加。空间选择：留在 sRGB 域直做，
# 不做线性往返——管线走到分颜色这一步时像素已经编码回 sRGB（grade_array
# 末尾 linear_to_srgb 之后），按引擎定义在 8 位网格量化输出即可；若在线性
# 域重写，色相门限、低色度保护、明度限幅这些手工标定的常数要整套重推，还
# 会和安卓端观感脱钩。照片源（JPEG / RAW 预览）本来就是 8 位像素，量化不
# 损失精度。

HSL_LUT_N = 1024
HSL_BAND_CENTERS = np.array([band[2] for band in COLOR_BANDS], np.float64)


def _hsl_sstep(t):
    """五次 smoothstep（quintic），安卓 HslMixer.sstep 的直译"""
    t = np.clip(t, np.float32(0.0), np.float32(1.0))
    return t * t * t * (t * (np.float32(6.0) * t - np.float32(15.0)) + np.float32(10.0))


def _hsl_lut(sliders):
    """滑杆 (8,3) -> (sinθ, cosθ, xs, dy) 四张 1024 项色相查找表。

    建表 float64、存储 float32，对齐安卓 HslMixer 构造函数（Java 的 double
    计算、float 存储）：每项取色相中点，落在相邻两个色带中心之间时按五次
    smoothstep 权重混两带的滑杆，θ = 0.30° × 色相混合量（±100 ≈ ±30°）。
    """
    hue = (np.arange(HSL_LUT_N) + 0.5) * 360.0 / HSL_LUT_N
    band = np.searchsorted(HSL_BAND_CENTERS, hue, side='right') - 1
    nxt = (band + 1) % len(HSL_BAND_CENTERS)
    end = np.where(nxt == 0, 360.0, HSL_BAND_CENTERS[nxt])
    t = (hue - HSL_BAND_CENTERS[band]) / (end - HSL_BAND_CENTERS[band])
    w = t * t * t * (t * (6.0 * t - 15.0) + 10.0)
    mix = (1.0 - w)[:, None] * sliders[band] + w[:, None] * sliders[nxt]
    theta = (0.30 * mix[:, 0]) / 180.0 * np.pi   # Math.toRadians 的运算顺序
    return (np.sin(theta).astype(np.float32), np.cos(theta).astype(np.float32),
            (mix[:, 1] / 100.0).astype(np.float32),
            (0.45 * mix[:, 2] / 100.0).astype(np.float32))


def hsl_mix8(rgb255, sliders):
    """八色带逐像素混合，纯函数（8 位 sRGB 域）。

    rgb255：(H,W,3) 0..255 的 float32 或 uint8；sliders：(8,3) 的
    −100..100（色相、饱和度、明度，色带顺序即 COLOR_BANDS：红橙黄绿浅绿
    蓝紫洋红）。返回 float32 0..255：非灰像素量化到 0..255 整数
    （floor(v×255+.5)），纯灰像素（max==min）与滑杆全 0 原样返回。

    逐位移植注意（NumPy 原型 → Java → 这里）：r、g、b、max、min 保持
    0..255 的浮点参与色相和色度除法，先除 255 再相减舍入顺序不同、个别像
    素会差 1；逐像素全 float32，除 LUT 的索引插值外不做 float64 混算；
    饱和度 −100 在满保护区精确变灰；明度走 d/√(1+(d/hr)²) 软限幅，到不了
    纯黑纯白；出界保持亮度和色相角、只把色度按 lam 比例压回，不逐通道截断。
    """
    sliders = np.asarray(sliders, np.float32).reshape(8, 3)
    rgb = np.asarray(rgb255, np.float32)
    if not sliders.any():
        return rgb
    lut_sin, lut_cos, lut_xs, lut_dy = _hsl_lut(sliders)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    out = rgb.copy()
    mx = np.maximum(r, np.maximum(g, b))
    mn = np.minimum(r, np.minimum(g, b))
    span = mx - mn
    gray = span <= 0                       # 纯灰像素原样返回
    safe = np.where(gray, np.float32(1.0), span)
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        # 色相由 max/min 直接算，不用三角函数；max==r 优先（对齐 Java 三目）
        is_r = mx == r
        is_g = ~is_r & (mx == g)
        hue = np.where(is_r, np.float32(60.0) * (g - b) / safe,
                       np.where(is_g, np.float32(60.0) * (np.float32(2.0) + (b - r) / safe),
                                np.float32(60.0) * (np.float32(4.0) + (r - g) / safe)))
        del mx, mn, is_r, is_g
        hue = np.where(hue < 0, hue + np.float32(360.0), hue)
        k = hue * (np.float32(HSL_LUT_N) / np.float32(360.0))
        del hue
        ik = k.astype(np.int32)            # k ≥ 0，截断即 floor
        i0 = ik % HSL_LUT_N
        i1 = (i0 + 1) % HSL_LUT_N
        t = k - ik.astype(np.float32)
        del k, ik
        sin_t = lut_sin[i0] + t * (lut_sin[i1] - lut_sin[i0])
        cos_t = lut_cos[i0] + t * (lut_cos[i1] - lut_cos[i0])
        x_s = lut_xs[i0] + t * (lut_xs[i1] - lut_xs[i0])
        d_y = lut_dy[i0] + t * (lut_dy[i1] - lut_dy[i0])
        del i0, i1, t

        y = (np.float32(77.0) * r + np.float32(150.0) * g + np.float32(29.0) * b) \
            / np.float32(256.0 * 255.0)
        cb = (b / np.float32(255.0) - y) / np.float32(1.772)
        cr = (r / np.float32(255.0) - y) / np.float32(1.402)
        del r, g, b

        # 三档低色度保护（c 从 lo 到 hi 用五次 smoothstep 升到 1）
        c = span / np.float32(255.0)
        del span, safe
        p_h = _hsl_sstep((c - np.float32(0.012)) / np.float32(0.098))
        p_s = _hsl_sstep((c - np.float32(0.008)) / np.float32(0.072))
        p_l = _hsl_sstep((c - np.float32(0.008)) / np.float32(0.090))

        # 色相：旋转 (cb, cr)，再按保护比例拉回
        cb_r = cos_t * cb - sin_t * cr
        cr_r = sin_t * cb + cos_t * cr
        del cos_t, sin_t
        cb = cb + p_h * (cb_r - cb)
        cr = cr + p_h * (cr_r - cr)
        del cb_r, cr_r, p_h

        # 饱和度：低色度再叠一段增益，+100 最多 2.6 倍
        low = np.maximum(np.float32(0.0), np.float32(1.0) - c / np.float32(0.30))
        gain = np.where(x_s > 0,
                        np.float32(1.0) + x_s * p_s * (np.float32(1.0) + np.float32(0.60) * low * low),
                        np.float32(1.0) + x_s * p_s)
        del low, x_s, p_s, c
        cb = cb * gain
        cr = cr * gain
        del gain

        # 明度：软限幅，全程单调、到不了纯黑纯白
        d = d_y * p_l
        del d_y, p_l
        hr = np.where(d > 0, (np.float32(1.0) - y) * np.float32(0.85), y * np.float32(0.85))
        ratio = d / hr
        del hr
        y = y + d / np.sqrt(np.float32(1.0) + ratio * ratio)
        del d, ratio

        # 回到 RGB（g 由亮度恒等式反解）
        r2 = y + np.float32(1.402) * cr
        b2 = y + np.float32(1.772) * cb
        g2 = (np.float32(256.0) * y - np.float32(77.0) * r2 - np.float32(29.0) * b2) / np.float32(150.0)
        del cb, cr

        # 出界时保持亮度和色相角，只把色度按 lam 压回
        m = np.minimum(r2, np.minimum(g2, b2))
        big = np.maximum(r2, np.maximum(g2, b2))
        lam = np.float32(1.0)
        lam = np.where(m < 0, np.minimum(lam, y / np.maximum(y - m, np.float32(1e-12))), lam)
        lam = np.where(big > 1, np.minimum(lam, (np.float32(1.0) - y) / np.maximum(big - y, np.float32(1e-12))), lam)
        del m, big
        r2 = y + lam * (r2 - y)
        g2 = y + lam * (g2 - y)
        b2 = y + lam * (b2 - y)
        del y, lam

        out[..., 0] = np.where(gray, out[..., 0],
                               np.clip(np.floor(r2 * np.float32(255.0) + np.float32(0.5)), 0.0, 255.0))
        out[..., 1] = np.where(gray, out[..., 1],
                               np.clip(np.floor(g2 * np.float32(255.0) + np.float32(0.5)), 0.0, 255.0))
        out[..., 2] = np.where(gray, out[..., 2],
                               np.clip(np.floor(b2 * np.float32(255.0) + np.float32(0.5)), 0.0, 255.0))
    return out


def _mix_colors(srgb, p, strength):
    """把 −1..1 的分颜色参数折算成 −100..100 滑杆，交给八色带引擎"""
    sliders = np.array([[float(np.clip(p[f'{band}_{axis}'], -1, 1)) * strength * 100.0
                         for axis, _ in COLOR_AXES]
                        for band, _, _, _ in COLOR_BANDS], np.float32)
    if not sliders.any():
        return srgb
    return hsl_mix8(srgb * np.float32(255.0), sliders) / np.float32(255.0)


def apply_grade(image, params, strength=1.0, band_rows=256):
    """PIL Image（RGB）-> 调色后的 PIL Image；强度 0 / params 恒等时原样返回

    大图分批（默认每 256 行，band_rows 可调）处理：整图一次性做线性化会为
    45MP 照片开出 3~4GB 的浮点临时数组（实测峰值 3.8GB / 8 秒）。调色是
    逐像素运算，分块结果与整图一致；"自动黑点"在 1/8 缩略图上算一次再复用。
    """
    if strength <= 0 or not params:
        return image
    return grade_rgb_to_image(np.asarray(image.convert('RGB'), np.uint8), params, strength, band_rows)


def grade_rgb_to_image(arr, params, strength=1.0, band_rows=256):
    """分块调色并量化，RAW 显影生成的 16 位 RGB 在此转换为 8 位。"""
    from PIL import Image

    t = float(np.clip(strength, 0.0, 1.0))
    p = _merge_params(params)
    h, w = arr.shape[:2]
    if h <= band_rows and w * h <= 4_000_000:
        out = grade_array(arr, p, t)
        return Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8), 'RGB')
    # 自动黑点：1/8 缩略图上算（BOX 平均，统计量与整图一致）
    black_auto = None
    if p.get('black_auto') and t > 0:
        s = arr[::8, ::8].astype(np.float32) / np.iinfo(arr.dtype).max
        black_auto = auto_black(_prelinear(s, p, t))
    out = np.empty((h, w, 3), np.uint8)
    for y0 in range(0, h, band_rows):
        band = arr[y0:y0 + band_rows]
        g = grade_array(band, p, t, black_auto_value=black_auto)
        out[y0:y0 + band_rows] = (np.clip(g, 0, 1) * 255 + 0.5).astype(np.uint8)
    return Image.fromarray(out, 'RGB')


# ---------- 模板读写 ----------

def _clean_name(name):
    return str(name).replace(']', '').replace('[', '').replace('\n', ' ').strip()


def parse_template_section(items):
    """configparser 段 items -> params dict（缺键取恒等，值 clamp，'auto' 支持）

    旧三色带的 ini 键（橙红*、绿叶*、蓝天*）按 OLD_BAND_KEYS 改写为新的
    橙/绿/蓝色带键，数值沿用。
    """
    fixed = []
    for key, value in items:
        for old, new in OLD_BAND_KEYS.items():
            if key.startswith(old):
                key = new + key[len(old):]
                break
        fixed.append((key, value))
    p = dict(IDENTITY, black_auto=False)
    curves = tone_curves.decode(dict(fixed).get('曲线'))
    if curves != tone_curves.EMPTY:
        p['curves'] = curves
    for key, name, ident, lo, hi in PARAM_DEFS:
        vals = [v for k, v in fixed if k == key]
        if not vals:
            continue
        raw = str(vals[-1]).strip()
        if name == 'black' and raw.lower() == 'auto':
            p['black_auto'] = True
            p['black'] = 0.0
            continue
        try:
            p[name] = float(np.clip(float(raw), lo, hi))
        except (TypeError, ValueError):
            p[name] = ident
    return p


def load_templates(ini_config):
    """内置 + ini 里的 [调色模板:*]（用户段覆盖同名内置）"""
    out = {k: dict(v) for k, v in BUILTIN_TEMPLATES.items()}
    for sec in ini_config.sections():
        if not sec.startswith(SECTION_PREFIX):
            continue
        name = _clean_name(sec[len(SECTION_PREFIX):])
        if not name:
            continue
        out[name] = parse_template_section(ini_config.items(sec))
    return out


def template_names(templates):
    """下拉框顺序：原图在最前，其余按名字排（以 _ 开头的是内部临时模板，不显示）"""
    rest = sorted(k for k in templates if k != OFF_TEMPLATE and not k.startswith('_'))
    return [OFF_TEMPLATE] + rest


def _user_ini_path(base_dir):
    return Path(base_dir) / '用户设置.ini'


def _write_user_sections(base_dir, mutate):
    """读 用户设置.ini -> mutate(cp) -> 写回（保留文件头注释）"""
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    path = _user_ini_path(base_dir)
    if path.exists():
        cp.read(path, encoding='utf-8')
    mutate(cp)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('# ==========================================\n')
        f.write('# 个人设置（由程序设置窗口自动生成，无需手动编辑）\n')
        f.write('# 此文件不会被程序更新覆盖，请放心使用\n')
        f.write('# ==========================================\n')
        cp.write(f)
    return True


def save_template(base_dir, name, params):
    """把参数写成 [调色模板:名字]（同名覆盖）到 用户设置.ini"""
    name = _clean_name(name)
    if not name:
        raise ValueError('模板名不能为空')
    if name == OFF_TEMPLATE:
        raise ValueError('「原图」是保留名，换一个名字')
    p = _merge_params(params)
    black = 'auto' if params.get('black_auto') else p['black']

    def mutate(cp):
        sec = SECTION_PREFIX + name
        if not cp.has_section(sec):
            cp.add_section(sec)
        for key, field, _, _, _ in PARAM_DEFS:
            if field != 'black':
                cp.set(sec, key, f'{p[field]:.4f}')
        cp.set(sec, '黑点', 'auto' if black == 'auto' else f"{float(black):.4f}")
        if p.get('curves', tone_curves.EMPTY) != tone_curves.EMPTY:
            cp.set(sec, '曲线', tone_curves.encode(p['curves']))
        else:
            cp.remove_option(sec, '曲线')
    return _write_user_sections(base_dir, mutate)


def delete_template(base_dir, name):
    name = _clean_name(name)
    if not name or name == OFF_TEMPLATE:
        return False

    def mutate(cp):
        sec = SECTION_PREFIX + name
        if cp.has_section(sec):
            cp.remove_section(sec)
    _write_user_sections(base_dir, mutate)
    return True


def is_builtin(name):
    return _clean_name(name) in BUILTIN_TEMPLATES
