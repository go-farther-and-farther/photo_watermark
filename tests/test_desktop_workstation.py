"""桌面工作台的预览、组合水印和批量导出约定。"""
from PIL import Image, ImageChops
from pytest import approx

import photo_watermark as pw


def test_preview_zoom_keeps_cursor_on_same_photo_point():
    from preview_viewport import Viewport

    view = Viewport()
    canvas, image = (500, 400), (1000, 800)
    point = (340, 135)
    location = view.photo_point(canvas, image, point)
    view.zoom_at(canvas, image, point, 1.6)
    assert view.photo_point(canvas, image, point) == approx(location)
    assert view.photo_point((400, 300), image, (200, 150)) == approx(view.center)
    view.actual_size()
    assert view.scale(canvas, image) == 1
    framed = (1100, 950)
    aperture = (50 / 1100, 50 / 950, 1000 / 1100, 800 / 950)
    assert view.photo_point(canvas, framed, point, aperture) == approx(view.photo_point(canvas, image, point))
    view.pan(canvas, image, (20, 25))
    assert view.center != (.5, .5)
    view.fit()
    assert view.scale(canvas, image) == .4875


def test_composed_blur_frame_and_each_text_layer_are_independent(monkeypatch):
    monkeypatch.setattr(pw, 'DEFAULT_TEXT', '')
    image = Image.new('RGB', (600, 400), '#35556c')
    exif = {'camera': 'NIKON Z 7', 'focal_length': '50mm', 'iso': 'ISO400'}
    plain = pw.apply_single_style(image, 'compose', exif, 'Signature', '', composition={'frame': 'blur', 'fields': ()})
    assert plain.size[0] > image.width
    for field in ('camera', 'params', 'signature'):
        settings = {'frame': 'blur', 'fields': (field,)}
        top = pw.apply_single_style(image, 'compose', exif, 'Signature', '', composition=settings,
                                    positions={f'compose_{field}': 'top-left'})
        bottom = pw.apply_single_style(image, 'compose', exif, 'Signature', '', composition=settings,
                                       positions={f'compose_{field}': 'bottom-right'})
        assert ImageChops.difference(top, plain).getbbox()
        assert ImageChops.difference(top, bottom).getbbox()


def test_gui_export_plan_deduplicates_imports_and_uses_copied_styles(tmp_path):
    source = tmp_path / '相册'
    source.mkdir()
    first, second = source / 'A.png', source / 'B.png'
    first.touch()
    second.touch()
    edits = {pw.photo_edit_key(second): {'style': 'art,none'}}
    plan = pw.gui_export_plan([source, first], 'blur', None, edits)
    assert {entry.source for entry in plan} == {first, second}
    assert sum(len(entry.destinations) for entry in plan) == 3
    destinations = {folder for entry in plan for folder in entry.destinations}
    assert destinations == {source, source / 'watermark_output', source / pw.sanitize_subfolder(pw.COMPRESS_SUBFOLDER)}


def test_copied_grade_and_watermark_match_preview_on_export(tmp_path, monkeypatch):
    import copy

    photo = tmp_path / '原片.png'
    Image.new('RGB', (480, 300), '#46627d').save(photo)
    monkeypatch.setattr(pw, 'COMPRESS_MAX_EDGE', 0)
    monkeypatch.setattr(pw, 'read_exif', lambda _: {'camera': 'NIKON Z 7'})
    settings = {'frame': 'border', 'fields': ('signature',), 'tone': 'dark'}
    grade = ({'exposure': -.75}, 100)
    positions = {'compose_signature': 'top-right'}
    edit = {'style': 'compose', 'composition': settings, 'grade': grade, 'positions': positions, 'text': 'Copied'}
    edits = {pw.photo_edit_key(photo): copy.deepcopy(edit)}
    out = tmp_path / '成片.png'
    assert pw.process_single_image(str(photo), str(out), photo_edits=edits) == 'ok'
    expected = pw.render_preview(str(photo), ['compose'], custom_text='Copied', composition=settings,
                                 grade=grade, positions=positions)
    with Image.open(out) as exported:
        assert exported.size == expected.size
        assert ImageChops.difference(exported.convert('RGB'), expected).getbbox() is None
