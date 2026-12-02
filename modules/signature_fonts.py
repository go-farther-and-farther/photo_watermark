# -*- coding: utf-8 -*-
"""签名字体（纯逻辑部分，不依赖 tkinter / photo_watermark）

电脑版「签名字体」功能的后端：
- 内置字体登记表（assets/fonts/ 下的 TTF，有序，key 存进 ini）
- resolve：把 key（+可选自定义路径）解析成字体文件路径，失败时返回可展示的原因
- load：带 LRU 缓存地加载 PIL 字体，文件损坏抛 SignatureFontError
- has_glyph：判断字体有没有某个字的字形（PIL 没有直接 API，用与 .notdef 的位图对比）
- draw_text_with_fallback / measure_text_with_fallback：签名混排兜底绘制与量宽，
  保证居中、右对齐时量出来的宽度和实际画出来的墨迹一致

字体文件查找顺序与 photo_watermark.resource_path 一致：
先 exe（或源码根目录）旁的 assets/fonts/（用户可自行替换），
打包 exe 时再看 PyInstaller 解压目录（sys._MEIPASS）里内嵌的资源。
"""
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont


class SignatureFontError(Exception):
    """字体文件损坏/无法加载时抛出，调用方可据此回退到全局字体。"""


# 一款内置签名字体的登记项。
# key：稳定英文键，存进 ini，不要改动；label：界面展示的中文名；
# filename：assets/fonts/ 下的文件名；note：备注（界面提示/排查用）。
@dataclass(frozen=True)
class SignatureFont:
    key: str
    label: str
    filename: str   # None 表示无独立文件（default 项）
    note: str = ''


# 「跟随全局字体」：沿用 config.FONT_PATH（get_font 的选择），不单独挑字体文件
DEFAULT_KEY = 'default'

# 内置字体登记表（顺序即界面下拉顺序，固定不要重排）；默认项「跟随全局字体」排在最前
SIGNATURE_FONTS = (
    SignatureFont(DEFAULT_KEY, '跟随全局字体', None,
                   '沿用全局字体路径（config 的 FONT_PATH）'),
    SignatureFont('montserrat', 'Montserrat 斜体', 'Montserrat-Italic.ttf',
                   '无衬线斜体，风格接近相机品牌字样'),
    SignatureFont('playfair', 'Playfair 斜体', 'PlayfairDisplay-Italic.ttf',
                   '衬线斜体，优雅印刷风'),
    SignatureFont('mashanzheng', '马善政楷书', 'MaShanZheng-Regular.ttf',
                   '手写楷书，中英文混排可用'),
    SignatureFont('longcang', '龙藏手写', 'LongCang-Regular.ttf',
                   '硬笔手写风，中英文混排可用'),
    SignatureFont('smileysans', '得意黑', 'SmileySans-Oblique.ttf',
                   '现代黑体斜切，中英文混排可用'),
    SignatureFont('zcool_kuaile', '站酷快乐体', 'ZCOOLKuaiLe-Regular.ttf',
                   '圆润活泼，中英文混排可用'),
    SignatureFont('lxgw_wenkai', '文楷 GB2312', 'PWWenKai-GB2312.ttf',
                   '霞鹜文楷的 GB2312 子集（原字体有保留字体名，裁剪版已改名），'
                   '开源楷体，中英文混排可用'),
    SignatureFont('noto_serif_sc', '思源宋体', 'NotoSerifSC-Regular-GB2312.ttf',
                   '正式印刷宋体，中英文混排可用'),
)

# key → 登记项
_FONT_BY_KEY = {f.key: f for f in SIGNATURE_FONTS}


def find(key):
    """按 key 查登记项；未知 key 返回 None。"""
    if not key:
        return None
    return _FONT_BY_KEY.get(str(key))


def font_choices():
    """界面下拉用的选项 [(key, 展示标签), ...]。

    「跟随全局字体」是默认值，放第一项；其余按登记表顺序。
    """
    entries = sorted(SIGNATURE_FONTS,
                     key=lambda f: 0 if f.key == DEFAULT_KEY else 1)
    return [(f.key, f.label) for f in entries]


def label_of(key):
    """key 的展示标签；未知 key 返回 None。"""
    entry = find(key)
    return entry.label if entry else None


# ========== 文件路径解析 ==========

def _base_dir() -> Path:
    """程序所在目录：exe 取 exe 旁，源码运行取仓库根（本文件在 modules/ 下）。"""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _font_file_candidates(filename):
    """一款内置字体的候选路径（与 photo_watermark.resource_path 同一优先级）。
    测试通过 monkeypatch 本函数来模拟内置文件缺失。"""
    candidates = [_base_dir() / 'assets' / 'fonts' / filename]
    if getattr(sys, 'frozen', False):
        bundled = Path(getattr(sys, '_MEIPASS', '')) / 'assets' / 'fonts' / filename
        candidates.append(bundled)
    return candidates


def _custom_path(custom_path):
    """自定义路径规范化：相对路径按程序目录展开（与 get_art_font 的处理一致）。"""
    p = Path(custom_path)
    if not p.is_absolute():
        p = _base_dir() / p
    return p


def resolve(key, custom_path=None):
    """把「签名字体」选择解析成字体文件路径。

    返回 (字体文件路径或 None, 实际使用的标签)。
    - key 是 default / 未知 / 为空 → (None, 标签或原因)：调用方沿用全局字体；
    - custom_path 非空且文件存在 → 用它（仅对已登记的内置字体生效）；
      否则落回内置文件；
    - 内置文件缺失 → (None, 可展示的原因)，不抛异常。
    路径为 None 时第二项是给用户看的原因说明。
    """
    entry = find(key)
    if entry is None:
        return None, f'未知字体「{key}」，已用全局字体'
    if entry.key == DEFAULT_KEY or not entry.filename:
        return None, entry.label

    if custom_path:
        p = _custom_path(custom_path)
        if p.is_file():
            return str(p), entry.label
        # 自定义路径无效时落回内置文件，不直接报错

    for cand in _font_file_candidates(entry.filename):
        if cand.is_file():
            return str(cand), entry.label
    return None, f'内置字体文件缺失：{entry.filename}（{entry.label}），已用全局字体'


# ========== 字体加载 ==========

@lru_cache(maxsize=32)
def _load_cached(path, size):
    try:
        return ImageFont.truetype(path, int(size))
    except (IOError, OSError, ValueError) as e:
        raise SignatureFontError(f'字体文件无法加载：{path}（{e}）') from e


def load(path, size):
    """加载 PIL 字体，带 LRU 缓存（同一 path+size 返回同一对象）。

    文件不存在或损坏时抛 SignatureFontError，调用方可回退全局字体。
    注意：缓存的字体对象是共享的，不要在上面做 set_variation 等修改。
    """
    if not path:
        raise SignatureFontError('未提供字体路径')
    if not Path(path).is_file():
        raise SignatureFontError(f'字体文件不存在：{path}')
    return _load_cached(str(path), int(size))


# ========== 字形检测 ==========

# 保证不被任何正常字体 cmap 收录的非字符，FreeType 会渲染成 .notdef
_NOTDEF_CHAR = chr(0xFFFE)

# 字形判断结果缓存：字体对象可复用（load 有缓存），按 (路径, 字号, 字) 记
_glyph_cache = {}
_GLYPH_CACHE_MAX = 8192


def _glyph_bitmap(font, ch):
    """把一个字符渲染成 L 模式位图（用于和 .notdef 对比）。"""
    canvas = int(getattr(font, 'size', 48) * 2.2) + 16
    margin = canvas // 6
    img = Image.new('L', (canvas, canvas), 0)
    ImageDraw.Draw(img).text((margin, margin), ch, font=font, fill=255)
    return img


def has_glyph(font, ch):
    """判断字体里有没有 ch 这个字的字形。

    PIL 没有直接 API：把 ch 渲染出来和 .notdef（未知字符）的位图对比，
    完全一样就说明字体没有这个字（缺字时 FreeType 画的就是 .notdef）。
    空白字符一律按有字形处理（画出来本来就是空白）。
    """
    if not ch:
        return False
    if ch.isspace():
        return True
    path = getattr(font, 'path', None) or id(font)
    cache_key = (path, getattr(font, 'size', 0), ch)
    hit = _glyph_cache.get(cache_key)
    if hit is not None:
        return hit
    try:
        same = not ImageChops.difference(
            _glyph_bitmap(font, ch),
            _glyph_bitmap(font, _NOTDEF_CHAR),
        ).getbbox()
    except (OSError, ValueError):
        # 位图对比失败时按「有字形」处理，避免误把整段签名落到兜底字体
        return True
    result = not same
    if len(_glyph_cache) >= _GLYPH_CACHE_MAX:
        _glyph_cache.clear()
    _glyph_cache[cache_key] = result
    return result


# ========== 兜底绘制与量宽 ==========

def _split_runs(text, font, fallback_font):
    """把文本按「主字体能不能画出」切成连续段：[(文字, 画该段的字体), ...]。"""
    runs = []
    for ch in text:
        f = font
        if fallback_font is not None and not has_glyph(font, ch):
            f = fallback_font
        if runs and runs[-1][1] is f:
            runs[-1][0] += ch
        else:
            runs.append([ch, f])
    return [(t, f) for t, f in runs]


def _advance(font, text):
    """段的推进宽度，取整保证量宽和绘制逐像素一致（误差 <1px 无感知）。"""
    return int(round(font.getlength(text)))


def _merge_bbox(bbox, other):
    if other is None:
        return bbox
    if bbox is None:
        return other
    return (min(bbox[0], other[0]), min(bbox[1], other[1]),
            max(bbox[2], other[2]), max(bbox[3], other[3]))


def _ink_bbox(text, font, cursor):
    """text 用 font 从横向位置 cursor 起绘制的墨迹框（相对整体，绝对坐标）。"""
    b = font.getbbox(text)
    if not b:
        return None
    return (cursor + b[0], b[1], cursor + b[2], b[3])


def measure_text_with_fallback(text, font, fallback_font):
    """返回混排文本绘制后的墨迹总宽度（右对齐/居中用它，和绘制严格一致）。

    与现有代码的 draw.textbbox((0,0), text, font) 宽度同口径：
    全部字符都能画时结果完全相同；混排时是各段墨迹框的并集宽度。
    """
    if not text:
        return 0
    if fallback_font is None:
        runs = [(text, font)]
    else:
        runs = _split_runs(text, font, fallback_font)
    cursor = 0
    left = right = None
    for t, f in runs:
        bbox = _ink_bbox(t, f, cursor)
        if bbox is not None:
            left = bbox[0] if left is None else min(left, bbox[0])
            right = bbox[2] if right is None else max(right, bbox[2])
        cursor += _advance(f, t)
    if left is None:
        return 0
    return int(right - left)


def expand_runs(text, font, fallback_font):
    """一段文字实际要画的段 [(文字, 字体), ...]：没有兜底字体就是整段一段。"""
    return [(text, font)] if fallback_font is None else _split_runs(text, font, fallback_font)


def measure_runs(runs):
    """runs 排成一行、绘制点在原点时的墨迹框 (x0, y0, x1, y1)，与 draw_runs 同一口径。

    纵向按 'a'（左上）锚点量；空行返回 (0, 0, 0, 0)。调用方拿它算右对齐/居中
    的起点，再交给 draw_runs 画，量出来的宽度和画出来的墨迹一致。
    """
    bbox = None
    cursor = 0
    for text, font in runs:
        if text:
            bbox = _merge_bbox(bbox, _ink_bbox(text, font, cursor))
        cursor += _advance(font, text)
    return bbox or (0, 0, 0, 0)


def draw_runs(draw, xy, runs, fill, anchor='la'):
    """把 [(文字, 字体), ...] 从左到右排成一行，逐段左对齐拼接。

    水平锚点 'l'/'m'/'r' 对整行生效（按各段推进宽度之和换算起点），纵向
    锚点原样传给每一段。返回整行墨迹框（和 draw.textbbox 同口径），全空返回 None。
    阴影由调用方换 fill 再画一遍（先阴影后正文）即可，这里不代劳。
    """
    runs = [(text, font) for text, font in runs if text]
    if not runs:
        return None
    x, y = xy
    horiz, vert = anchor[0], anchor[1:]
    if horiz == 'm':
        x -= sum(_advance(font, text) for text, font in runs) / 2
    elif horiz == 'r':
        x -= sum(_advance(font, text) for text, font in runs)
    # 'l'/'s'（基线）起点即 xy

    bbox = None
    cursor = x
    for text, font in runs:
        seg_anchor = 'l' + vert  # 段内一律从光标处向右排
        draw.text((cursor, y), text, fill=fill, font=font, anchor=seg_anchor)
        bbox = _merge_bbox(bbox, draw.textbbox((cursor, y), text, font=font, anchor=seg_anchor))
        cursor += _advance(font, text)
    return bbox


def draw_text_with_fallback(draw, xy, text, font, fallback_font, fill, anchor='la'):
    """逐段选能画出该字的字体来绘制一行文字，缺字部分落到 fallback_font。

    返回实际墨迹框 (x0, y0, x1, y1)（和 draw.textbbox 同口径），text 为空返回 None。
    水平锚点 'l'/'m'/'r' 对整行生效（按各段推进宽度之和换算起点），
    纵向锚点原样传给每一段；常见调用都是默认 'la'。
    阴影由调用方用同一函数再画一遍（先阴影后正文）即可，这里不代劳。
    """
    if not text:
        return None
    runs = expand_runs(text, font, fallback_font)
    if len(runs) == 1:
        # 单段走 PIL 原生路径，锚点/字距行为与整段绘制完全一致
        run_text, run_font = runs[0]
        draw.text(xy, run_text, fill=fill, font=run_font, anchor=anchor)
        return draw.textbbox(xy, run_text, font=run_font, anchor=anchor)
    return draw_runs(draw, xy, runs, fill, anchor)
