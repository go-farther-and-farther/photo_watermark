# -*- coding: utf-8 -*-
"""签名字体模块测试：登记表、resolve 分支、字形检测、兜底绘制/量宽、加载缓存

字体文件用仓库里现成的 assets/fonts/，缺哪个就跳过对应用例（不下载）。
"""
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

import signature_fonts as sf  # noqa: E402

FONTS_DIR = PROJECT_ROOT / 'assets' / 'fonts'
MONT_FILE = FONTS_DIR / 'Montserrat-Italic.ttf'
MA_FILE = FONTS_DIR / 'MaShanZheng-Regular.ttf'

needs_mont = pytest.mark.skipif(not MONT_FILE.is_file(), reason='缺少内置字体 Montserrat-Italic.ttf')
needs_ma = pytest.mark.skipif(not MA_FILE.is_file(), reason='缺少内置字体 MaShanZheng-Regular.ttf')


@needs_ma
def test_art_font_dropdown_loads_selected_font_from_embedded_resources(tmp_path, monkeypatch):
    """内置艺术字体选择可从打包资源加载，程序目录里的同名字体仍然优先。"""
    import photo_watermark as pw

    relative_path = pw.art_font_path('马善政楷书')
    embedded_root = tmp_path / '内嵌'
    external_root = tmp_path / '程序目录'
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(embedded_root), raising=False)
    monkeypatch.setattr(pw, 'get_base_dir', lambda: external_root)
    monkeypatch.setattr(pw, 'ART_FONT_PATH', relative_path)
    monkeypatch.setattr(pw, '_art_font_cache', {})
    embedded = embedded_root / relative_path
    embedded.parent.mkdir(parents=True)
    embedded.write_bytes(MA_FILE.read_bytes())
    assert Path(pw.get_art_font(48).path) == embedded

    external = external_root / relative_path
    external.parent.mkdir(parents=True)
    external.write_bytes(MA_FILE.read_bytes())
    assert Path(pw.get_art_font(48).path) == external


# ========== 登记表 ==========

def test_registry_order_and_keys():
    """登记表顺序固定，key 与标签均不重复，首项是默认的「跟随全局字体」。"""
    expect_keys = [sf.DEFAULT_KEY, 'montserrat', 'playfair', 'mashanzheng', 'longcang',
                   'smileysans', 'zcool_kuaile', 'lxgw_wenkai', 'noto_serif_sc']
    assert [f.key for f in sf.SIGNATURE_FONTS] == expect_keys
    expect_labels = ['跟随全局字体', 'Montserrat 斜体', 'Playfair 斜体', '马善政楷书', '龙藏手写',
                     '得意黑', '站酷快乐体', '文楷 GB2312', '思源宋体']
    assert [f.label for f in sf.SIGNATURE_FONTS] == expect_labels
    keys = [f.key for f in sf.SIGNATURE_FONTS]
    labels = [f.label for f in sf.SIGNATURE_FONTS]
    assert len(set(keys)) == len(keys)
    assert len(set(labels)) == len(labels)
    # 每一项都有备注，default 之外都有文件名
    for f in sf.SIGNATURE_FONTS:
        assert f.note
        assert f.filename or f.key == sf.DEFAULT_KEY
    # 下拉顺序：「跟随全局字体」第一，其余按登记表顺序
    assert sf.font_choices() == [(sf.DEFAULT_KEY, '跟随全局字体')] + [
        (f.key, f.label) for f in sf.SIGNATURE_FONTS if f.key != sf.DEFAULT_KEY]


def test_find_and_label():
    assert sf.find('mashanzheng').label == '马善政楷书'
    assert sf.find('no_such_font') is None
    assert sf.find('') is None
    assert sf.find(None) is None
    assert sf.label_of('longcang') == '龙藏手写'
    assert sf.label_of('nope') is None


# ========== resolve 各分支 ==========

def test_resolve_default_follows_global_font():
    """default 和未知 key 都返回 None（调用方沿用全局字体）。"""
    path, label = sf.resolve(sf.DEFAULT_KEY)
    assert path is None
    assert label == '跟随全局字体'
    # 未知 key：路径为 None，第二项是可读的原因
    path, reason = sf.resolve('no_such_font')
    assert path is None
    assert '未知' in reason


def test_resolve_builtin_file_exists():
    if not MONT_FILE.is_file():
        pytest.skip('缺少内置字体 Montserrat-Italic.ttf')
    path, label = sf.resolve('montserrat')
    assert path == str(MONT_FILE)
    assert label == 'Montserrat 斜体'


def test_resolve_custom_path():
    """自定义路径存在 → 用它；不存在 → 落回内置文件。"""
    if not MONT_FILE.is_file():
        pytest.skip('缺少内置字体 Montserrat-Italic.ttf')
    path, label = sf.resolve('montserrat', custom_path=str(MA_FILE))
    assert path == str(MA_FILE)
    assert label == 'Montserrat 斜体'

    path, label = sf.resolve('montserrat', custom_path=str(FONTS_DIR / '不存在.ttf'))
    assert path == str(MONT_FILE)
    assert label == 'Montserrat 斜体'

    # default 项不受自定义路径影响
    path, label = sf.resolve(sf.DEFAULT_KEY, custom_path=str(MA_FILE))
    assert path is None


def test_resolve_builtin_missing(monkeypatch, tmp_path):
    """内置文件缺失 → (None, 可展示的原因)，不抛异常。"""
    missing = tmp_path / 'MaShanZheng-Regular.ttf'
    monkeypatch.setattr(sf, '_font_file_candidates', lambda name: [missing])
    path, reason = sf.resolve('mashanzheng')
    assert path is None
    assert 'MaShanZheng-Regular.ttf' in reason


def test_resolve_custom_relative_path(tmp_path):
    """相对的自定义路径按程序目录展开。"""
    if not MONT_FILE.is_file():
        pytest.skip('缺少内置字体 Montserrat-Italic.ttf')
    path, _ = sf.resolve('montserrat', custom_path='assets/fonts/Montserrat-Italic.ttf')
    assert path == str(MONT_FILE)


# ========== 字形检测 ==========

@needs_mont
@needs_ma
def test_has_glyph():
    mont = sf.load(str(MONT_FILE), 64)
    ma = sf.load(str(MA_FILE), 64)
    assert sf.has_glyph(mont, '风') is False      # Montserrat 没有中文字形
    assert sf.has_glyph(ma, '风') is True          # 马善政楷书有「风」
    assert sf.has_glyph(ma, 'A') is True           # 以及拉丁字母
    assert sf.has_glyph(mont, 'A') is True
    assert sf.has_glyph(mont, ' ') is True         # 空白按有字形处理
    assert sf.has_glyph(mont, '') is False


@needs_mont
@needs_ma
def test_has_glyph_cache_reuses_result():
    mont = sf.load(str(MONT_FILE), 64)
    assert sf.has_glyph(mont, '风') is False
    assert sf.has_glyph(mont, '风') is False       # 走缓存，结果一致


# ========== 兜底绘制与量宽 ==========

@needs_mont
@needs_ma
def test_mixed_text_falls_back_for_cjk():
    """混排「风景ABC」用 Montserrat 画时中文落到兜底字体上。"""
    mont = sf.load(str(MONT_FILE), 48)
    ma = sf.load(str(MA_FILE), 48)
    img = Image.new('RGB', (400, 120), 'white')
    draw = ImageDraw.Draw(img)
    bbox = sf.draw_text_with_fallback(draw, (10, 30), '风景ABC', mont, ma, 'black')
    assert bbox is not None
    # 墨迹框比只有 ABC 宽，说明中文确实被画出来了
    abc_only = mont.getbbox('ABC')
    assert bbox[2] - bbox[0] > abc_only[2] - abc_only[0]
    # 中文段的墨迹宽度应与兜底字体单独量出的接近（逐段用了兜底字体）
    assert sf.measure_text_with_fallback('风景', mont, ma) > 0
    # 逐段字体验证：「风」「景」分到兜底，「A/B/C」留在主字体
    runs = sf._split_runs('风景ABC', mont, ma)
    assert [t for t, _ in runs] == ['风景', 'ABC']
    assert [f for _, f in runs] == [ma, mont]


@needs_mont
@needs_ma
def test_measure_matches_drawn_ink():
    """量宽和实际绘制的墨迹框一致（含混排与单字体两种情形）。"""
    mont = sf.load(str(MONT_FILE), 48)
    ma = sf.load(str(MA_FILE), 48)
    img = Image.new('RGB', (500, 120), 'white')
    draw = ImageDraw.Draw(img)
    for text in ('风景ABC', 'ABC', '风', '©龙藏 2024'):
        bbox = sf.draw_text_with_fallback(draw, (20, 30), text, mont, ma, 'black')
        width = sf.measure_text_with_fallback(text, mont, ma)
        assert width == bbox[2] - bbox[0], text
    # 单字体（无缺字）时与旧口径 draw.textbbox 的宽度相同
    assert sf.measure_text_with_fallback('ABC', mont, ma) == (
        draw.textbbox((0, 0), 'ABC', font=mont)[2] - draw.textbbox((0, 0), 'ABC', font=mont)[0])
    assert sf.measure_text_with_fallback('', mont, ma) == 0


@needs_mont
@needs_ma
def test_fallback_painted_content_differs_from_primary_only():
    """中文确实用兜底字体画出来了：带兜底与只用主字体的像素不同。"""
    mont = sf.load(str(MONT_FILE), 48)
    ma = sf.load(str(MA_FILE), 48)
    text = '风景'

    with_fb = Image.new('RGB', (300, 120), 'white')
    sf.draw_text_with_fallback(ImageDraw.Draw(with_fb), (10, 30), text, mont, ma, 'black')
    no_fb = Image.new('RGB', (300, 120), 'white')
    sf.draw_text_with_fallback(ImageDraw.Draw(no_fb), (10, 30), text, mont, None, 'black')
    # 不带兜底时缺字只剩 .notdef/空白，和带兜底的画面明显不同
    from PIL import ImageChops
    assert ImageChops.difference(with_fb, no_fb).getbbox() is not None
    # 且带兜底时真有墨迹
    assert with_fb.convert('L').point(lambda v: 255 - v).getbbox() is not None


# ========== 字体加载 ==========

@needs_mont
def test_load_cache_hit():
    a = sf.load(str(MONT_FILE), 48)
    b = sf.load(str(MONT_FILE), 48)
    assert a is b                     # 同 path+size 命中缓存
    c = sf.load(str(MONT_FILE), 64)
    assert c is not a                 # 不同字号是新对象
    assert c.size == 64


def test_load_corrupt_file_raises(tmp_path):
    bad = tmp_path / 'broken.ttf'
    bad.write_bytes(b'not a ttf at all' * 16)
    with pytest.raises(sf.SignatureFontError):
        sf.load(str(bad), 32)
    with pytest.raises(sf.SignatureFontError):
        sf.load(str(tmp_path / 'missing.ttf'), 32)
    with pytest.raises(sf.SignatureFontError):
        sf.load('', 32)
