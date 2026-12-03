# -*- coding: utf-8 -*-
"""用合成图片覆盖压缩重名、EXIF 方向、透明预览和亚秒时间回归。"""
import datetime
import json
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageOps, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))


@pytest.fixture
def wm(monkeypatch):
    """固定与本批回归有关的设置，避免个人配置影响结果。"""
    import photo_watermark as pw

    for name, value in {
        'COMPRESS_SUBFOLDER': 'JPEG',
        'COMPRESS_TARGET_MB': 0,
        'COMPRESS_MAX_EDGE': 0,
        'JPEG_QUALITY': 40,
        'GRADE_TEMPLATE': pw.color_grade.OFF_TEMPLATE,
        'GRADE_STRENGTH': 0,
        'DEFAULT_BRAND': '',
        'OVERWRITE_EXISTING': False,
    }.items():
        monkeypatch.setattr(pw, name, value)
    return pw


def test_custom_watermark_position_roundtrips_and_keeps_legacy_corners(wm):
    assert wm.parse_position('右下') == 'bottom-right'
    assert wm.parse_position('custom:0.25,0.75') == (.25, .75)
    assert wm.parse_position('custom:-1,2') == (0., 1.)
    assert wm.parse_position('custom:nan,0.5') == 'bottom-right'


@pytest.mark.parametrize('size', [(640, 400), (400, 640), (1280, 800)])
def test_free_watermark_position_uses_the_visible_image_and_scales(wm, size):
    base = Image.new('RGB', size, 'black')
    layers = {}
    rendered = wm.apply_transparent_watermark(base, 'Photo', position=(.25, .75),
                                               opacity=255, text_color=(255, 255, 255),
                                               _preview_layers=layers)
    bounds, travel = layers['bounds'], layers['travel']
    left, top, right, bottom = bounds
    assert 0 <= left < right <= size[0]
    assert 0 <= top < bottom <= size[1]
    assert wm.watermark_position_from_pixel(travel, left, top) == pytest.approx((.25, .75), abs=.003)
    assert rendered.size == size
    assert rendered.getbbox() is not None


def test_free_position_matches_preview_and_batch_output(wm, tmp_path, monkeypatch):
    from PIL import ImageChops

    source = tmp_path / '相机原图.png'
    output = tmp_path / '水印成品.png'
    Image.new('RGB', (640, 400), '#324471').save(source)
    monkeypatch.setattr(wm, 'TRANSPARENT_POSITION', wm.parse_position('custom:0.25,0.75'))
    monkeypatch.setattr(wm, 'read_exif', lambda _: {})
    layers = {}
    preview = wm.render_preview(str(source), ['transparent'], custom_text='Photo',
                                max_size=640, _preview_layers=layers)
    assert layers and preview.size == (640, 400)
    assert wm.process_single_image(str(source), str(output), 'transparent', 'Photo',
                                   explicit_style=True) == 'ok'
    with Image.open(output) as result:
        assert ImageChops.difference(result, preview).getbbox() is None


def test_artistic_watermark_can_move_for_only_one_photo(wm, tmp_path, monkeypatch):
    from PIL import ImageChops

    source = tmp_path / '样张.png'
    output = tmp_path / '艺术字体.png'
    base = Image.new('RGB', (640, 400), '#324471')
    base.save(source)
    monkeypatch.setattr(wm, 'read_exif', lambda _: {'camera': 'Nikon Z 8'})
    placement = {'art': (.20, .22)}
    layers = {}
    preview = wm.render_preview(str(source), ['art'], custom_text='Photo', max_size=640,
                                positions=placement, _preview_layers=layers)
    assert layers['bounds'][1] < 150
    assert wm.process_single_image(str(source), str(output), 'art', 'Photo', explicit_style=True,
                                   photo_positions={wm.photo_edit_key(source): placement}) == 'ok'
    with Image.open(output) as result:
        assert ImageChops.difference(result, preview).getbbox() is None
    default = wm.render_preview(str(source), ['art'], custom_text='Photo', max_size=640)
    assert ImageChops.difference(default, preview).getbbox() is not None


@pytest.mark.parametrize('size', [(600, 400), (400, 600)])
def test_parameter_card_keeps_pixels_and_omits_missing_badges(wm, size):
    width, height = size
    warm = Image.new('RGB', size, (220, 80, 30))
    cool = Image.new('RGB', size, (30, 80, 220))
    metadata = {'focal_length': '50mm', 'iso': 'ISO100', 'aperture': '', 'shutter': ''}
    rendered = wm.apply_single_style(warm, 'parameter_card', metadata, '', '')
    other = wm.apply_single_style(cool, 'parameter_card', metadata, '', '')
    assert rendered.width == width
    assert rendered.height > height
    assert rendered.crop((0, 0, width, height)).tobytes() == warm.tobytes()
    assert rendered.getpixel((0, height)) != other.getpixel((0, height))
    sample_y = height + (rendered.height - height) // 2
    background = rendered.getpixel((0, sample_y))
    runs = [rendered.getpixel((x, sample_y)) != background for x in range(width)]
    assert sum(current and not previous for previous, current in zip([False] + runs, runs)) == 2
    assert wm.apply_single_style(warm, 'parameter_card', {}, '', '') is warm


def test_card_template_roundtrips_and_applies_display_only_override(wm):
    from card_options import CardOptions
    options = CardOptions.from_dict({'fields': ['camera', 'lens'], 'manual_camera': 'Sony A7 V', 'theme': 'dark'})
    assert CardOptions.from_dict(options.to_dict()) == options
    assert options.camera({'camera': ''}) == 'Sony A7 V'
    assert options.camera({'camera': 'Nikon Z 9'}) == 'Nikon Z 9'
    source = Image.new('RGB', (400, 300), 'white')
    result = wm.apply_parameter_card(source, {'lens': '50mm'}, '', options=options)
    assert result.height > 300 and max(result.getpixel((0, 300))) < 80
    assert source.height == 300


def test_parameter_card_omits_brand_only_when_matching_logo_is_drawn(wm, tmp_path):
    source = Image.new('RGB', (600, 400), 'white')
    logo = tmp_path / 'nikon_logo.png'
    Image.new('RGBA', (60, 18), 'black').save(logo)
    missing = logo.with_name('nikon.png')
    metadata = {'camera': 'NIKON Z 6', 'brand': 'NIKON CORPORATION'}
    model = dict(metadata, camera='Z 6')
    with_logo = wm.apply_parameter_card(source, metadata, '', logo_path=logo)
    assert with_logo.tobytes() == wm.apply_parameter_card(source, model, '', logo_path=logo).tobytes()
    assert wm.apply_parameter_card(source, metadata, '', logo_path=missing).tobytes() != (
        wm.apply_parameter_card(source, model, '', logo_path=missing).tobytes())
    other = logo.with_name('canon_logo.png')
    Image.new('RGBA', (60, 18), 'black').save(other)
    assert wm.apply_parameter_card(source, metadata, '', logo_path=other).tobytes() != (
        wm.apply_parameter_card(source, model, '', logo_path=other).tobytes())


def test_original_preview_bypasses_both_grade_and_parameter_card(wm, tmp_path, monkeypatch):
    source = tmp_path / 'color.png'
    Image.new('RGB', (400, 300), (130, 45, 80)).save(source)
    monkeypatch.setattr(wm, 'GRADE_TEMPLATE', '黑白')
    monkeypatch.setattr(wm, 'GRADE_STRENGTH', 100)
    before = wm.render_preview(str(source), ['parameter_card'], custom_text='Studio', original=True)
    after = wm.render_preview(str(source), ['parameter_card'], custom_text='Studio')
    assert before.size == (400, 300) and before.getpixel((0, 0)) == (130, 45, 80)
    assert after.height > before.height
    assert len(set(after.getpixel((0, 0)))) == 1
    assert wm.GRADE_STRENGTH == 100


def test_leica_card_draws_local_badge_without_changing_photo(wm, tmp_path, monkeypatch):
    local = tmp_path / '.local-watermark-assets' / 'leica-card'
    local.mkdir(parents=True)
    Image.new('RGBA', (20, 20), (220, 0, 40, 255)).save(local / 'badge.webp', lossless=True)
    monkeypatch.setattr(wm, 'get_base_dir', lambda: tmp_path)
    source = Image.new('RGB', (500, 360), (45, 60, 80))
    out = wm.apply_single_style(source, 'leica_card', {'camera': 'Nikon Z 6', 'shutter': '1/250'}, '', '')
    assert out.height > source.height
    assert out.crop((0, 0, *source.size)).tobytes() == source.tobytes()
    footer_colors = out.crop((0, source.height, 50, out.height)).getcolors(5000)
    assert any(color == (220, 0, 40) for _, color in footer_colors)
    assert wm.apply_single_style(source, 'leica_card', {}, '', '').height > source.height


def test_blur_border_adds_soft_shadow_without_resampling_photo(wm, monkeypatch):
    monkeypatch.setattr(wm, 'TEMPLATE_BLUR', '')
    monkeypatch.setattr(wm, 'TEMPLATE_BLUR_LINE2', '')
    photo = Image.new('RGB', (400, 300), (190, 190, 190))
    photo.paste(_noise_image().crop((0, 0, 100, 100)), (150, 100))
    result = wm.apply_blur_border(photo, {}, border_ratio=0.1, text_shadow=False)
    assert result.width == 480
    assert result.crop((190, 140, 290, 240)).tobytes() == photo.crop(
        (150, 100, 250, 200)).tobytes()
    assert result.getpixel((240, 344))[0] < result.getpixel((240, result.height - 2))[0] - 10


def _noise_image():
    """固定种子的噪声图，保证转成低质量 JPEG 后小于源文件。"""
    import random

    return Image.frombytes('RGB', (400, 300), random.Random(27).randbytes(400 * 300 * 3))


def test_pure_compression_summary_reports_skips_and_failures(wm, tmp_path, monkeypatch):
    monkeypatch.setattr(wm, 'AUTO_OPEN_OUTPUT', False)
    flat = tmp_path / 'flat.png'
    Image.new('RGB', (400, 300), 'white').save(flat, optimize=True)
    good = tmp_path / 'good.png'
    _noise_image().save(good)
    broken = tmp_path / 'broken.jpg'
    broken.write_bytes(b'broken')
    options = {'explicit_style': True}

    single, ok = wm._process_photo_paths(flat, None, None, 'none', '', None, options, gui_mode=True)
    assert ok
    assert single == '处理完成：生成 0 张，跳过 1 张，失败 0 张'

    message, _ = wm._process_photo_paths(
        None, [flat, good, broken], None, 'none', '', None, options, gui_mode=True,
    )
    assert message == '处理完成：生成 1 张，跳过 1 张，失败 1 张'
    assert sorted(p.name for p in (tmp_path / 'JPEG').glob('*.jpg')) == ['good.jpg']
    folder_message, _ = wm._process_photo_paths(
        tmp_path, None, None, 'none', '', None, options, gui_mode=True,
    )
    assert folder_message == message


def test_mixed_styles_report_compression_skip_and_watermark_output(wm, tmp_path, monkeypatch):
    monkeypatch.setattr(wm, 'AUTO_OPEN_OUTPUT', False)
    source = tmp_path / 'flat.png'
    Image.new('RGB', (400, 300), 'white').save(source, optimize=True)
    report, ok = wm._process_photo_paths(
        source, None, None, 'none,strip', '', None, {'explicit_style': True}, gui_mode=True,
    )
    assert ok
    assert report == '处理完成：生成 1 张，跳过 1 张，失败 0 张'


def test_compression_batch_scans_each_source_directory_once(wm, tmp_path, monkeypatch):
    photos = []
    for n in range(2):
        folder = tmp_path / str(n)
        folder.mkdir()
        for filename in ('same.png', 'same.bmp', 'unselected.tiff'):
            path = folder / filename
            _noise_image().save(path)
            if filename != 'unselected.tiff':
                photos.append(path)
    scans = []
    iterdir = Path.iterdir

    def track_scan(path):
        if path in {photo.parent for photo in photos}:
            scans.append(path)
        return iterdir(path)

    monkeypatch.setattr(Path, 'iterdir', track_scan)
    assert wm.process_multiple_files(photos, 'none', explicit_style=True)[:2] == (4, 4)
    assert scans == [tmp_path / '0', tmp_path / '1']
    for folder in scans:
        assert sorted(p.name for p in (folder / 'JPEG').glob('*.jpg')) == ['same.bmp.jpg', 'same.png.jpg']


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('names', [
    ['same.png', 'same.bmp'],
    ['same.png', 'SAME.JPG'],
    ['same.png', 'same.bmp', 'same.png.jpeg'],
    ['same.png', 'same.bmp', 'same.png.jpeg', 'same.png.tiff'],
])
def test_compression_name_collisions_keep_all_sources(wm, tmp_path, reverse, names):
    """不同扩展名及带扩展名的自然文件名都不串图，反序重跑不新增副本。"""
    image = _noise_image()
    for i, name in enumerate(names):
        frame = image if i % 2 == 0 else ImageOps.invert(image)
        if name.endswith('.png'):
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text('workflow', json.dumps({'source': name}))
            frame.save(tmp_path / name, pnginfo=metadata)
        else:
            frame.save(tmp_path / name, quality=100)
    originals = {name: (tmp_path / name).read_bytes() for name in names}
    ordered = list(reversed(names)) if reverse else names
    for name in ordered:
        assert wm.process_single_image(
            str(tmp_path / name), str(tmp_path / 'unused.jpg'),
            'none', explicit_style=True) == 'ok'

    out_dir = tmp_path / 'JPEG'
    outputs = {p.name: p.read_bytes() for p in out_dir.glob('*.jpg')}
    assert set(outputs) == {f'{name}.jpg' for name in names}
    assert json.loads((out_dir / 'same.png.json').read_text(encoding='utf-8')) == {
        'workflow': {'source': 'same.png'}}
    for name in reversed(ordered):
        assert wm.process_single_image(
            str(tmp_path / name), str(tmp_path / 'unused.jpg'),
            'none', explicit_style=True) == 'ok'
    assert {p.name: p.read_bytes() for p in out_dir.glob('*.jpg')} == outputs
    assert {name: (tmp_path / name).read_bytes() for name in names} == originals


@pytest.mark.parametrize('orientation', range(1, 9))
@pytest.mark.parametrize('target_mb', [0, 0.012])
def test_compression_updates_exif_after_rotation_and_resize(
        wm, tmp_path, monkeypatch, orientation, target_mb):
    """两种编码路径都按最终像素更新方向和尺寸，并保留其他 EXIF 与 ICC。"""
    exif = Image.Exif()
    exif[274] = orientation
    exif[256], exif[257] = 400, 300
    exif[271] = 'Test Camera'
    exif[34665] = {
        40962: 400, 40963: 300,
        36867: '2026:10:27 12:00:00',
        42036: 'Test Lens',
        37500: b'test camera maker note',
    }
    src = tmp_path / 'rotated.jpg'
    _noise_image().save(src, quality=100, exif=exif, icc_profile=b'test-profile')
    source_bytes = src.read_bytes()
    monkeypatch.setattr(wm, 'COMPRESS_MAX_EDGE', 200)
    monkeypatch.setattr(wm, 'COMPRESS_TARGET_MB', target_mb)
    assert wm.process_single_image(
        str(src), str(tmp_path / 'unused.jpg'), 'none', explicit_style=True) == 'ok'

    expected_size = (150, 200) if orientation >= 5 else (200, 150)
    with Image.open(tmp_path / 'JPEG' / 'rotated.jpg') as out:
        assert out.size == expected_size
        assert out.getexif().get(274, 1) == 1
        assert ImageOps.exif_transpose(out).size == expected_size
        assert (out.getexif()[256], out.getexif()[257]) == expected_size
        photo_exif = out.getexif().get_ifd(34665)
        assert (photo_exif[40962], photo_exif[40963]) == expected_size
        assert out.getexif()[271] == 'Test Camera'
        assert photo_exif[36867] == '2026:10:27 12:00:00'
        assert photo_exif[42036] == 'Test Lens'
        assert photo_exif[37500] == b'test camera maker note'
        assert out.info['icc_profile'] == b'test-profile'
    assert src.read_bytes() == source_bytes


@pytest.mark.parametrize('mode', ['RGBA', 'LA', 'P'])
@pytest.mark.parametrize('entrypoint', ['gui', 'cli'])
def test_transparent_preview_matches_export(wm, tmp_path, mode, entrypoint):
    """两处预览都与真实 PNG 导出的白底合成结果逐像素一致。"""
    if mode == 'P':
        image = Image.new('P', (400, 300), 0)
        image.putpalette([255, 0, 0] + [0, 0, 0] * 255)
        image.info['transparency'] = 0
    elif mode == 'LA':
        image = Image.new(mode, (400, 300), (50, 128))
    else:
        image = Image.new(mode, (400, 300), (255, 0, 0, 128))
    src = tmp_path / 'transparent.png'
    image.save(src)
    output = tmp_path / 'export.png'
    assert wm.process_single_image(str(src), str(output), 'strip', explicit_style=True) == 'ok'
    if entrypoint == 'gui':
        preview = wm.render_preview(str(src), ['strip'], max_size=2000)
    else:
        preview = wm.render_cli_preview(str(src), 'strip', '')
    assert preview is not None
    with Image.open(output) as exported:
        assert preview.size == exported.size
        assert preview.tobytes() == exported.tobytes()


@pytest.mark.parametrize('subsecond', ['1', '12', '012', '1234', '123456', '', 'abc'])
@pytest.mark.parametrize('reader', ['sr', 'cull'])
def test_subsecond_timestamp_keeps_decimal_precision(tmp_path, subsecond, reader):
    """真实 EXIF 链路按小数位数解析，空值或坏值仍回退整秒。"""
    exif = Image.Exif()
    exif[34665] = {36867: '2026:10:27 12:00:00', 37521: subsecond}
    src = tmp_path / 'timestamp.jpg'
    Image.new('RGB', (400, 300), 'gray').save(src, exif=exif)
    if reader == 'sr':
        from sr_suggest import _read_timestamp
        timestamp, _ = _read_timestamp(src)
    else:
        from blur_cull import read_meta
        timestamp = read_meta(src)['ts']
    base = datetime.datetime(2026, 10, 27, 12, 0, 0).timestamp()
    fraction = float(f'0.{subsecond}') if subsecond.isdigit() else 0.0
    assert timestamp == pytest.approx(base + fraction, rel=0, abs=1e-6)
