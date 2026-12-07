# -*- coding: utf-8 -*-
"""内置合成模式与计算档位定义。"""
PROFILE_NAMES = ('性能', '均衡', '质量')
PROFILE_HINTS = {
    '性能': '最多8张；先快速看效果，电脑还要做其他事时可选。',
    '均衡': '最多16张；兼顾时间和效果，日常建议从这里开始。',
    '质量': '最多24张；适合静态细节，耗时和内存更多，不保证一定更清楚。',
}

# 新版合成模式：对应“自动选档 / 1x 净彩（4/8张摇摇乐定位）/ 1.5x 折中 / 2x 满血（16张摇摇乐定位）”
SYNTH_MODES = ('auto', '1x', '1.5x', '2x')
MODE_DISPLAY_NAMES = ('自动推荐', '1x 原像素净彩', '1.5x 折中超分', '2x 满血超分')
MODE_DISPLAY_TO_KEY = {
    '自动推荐': 'auto',
    '自动推荐（默认）': 'auto',
    'auto': 'auto',
    '1x 原像素净彩': '1x',
    '1x': '1x',
    '1.0': '1x',
    '1.5x 折中超分': '1.5x',
    '1.5x': '1.5x',
    '1.5': '1.5x',
    '2x 满血超分': '2x',
    '2x': '2x',
    '2.0': '2x',
}
MODE_KEY_TO_DISPLAY = {
    'auto': '自动推荐',
    '1x': '1x 原像素净彩',
    '1.5x': '1.5x 折中超分',
    '2x': '2x 满血超分',
}
MODE_HINTS = {
    'auto': '按每组可用帧数和手抖分布自动选 1x 净彩、1.5x 或 2x 超分（省心推荐）。',
    '1x': '保持原像素尺寸直接融合（如 Z7 为 4575 万），消除伪色摩尔纹并显著降噪，速度快、体积小。',
    '1.5x': '直接在 1.5 倍网格重建（像素量 2.25 倍），兼顾细节提升与 DNG 母版体积。',
    '2x': '在 2 倍网格重建（像素量 4 倍），适合 10 张以上且亚像素分布均匀的静态手持连拍。',
}


def normalize_mode(mode) -> str:
    """将界面显示文本或简写统一映射为 ('auto', '1x', '1.5x', '2x')。"""
    key = MODE_DISPLAY_TO_KEY.get(str(mode).strip())
    if key is None:
        raise ValueError('合成模式请选择自动推荐、1x、1.5x 或 2x')
    return key


def mode_kwargs(mode, recommended_scale=None):
    """返回指定合成模式对应的目标倍率与默认帧数上限。"""
    key = normalize_mode(mode)
    if key == 'auto':
        rs = float(recommended_scale) if recommended_scale is not None else 2.0
        if rs <= 1.05:
            key = '1x'
        elif rs <= 1.65:
            key = '1.5x'
        else:
            key = '2x'
    table = {
        '1x': dict(scale=1.0, max_frames=12),
        '1.5x': dict(scale=1.5, max_frames=14),
        '2x': dict(scale=2.0, max_frames=16),
    }
    return dict(table[key])


def profile_kwargs(name):
    """返回独立配置，允许调用者在高级设置覆盖帧数等参数。"""
    aliases = {'performance': '性能', 'balanced': '均衡', 'quality': '质量'}
    name = aliases.get(name, name)
    if name not in PROFILE_NAMES:
        raise ValueError('处理档位请选择性能、均衡或质量')
    return dict(max_frames={'性能': 8, '均衡': 16, '质量': 24}[name],
                use_homography=name != '性能', use_local_align=name == '质量',
                use_noise_weight=True, rl_sharpen=name != '性能',
                use_deghost=True, blur_gate=True, sharp_gate=True)
