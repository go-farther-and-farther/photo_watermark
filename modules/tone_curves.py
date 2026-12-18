"""与安卓 ToneCurves 相同的四通道控制点、模板格式与分段线性查表。"""
from functools import lru_cache

import numpy as np

LINE = ((0, 0), (255, 255))
EMPTY = (LINE,) * 4
MAX_POINTS = 16


def _validated(points):
    if not 2 <= len(points) <= MAX_POINTS or points[0][0] != 0 or points[-1][0] != 255:
        return LINE
    previous = -1
    for x, y in points:
        if type(x) is not int or type(y) is not int or x <= previous or not 0 <= y <= 255:
            return LINE
        previous = x
    return points


def decode(text):
    """单通道损坏时仅恢复该通道，保留其他通道的调整。"""
    if not isinstance(text, str) or len(text) > 515 or text.count('|') != 3:
        return EMPTY
    channels = []
    for value in text.split('|'):
        try:
            points = tuple(tuple(map(int, pair.split(','))) for pair in value.split(';')) if value else LINE
            channels.append(_validated(points))
        except ValueError:
            channels.append(LINE)
    return tuple(channels)


def encode(curves):
    return '|'.join('' if points == LINE else ';'.join(f'{x},{y}' for x, y in points)
                    for points in curves)


def _table(points):
    table = np.empty(256, np.uint8)
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        width = x1 - x0
        offset = np.arange(width + 1)
        table[x0:x1 + 1] = (y0 * (width - offset) + y1 * offset + width // 2) // width
    return table


@lru_cache(maxsize=32)
def _tables(curves):
    master = _table(curves[0])
    return tuple(_table(points)[master].astype(np.float32) / 255 for points in curves[1:])


def apply(srgb, curves, strength):
    """先总曲线再分通道，恒等曲线不量化 RAW 的中间结果。"""
    if not curves or all(x == y for points in curves for x, y in points):
        return srgb
    result = np.empty_like(srgb)
    for ch, table in enumerate(_tables(curves)):
        source = srgb[..., ch]
        adjusted = table[np.clip(source * 255 + .5, 0, 255).astype(np.uint8)]
        result[..., ch] = adjusted if strength == 1 else source + (adjusted - source) * strength
    return result
