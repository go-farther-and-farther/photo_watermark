"""手机相框移植回归，全部使用合成图片。"""
import configparser
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import photo_watermark as pw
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
    assert load_frame_sizes(config) == {'film': (.08, .12), 'palette': (.03, .15), 'instant': (.06, .19)}
    assert _camera_title({'camera': 'NIKON Z 7'}) == 'Nikon Z7'
    assert _camera_title({'camera': 'SONY ZV-E10'}) == 'Sony ZV-E10'


def test_multi_export_matches_preview_and_copied_sizes(tmp_path, monkeypatch):
    photo = tmp_path / '样张.png'
    Image.new('RGB', (600, 400), '#2468ac').save(photo)
    monkeypatch.setattr(pw, 'OUTPUT_FILENAME_FORMAT', '{name}_{style}')
    monkeypatch.setattr(pw, 'read_exif', lambda _: {'camera': 'NIKON Z 7', 'iso': 'ISO100', 'shutter': '1/60'})
    styles = ['film', 'palette', 'instant']
    assert pw.preview_styles(styles + ['none']) == styles
    look = {'FRAME_SIZES': dict(pw.FRAME_SIZES, film=(.05, .1))}
    edit = {'style': ','.join(styles), 'look': look, 'text': '摄影 Photo', 'grade': ({}, 0)}
    result = pw.process_single_image(str(photo), str(tmp_path / '成品.png'), 'strip', '',
                                     photo_edits={pw.photo_edit_key(photo): edit})
    assert result == 'ok'
    for style in styles:
        preview = pw.render_preview(str(photo), [style], custom_text=edit['text'], max_size=0,
                                    overrides=look, grade=edit['grade'])
        with Image.open(tmp_path / f'样张_{style}.png') as exported:
            assert exported.size == preview.size
            if style == 'film':
                assert exported.size == (640, 460)
            assert ImageChops.difference(exported, preview).getbbox() is None
    assert pw.FRAME_SIZES['film'] == (.07, .12)
