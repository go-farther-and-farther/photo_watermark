# -*- coding: utf-8 -*-
"""成品 EXIF 输出：保留拍摄参数，去掉定位和机身/镜头隐私信息。

桌面版「带水印的成品」此前不写任何 EXIF。本模块补上与安卓版一致的
成品 EXIF 行为（白名单照搬 android/.../PhotoExif.java 的 SHOOTING_TAGS）：

- 保留：机身、镜头、曝光、光圈、ISO、焦距、测光/闪光/白平衡/曝光程序、
  拍摄时间（含时区偏移与亚秒）等拍摄参数，以及分辨率、色彩空间等
  结构性标签（ExifVersion、ColorSpace、XResolution 等，不含身份信息）；
- 更新：方向固定 1（成品像素已转正），主图宽高（ImageWidth/ImageLength）
  与有效像素宽高（PixelXDimension/PixelYDimension）写成品的宽高；
- 丢弃：GPS 定位（整个 GPS IFD）、缩略图（1st IFD + thumbnail）、
  MakerNote（厂商内部块，Nikon 快门数也在这里）、UserComment、
  机身序列号（BodySerialNumber）、镜头序列号（LensSerialNumber）、
  机主名（CameraOwnerName）、图像唯一 ID（ImageUniqueID）、
  软件/作者/版权（Software/Artist/Copyright）、Windows XP 标题系列
  （0x9C9B–0x9C9F）、Interop IFD，以及所有不在白名单里的厂商扩展标签。

两个入口：
    filtered_exif(exif_bytes, width, height)
        来源本身带 EXIF 字节时用（JPEG/PNG/WebP 拍摄图）。
        来源没有 EXIF、EXIF 畸形或无法重组时返回 None。
    exif_from_metadata(metadata, width, height)
        RAW 来源用：LibRaw 显影后没有可用的原始 EXIF 字节，按
        photo_watermark.read_exif 的显示字典重建最小 EXIF。metadata 的
        键和取值格式就是 read_exif 的产物：
            brand（'PANASONIC'）、camera（'DMC-G100'，可为品牌+型号）、
            lens（'LEICA DG ...'）、datetime（'2026:07:26 10:00:00'）、
            aperture（'F4.5'）、shutter（'1/500s' / '30s' / '8/10s'）、
            iso（'ISO200'）、focal_length（'24mm'）。
        解析不了或缺席的字段直接不写，不编造。metadata 不是字典
        （或为 None）时返回 None。

接入 PIL 保存（本机 Pillow 12.3.0 实测）：
    JPEG / PNG：img.save(path, 'JPEG', quality=..., exif=exif_bytes)，
                PNG 同理加 exif=。exif 为 None 时不要传参（传空串会
                写一个空的 APP1）。字节带不带 b'Exif\x00\x00' 头都认。
    WebP：      img.save(path, 'WEBP', exif=exif_bytes) 同样可用，EXIF
                存进 RIFF 的 EXIF 块；Image.getexif() 能读回，
                info['exif'] 是裸 TIFF 头（没有 b"Exif\x00\x00" 前缀，
                与 JPEG/PNG 不同，读取时需要自行兼容两种形态）。

只依赖 piexif，不 import tkinter，不依赖主程序。
"""

import re
from fractions import Fraction
from typing import Optional

import piexif
from piexif import ExifIFD, ImageIFD

# 0th IFD 白名单：拍摄主体信息 + 结构性标签（宽高/方向由成品尺寸覆盖）
_KEEP_ZEROTH = (
    ImageIFD.Make,                # 机身品牌
    ImageIFD.Model,               # 机身型号
    ImageIFD.DateTime,            # 文件修改时间（拍摄时间一并写）
    ImageIFD.XResolution,
    ImageIFD.YResolution,
    ImageIFD.ResolutionUnit,
    ImageIFD.YCbCrPositioning,
)

# Exif IFD 白名单：与安卓 PhotoExif.SHOOTING_TAGS 一一对应 + 结构性标签
_KEEP_EXIF = (
    ExifIFD.ExposureTime,              # 曝光时间
    ExifIFD.FNumber,                   # 光圈
    ExifIFD.ExposureProgram,           # 曝光程序
    ExifIFD.ISOSpeedRatings,           # ISO（PhotographicSensitivity）
    ExifIFD.ShutterSpeedValue,         # APEX 快门（安卓白名单含 ShutterSpeedValue）
    ExifIFD.ApertureValue,             # APEX 光圈
    ExifIFD.ExposureBiasValue,         # 曝光补偿
    ExifIFD.MaxApertureValue,          # 镜头最大光圈
    ExifIFD.MeteringMode,              # 测光模式
    ExifIFD.Flash,                     # 闪光灯
    ExifIFD.FocalLength,               # 焦距
    ExifIFD.DateTimeOriginal,          # 拍摄时间
    ExifIFD.DateTimeDigitized,         # 数字化时间
    ExifIFD.OffsetTime,                # 时区偏移
    ExifIFD.OffsetTimeOriginal,
    ExifIFD.OffsetTimeDigitized,
    ExifIFD.SubSecTime,                # 亚秒
    ExifIFD.SubSecTimeOriginal,
    ExifIFD.SubSecTimeDigitized,
    ExifIFD.ExifVersion,               # 结构性：EXIF 版本号
    ExifIFD.ColorSpace,                # 结构性：色彩空间
    ExifIFD.ExposureMode,              # 曝光模式
    ExifIFD.WhiteBalance,              # 白平衡
    ExifIFD.FocalLengthIn35mmFilm,     # 35mm 等效焦距
    ExifIFD.LensMake,                  # 镜头品牌
    ExifIFD.LensModel,                 # 镜头型号
)

# 明确要丢的隐私标签（白名单本身已排除，列出便于对照和评审）：
#   GPS IFD 整体、1st IFD/缩略图、Interop IFD
#   ExifIFD.MakerNote(0x927C)、UserComment(0x9286)、
#   ExifIFD.CameraOwnerName(0xA430)、BodySerialNumber(0xA431)、
#   ExifIFD.LensSerialNumber(0xA435)、ImageUniqueID(0xA420)、
#   ImageIFD.Software(0x0131)、Artist(0x013B)、Copyright(0x8298)、
#   ImageIFD.XP* 系列(0x9C9B–0x9C9F) 及其它未识别标签。


def filtered_exif(exif_bytes: Optional[bytes], width, height) -> Optional[bytes]:
    """按白名单重组来源 EXIF：保留拍摄参数，去掉隐私标签，同步成品尺寸。

    宽高/方向无论来源如何都强制更新（像素已被旋转、缩放为成品尺寸）。
    来源没有 EXIF、数据畸形或重组失败时返回 None，调用方应跳过写 EXIF。
    """
    if not exif_bytes:
        return None
    try:
        source = piexif.load(exif_bytes)
    except Exception:  # noqa: BLE001 畸形 EXIF：当没有 EXIF 处理
        return None

    zeroth = {tag: source['0th'][tag] for tag in _KEEP_ZEROTH
              if tag in (source.get('0th') or {})}
    exif_ifd = {tag: source['Exif'][tag] for tag in _KEEP_EXIF
                if tag in (source.get('Exif') or {})}
    zeroth[ImageIFD.Orientation] = 1                       # 像素已转正
    zeroth[ImageIFD.ImageWidth] = int(width)
    zeroth[ImageIFD.ImageLength] = int(height)
    exif_ifd[ExifIFD.PixelXDimension] = int(width)
    exif_ifd[ExifIFD.PixelYDimension] = int(height)

    try:
        return piexif.dump({'0th': zeroth, 'Exif': exif_ifd,
                            'GPS': {}, '1st': {}, 'thumbnail': None})
    except Exception:  # noqa: BLE001 个别来源的类型不合规范：宁可不写
        return None


# ---------- exif_from_metadata 的字段解析 ----------

def _clean_text(value) -> Optional[bytes]:
    """字典里的字符串清洗为可写入 EXIF 的 UTF-8 字节；空值返回 None。

    piexif.dump 只给 latin1 的 str 自动补终止符，非拉丁字符必须先编码成字节。
    """
    text = str(value or '').strip().strip('\x00').strip()
    if not text:
        return None
    return text.encode('utf-8')


def _rational(value, *, prefixes=(), suffixes=()) -> Optional[tuple]:
    """'F4.5' / '1/500s' / '30s' / '24mm' -> (num, den)；解析不了返回 None。"""
    text = str(value or '').strip()
    lowered = text.lower()
    for prefix in prefixes:
        if lowered.startswith(prefix.lower()):
            text = text[len(prefix):].strip()
            break
    lowered = text.lower()
    for suffix in suffixes:
        if lowered.endswith(suffix.lower()):
            text = text[:-len(suffix)].strip()
            break
    if not text:
        return None
    try:
        frac = Fraction(text)          # 支持 '4.5'、'1/500'、'8/10'
    except (ValueError, ZeroDivisionError):
        return None
    if frac <= 0 or frac.denominator <= 0:
        return None
    return (frac.numerator, frac.denominator)


def _iso_int(value) -> Optional[int]:
    """'ISO200' -> 200；越界或解析不了返回 None（SHORT 标签只到 65535）。"""
    text = str(value or '').strip()
    if text.lower().startswith('iso'):
        text = text[3:].strip()
    try:
        iso = int(text)
    except ValueError:
        return None
    return iso if 0 < iso <= 65535 else None


def _exif_datetime(value) -> Optional[str]:
    """'2026:07:26 10:00:00'（日期分隔也认 '-'）-> EXIF 标准格式；否则 None。

    只认到秒的完整时间：缺时间的日期不带（不编造时刻）。
    """
    match = re.match(r'^(\d{4})[:-](\d{2})[:-](\d{2})\s+(\d{2}:\d{2}:\d{2})$',
                     str(value or '').strip())
    if not match:
        return None
    return f'{match.group(1)}:{match.group(2)}:{match.group(3)} {match.group(4)}'


def exif_from_metadata(metadata, width, height) -> Optional[bytes]:
    """从 read_exif 风格的拍摄参数字典造最小 EXIF（RAW 来源用）。

    写入：Make/Model/DateTime（0th），DateTimeOriginal/DateTimeDigitized/
    ExposureTime/FNumber/ISOSpeedRatings/FocalLength/LensModel（Exif IFD），
    方向固定 1，宽高为成品。缺的字段不写。
    """
    if not isinstance(metadata, dict):
        return None

    zeroth = {
        ImageIFD.Orientation: 1,
        ImageIFD.ImageWidth: int(width),
        ImageIFD.ImageLength: int(height),
    }
    exif_ifd = {
        ExifIFD.PixelXDimension: int(width),
        ExifIFD.PixelYDimension: int(height),
    }
    make = _clean_text(metadata.get('brand'))
    if make:
        zeroth[ImageIFD.Make] = make
    model = _clean_text(metadata.get('camera'))
    if model:
        zeroth[ImageIFD.Model] = model
    lens = _clean_text(metadata.get('lens'))
    if lens:
        exif_ifd[ExifIFD.LensModel] = lens
    dt = _exif_datetime(metadata.get('datetime'))
    if dt:
        zeroth[ImageIFD.DateTime] = dt
        exif_ifd[ExifIFD.DateTimeOriginal] = dt
        exif_ifd[ExifIFD.DateTimeDigitized] = dt
    shutter = _rational(metadata.get('shutter'), suffixes=('s',))
    if shutter:
        exif_ifd[ExifIFD.ExposureTime] = shutter
    aperture = _rational(metadata.get('aperture'), prefixes=('ƒ/', 'f/', 'ƒ', 'F'))
    if aperture:
        exif_ifd[ExifIFD.FNumber] = aperture
    iso = _iso_int(metadata.get('iso'))
    if iso:
        exif_ifd[ExifIFD.ISOSpeedRatings] = iso
    focal = _rational(metadata.get('focal_length'), suffixes=('mm',))
    if focal:
        exif_ifd[ExifIFD.FocalLength] = focal

    try:
        return piexif.dump({'0th': zeroth, 'Exif': exif_ifd,
                            'GPS': {}, '1st': {}, 'thumbnail': None})
    except Exception:  # noqa: BLE001 极端数据不让保存流程失败
        return None
