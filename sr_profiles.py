# -*- coding: utf-8 -*-
"""内置融合档位，只控制计算步骤，不修改输出尺寸、无损格式或基础防护。"""
PROFILE_NAMES = ('性能', '均衡', '质量')
PROFILE_HINTS = {
    '性能': '最多8帧；快速全局对齐，不做局部校正和JPG反卷积。适合先看效果。',
    '均衡': '最多16帧；全局精修和JPG锐化。日常手持连拍建议从这里开始。',
    '质量': '最多24帧；增加局部校正。适合静态细节和视差，耗时、内存更多。',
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
