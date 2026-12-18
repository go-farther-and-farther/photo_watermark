"""手机相框移植回归，全部使用合成图片。"""
import configparser
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import photo_watermark as pw
import capture_stamp
from photo_frames import _camera_title, load_frame_sizes, sample_palette


@pytest.fixture(autouse=True)
def defaults(monkeypatch):
    monkeypatch.setattr(pw, 'FRAME_SIZES', load_frame_sizes(configparser.ConfigParser()))
    monkeypatch.setattr(pw, 'COMPRESS_MAX_EDGE', 0)
    monkeypatch.setattr(pw, 'DEFAULT_BRAND', '')
    monkeypatch.setattr(pw, 'SIGNATURE_FONT', 'default')


@pytest.mark.parametrize('size', [(600, 400), (400, 600), (400, 400)])
@pytest.mark.parametrize('style,side,bottom,paper', [
    ('film', 28, 48, (23, 21, 18)),
    ('palette', 12, 44, (255, 255, 255)),
    ('instant', 24, 76, (255, 246, 229)),
])
def test_default_geometry_keeps_photo_without_exif(size, style, side, bottom, paper):
    source = Image.new('RGB', size, '#427a9a')
    result = pw.apply_single_style(source, style, {}, '', '')
    w, h = size
    assert result.size == (w + 2 * side, h + side + bottom)
    assert result.getpixel((0, 0)) == paper
    assert result.crop((side, side, w + side, h + side)).tobytes() == source.tobytes()
    if style == 'instant':
        assert result.crop((0, side + h, result.width, result.height)).getcolors() == [
            (result.width * bottom, paper)]
    if style == 'film':
        for y in (side // 2, result.height - round(bottom * .2)):
            row = [result.getpixel((x, y)) for x in range(result.width)]
            assert row.count((222, 214, 197)) > result.width / 4


def test_palette_clusters_and_sorts_by_luminance():
    colors = [(20, 20, 20), (220, 0, 0), (50, 100, 100), (80, 180, 160), (255, 246, 230)]
    source = Image.new('RGB', (360, 360))
    for i, color in enumerate(reversed(colors)):
        source.paste(color, (72 * i, 0, 72 * (i + 1), 360))
    assert sample_palette(source) == colors
    assert sample_palette(Image.new('RGB', (1, 1), 'red')) == [(255, 0, 0)] * 5


def test_palette_uses_graded_pixels_and_leaves_room_for_long_captions(tmp_path, monkeypatch):
    source = tmp_path / '合成图.png'
    Image.new('RGB', (1000, 1200), '#ffbb00').save(source)
    monkeypatch.setattr(pw, 'read_exif', lambda _: {'camera': '很长的机型 Model ' * 20})
    monkeypatch.setattr(pw, '_apply_grade', lambda image, grade: Image.new('RGB', image.size, '#1a456c'))
    result = pw.render_preview(str(source), ['palette'], custom_text='很长的签名 Artist ' * 20, max_size=0)
    assert result.getpixel((500, 500)) == (26, 69, 108)
    for x in (780, 827, 877, 924, 971):
        assert result.getpixel((x, 1285)) == (26, 69, 108)
    assert result.crop((680, 1230, 750, 1340)).getcolors() == [(70 * 110, (255, 255, 255))]
    original = pw.render_preview(str(source), ['palette'], original=True, max_size=0)
    assert original.size == (1000, 1200)
    assert original.getpixel((500, 500)) == (255, 187, 0)


def test_frame_sizes_restore_per_field_and_camera_title():
    config = configparser.ConfigParser()
    config.read_dict({'胶片': {'边框宽度': '0.08', '底栏高度': 'nan'},
                      '取色条': {'边框宽度': '错误', '底栏高度': '0.15'},
                      '拍立得': {'边框宽度': '-1', '底栏高度': '100'}})
    assert load_frame_sizes(config) == {'film': (.08, .12), 'palette': (.03, .15), 'instant': (.06, .19),
                                        'sidebar': (.03, .12), 'calendar': (.03, .18), 'cinema': (0, .11)}
    assert _camera_title({'camera': 'NIKON Z 7'}) == 'Nikon Z7'
    assert _camera_title({'camera': 'SONY ZV-E10'}) == 'Sony ZV-E10'


def test_multi_export_matches_preview_and_copied_sizes(tmp_path, monkeypatch):
    photo = tmp_path / '样张.png'
    Image.new('RGB', (600, 400), '#2468ac').save(photo)
    monkeypatch.setattr(pw, 'OUTPUT_FILENAME_FORMAT', '{name}_{style}')
    monkeypatch.setattr(pw, 'read_exif', lambda _: {'camera': 'NIKON Z 7', 'iso': 'ISO100', 'shutter': '1/60'})
    styles = ['stamp', 'film', 'palette', 'instant', 'sidebar', 'calendar', 'cinema']
    assert pw.preview_styles(styles + ['none']) == styles
    look = {'FRAME_SIZES': dict(pw.FRAME_SIZES, film=(.05, .1))}
    edit = {'style': ','.join(styles), 'look': look, 'text': '摄影 Photo',
            'grade': (pw.color_grade.BUILTIN_TEMPLATES['电影冷调'], 80),
            'captured': '2024-02-29 15:30', 'positions': {'stamp': (.1, .3)}}
    result = pw.process_single_image(str(photo), str(tmp_path / '成品.png'), 'strip', '',
                                     photo_edits={pw.photo_edit_key(photo): edit})
    assert result == 'ok'
    for style in styles:
        preview = pw.render_preview(str(photo), [style], custom_text=edit['text'], max_size=0,
                                    overrides=look, grade=edit['grade'], captured=edit['captured'],
                                    positions=edit['positions'])
        with Image.open(tmp_path / f'样张_{style}.png') as exported:
            assert exported.size == preview.size
            if style == 'film':
                assert exported.size == (640, 460)
            assert ImageChops.difference(exported, preview).getbbox() is None
    assert pw.FRAME_SIZES['film'] == (.07, .12)


@pytest.mark.parametrize('size', [(600, 400), (400, 600), (400, 400)])
@pytest.mark.parametrize('style,margins', [('sidebar', (12, 12, 48, 12)), ('calendar', (12, 12, 12, 72)),
                                          ('cinema', (0, 44, 0, 44))])
def test_new_frame_aperture_and_photo_pixels(style, margins, size):
    left, top, right, bottom = margins
    w, h = size
    source = Image.new('RGB', size, '#6023bf')
    source.putpixel((0, 0), (1, 2, 3))
    meta = {'camera': 'NIKON Z 7', 'captured': '2024-02-29', 'iso': 'ISO100'}
    result = pw.apply_single_style(source, style, meta, '中文签名 Artist ' * 12, '')
    assert result.size == (w + left + right, h + top + bottom)
    assert result.crop((left, top, left + w, top + h)).tobytes() == source.tobytes()
    assert result.info['preview_aperture'] == pytest.approx(
        (left / result.width, top / result.height, w / result.width, h / result.height))


def test_capture_time_only_real_dates_and_exif_priority(tmp_path, monkeypatch):
    path = tmp_path / '无日期.jpg'
    Image.new('RGB', (600, 400)).save(path)
    tags = {}
    monkeypatch.setattr(pw.exifread, 'process_file', lambda *args, **kwargs: tags)
    info = pw.read_exif(str(path))
    assert info['datetime'] and capture_stamp.capture_time(info) == ''
    tags.update({'Image DateTime': '2020:02:19 00:03:00', 'EXIF DateTimeOriginal': '2025:02:29 14:03:00'})
    assert not pw.read_exif(str(path))['captured']
    tags['EXIF DateTimeDigitized'] = '2024:02:29 12:13:14'
    assert pw.read_exif(str(path))['captured'] == '2024-02-29 12:13'
    tags['EXIF DateTimeOriginal'] = '2024:01:30 03:04:14'
    assert pw.read_exif(str(path))['captured'] == '2024-01-30 03:04'
    for value in ('0000:00:00', '2026-02-29', '2024-02-29 24:00', '2026/01/02 04:61', '无'):
        assert not capture_stamp.normalize(value)
    assert capture_stamp.display('2024-01-30 03:04', False) == "'24 01 30 03:04"
    assert capture_stamp.display('2024-01-30 03:04', True) == "'24 01 30"
    assert capture_stamp.display(capture_stamp.normalize('2024/01/30'), False) == "'24 01 30"


def test_missing_date_and_per_photo_value(tmp_path, monkeypatch):
    path = tmp_path / '无日期.png'
    original = Image.new('RGB', (600, 400), '#506070')
    original.save(path)
    monkeypatch.setattr(pw, 'read_exif', lambda _: {'captured': '', 'datetime': '2024:02:29 16:30:00'})
    for style in ('stamp', 'calendar'):
        plain = pw.render_preview(str(path), [style], grade=({}, 0))
        assert plain.info['missing_date']
        if style == 'stamp':
            assert plain.tobytes() == original.tobytes()
        else:
            assert len(plain.getcolors()) == 2
        dated = pw.render_preview(str(path), [style], grade=({}, 0), captured='2024-02-29')
        assert not dated.info['missing_date']
        assert ImageChops.difference(plain, dated).getbbox()
    with Image.open(path) as untouched:
        assert untouched.tobytes() == original.tobytes()


def test_stamp_overlay_and_position(monkeypatch):
    photo = Image.new('RGB', (600, 400), 'white')
    meta = {'captured': '2024-12-18 13:01'}
    widths = []
    for date_only in (True, False):
        monkeypatch.setattr(pw, 'STAMP_DATE_ONLY', date_only)
        for position in ((0, 0), (1, 1)):
            layers = {}
            result = pw.apply_single_style(photo, 'stamp', meta, '', '', positions={'stamp': position},
                                           _preview_layers=layers)
            x0, y0, x1, y1 = layers['bounds']
            assert (x0, y0) == (20, 20) if position == (0, 0) else (x1, y1) == (580, 380)
            widths.append(x1 - x0)
            base = layers['base'].copy()
            base.paste(layers['overlay'], mask=layers['overlay'])
            assert base.tobytes() == result.tobytes() != photo.tobytes()
    assert widths[0] < widths[-1]


def test_histogram_uses_graded_photo_and_excludes_black_bars(tmp_path):
    path = tmp_path / '纯色.png'
    Image.new('RGB', (200, 100), (64, 32, 255)).save(path)
    curves = pw.tone_curves.decode('|0,0;64,128;255,255||')
    preview = pw.render_preview(str(path), ['cinema'], grade=({'curves': curves}, 100), histogram=True)
    hist = preview.info['grade_histogram']
    assert len(hist) == 768 and sum(hist) == 60000
    assert hist[128] == hist[256 + 32] == hist[512 + 255] == 20000
