# -*- coding: utf-8 -*-
"""成品 EXIF 输出测试（合成数据，不依赖真实 RAW）：

- filtered_exif：带 GPS/MakerNote/序列号/机主名/方向 6/缩略图的 JPEG，
  过滤后隐私标签消失、拍摄参数保留、方向与尺寸同步、缩略图丢弃；
  产物带 exif= 存成 JPEG/PNG/WebP 后用 Pillow 与 exifread 读回核对。
- exif_from_metadata：按 photo_watermark.read_exif 的显示字典重建最小
  EXIF，核对字段类型与缺失字段容错，三种读法（piexif/Pillow/exifread）核对。
"""
import io
import sys
from pathlib import Path

import pytest
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'modules'))

import exifread  # noqa: E402
import piexif  # noqa: E402
from piexif import ExifIFD, ImageIFD  # noqa: E402

import output_exif  # noqa: E402

OUT_W, OUT_H = 800, 600     # 成品尺寸（来源大于它且方向 6，会被转正缩放）


def make_source_exif() -> bytes:
    """合成一份「什么都带」的来源 EXIF：拍摄参数 + 各类隐私标签 + 缩略图。"""
    thumb = io.BytesIO()
    Image.new('RGB', (64, 48), (200, 30, 30)).save(thumb, 'JPEG', quality=70)
    exif_dict = {
        '0th': {
            ImageIFD.Make: 'NIKON CORPORATION',
            ImageIFD.Model: 'NIKON Z 30',
            ImageIFD.Orientation: 6,                  # 来源竖拍，成品已转正
            ImageIFD.XResolution: (72, 1),
            ImageIFD.YResolution: (72, 1),
            ImageIFD.ResolutionUnit: 2,
            ImageIFD.DateTime: '2026:07:26 10:00:00',
            ImageIFD.Software: 'Capture One',          # 应丢：软件名
            ImageIFD.Artist: 'Photographer',           # 应丢：作者
            ImageIFD.Copyright: '(c) Photographer',    # 应丢：版权
        },
        'Exif': {
            ExifIFD.ExposureTime: (1, 500),
            ExifIFD.FNumber: (45, 10),
            ExifIFD.ISOSpeedRatings: 2000,
            ExifIFD.DateTimeOriginal: '2026:07:26 10:00:00',
            ExifIFD.DateTimeDigitized: '2026:07:26 10:00:00',
            ExifIFD.ShutterSpeedValue: (8965784, 1000000),
            ExifIFD.ExposureBiasValue: (1, 3),
            ExifIFD.MeteringMode: 5,
            ExifIFD.Flash: 16,
            ExifIFD.FocalLength: (24, 1),
            ExifIFD.UserComment: b'comment should be dropped',
            ExifIFD.MakerNote: b'NIKON INTERNAL \x01\x02\x03',
            ExifIFD.CameraOwnerName: 'Camera Owner',    # 应丢：机主
            ExifIFD.BodySerialNumber: '6123456',        # 应丢：机身序列号
            ExifIFD.LensMake: 'NIKKOR',
            ExifIFD.LensModel: 'NIKKOR Z 16-50mm f/3.5-6.3 VR',
            ExifIFD.LensSerialNumber: 'A1234567',       # 应丢：镜头序列号
            ExifIFD.ImageUniqueID: 'a1b2c3d4e5f60718',  # 应丢：图像唯一 ID
            ExifIFD.PixelXDimension: 5568,
            ExifIFD.PixelYDimension: 3712,
        },
        'GPS': {                                       # 应丢：整个 GPS IFD
            piexif.GPSIFD.GPSLatitudeRef: 'N',
            piexif.GPSIFD.GPSLatitude: ((39, 1), (54, 1), (0, 1)),
            piexif.GPSIFD.GPSLongitudeRef: 'E',
            piexif.GPSIFD.GPSLongitude: ((116, 1), (23, 1), (0, 1)),
        },
        '1st': {},
        'thumbnail': thumb.getvalue(),
    }
    return piexif.dump(exif_dict)


@pytest.fixture(scope='module')
def filtered() -> bytes:
    """来源 JPEG（EXIF 带 b'Exif\\0\\0' 头，模拟 Pillow info['exif']）过滤后的产物。"""
    src = io.BytesIO()
    Image.new('RGB', (400, 300), (10, 200, 30)).save(src, 'JPEG', quality=90,
                                                     exif=make_source_exif())
    src.seek(0)
    with Image.open(src) as img:
        result = output_exif.filtered_exif(img.info.get('exif'), OUT_W, OUT_H)
    assert result, '来源带 EXIF 时过滤不应返回 None'
    return result


# ---------- filtered_exif：隐私标签丢弃 ----------

def test_gps_removed(filtered):
    loaded = piexif.load(filtered)
    assert not loaded['GPS']


def test_makernote_and_usercomment_removed(filtered):
    exif_ifd = piexif.load(filtered)['Exif']
    assert ExifIFD.MakerNote not in exif_ifd
    assert ExifIFD.UserComment not in exif_ifd


def test_serials_and_owner_removed(filtered):
    exif_ifd = piexif.load(filtered)['Exif']
    assert ExifIFD.CameraOwnerName not in exif_ifd
    assert ExifIFD.BodySerialNumber not in exif_ifd
    assert ExifIFD.LensSerialNumber not in exif_ifd
    assert ExifIFD.ImageUniqueID not in exif_ifd


def test_software_artist_copyright_removed(filtered):
    zeroth = piexif.load(filtered)['0th']
    assert ImageIFD.Software not in zeroth
    assert ImageIFD.Artist not in zeroth
    assert ImageIFD.Copyright not in zeroth


def test_thumbnail_removed(filtered):
    loaded = piexif.load(filtered)
    assert not loaded['1st']
    assert loaded['thumbnail'] is None


# ---------- filtered_exif：拍摄参数保留 ----------

def test_shooting_params_kept(filtered):
    loaded = piexif.load(filtered)
    source = piexif.load(make_source_exif())
    zeroth, exif_ifd = loaded['0th'], loaded['Exif']
    assert zeroth[ImageIFD.Make] == source['0th'][ImageIFD.Make]
    assert zeroth[ImageIFD.Model] == source['0th'][ImageIFD.Model]
    assert zeroth[ImageIFD.DateTime] == source['0th'][ImageIFD.DateTime]
    assert exif_ifd[ExifIFD.ExposureTime] == (1, 500)
    assert exif_ifd[ExifIFD.FNumber] == (45, 10)
    assert exif_ifd[ExifIFD.ISOSpeedRatings] == 2000
    assert exif_ifd[ExifIFD.DateTimeOriginal] == b'2026:07:26 10:00:00'
    assert exif_ifd[ExifIFD.FocalLength] == (24, 1)
    assert exif_ifd[ExifIFD.LensModel] == b'NIKKOR Z 16-50mm f/3.5-6.3 VR'
    assert exif_ifd[ExifIFD.MeteringMode] == 5


def test_orientation_and_size_updated(filtered):
    loaded = piexif.load(filtered)
    zeroth, exif_ifd = loaded['0th'], loaded['Exif']
    assert zeroth[ImageIFD.Orientation] == 1
    assert zeroth[ImageIFD.ImageWidth] == OUT_W
    assert zeroth[ImageIFD.ImageLength] == OUT_H
    assert exif_ifd[ExifIFD.PixelXDimension] == OUT_W
    assert exif_ifd[ExifIFD.PixelYDimension] == OUT_H


def test_no_exif_returns_none():
    assert output_exif.filtered_exif(None, OUT_W, OUT_H) is None
    assert output_exif.filtered_exif(b'', OUT_W, OUT_H) is None
    assert output_exif.filtered_exif(b'not an exif block', OUT_W, OUT_H) is None


# ---------- filtered_exif：接入 PIL 保存后读回（JPEG/PNG/WebP） ----------

def _assert_readback(img: Image.Image):
    """Pillow 读回：拍摄参数在、方向 1、尺寸是成品、GPS 没了。"""
    ex = img.getexif()
    assert ex[ImageIFD.Make] == 'NIKON CORPORATION'
    assert ex[ImageIFD.Model] == 'NIKON Z 30'
    assert ex[ImageIFD.Orientation] == 1
    assert ex.get_ifd(0x8769)[ExifIFD.DateTimeOriginal] == '2026:07:26 10:00:00'
    assert ex.get_ifd(0x8769)[ExifIFD.FNumber] == pytest.approx(4.5)
    assert ex.get_ifd(0x8769)[ExifIFD.PixelXDimension] == OUT_W
    assert not ex.get_ifd(0x8825)          # GPS IFD 为空


def test_save_jpeg_png_webp_readback(filtered, tmp_path):
    img = Image.new('RGB', (OUT_W, OUT_H), (30, 60, 200))
    for fmt, ext in (('JPEG', '.jpg'), ('PNG', '.png'), ('WEBP', '.webp')):
        target = tmp_path / f'out{ext}'
        img.save(target, fmt, exif=filtered,
                 **({'quality': 90} if fmt in ('JPEG', 'WEBP') else {}))
        with Image.open(target) as back:
            _assert_readback(back)
        if fmt == 'WEBP':
            # WebP 的 info['exif'] 是裸 TIFF 头（无 b"Exif\0\0" 前缀），过滤函数也能吃
            with Image.open(target) as back:
                assert back.info['exif'][:4] == b'MM\x00*'
                assert piexif.load(back.info['exif'])['Exif'][ExifIFD.FocalLength] == (24, 1)


def test_exifread_readback(filtered, tmp_path):
    target = tmp_path / 'out.jpg'
    Image.new('RGB', (OUT_W, OUT_H), (30, 60, 200)).save(
        target, 'JPEG', quality=90, exif=filtered)
    with target.open('rb') as fh:
        tags = exifread.process_file(fh, details=True)   # details=True 才会碰 MakerNote
    assert str(tags['Image Make']).strip() == 'NIKON CORPORATION'
    assert str(tags['EXIF ExposureTime']) == '1/500'
    assert str(tags['EXIF DateTimeOriginal']) == '2026:07:26 10:00:00'
    assert not [k for k in tags if k.startswith('GPS ')]
    assert not [k for k in tags if k.startswith('MakerNote')]


# ---------- exif_from_metadata ----------

READ_EXIF_STYLE = {   # photo_watermark.read_exif 的产物格式（显示字符串）
    'camera': 'DMC-G100',
    'lens': 'LEICA DG 12-60mm F2.8-4.0',
    'aperture': 'F4.5',
    'shutter': '1/250s',
    'iso': 'ISO200',
    'focal_length': '12mm',
    'datetime': '2026:07:26 10:00:00',
    'orientation': 6,          # 来源方向，输出一律写 1
    'brand': 'PANASONIC',
    'capture_date': '2026-07-26',
    'folder': 'G100_101',
}


def test_metadata_full_fields():
    result = output_exif.exif_from_metadata(READ_EXIF_STYLE, OUT_W, OUT_H)
    assert result
    loaded = piexif.load(result)
    zeroth, exif_ifd = loaded['0th'], loaded['Exif']
    assert zeroth[ImageIFD.Make] == b'PANASONIC'
    assert zeroth[ImageIFD.Model] == b'DMC-G100'
    assert zeroth[ImageIFD.DateTime] == b'2026:07:26 10:00:00'
    assert zeroth[ImageIFD.Orientation] == 1
    assert zeroth[ImageIFD.ImageWidth] == OUT_W
    assert zeroth[ImageIFD.ImageLength] == OUT_H
    assert exif_ifd[ExifIFD.LensModel] == b'LEICA DG 12-60mm F2.8-4.0'
    assert exif_ifd[ExifIFD.DateTimeOriginal] == b'2026:07:26 10:00:00'
    assert exif_ifd[ExifIFD.DateTimeDigitized] == b'2026:07:26 10:00:00'
    assert exif_ifd[ExifIFD.ExposureTime] == (1, 250)          # RATIONAL
    assert exif_ifd[ExifIFD.FNumber] == (9, 2)                 # F4.5 -> 9/2
    assert exif_ifd[ExifIFD.ISOSpeedRatings] == 200            # SHORT
    assert exif_ifd[ExifIFD.FocalLength] == (12, 1)
    assert not loaded['GPS']
    assert loaded['thumbnail'] is None


def test_metadata_string_formats():
    """read_exif 的各种显示格式都要能解析回 RATIONAL。"""
    result = output_exif.exif_from_metadata({
        'shutter': '30s', 'aperture': 'F5', 'iso': 'ISO6400', 'focal_length': '24mm',
    }, 100, 80)
    exif_ifd = piexif.load(result)['Exif']
    assert exif_ifd[ExifIFD.ExposureTime] == (30, 1)
    assert exif_ifd[ExifIFD.FNumber] == (5, 1)
    assert exif_ifd[ExifIFD.ISOSpeedRatings] == 6400
    assert exif_ifd[ExifIFD.FocalLength] == (24, 1)

    result = output_exif.exif_from_metadata({
        'shutter': '8/10s', 'aperture': 'f/2.8', 'focal_length': '24.5mm',
    }, 100, 80)
    exif_ifd = piexif.load(result)['Exif']
    assert exif_ifd[ExifIFD.ExposureTime] == (4, 5)            # 约分
    assert exif_ifd[ExifIFD.FNumber] == (14, 5)
    assert exif_ifd[ExifIFD.FocalLength] == (49, 2)


def test_metadata_missing_or_garbage_fields():
    """缺字段/解析不了就不写：只剩方向与尺寸，不编造。"""
    result = output_exif.exif_from_metadata({
        'camera': '', 'brand': '',
        'shutter': 'auto', 'iso': 'ISO', 'aperture': 'F',
        'datetime': '2026-07-26',              # 只有日期没有时刻 -> 不写
        'focal_length': 'unknown mm',
    }, 100, 80)
    assert result
    loaded = piexif.load(result)
    zeroth, exif_ifd = loaded['0th'], loaded['Exif']
    assert zeroth[ImageIFD.Orientation] == 1
    assert zeroth[ImageIFD.ImageWidth] == 100
    assert zeroth[ImageIFD.ImageLength] == 80
    assert ImageIFD.Make not in zeroth and ImageIFD.Model not in zeroth
    assert ImageIFD.DateTime not in zeroth
    assert exif_ifd == {ExifIFD.PixelXDimension: 100, ExifIFD.PixelYDimension: 80}
    assert not loaded['GPS']


def test_metadata_none_returns_none():
    assert output_exif.exif_from_metadata(None, OUT_W, OUT_H) is None
    assert output_exif.exif_from_metadata('no dict', OUT_W, OUT_H) is None


def test_metadata_readback_three_ways(tmp_path):
    """产物经 JPEG 落盘后，piexif、Pillow getexif、exifread 都能读回。"""
    result = output_exif.exif_from_metadata(READ_EXIF_STYLE, OUT_W, OUT_H)
    target = tmp_path / 'raw_out.jpg'
    Image.new('RGB', (OUT_W, OUT_H), (10, 200, 30)).save(
        target, 'JPEG', quality=90, exif=result)
    loaded = piexif.load(target.read_bytes())   # piexif.load 直接吃整个 JPEG
    assert loaded['Exif'][ExifIFD.ExposureTime] == (1, 250)
    with Image.open(target) as img:
        ex = img.getexif()
        assert ex[ImageIFD.Make] == 'PANASONIC'
        assert ex.get_ifd(0x8769)[ExifIFD.ISOSpeedRatings] == 200
    with target.open('rb') as fh:
        tags = exifread.process_file(fh, details=False)
    assert str(tags['EXIF FNumber']) == '9/2'    # F4.5 -> 9/2（约分）
    assert str(tags['Image Model']).strip() == 'DMC-G100'


# ---------- 接线：带水印的导出流程 ----------

@pytest.fixture
def wm(monkeypatch):
    """固定与本模块有关的设置，避免个人配置影响结果；默认开启成品保留拍摄参数。"""
    import photo_watermark as pw

    for name, value in {
        'COMPRESS_SUBFOLDER': 'JPEG', 'COMPRESS_TARGET_MB': 0, 'COMPRESS_MAX_EDGE': 0,
        'JPEG_QUALITY': 60, 'GRADE_TEMPLATE': pw.color_grade.OFF_TEMPLATE, 'GRADE_STRENGTH': 0,
        'DEFAULT_BRAND': '', 'OVERWRITE_EXISTING': False, 'KEEP_SHOOTING_EXIF': True,
    }.items():
        monkeypatch.setattr(pw, name, value)
    return pw


def _source_with_private_exif(path: Path) -> Path:
    Image.new('RGB', (400, 300), (10, 200, 30)).save(path, 'JPEG', quality=90, exif=make_source_exif())
    return path


def test_watermarked_export_keeps_shooting_exif_and_drops_private(wm, tmp_path):
    """带水印成品默认保留拍摄参数：定位和 MakerNote 没了，机身和曝光还在，
    方向和尺寸是成品的；来源里的其它标签（ICC 之外的软件名、作者）不带。"""
    src = _source_with_private_exif(tmp_path / 'src.jpg')
    out = tmp_path / 'out.jpg'
    assert wm.process_single_image(str(src), str(out), 'strip', explicit_style=True) == 'ok'
    with Image.open(out) as img:
        exif = img.getexif()
        assert exif[ImageIFD.Make] == 'NIKON CORPORATION'
        assert exif[ImageIFD.Model] == 'NIKON Z 30'
        assert exif[ImageIFD.Orientation] == 1
        assert (exif[ImageIFD.ImageWidth], exif[ImageIFD.ImageLength]) == img.size
        photo = exif.get_ifd(0x8769)
        assert float(photo[ExifIFD.ExposureTime]) == pytest.approx(1 / 500)   # Pillow 读成有理数
        assert photo[ExifIFD.DateTimeOriginal] == '2026:07:26 10:00:00'
        assert ExifIFD.MakerNote not in photo
        assert ExifIFD.CameraOwnerName not in photo
        assert ImageIFD.Software not in exif
        assert not exif.get_ifd(0x8825)          # GPS IFD 为空
        assert not exif.get_ifd(1)               # 没有缩略图 IFD


def test_watermarked_export_writes_no_exif_when_disabled(wm, tmp_path, monkeypatch):
    """关掉开关后成品不带 EXIF，和改动之前一致。"""
    monkeypatch.setattr(wm, 'KEEP_SHOOTING_EXIF', False)
    src = _source_with_private_exif(tmp_path / 'src.jpg')
    out = tmp_path / 'out.jpg'
    assert wm.process_single_image(str(src), str(out), 'strip', explicit_style=True) == 'ok'
    with Image.open(out) as img:
        assert len(img.getexif()) == 0


def test_compression_output_is_not_saved_twice(wm, tmp_path):
    """保存流程里「无水印(仅压缩)」和带水印分支互斥：压缩成品仍带完整 EXIF 和 ICC，
    不会被第二次不带信息的保存覆盖。"""
    src = tmp_path / 'src.jpg'
    icc = b'\x00' * 128                       # 占位 ICC（compressor 原样透传）
    exif_bytes = make_source_exif()
    Image.new('RGB', (400, 300), (10, 200, 30)).save(src, 'JPEG', quality=90,
                                                     exif=exif_bytes, icc_profile=icc)
    assert wm.process_single_image(str(src), str(tmp_path / 'unused.jpg'),
                                   'none', explicit_style=True) == 'ok'
    outs = list((tmp_path / 'JPEG').glob('src*'))
    assert len(outs) == 1
    with Image.open(outs[0]) as img:
        assert img.info.get('icc_profile') == b'\x00' * 128
        assert img.getexif()[ImageIFD.Make] == 'NIKON CORPORATION'
