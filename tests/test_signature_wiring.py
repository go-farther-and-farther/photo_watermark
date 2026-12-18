# -*- coding: utf-8 -*-
"""签名字体在主程序里的接线：多段排版的量宽/绘制、各水印样式换签名字体、
设置窗口的签名字体与艺术字体下拉、调色页三个光线滑杆的保存。

默认「跟随全局字体」时所有样式必须走原来的单段画法；签名字体整段缺字
（拉丁字体写不了中文）时也要原样落回全局字体，不能出现方框。
真实 Tk 窗口的用例在没有图形显示的环境里跳过。字体文件用仓库自带的
assets/fonts/，缺哪个就跳过对应用例。
"""
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

import photo_watermark as pw  # noqa: E402
import signature_fonts as sf  # noqa: E402

FONTS_DIR = PROJECT_ROOT / 'assets' / 'fonts'
LONG_FILE = FONTS_DIR / 'LongCang-Regular.ttf'
MONT_FILE = FONTS_DIR / 'Montserrat-Italic.ttf'
needs_long = pytest.mark.skipif(not LONG_FILE.is_file(), reason='缺少内置字体 LongCang-Regular.ttf')
needs_mont = pytest.mark.skipif(not MONT_FILE.is_file(), reason='缺少内置字体 Montserrat-Italic.ttf')

# 签名单独占一行的样式：换字体时只有签名段参与排版
STANDALONE_STYLES = ['blur', 'art', 'wordmark', 'parameter_card', 'leica_card', 'film', 'palette', 'instant',
                     'stamp', 'sidebar', 'calendar', 'cinema']
# 签名和参数/日期连成一行的样式
MERGED_STYLES = ['strip', 'transparent', 'border']
ALL_STYLES = MERGED_STYLES + STANDALONE_STYLES
BAND_AXES = ('hue', 'sat', 'light')


@pytest.fixture(scope='module')
def display():
    import tkinter as tk

    try:
        win = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'当前环境没有可用的图形显示：{exc}')
    win.withdraw()
    yield win
    if win.winfo_exists():
        win.destroy()


@pytest.fixture
def root(display):
    import tkinter as tk

    before = set(display.tk.call('after', 'info'))
    win = tk.Toplevel(display)
    win.withdraw()
    yield win
    for callback in set(display.tk.call('after', 'info')) - before:
        display.tk.call('after', 'cancel', callback)
    if win.winfo_exists():
        win.destroy()


@pytest.fixture
def photo():
    rng = np.random.default_rng(7)
    return Image.fromarray(rng.integers(30, 200, (540, 800, 3), dtype=np.uint8), 'RGB')


@pytest.fixture
def exif():
    return {'brand': 'NIKON', 'camera': 'NIKON Z7 2', 'lens': 'NIKKOR Z 35mm f/1.8 S',
            'focal_length': '35mm', 'aperture': 'F1.8', 'shutter': '1/500s', 'iso': 'ISO 100',
            'datetime': '2026:12:03 10:20:30', 'capture_date': '2026-12-03'}


def _render(style, photo, exif, signature, font_key):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pw, 'SIGNATURE_FONT', font_key)
        return pw.apply_single_style(photo.copy(), style, exif, signature, logo_path='')


def _pixels(image):
    return np.asarray(image.convert('RGB'))


# ========== 多段排版的纯函数 ==========

@needs_mont
@needs_long
def test_measure_runs_matches_drawn_runs():
    """多段一行：量出的墨迹框与实际画出的墨迹框一致（右对齐/居中都靠它）。"""
    long_font = sf.load(str(LONG_FILE), 40)
    mont = sf.load(str(MONT_FILE), 40)
    runs = [('2026-12-03', long_font), ('  ', long_font), ('ABC', mont), (' Zhang', mont)]
    img = Image.new('L', (900, 120), 0)
    drawn = sf.draw_runs(ImageDraw.Draw(img), (37, 20), runs, 255)
    x0, y0, x1, y1 = sf.measure_runs(runs)
    assert drawn == (x0 + 37, y0 + 20, x1 + 37, y1 + 20)
    # 实际着色的像素落在量出的框以内（字形框可以比墨迹略宽，但不能漏）
    ink = img.getbbox()
    assert drawn[0] <= ink[0] and ink[2] <= drawn[2]
    assert drawn[1] <= ink[1] and ink[3] <= drawn[3]


@needs_mont
def test_draw_runs_anchors_and_empty_runs():
    """右锚点整行收在 x 左侧、宽度不变；空段不画也不报错。"""
    mont = sf.load(str(MONT_FILE), 40)
    runs = [('AB', mont), ('CD', mont)]
    img = Image.new('L', (600, 120), 0)
    draw = ImageDraw.Draw(img)
    right = sf.draw_runs(draw, (500, 20), runs, 255, anchor='ra')
    left = sf.draw_runs(draw, (500, 70), runs, 255)
    assert right[2] <= 500 < left[2]
    assert right[2] - right[0] == left[2] - left[0]
    assert sf.draw_runs(draw, (0, 0), [('', mont)], 255) is None
    assert sf.measure_runs([]) == sf.measure_runs([('', mont)]) == (0, 0, 0, 0)


# ========== 主程序：一行怎么拆段 ==========

def test_signature_runs_follows_global_font_by_default(monkeypatch):
    """「跟随全局字体」：正文和签名连成一段，写法与旧版一致。"""
    monkeypatch.setattr(pw, 'SIGNATURE_FONT', sf.DEFAULT_KEY)
    font = pw.get_font(30)
    assert pw._signature_runs('2026-12-03', '  ', '张三', font) == [('2026-12-03  张三', font)]
    assert pw._signature_runs('', '  ', '张三', font) == [('张三', font)]
    assert pw._signature_runs('2026-12-03', '  ', '', font) == [('2026-12-03', font)]
    assert pw._signature_runs('', '  ', '', font) == []


@needs_long
def test_signature_runs_splits_signature_when_font_selected(monkeypatch):
    """选了签名字体：正文和分隔符仍是全局字体，签名单独成段、字号相同。"""
    monkeypatch.setattr(pw, 'SIGNATURE_FONT', 'longcang')
    font = pw.get_font(30)
    runs = pw._signature_runs('2026-12-03', '  ', 'Zhang', font)
    assert [text for text, _ in runs] == ['2026-12-03', '  ', 'Zhang']
    assert runs[0][1] is font and runs[1][1] is font
    assert Path(runs[2][1].path).name == 'LongCang-Regular.ttf'
    assert runs[2][1].size == font.size


@needs_mont
def test_signature_runs_fills_missing_glyphs_with_global_font(monkeypatch):
    """签名字体写不了的字落到全局字体：拉丁字留在签名字体，中文回到全局字体。"""
    monkeypatch.setattr(pw, 'SIGNATURE_FONT', 'montserrat')
    font = pw.get_font(30)
    runs = pw._signature_runs('', ' ', '张三A', font)
    assert [text for text, _ in runs] == ['张三', 'A']
    assert runs[0][1] is font                      # 中文：兜底字体就是参考字体
    assert Path(runs[1][1].path).name == 'Montserrat-Italic.ttf'


def test_missing_font_file_falls_back_and_warns_once(monkeypatch, capsys):
    """选中的内置字体文件缺失：退回全局字体出图，控制台只提示一次。"""
    monkeypatch.setattr(sf, '_font_file_candidates', lambda name: [])
    monkeypatch.setattr(pw, 'SIGNATURE_FONT', 'longcang')
    monkeypatch.setattr(pw, '_sig_warned', False)
    font = pw.get_font(20)
    assert pw._signature_font(font) == (None, None)
    assert pw._signature_font(pw.get_font(24)) == (None, None)
    assert capsys.readouterr().out.count('内置字体文件缺失') == 1
    assert pw._signature_runs('日期', '  ', '张三', font) == [('日期  张三', font)]


# ========== 主程序：各水印样式出图 ==========

@needs_mont
@pytest.mark.parametrize('style', STANDALONE_STYLES)
def test_fallback_only_signature_keeps_default_output(style, photo, exif):
    """签名字体整段缺字时原样用全局字体画，输出与「跟随全局字体」逐像素相同。"""
    base = _render(style, photo, exif, '张三摄影', sf.DEFAULT_KEY)
    fell_back = _render(style, photo, exif, '张三摄影', 'montserrat')
    assert np.array_equal(_pixels(fell_back), _pixels(base))


@needs_long
@pytest.mark.parametrize('style', ALL_STYLES)
def test_selected_signature_font_changes_output_but_not_canvas(style, photo, exif):
    """换了有字形的签名字体：画面尺寸不变，签名确实变了。"""
    base = _render(style, photo, exif, '©张三 Zhang', sf.DEFAULT_KEY)
    styled = _render(style, photo, exif, '©张三 Zhang', 'longcang')
    assert styled.size == base.size
    assert np.any(_pixels(styled) != _pixels(base))


@needs_mont
@pytest.mark.parametrize('style', ALL_STYLES)
def test_mixed_glyph_signature_does_not_render_boxes(style, photo, exif):
    """拉丁签名字体写中文：缺的字由全局字体补上，结果不同于把缺字画成方框。"""
    mixed = _render(style, photo, exif, '©张三 Zhang', 'montserrat')
    with pytest.MonkeyPatch.context() as mp:
        # 假装签名字体什么字都有 → 中文全部画成 .notdef 方框
        mp.setattr(sf, 'has_glyph', lambda font, ch: True)
        boxes = _render(style, photo, exif, '©张三 Zhang', 'montserrat')
    assert mixed.size == boxes.size
    assert np.any(_pixels(mixed) != _pixels(boxes))


# ========== 设置窗口的下拉框与滑杆 ==========

def test_art_font_dropdown_maps_labels_and_paths(tmp_path):
    """艺术字体下拉：内置 Montserrat 对应留空，其余内置字体存相对路径，自定义路径原样。"""
    choices = pw.art_font_choices()
    assert choices[0] == pw.ART_BUNDLED_LABEL
    assert 'Montserrat 斜体' not in choices and '得意黑' in choices
    assert pw.art_font_path(pw.ART_BUNDLED_LABEL) == ''
    assert pw.art_font_path('得意黑') == 'assets/fonts/SmileySans-Oblique.ttf'
    assert pw.art_font_label('') == pw.ART_BUNDLED_LABEL
    assert pw.art_font_label('assets/fonts/SmileySans-Oblique.ttf') == '得意黑'
    custom = str(tmp_path / '我的字体.ttf')
    assert pw.art_font_label(custom) == custom
    assert pw.art_font_path(custom) == custom


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


def _scale_after(win, label_text):
    """紧挨着指定文字标签的那个滑杆：同一容器里按网格行配对。"""
    from tkinter import ttk

    label = next(w for w in _walk(win) if isinstance(w, ttk.Label) and w.cget('text') == label_text)
    row = label.grid_info()['row']
    return next(w for w in label.master.winfo_children()
                if isinstance(w, ttk.Scale) and w.grid_info()['row'] == row)


def _save_and_collect(root, inspect, **kwargs):
    """打开设置窗口，100ms 后在里面执行 inspect 并点「保存」，返回写出的 (段, 键, 值)。"""
    from tkinter import ttk

    saved_items = []

    def run():
        win = next(w for w in root.winfo_children() if w.title() == 'Photo Watermark - 设置')
        try:
            win.update_idletasks()
            inspect(win)
            next(w for w in _walk(win) if isinstance(w, ttk.Button) and w.cget('text') == '保存').invoke()
        finally:
            if win.winfo_exists():
                win.destroy()

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pw, 'get_demo_photo', lambda: '')
        mp.setattr(pw, 'update_ini_value', lambda *item: saved_items.append(item) or True)
        mp.setattr(pw, 'refresh_globals_from_ini', lambda: None)
        root.deiconify()
        root.after(100, run)
        assert pw.open_settings_window(root, **kwargs)
    return saved_items


@pytest.mark.parametrize('focus', [None, 'art', 'film', 'palette', 'instant', 'stamp', 'sidebar', 'calendar', 'cinema'])
def test_settings_signature_font_dropdown_saves_key(root, monkeypatch, focus):
    """总设置和样式页都能选签名字体：默认「跟随全局字体」，选「龙藏手写」保存为 key。"""
    from tkinter import ttk

    monkeypatch.setattr(pw, 'SIGNATURE_FONT', sf.DEFAULT_KEY)
    seen = {}

    def inspect(win):
        combos = [w for w in _walk(win) if isinstance(w, ttk.Combobox) and w.winfo_viewable()
                  and tuple(w.cget('values'))[:1] == ('跟随全局字体',)]
        seen['values'] = [tuple(w.cget('values')) for w in combos]
        seen['current'] = [w.get() for w in combos]
        combos[0].set('龙藏手写')

    saved_items = _save_and_collect(root, inspect, focus=focus)
    labels = [label for _, label in sf.font_choices()]
    assert seen['values'] == [tuple(labels)]
    assert seen['current'] == ['跟随全局字体']
    assert ('基础设置', '签名字体', 'longcang') in saved_items


@pytest.mark.parametrize('style,section', [(k, f.label) for k, f in pw.FRAMES.items()])
def test_frame_dialog_only_writes_selected_frame(root, style, section):
    """单独调一款相框，不改其他款的尺寸。"""
    from tkinter import ttk

    def inspect(win):
        for w in _walk(win):
            if isinstance(w, ttk.LabelFrame) and w.winfo_viewable() and w.cget('text') == section:
                _scale_after(w, '边框宽度:').set(51)
                label = {'sidebar': '侧栏宽度:', 'cinema': '上下黑边:'}.get(style, '底栏高度:')
                _scale_after(w, label).set(173)

    items = _save_and_collect(root, inspect, focus=style)
    assert [(s, k, v) for s, k, v in items if s != '基础设置'] == [
        (section, '边框宽度', '0.051'), (section, '底栏高度', '0.173')]


def test_grade_page_saves_light_sliders_and_band_values(root, monkeypatch):
    """调色页：三个光线滑杆和八色带子页的值，点「保存」时写进「当前调色」模板。"""
    from tkinter import ttk
    from curve_editor import CurveEditor

    templates = []
    monkeypatch.setattr(pw, 'GRADE_TEMPLATE', '电影冷调')
    monkeypatch.setattr(pw.color_grade, 'save_template',
                        lambda base, name, params: templates.append((name, params)))
    seen = {}

    def inspect(win):
        tabs = [[n.tab(t, 'text').strip() for t in n.tabs()] for n in _walk(win) if isinstance(n, ttk.Notebook)]
        seen['bands'] = next(names for names in tabs if '红' in names)
        editor = next(w for w in _walk(win) if isinstance(w, CurveEditor))
        seen['curves'] = editor.curves
        editor.channel.current(3)
        editor.reset.invoke()
        _scale_after(win, '白色色阶:').set(40)
        _scale_after(win, '黑色色阶:').set(-25)
        _scale_after(win, '亮度:').set(10)
        _scale_after(win, '色相').set(60)          # 第一个「色相」在红色带子页

    _save_and_collect(root, inspect, show_grade=True)
    assert seen['bands'] == ['红', '橙', '黄', '绿', '浅绿', '蓝', '紫', '洋红']
    assert len(templates) == 1
    name, params = templates[0]
    assert name == '当前调色'
    assert seen['curves'] == pw.GRADE_TEMPLATES['电影冷调']['curves']
    assert params['curves'] == seen['curves'][:3] + (pw.tone_curves.LINE,)
    assert (params['whites'], params['blacks'], params['brightness'], params['red_hue']) == (0.4, -0.25, 0.1, 0.6)
    assert {key for key in params if key.endswith(BAND_AXES)} == {
        f'{band[0]}_{axis}' for band in pw.color_grade.COLOR_BANDS for axis in BAND_AXES}


def test_advanced_curves_respect_single_photo_scope(root, monkeypatch):
    from curve_editor import CurveEditor

    templates = []
    monkeypatch.setattr(pw.color_grade, 'save_template', lambda *args: templates.append(args))
    params = dict(pw.color_grade.BUILTIN_TEMPLATES['电影冷调'])
    local = [params, 71]

    def inspect(win):
        editor = next(w for w in _walk(win) if isinstance(w, CurveEditor))
        editor.reset.invoke()
        _scale_after(win, '亮度:').set(23)

    writes = _save_and_collect(root, inspect, show_grade=True, local_grade=local)
    assert not writes and not templates
    assert local[1] == 71 and local[0]['brightness'] == .23
    assert local[0]['curves'] == (pw.tone_curves.LINE,) + params['curves'][1:]
    assert '__编辑中__' not in pw.GRADE_TEMPLATES


def test_curve_editor_add_drag_clamp_remove_and_reload(root):
    from curve_editor import CurveEditor

    changes, commits = [], []
    editor = CurveEditor(root, changes.append, lambda: commits.append(True), size=273)
    editor.pack()
    root.deiconify()
    root.update()
    cv = editor.canvas

    def event(name, x, y):
        px, py = editor._pixel(x, y)
        cv.event_generate(name, x=round(px), y=round(py))

    editor.set_histogram((4,) * 768)
    editor.load(None)
    assert not changes and not commits
    event('<ButtonPress-1>', 130, 150)
    event('<B1-Motion>', 120, 140)
    assert not commits
    event('<ButtonRelease-1>', 120, 140)
    assert changes[-1][0][1] == (120, 140)
    assert len(commits) == 1
    event('<ButtonPress-1>', 0, 0)
    event('<B1-Motion>', 72, 25)
    event('<ButtonRelease-1>', 72, 25)
    assert editor.points[0] == (0, 25)
    event('<ButtonPress-1>', 120, 140)
    event('<B1-Motion>', 0, 100)
    event('<ButtonRelease-1>', 0, 100)
    assert editor.points[1] == (1, 100)
    event('<ButtonPress-3>', 1, 100)
    assert editor.points == ((0, 25), (255, 255))
    editor.reset.invoke()
    assert editor.curves == pw.tone_curves.EMPTY
    editor.set_enabled(False)
    event('<ButtonPress-1>', 120, 150)
    assert editor.curves == pw.tone_curves.EMPTY
