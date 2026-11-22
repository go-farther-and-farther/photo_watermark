# -*- coding: utf-8 -*-
"""内置融合档位，只控制计算步骤，不修改输出尺寸、无损格式或基础防护。"""
PROFILE_NAMES = ('性能', '均衡', '质量')
PROFILE_HINTS = {
    '性能': '最多8张；先快速看效果，电脑还要做其他事时可选。',
    '均衡': '最多16张；兼顾时间和效果，日常建议从这里开始。',
    '质量': '最多24张；适合静态细节，耗时和内存更多，不保证一定更清楚。',
}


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
