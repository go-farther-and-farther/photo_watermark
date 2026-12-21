#!/usr/bin/env python3
"""
相机照片水印边框生成器
支持多种边框样式、EXIF拍摄参数显示、自定义文字、批量处理

使用方法:
    # 单张图片处理
    python photo_watermark.py input.jpg -o output.jpg

    # 批量处理文件夹
    python photo_watermark.py ./input/ -o ./output/

    # 修改配置：编辑 config.py 文件
"""

import argparse
import sys
import os
import threading
import webbrowser
import configparser
from contextlib import contextmanager
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Tuple
from PIL import Image, ImageDraw, ImageFont, ImageChops

try:
    import exifread
except ImportError:
    print("错误: 请安装 exifread 库 - pip install exifread")
    sys.exit(1)

# 库模块目录（exif_viewer / compressor / color_grade 等在 modules/ 下，
# 沿用扁平 import，需先把该目录加进 sys.path；打包 exe 时由 spec 的 pathex 覆盖）
_MODULES_DIR = str(Path(__file__).resolve().parent / 'modules')
if os.path.isdir(_MODULES_DIR) and _MODULES_DIR not in sys.path:
    sys.path.insert(0, _MODULES_DIR)

# EXIF 查看窗口（快门数等），与主程序解耦的独立模块
try:
    from exif_viewer import open_exif_window
except ImportError:
    open_exif_window = None

# 压缩/转换核心（「无水印(仅压缩)」样式的后端），与主程序解耦
from compressor import (
    resize_image, flatten_to_rgb, encode_jpeg_bytes, encode_to_target_size,
    write_atomic, sanitize_subfolder, save_metadata_sidecar,
    normalize_output_exif, compression_output_path,
)

# 照片调色模板、八色带和四通道曲线
import color_grade
import tone_curves
# 带水印成品的 EXIF：保留拍摄参数，去掉定位和机身序列号
import output_exif
# 签名（自定义文字）专用字体：内置字体登记、缺字回退、多段混排
import signature_fonts
import capture_stamp
from card_options import CARD_FIELDS, THEMES, CardOptions, load_card_settings
from parameter_card import render_parameter_card
from photo_frames import FRAMES, load_frame_sizes, render_frame
from raw_photo import RAW_FORMATS, develop_raw, is_raw, raw_dimensions
import ui_common


# 控制台输出容错：避免中文环境下重定向输出时因编码崩溃（如 © 等字符）
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(errors='replace')
        sys.stderr.reconfigure(errors='replace')
    except Exception:
        pass


# ========== 版本与项目信息 ==========
VERSION = 'v2.5.0'
PROJECT_URL = 'https://github.com/go-farther-and-farther/photo_watermark'


def get_base_dir() -> Path:
    """获取程序所在目录（兼容exe和源码运行）"""
    if getattr(sys, 'frozen', False):
        # PyInstaller 打包的 exe
        return Path(sys.executable).parent
    else:
        # 源码运行
        return Path(__file__).parent


def resource_path(name: str) -> str:
    """
    获取资源文件（logos、水印设置.ini）路径：
    优先 exe 同目录下的文件（用户可覆盖/自定义），
    否则用 exe 内嵌的默认资源（PyInstaller 解压到 sys._MEIPASS）。
    这样单独把 exe 发给别人也能用（自带 logo 和默认配置）。
    """
    external = get_base_dir() / name
    if external.exists():
        return str(external)
    if getattr(sys, 'frozen', False):
        bundled = Path(sys._MEIPASS) / name
        if bundled.exists():
            return str(bundled)
    return str(external)


def ensure_external_configs():
    """
    exe 无法修改自己（内嵌资源是只读的），配置必须保存在 exe 旁边的外部文件里。
    启动时若 exe 旁边没有「水印设置.ini」，自动从内嵌资源生成一份，方便查看/修改默认配置。
    个人配置「用户设置.ini」在保存设置时自动创建。
    """
    if not getattr(sys, 'frozen', False):
        return  # 源码运行本来就有
    try:
        ini = get_base_dir() / '水印设置.ini'
        if not ini.exists():
            embedded = Path(sys._MEIPASS) / '水印设置.ini'
            if embedded.exists():
                ini.write_bytes(embedded.read_bytes())
                print(f"[OK] 已生成默认配置文件: {ini.name}（可编辑，程序重启后生效）")
    except Exception as e:
        print(f"[警告] 生成配置文件失败: {e}")


def load_ini_config() -> configparser.ConfigParser:
    """
    加载配置：默认配置（水印设置.ini）+ 个人配置（用户设置.ini）

    个人配置后加载，覆盖默认配置；个人配置不存在时全部用默认值。
    这样更新程序时个人设置保留在 用户设置.ini 中，不会被新版默认配置覆盖。
    """
    # interpolation=None：配置值可能含 %（如「满100减20%」、带%的路径），
    # 默认插值器会让读取阶段抛 InterpolationSyntaxError 导致启动崩溃
    # strict=False：容忍同一节里仅大小写不同的重复键（旧版写入小写键、新版
    # 写入原样键的历史遗留），重复时取后值，避免整个文件解析失败丢失全部个人配置
    config = configparser.ConfigParser(interpolation=None, strict=False)
    default_path = Path(resource_path('水印设置.ini'))
    user_path = get_base_dir() / '用户设置.ini'

    if default_path.exists():
        try:
            config.read(default_path, encoding='utf-8')
            print(f"[OK] 已加载默认配置: {default_path.name}")
        except Exception as e:
            print(f"[警告] 默认配置读取失败: {e}")

    if user_path.exists():
        try:
            config.read(user_path, encoding='utf-8')  # 后读覆盖先读
            print(f"[OK] 已加载个人配置: {user_path.name}")
        except Exception as e:
            print(f"[警告] 个人配置读取失败: {e}")

        # 旧版模板把边框颜色放在 [纯色边框]，新版统一在 [颜色设置]；
        # 默认 ini 固定含 [颜色设置]，若不在此处提升旧键，用户旧颜色会被
        # 默认的 黑色/白色 提前命中而静默丢失（upgrade 兼容的关键一步）
        try:
            legacy = configparser.ConfigParser(interpolation=None, strict=False)
            legacy.read(user_path, encoding='utf-8')
            for old_key, new_key in (('边框颜色', '边框颜色'), ('文字颜色', '边框文字颜色')):
                if legacy.has_option('纯色边框', old_key):
                    if not config.has_section('颜色设置'):
                        config.add_section('颜色设置')
                    config.set('颜色设置', new_key, legacy.get('纯色边框', old_key))
        except Exception as e:
            print(f"[警告] 旧版边框颜色迁移失败: {e}")

    return config


# 加载 .ini 配置
_ini_config = load_ini_config()


def get_config_value(section: str, key: str, fallback, value_type: str = 'str'):
    """从 .ini 配置获取值，支持类型转换"""
    if _ini_config.has_option(section, key):
        try:
            if value_type == 'int':
                return _ini_config.getint(section, key)
            elif value_type == 'float':
                return _ini_config.getfloat(section, key)
            elif value_type == 'bool':
                return _ini_config.get(section, key).lower() in ('是', 'yes', 'true', '1')
            else:
                return _ini_config.get(section, key)
        except (ValueError, TypeError):
            # 手编 ini 写坏数字字段时回退默认值，不让程序在导入期崩溃
            print(f"[警告] 配置 {section}/{key} 值非法，使用默认值: {fallback!r}")
            return fallback
    return fallback


def parse_color(color_str) -> Tuple[int, int, int]:
    """解析颜色字符串（支持中文）。

    也接受三元组直通：config.py 的颜色键存的就是 (r, g, b)——exe 在
    没有配套 ini 的干净目录启动时（朋友拿到单个 exe 的场景），
    get_config_value 会把 config.py 的元组当默认值传进来，
    按字符串处理会 AttributeError 直接崩（v2.2.0 打包实测抓到）。"""
    if isinstance(color_str, (tuple, list)) and len(color_str) == 3:
        try:
            return tuple(int(v) for v in color_str)
        except (TypeError, ValueError):
            return (0, 0, 0)
    if not isinstance(color_str, str):
        # 非法类型（如 None/数字）：回退黑色，不让调用方在这里崩
        return (0, 0, 0)
    colors = {
        'black': (0, 0, 0), 'white': (255, 255, 255),
        'red': (255, 0, 0), 'green': (0, 128, 0), 'blue': (0, 0, 255),
        'gray': (128, 128, 128), 'grey': (128, 128, 128),
        '黑色': (0, 0, 0), '白色': (255, 255, 255),
        '红色': (255, 0, 0), '绿色': (0, 128, 0), '蓝色': (0, 0, 255),
        '灰色': (128, 128, 128),
    }
    color_str = color_str.lower().strip()
    if color_str in colors:
        return colors[color_str]
    try:
        parts = [int(x.strip()) for x in color_str.split(',')]
        if len(parts) == 3 and all(0 <= x <= 255 for x in parts):
            return tuple(parts)
    except (ValueError, AttributeError):
        pass
    return (0, 0, 0)


POSITION_LABELS = {
    'top-left': '左上', 'top-center': '上中', 'top-right': '右上',
    'center-left': '左中', 'center': '居中', 'center-right': '右中',
    'bottom-left': '左下', 'bottom-center': '下中', 'bottom-right': '右下',
}
POSITION_RATIOS = {key: ((i % 3) / 2, (i // 3) / 2) for i, key in enumerate(POSITION_LABELS)}


def parse_position(position):
    """解析旧版四角设置或自定义位置，自定义位置按可移动区域的比例保存。"""
    from math import isfinite

    if isinstance(position, str):
        position = position.strip()
        if not position.startswith('custom:'):
            if position in POSITION_LABELS:
                return position
            return next((key for key, label in POSITION_LABELS.items() if label == position), 'bottom-right')
        position = position.removeprefix('custom:').split(',')
    try:
        x, y = map(float, position)
        if isfinite(x) and isfinite(y):
            return max(0., min(1., x)), max(0., min(1., y))
    except (TypeError, ValueError):
        pass
    return 'bottom-right'


def watermark_position_setting(position):
    """把水印位置转成 ini 中的值。"""
    if isinstance(position, tuple):
        return f'custom:{position[0]:.6f},{position[1]:.6f}'
    return position


def watermark_position_from_pixel(travel, x, y):
    """把实际文字左上角的位置换算成可移动范围中的比例。"""
    left, top, span_x, span_y = travel
    return (max(0., min(1., (x - left) / span_x)) if span_x else .5,
            max(0., min(1., (y - top) / span_y)) if span_y else .5)


def photo_edit_key(path):
    """同一张照片从文件夹导入或单选时共用编辑记录。"""
    return os.path.normcase(str(Path(path).resolve()))


# 导入配置（优先 .ini，其次 config.py，最后默认值）
try:
    from config import *
except ImportError:
    pass

# 用 .ini 配置覆盖（如果存在）
DEFAULT_STYLE = get_config_value('基础设置', '默认样式', DEFAULT_STYLE if 'DEFAULT_STYLE' in dir() else 'strip')
DEFAULT_INPUT = get_config_value('基础设置', '默认输入路径', DEFAULT_INPUT if 'DEFAULT_INPUT' in dir() else '')
DEFAULT_OUTPUT = get_config_value('基础设置', '默认输出路径', DEFAULT_OUTPUT if 'DEFAULT_OUTPUT' in dir() else '')
JPEG_QUALITY = get_config_value('基础设置', 'JPEG质量', JPEG_QUALITY if 'JPEG_QUALITY' in dir() else 98, 'int')
JPEG_SUBSAMPLING = get_config_value('基础设置', 'JPEG色度采样', JPEG_SUBSAMPLING if 'JPEG_SUBSAMPLING' in dir() else 0, 'int')
AUTO_OPEN_OUTPUT = get_config_value('基础设置', '自动打开输出', AUTO_OPEN_OUTPUT if 'AUTO_OPEN_OUTPUT' in dir() else False, 'bool')
KEEP_SHOOTING_EXIF = get_config_value('基础设置', '保留拍摄参数', KEEP_SHOOTING_EXIF if 'KEEP_SHOOTING_EXIF' in dir() else True, 'bool')
SHOW_CONSOLE_WINDOW = get_config_value('基础设置', '显示控制台窗口', SHOW_CONSOLE_WINDOW if 'SHOW_CONSOLE_WINDOW' in dir() else False, 'bool')
BORDER_BACKGROUND_IMAGE = get_config_value('基础设置', '边框背景图', BORDER_BACKGROUND_IMAGE if 'BORDER_BACKGROUND_IMAGE' in dir() else '')
BORDER_BACKGROUND_OPACITY = get_config_value('基础设置', '边框背景图透明度', BORDER_BACKGROUND_OPACITY if 'BORDER_BACKGROUND_OPACITY' in dir() else 128, 'int')
DEFAULT_BRAND = get_config_value('基础设置', '默认品牌', DEFAULT_BRAND if 'DEFAULT_BRAND' in dir() else '')
DEFAULT_TEXT = get_config_value('基础设置', '自定义文字', DEFAULT_TEXT if 'DEFAULT_TEXT' in dir() else '')
# 签名字体（自定义文字专用）：default = 跟随全局字体，其余为 signature_fonts 里的 key
SIGNATURE_FONT = get_config_value('基础设置', '签名字体', SIGNATURE_FONT if 'SIGNATURE_FONT' in dir() else signature_fonts.DEFAULT_KEY)
DEFAULT_PREVIEW_PHOTO = get_config_value('基础设置', '默认预览照片', DEFAULT_PREVIEW_PHOTO if 'DEFAULT_PREVIEW_PHOTO' in dir() else '')

# 文字模板
TEMPLATE_LINE1 = get_config_value('文字模板', '第一行格式', TEMPLATE_LINE1 if 'TEMPLATE_LINE1' in dir() else '{相机}')
TEMPLATE_LINE2 = get_config_value('文字模板', '第二行格式', TEMPLATE_LINE2 if 'TEMPLATE_LINE2' in dir() else '{镜头}')
TEMPLATE_PARAMS = get_config_value('文字模板', '右侧参数格式', TEMPLATE_PARAMS if 'TEMPLATE_PARAMS' in dir() else '{焦距} {光圈} {快门} {ISO}')
TEMPLATE_DATE = get_config_value('文字模板', '右侧日期格式', TEMPLATE_DATE if 'TEMPLATE_DATE' in dir() else '{日期}')
TEMPLATE_TRANSPARENT = get_config_value('文字模板', '半透明格式', TEMPLATE_TRANSPARENT if 'TEMPLATE_TRANSPARENT' in dir() else '{相机} | {焦距} {光圈} {快门} {ISO}')
TEMPLATE_BORDER = get_config_value('文字模板', '边框格式', TEMPLATE_BORDER if 'TEMPLATE_BORDER' in dir() else '{焦距} {光圈} {快门} {ISO} | {日期}')
TEMPLATE_BLUR = get_config_value('文字模板', '模糊格式', TEMPLATE_BLUR if 'TEMPLATE_BLUR' in dir() else '{焦距} {光圈} {快门} {ISO}')
TEMPLATE_BLUR_LINE2 = get_config_value('文字模板', '模糊第二行格式', TEMPLATE_BLUR_LINE2 if 'TEMPLATE_BLUR_LINE2' in dir() else '{日期}')
TEMPLATE_ART = get_config_value('文字模板', '艺术格式', TEMPLATE_ART if 'TEMPLATE_ART' in dir() else '{相机}')
TEMPLATE_ART_PARAMS = get_config_value('文字模板', '艺术参数格式', TEMPLATE_ART_PARAMS if 'TEMPLATE_ART_PARAMS' in dir() else '{焦距} {光圈} {快门} {ISO}')

# 字体设置
FONT_PATH = get_config_value('字体设置', '字体路径', FONT_PATH if 'FONT_PATH' in dir() else '')

# 颜色设置
COLOR_BORDER = parse_color(get_config_value('颜色设置', '白条背景', COLOR_BORDER if 'COLOR_BORDER' in dir() else '白色'))
COLOR_CAMERA = parse_color(get_config_value('颜色设置', '白条相机颜色', COLOR_CAMERA if 'COLOR_CAMERA' in dir() else '30,30,30'))
COLOR_LENS = parse_color(get_config_value('颜色设置', '白条镜头颜色', COLOR_LENS if 'COLOR_LENS' in dir() else '120,120,120'))
COLOR_PARAMS = parse_color(get_config_value('颜色设置', '白条参数颜色', COLOR_PARAMS if 'COLOR_PARAMS' in dir() else '30,30,30'))
COLOR_DATE = parse_color(get_config_value('颜色设置', '白条日期颜色', COLOR_DATE if 'COLOR_DATE' in dir() else '100,100,100'))
BLUR_TEXT_COLOR = parse_color(get_config_value('颜色设置', '模糊文字颜色', BLUR_TEXT_COLOR if 'BLUR_TEXT_COLOR' in dir() else '白色'))

# 白条边框垂直对齐
STRIP_VALIGN = get_config_value('白条边框', '垂直对齐', STRIP_VALIGN if 'STRIP_VALIGN' in dir() else '中')

# 白条边框样式
BORDER_HEIGHT_RATIO = get_config_value('白条边框', '边框高度', BORDER_HEIGHT_RATIO if 'BORDER_HEIGHT_RATIO' in dir() else 0.08, 'float')
FONT_SIZE_RATIO = get_config_value('白条边框', '字体大小', FONT_SIZE_RATIO if 'FONT_SIZE_RATIO' in dir() else 3, 'int')
LEFT_MARGIN_RATIO = get_config_value('白条边框', '左侧边距', LEFT_MARGIN_RATIO if 'LEFT_MARGIN_RATIO' in dir() else 0.025, 'float')
RIGHT_MARGIN_RATIO = get_config_value('白条边框', '右侧边距', RIGHT_MARGIN_RATIO if 'RIGHT_MARGIN_RATIO' in dir() else 0.025, 'float')
LINE_SPACING = get_config_value('白条边框', '文字间距', LINE_SPACING if 'LINE_SPACING' in dir() else 6, 'int')
LOGO_HEIGHT_RATIO = get_config_value('白条边框', 'Logo高度', LOGO_HEIGHT_RATIO if 'LOGO_HEIGHT_RATIO' in dir() else 0.7, 'float')

# 半透明水印样式
TRANSPARENT_POSITION = parse_position(get_config_value('半透明水印', '位置', TRANSPARENT_POSITION if 'TRANSPARENT_POSITION' in dir() else 'bottom-right'))
TRANSPARENT_OPACITY = get_config_value('半透明水印', '透明度', TRANSPARENT_OPACITY if 'TRANSPARENT_OPACITY' in dir() else 128, 'int')
TRANSPARENT_FONT_RATIO = get_config_value('半透明水印', '字体大小', TRANSPARENT_FONT_RATIO if 'TRANSPARENT_FONT_RATIO' in dir() else 0.03, 'float')

# 纯色边框样式（颜色键统一在 [颜色设置]；旧模板 [纯色边框] 的键
# 由 load_ini_config 在加载时提升过来，见其中的迁移注释）
BORDER_FRAME_COLOR = parse_color(get_config_value('颜色设置', '边框颜色', BORDER_FRAME_COLOR if 'BORDER_FRAME_COLOR' in dir() else '黑色'))
BORDER_TEXT_COLOR = parse_color(get_config_value('颜色设置', '边框文字颜色', BORDER_TEXT_COLOR if 'BORDER_TEXT_COLOR' in dir() else '白色'))
BORDER_SIDE_RATIO = get_config_value('纯色边框', '边框宽度', BORDER_SIDE_RATIO if 'BORDER_SIDE_RATIO' in dir() else 0.04, 'float')
BORDER_BOTTOM_RATIO = get_config_value('纯色边框', '底部宽度', BORDER_BOTTOM_RATIO if 'BORDER_BOTTOM_RATIO' in dir() else 0.08, 'float')

# 模糊边框样式
BLUR_BORDER_RATIO = get_config_value('模糊边框', '边框宽度', BLUR_BORDER_RATIO if 'BLUR_BORDER_RATIO' in dir() else 0.06, 'float')
BLUR_INTENSITY = get_config_value('模糊边框', '模糊强度', BLUR_INTENSITY if 'BLUR_INTENSITY' in dir() else 15, 'int')
BLUR_CORNER_RADIUS = get_config_value('模糊边框', '圆角大小', BLUR_CORNER_RADIUS if 'BLUR_CORNER_RADIUS' in dir() else 0.03, 'float')
BLUR_TEXT_SHADOW = get_config_value('模糊边框', '文字阴影', BLUR_TEXT_SHADOW if 'BLUR_TEXT_SHADOW' in dir() else True, 'bool')

# 艺术字体样式（art）：品牌艺术字 + 参数，叠加在照片底部（无边框）
ART_FONT_PATH = get_config_value('艺术字体', '艺术字体路径', ART_FONT_PATH if 'ART_FONT_PATH' in dir() else '')  # 留空=内置 Montserrat Italic
ART_FONT_RATIO = get_config_value('艺术字体', '字体大小', ART_FONT_RATIO if 'ART_FONT_RATIO' in dir() else 0.028, 'float')
ART_PARAMS_RATIO = get_config_value('艺术字体', '参数字体大小', ART_PARAMS_RATIO if 'ART_PARAMS_RATIO' in dir() else 0.015, 'float')
ART_TEXT_COLOR = parse_color(get_config_value('艺术字体', '文字颜色', ART_TEXT_COLOR if 'ART_TEXT_COLOR' in dir() else '白色'))
ART_POSITION = get_config_value('艺术字体', '位置', '')
ART_OPACITY = get_config_value('艺术字体', '不透明度', 255, 'int')
ART_TEXT_SHADOW = get_config_value('艺术字体', '文字阴影', ART_TEXT_SHADOW if 'ART_TEXT_SHADOW' in dir() else True, 'bool')

# 官方LOGO字标样式（wordmark）：品牌官方字标图 + 机型 + 参数，叠加照片底部（无边框）
WORDMARK_RATIO = get_config_value('官方字标', '字标大小', WORDMARK_RATIO if 'WORDMARK_RATIO' in dir() else 0.04, 'float')
WORDMARK_TEXT_COLOR = parse_color(get_config_value('官方字标', '文字颜色', WORDMARK_TEXT_COLOR if 'WORDMARK_TEXT_COLOR' in dir() else '白色'))
WORDMARK_TEXT_SHADOW = get_config_value('官方字标', '文字阴影', WORDMARK_TEXT_SHADOW if 'WORDMARK_TEXT_SHADOW' in dir() else True, 'bool')

# 压缩/转换设置（「无水印(仅压缩)」样式；最大边长对所有样式生效）
COMPRESS_MAX_EDGE = get_config_value('压缩设置', '最大边长', COMPRESS_MAX_EDGE if 'COMPRESS_MAX_EDGE' in dir() else 0, 'int')
COMPRESS_TARGET_MB = get_config_value('压缩设置', '目标体积MB', COMPRESS_TARGET_MB if 'COMPRESS_TARGET_MB' in dir() else 0, 'float')
COMPRESS_SUBFOLDER = get_config_value('压缩设置', '压缩输出子文件夹', COMPRESS_SUBFOLDER if 'COMPRESS_SUBFOLDER' in dir() else 'JPEG')

# 智能样式（'auto'=按照片方向自动选样式，'off'=固定用默认样式）
SMART_STYLE = 'auto' if get_config_value('智能样式', '启用智能样式', SMART_STYLE if 'SMART_STYLE' in dir() else False, 'bool') else 'off'
LANDSCAPE_STYLE = get_config_value('智能样式', '横版样式', LANDSCAPE_STYLE if 'LANDSCAPE_STYLE' in dir() else 'strip')
PORTRAIT_STYLE = get_config_value('智能样式', '竖版样式', PORTRAIT_STYLE if 'PORTRAIT_STYLE' in dir() else 'blur')
SQUARE_STYLE = get_config_value('智能样式', '方形样式', SQUARE_STYLE if 'SQUARE_STYLE' in dir() else 'transparent')

# 调色模板（作用于照片本体；「原图」=关闭，强度 0-100）
GRADE_TEMPLATE = get_config_value('基础设置', '调色模板', GRADE_TEMPLATE if 'GRADE_TEMPLATE' in dir() else '原图')
GRADE_STRENGTH = get_config_value('基础设置', '调色强度', GRADE_STRENGTH if 'GRADE_STRENGTH' in dir() else 100, 'int')
RAW_RECOVER_HIGHLIGHTS = get_config_value('基础设置', 'RAW高光恢复', RAW_RECOVER_HIGHLIGHTS, 'bool')
GRADE_TEMPLATES = color_grade.load_templates(_ini_config)
CARD_OPTIONS, CARD_TEMPLATES = load_card_settings(_ini_config.get('参数卡', '预设', fallback=''))
FRAME_SIZES = load_frame_sizes(_ini_config)
STAMP_POSITION = parse_position(get_config_value('时间印', '位置', 'bottom-right'))
STAMP_DATE_ONLY = get_config_value('时间印', '仅日期', False, 'bool')
STAMP_SCALE = get_config_value('时间印', '字号百分比', 100, 'int')
STAMP_INK = get_config_value('时间印', '颜色', '琥珀橙')

# 确保必要变量存在
if 'DEFAULT_LOGO' not in dir():
    DEFAULT_LOGO = ''
if 'LOGO_PARAMS_SPACING_RATIO' not in dir():
    LOGO_PARAMS_SPACING_RATIO = 0.03
if 'VERTICAL_OFFSET_RATIO' not in dir():
    VERTICAL_OFFSET_RATIO = 0.15
if 'TRANSPARENT_TEXT_COLOR' not in dir():
    TRANSPARENT_TEXT_COLOR = (255, 255, 255)
TRANSPARENT_TEXT_COLOR = parse_color(get_config_value('半透明水印', '文字颜色', TRANSPARENT_TEXT_COLOR))
if 'TRANSPARENT_MARGIN_RATIO' not in dir():
    TRANSPARENT_MARGIN_RATIO = 0.02
if 'BLUR_BOTTOM_RATIO_MULTIPLIER' not in dir():
    BLUR_BOTTOM_RATIO_MULTIPLIER = 1.8
if 'BLUR_BRIGHTNESS_FACTOR' not in dir():
    BLUR_BRIGHTNESS_FACTOR = 0.85
if 'BLUR_DOWNSAMPLE_FACTOR' not in dir():
    BLUR_DOWNSAMPLE_FACTOR = 4
if 'OUTPUT_FILENAME_FORMAT' not in dir():
    OUTPUT_FILENAME_FORMAT = '{name}_{style}_watermark'
if 'OVERWRITE_EXISTING' not in dir():
    OVERWRITE_EXISTING = False

# ========== 控制台窗口显示控制（仅exe模式生效） ==========
# 源码运行时始终显示控制台，方便调试；exe模式按配置隐藏
CONSOLE_HIDDEN = False
if getattr(sys, 'frozen', False) and not SHOW_CONSOLE_WINDOW:
    CONSOLE_HIDDEN = True
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # 0 = SW_HIDE
    except Exception:
        pass

# 支持的图片格式
IMAGE_FORMATS = {'.jpg', '.jpeg', '.png', '.tiff', '.bmp'}
SUPPORTED_FORMATS = IMAGE_FORMATS | RAW_FORMATS
PHOTO_FILE_FILTER = ' '.join(f'*{ext}' for ext in sorted(SUPPORTED_FORMATS))


def developed_suffix(path):
    return '.jpg' if is_raw(path) else Path(path).suffix


def developed_stem(path):
    """RAW 默认成品名保留来源扩展名，避免和同名 JPG 成品相互覆盖。"""
    source = Path(path)
    return source.name if is_raw(source) else source.stem


def _strip_company_suffixes(brand_upper: str) -> str:
    """去掉品牌名里的公司后缀词（CORPORATION/CORP./INC./LTD.）。

    用于「品牌名与相机型号开头做前缀匹配」前的清洗
    （如 NIKON CORPORATION → NIKON）；read_exif 与 wordmark 样式共用。
    """
    for word in ['CORPORATION', 'CORP.', 'INC.', 'LTD.']:
        brand_upper = brand_upper.replace(word, '')
    return brand_upper.strip()


def read_exif(image_path: str) -> Dict[str, str]:
    """
    读取照片的EXIF信息

    Args:
        image_path: 图片文件路径

    Returns:
        包含EXIF信息的字典
    """
    exif_data = {
        'captured': '',
        'camera': '',
        'lens': '',
        'aperture': '',
        'shutter': '',
        'iso': '',
        'focal_length': '',
        'datetime': '',
        'orientation': 1,  # 默认方向
        'brand': '',  # 品牌
    }

    try:
        with open(image_path, 'rb') as f:
            tags = exifread.process_file(f, details=False)

        # 方向信息
        if 'Image Orientation' in tags:
            tag = tags['Image Orientation']
            # 优先取原始数值（exifread 的 str() 是文本描述，数值才是权威）
            try:
                values = getattr(tag, 'values', None)
                exif_data['orientation'] = int(values[0])
            except (IndexError, TypeError, ValueError):
                exif_data['orientation'] = None
            if exif_data['orientation'] is None:
                # 兜底：解析文本描述（键名与 exifread 3.x 打印措辞一致）
                orientation_str = str(tag).strip()
                orientation_map = {
                    'Horizontal (normal)': 1,
                    'Rotated 90 CCW': 8,   # 逆时针90度 = EXIF的8
                    'Rotated 180': 3,
                    'Rotated 90 CW': 6,    # 顺时针90度 = EXIF的6
                    'Mirrored horizontal': 2,
                    'Mirrored vertical': 4,
                    'Mirrored horizontal then rotated 90 CCW': 5,
                    'Mirrored horizontal then rotated 90 CW': 7,
                }
                exif_data['orientation'] = orientation_map.get(orientation_str, 1)
                if exif_data['orientation'] != 1:
                    print(f"  EXIF方向: {orientation_str} -> {exif_data['orientation']}")

        # 品牌信息（优先从 Image Make 读取）
        if 'Image Make' in tags:
            make = str(tags['Image Make']).strip()
            exif_data['brand'] = make.upper()
            print(f"  EXIF品牌: {make} -> {exif_data['brand']}")

        # 相机型号
        if 'Image Model' in tags:
            make = str(tags.get('Image Make', '')).strip()
            model = str(tags['Image Model']).strip()
            # 显示规范化：部分相机固件的型号带下划线（如 Z7_2）→ 空格（Z7 2）
            model = model.replace('_', ' ')
            # 精简显示：只保留品牌核心词+型号
            if make and model:
                make_clean = _strip_company_suffixes(make.upper())
                # 如果清理后的品牌词出现在型号开头，只用型号
                if model.upper().startswith(make_clean):
                    exif_data['camera'] = model
                else:
                    exif_data['camera'] = f"{make_clean} {model}" if make_clean else model
            else:
                exif_data['camera'] = model

        # 镜头型号
        if 'EXIF LensModel' in tags:
            exif_data['lens'] = str(tags['EXIF LensModel']).strip()

        # 光圈
        if 'EXIF FNumber' in tags:
            try:
                aperture = tags['EXIF FNumber']
                aperture_str = str(aperture)
                # exifread 返回的格式如 "28/5"
                if '/' in aperture_str:
                    num, den = aperture_str.split('/')
                    f_value = int(num) / int(den)
                    # 整数光圈不显示小数点
                    if f_value == int(f_value):
                        exif_data['aperture'] = f"F{int(f_value)}"
                    else:
                        exif_data['aperture'] = f"F{f_value:.1f}"
                else:
                    f_value = float(aperture_str)
                    if f_value == int(f_value):
                        exif_data['aperture'] = f"F{int(f_value)}"
                    else:
                        exif_data['aperture'] = f"F{f_value:.1f}"
            except (ValueError, ZeroDivisionError):
                exif_data['aperture'] = str(aperture)

        # 快门速度
        if 'EXIF ExposureTime' in tags:
            shutter = tags['EXIF ExposureTime']
            if hasattr(shutter, 'num') and hasattr(shutter, 'den'):
                if shutter.den == 1:
                    # 快门速度 >= 1秒（含恰为 1s，exifread 会约分成 1/1），显示为整数秒
                    exif_data['shutter'] = f"{shutter.num}s"
                elif shutter.num == 1:
                    exif_data['shutter'] = f"1/{shutter.den}s"
                else:
                    exif_data['shutter'] = f"{shutter.num}/{shutter.den}s"
            else:
                exif_data['shutter'] = str(shutter)

        # ISO
        if 'EXIF ISOSpeedRatings' in tags:
            exif_data['iso'] = f"ISO{tags['EXIF ISOSpeedRatings']}"

        # 焦距
        if 'EXIF FocalLength' in tags:
            focal = tags['EXIF FocalLength']
            if hasattr(focal, 'num') and hasattr(focal, 'den'):
                try:
                    focal_mm = focal.num / focal.den
                    exif_data['focal_length'] = f"{focal_mm:.0f}mm"
                except (ZeroDivisionError, ValueError, TypeError):
                    pass  # 畸形 EXIF：焦距留空，不中断后续字段解析
            else:
                exif_data['focal_length'] = f"{focal}mm"

        # 时间印与日历卡只用有效拍摄时间，旧文字模板继续沿用原来的回退规则。
        for tag in ('EXIF DateTimeOriginal', 'EXIF DateTimeDigitized'):
            captured = capture_stamp.normalize(tags.get(tag))
            if captured:
                exif_data['captured'] = captured
                break
        for tag in ['EXIF DateTimeOriginal', 'EXIF DateTimeDigitized', 'Image DateTime']:
            if tag in tags:
                exif_data['datetime'] = str(tags[tag]).strip()
                exif_data['capture_date'] = exif_data['datetime'][:10].replace(':', '-')
                break
        if not exif_data['datetime']:
            ctime = os.path.getctime(image_path)
            exif_data['datetime'] = datetime.fromtimestamp(ctime).strftime('%Y:%m:%d %H:%M:%S')

        # 输出识别结果
        print(f"  相机: {exif_data.get('camera', '未识别')}")
        print(f"  镜头: {exif_data.get('lens', '未识别')}")
        print(f"  参数: {exif_data.get('aperture', '-')} {exif_data.get('shutter', '-')} {exif_data.get('iso', '-')} {exif_data.get('focal_length', '-')}")

        # 文件夹名（用于模板 {文件夹}）
        exif_data['folder'] = Path(image_path).parent.name

    except Exception as e:
        print(f"[警告] 未找到EXIF信息: {e}")
        print(f"   提示：手机照片可能需要先关闭'优化存储'功能")

    return exif_data


def format_template(template: str, exif_data: Dict[str, str]) -> str:
    """
    根据模板格式化EXIF数据

    Args:
        template: 模板字符串，如 "{相机} | {焦距} {光圈}"
        exif_data: EXIF数据字典

    Returns:
        格式化后的字符串
    """
    # 日期格式化：2026:07:26 -> 2026-07-26
    date_str = exif_data.get('datetime', '')
    if date_str:
        date_str = date_str.replace(':', '-', 2)[:10]

    replacements = {
        '{相机}': exif_data.get('camera', ''),
        '{镜头}': exif_data.get('lens', ''),
        '{焦距}': exif_data.get('focal_length', ''),
        '{光圈}': exif_data.get('aperture', ''),
        '{快门}': exif_data.get('shutter', ''),
        '{ISO}': exif_data.get('iso', ''),
        '{日期}': date_str,
        '{品牌}': exif_data.get('brand', ''),
        '{文件夹}': exif_data.get('folder', ''),   # 照片所在文件夹名
    }

    result = template
    for key, value in replacements.items():
        result = result.replace(key, value)

    # 清理多余空格
    result = ' '.join(result.split())

    # 如果只剩分隔符号（如 "|"），说明没有可显示的内容，返回空
    if not any(ch.isalnum() for ch in result):
        return ''

    return result


# 字体缓存
_font_cache = {}

def get_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """
    获取字体，优先使用系统字体

    Args:
        size: 字体大小
        bold: 是否使用粗体

    Returns:
        字体对象
    """
    # 检查缓存
    cache_key = (size, bold)
    if cache_key in _font_cache:
        return _font_cache[cache_key]

    # 字体路径列表
    font_paths = []

    # 如果配置了字体路径，优先使用
    if FONT_PATH and Path(FONT_PATH).exists():
        font_paths.append(FONT_PATH)

    # Windows系统字体路径（粗体用 msyhbd.ttc）
    font_paths.extend([
        'C:/Windows/Fonts/msyhbd.ttc' if bold else 'C:/Windows/Fonts/msyh.ttc',  # 微软雅黑
        'C:/Windows/Fonts/simhei.ttf',     # 黑体
        'C:/Windows/Fonts/simsun.ttc',     # 宋体
        'C:/Windows/Fonts/arial.ttf',      # Arial
    ])

    for font_path in font_paths:
        try:
            font = ImageFont.truetype(font_path, size)
            _font_cache[cache_key] = font
            return font
        except (IOError, OSError):
            continue

    # 如果都失败，使用默认字体
    default_font = ImageFont.load_default()
    _font_cache[cache_key] = default_font
    return default_font


# ========== 签名字体（自定义文字/签名专用，缺字回退全局字体）==========

_sig_warned = False


def _warn_signature_font(reason):
    """签名字体用不上时在控制台提示一次；出图不受影响（签名沿用全局字体）。"""
    global _sig_warned
    if not _sig_warned:
        _sig_warned = True
        print(f'  [警告] {reason}')


def _signature_font(reference_font):
    """签名/自定义文字用的字体，字号与 reference_font 相同。

    返回 (签名字体, 兜底字体)。设置为「跟随全局字体」，或选中的内置字体文件缺失/
    损坏（控制台提示一次）时返回 (None, None)——调用方沿用原画法，所以默认设置下
    出图与旧版逐像素相同。内置字体没收录的字（生僻字、emoji）由兜底字体（就是
    reference_font）补上，不会显示成方框。
    """
    path, reason = signature_fonts.resolve(SIGNATURE_FONT)
    if not path:
        if SIGNATURE_FONT and SIGNATURE_FONT != signature_fonts.DEFAULT_KEY:
            _warn_signature_font(reason)
        return None, None
    try:
        return signature_fonts.load(path, getattr(reference_font, 'size', 12)), reference_font
    except signature_fonts.SignatureFontError as e:
        _warn_signature_font(e)
        return None, None


def _signature_runs(text, sep, signature, font):
    """把正文 text 和签名 signature 排成一行，返回 [(文字, 字体), ...]。

    签名字体为「跟随全局字体」时用 sep 连成一段，与旧版写法完全一致；选了签名
    字体时签名单独成段（缺字再拆给兜底字体），正文和分隔符仍是全局字体 font。
    只画签名时 text 传空即可。
    """
    sig_font, sig_fb = _signature_font(font)
    if not signature or sig_font is None:
        joined = sep.join(part for part in (text, signature) if part)
        return [(joined, font)] if joined else []
    return ([(text, font), (sep, font)] if text else []) + \
        signature_fonts.expand_runs(signature, sig_font, sig_fb)


def _measure_line(draw, runs):
    """一行 runs 的墨迹框（行首在原点）：(x0, y0, x1, y1)；空行返回 (0, 0, 0, 0)。"""
    if not runs:
        return (0, 0, 0, 0)
    if len(runs) == 1:
        return draw.textbbox((0, 0), runs[0][0], font=runs[0][1])
    return signature_fonts.measure_runs(runs)


def _draw_line(draw, runs, xy, fill):
    """在 xy（左上锚点）画一行 runs。只有一段时就是原来的 draw.text，逐像素不变。"""
    if not runs:
        return None
    if len(runs) == 1:
        draw.text(xy, runs[0][0], fill=fill, font=runs[0][1])
        return None
    return signature_fonts.draw_runs(draw, xy, runs, fill)


def get_logo_by_brand(brand: str, logo_dir: str = '') -> str:
    """
    根据相机品牌自动选择对应的Logo

    Args:
        brand: 相机品牌（如 NIKON, CANON, SONY, FUJIFILM）
        logo_dir: Logo文件所在目录

    Returns:
        Logo文件路径
    """
    # 品牌到Logo文件的映射（短关键字放前面，避免先匹配长的失败）
    brand_logo_map = {
        'NIKON': 'nikon_logo.png',
        'CANON': 'canon_logo.png',
        'SONY': 'sony_logo.png',
        'FUJI': 'fuji_logo.png',
        'HASSELBLAD': 'hasselblad_logo.png',
        'OLYMPUS': 'olympus_logo.png',
        'OM DIGITAL': 'olympus_logo.png',  # OM System（前身奥林巴斯）
        'OM SYSTEM': 'olympus_logo.png',   # OM System
        'PENTAX': 'pentax_logo.png',
        'RICOH': 'ricoh_logo.png',           # 理光独立Logo
        'LEICA': 'leica_logo.png',           # 徕卡
        'PANASONIC': 'panasonic_logo.png',
        # 手机/无人机品牌（可自行放入对应 logo 文件）
        'XIAOMI': 'xiaomi.png',
        'HUAWEI': 'huawei-color.png',
        'HONOR': 'honor_logo.png',
        'APPLE': 'apple_logo.png',
        'IPHONE': 'apple_logo.png',
        'DJI': 'dji_logo.png',
        'SAMSUNG': 'samsung_logo.png',
        'GOOGLE': 'google_logo.png',
        'VIVO': 'vivo.png',
        'OPPO': 'Oppo-Logo.wine.png',
    }

    # 清理品牌名称
    brand_upper = brand.upper().strip()

    # Logo所在目录（默认为 logos/，优先 exe 旁，其次 exe 内嵌）
    logo_base = Path(logo_dir) if logo_dir else Path(resource_path('logos'))

    # 查找匹配的Logo
    print(f"  品牌匹配: brand_upper=[{brand_upper}], logo_base=[{logo_base}]")
    for key, logo_file in brand_logo_map.items():
        if key in brand_upper:
            logo_path = logo_base / logo_file
            print(f"  匹配到: key=[{key}], logo_file=[{logo_file}], exists={logo_path.exists()}")
            if logo_path.exists():
                return str(logo_path)
            else:
                print(f"  Logo文件不存在: {logo_path}")

    # 未匹配到品牌，返回空（不使用Logo）
    print(f"  未匹配到品牌Logo: {brand_upper}")
    return ''


# 品牌 → 官方LOGO字标（透明PNG，从品牌LOGO抠出的文字）映射
BRAND_WORDMARK_MAP = {
    'NIKON': 'nikon.png',
    'CANON': 'canon.png',
    'SONY': 'sony.png',
    'FUJI': 'fuji.png',
    'HASSELBLAD': 'hasselblad.png',
    'OLYMPUS': 'olympus.png',
    'OM DIGITAL': 'olympus.png',
    'OM SYSTEM': 'olympus.png',
    'PENTAX': 'pentax.png',
    'RICOH': 'ricoh.png',
    'LEICA': 'leica.png',
    'PANASONIC': 'panasonic.png',
    'XIAOMI': 'xiaomi.png',
    'HUAWEI': 'huawei.png',
    'APPLE': 'apple.png',
    'IPHONE': 'apple.png',
    'DJI': 'dji.png',
    'VIVO': 'vivo.png',
    'OPPO': 'oppo.png',
}


def get_wordmark_path(brand: str) -> str:
    """品牌对应的官方LOGO字标路径（assets/wordmarks/，透明PNG），无则返回空"""
    brand_upper = (brand or '').upper().strip()
    if not brand_upper:
        return ''
    wm_dir = Path(resource_path('assets/wordmarks'))
    for key, fname in BRAND_WORDMARK_MAP.items():
        if key in brand_upper:
            p = wm_dir / fname
            if p.exists():
                return str(p)
    return ''


def auto_rotate_image(image: Image.Image, orientation: int) -> Image.Image:
    """
    根据EXIF方向信息自动旋转图片（与 Pillow exif_transpose 权威映射一致）

    Args:
        image: 原始图片
        orientation: EXIF方向值

    Returns:
        旋转后的图片
    """
    ops = {
        2: lambda im: im.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
        3: lambda im: im.transpose(Image.Transpose.ROTATE_180),
        4: lambda im: im.transpose(Image.Transpose.FLIP_TOP_BOTTOM),
        5: lambda im: im.transpose(Image.Transpose.TRANSPOSE),
        6: lambda im: im.transpose(Image.Transpose.ROTATE_270),
        7: lambda im: im.transpose(Image.Transpose.TRANSVERSE),
        8: lambda im: im.transpose(Image.Transpose.ROTATE_90),
    }
    op = ops.get(orientation)
    if op is None:
        return image
    return op(image)


def create_frame_canvas(size: Tuple[int, int], base_color: Tuple[int, int, int]) -> Image.Image:
    """
    创建水印边框画布：
    - 未设置背景图：纯色画布
    - 设置了背景图：图片铺满画布（居中裁剪），并按配置的透明度与底色混合（半透明）

    Args:
        size: 画布尺寸 (宽, 高)
        base_color: 底色 (R, G, B)

    Returns:
        画布图片
    """
    canvas = Image.new('RGB', size, base_color)
    bg_path = BORDER_BACKGROUND_IMAGE
    if bg_path and Path(bg_path).exists():
        try:
            bg = Image.open(bg_path).convert('RGB')
            target_w, target_h = size
            # cover 缩放：等比放大铺满，超出部分居中裁剪
            scale = max(target_w / bg.width, target_h / bg.height)
            new_w = max(target_w, int(bg.width * scale))
            new_h = max(target_h, int(bg.height * scale))
            bg = bg.resize((new_w, new_h), Image.Resampling.LANCZOS)
            left = (new_w - target_w) // 2
            top = (new_h - target_h) // 2
            bg = bg.crop((left, top, left + target_w, top + target_h))
            # 按透明度与底色混合
            alpha = max(0, min(255, BORDER_BACKGROUND_OPACITY)) / 255.0
            canvas = Image.blend(canvas, bg, alpha)
            print(f"  边框背景图: {Path(bg_path).name} (透明度: {int(alpha * 255)})")
        except Exception as e:
            print(f"  [警告] 背景图加载失败: {e}，使用纯色背景")
    return canvas


def trim_logo_margins(logo: Image.Image) -> Image.Image:
    """
    裁剪 logo 四周的空白边距，让 logo 内容尽量占满边框高度。

    原因：半透明/高清版品牌 logo（如哈苏 2048x2048 白底图）四周留白很多，
    直接按高度缩放会导致 logo 实际看起来很小。裁剪后内容会变大、更清晰。

    - RGBA 图：按透明通道裁剪
    - RGB 图（白底等）：按与角落背景色的差异裁剪（容差 30）
    """
    try:
        if logo.mode == 'RGBA':
            bbox = logo.split()[3].getbbox()
        else:
            w, h = logo.size
            rgba = logo.convert('RGBA')
            # 取四角颜色中出现最多的作为背景色（兼容白底/浅色底）
            corners = [rgba.getpixel((min(2, w - 1), min(2, h - 1))),
                       rgba.getpixel((max(0, w - 3), min(2, h - 1))),
                       rgba.getpixel((min(2, w - 1), max(0, h - 3))),
                       rgba.getpixel((max(0, w - 3), max(0, h - 3)))]
            bg_rgb = [c[:3] for c in corners]
            bg = max(set(bg_rgb), key=bg_rgb.count)

            # 与背景色的差异掩码（快速：用 ImageChops 计算，避免 Python 逐像素循环）
            bg_img = Image.new('RGB', logo.size, bg)
            diff = ImageChops.difference(logo.convert('RGB'), bg_img)
            # 取 RGB 三通道最大差异
            r, g, b = diff.split()
            maxdiff = ImageChops.lighter(ImageChops.lighter(r, g), b)
            mask = maxdiff.point(lambda v: 255 if v > 30 else 0)
            bbox = mask.getbbox()

        if not bbox:
            return logo

        # 留少量边距，避免贴边
        pad_x = max(2, (bbox[2] - bbox[0]) // 80)
        pad_y = max(2, (bbox[3] - bbox[1]) // 80)
        left = max(0, bbox[0] - pad_x)
        top = max(0, bbox[1] - pad_y)
        right = min(logo.width, bbox[2] + pad_x)
        bottom = min(logo.height, bbox[3] + pad_y)
        return logo.crop((left, top, right, bottom))
    except Exception as e:
        print(f"  [警告] Logo边距裁剪失败，使用原图: {e}")
        return logo


def apply_white_border(
    image: Image.Image,
    exif_data: Dict[str, str],
    custom_text: str = '',
    logo_path: str = '',
) -> Image.Image:
    """
    应用白底黑字条形边框样式（尼康/佳能风格）

    布局：
    - 左上：镜头型号
    - 左下：相机型号
    - 右侧：Logo + 拍摄参数 + 日期时间

    Args:
        image: 原始图片
        exif_data: EXIF数据
        custom_text: 自定义文字
        logo_path: logo图片路径（可选）

    Returns:
        添加边框后的图片
    """
    width, height = image.size
    # 边框高度按短边计算：竖版照片白条不会过粗（与横版比例一致）
    border_height = int(min(width, height) * BORDER_HEIGHT_RATIO)

    # ========== 使用全局布局参数 ==========
    left_margin = int(width * LEFT_MARGIN_RATIO)
    right_margin = int(width * RIGHT_MARGIN_RATIO)
    logo_params_spacing = int(width * LOGO_PARAMS_SPACING_RATIO)
    vertical_offset = int(border_height * VERTICAL_OFFSET_RATIO)

    # 字体设置
    font_size = max(16, border_height // FONT_SIZE_RATIO)
    font = get_font(font_size)
    font_bold = get_font(font_size + 2)

    # ========== 计算位置 ==========
    margin_top = height + vertical_offset
    right_x = width - right_margin

    # 创建新图片（原图 + 底部边框），底色支持自定义半透明背景图
    new_height = height + border_height
    new_image = create_frame_canvas((width, new_height), COLOR_BORDER)

    # 粘贴原图
    new_image.paste(image, (0, 0))

    # 绘制文字
    draw = ImageDraw.Draw(new_image)

    # ========== 右侧布局计算：参数 + Logo（先算位置，供左侧文字截断用） ==========
    params_text = format_template(TEMPLATE_PARAMS, exif_data)
    datetime_text = format_template(TEMPLATE_DATE, exif_data)

    # 参数（第一行右侧，右对齐）
    params_x = right_x  # 默认右对齐
    if params_text:
        bbox = draw.textbbox((0, 0), params_text, font=font_bold)
        text_width = bbox[2] - bbox[0]
        params_x = right_x - text_width

    # 加载Logo并定位（参数左侧）
    logo_width = 0
    logo_x = params_x  # 无Logo时左侧文字右边界 = 参数左边界
    if logo_path and Path(logo_path).exists():
        try:
            logo = Image.open(logo_path)
            # P模式（调色板）转 RGBA，保证透明通道正常（如 huawei-color.png）
            if logo.mode == 'P':
                logo = logo.convert('RGBA')
            print(f"  Logo文件: {Path(logo_path).name} (原始尺寸: {logo.width}x{logo.height})")

            # 裁剪 logo 四周空白边距（修复哈苏等白底大图 logo 显示过小的问题）
            logo = trim_logo_margins(logo)

            # 调整logo大小（高度按配置比例，宽度等比）
            logo_height = int(border_height * LOGO_HEIGHT_RATIO)
            logo_ratio = logo_height / logo.height
            logo_width = int(logo.width * logo_ratio)

            # 宽度上限：横排文字类 logo（如奥林巴斯/佳能）裁剪后会很宽，
            # 限制其宽度不超过照片宽度的 25%，避免占据整条边框
            max_logo_width = int(width * 0.25)
            if logo_width > max_logo_width:
                logo_width = max_logo_width
                logo_height = max(8, int(logo_width * logo.height / logo.width))
                print(f"  Logo宽度超限，按宽度缩放: {logo_width}x{logo_height}")

            logo = logo.resize((logo_width, logo_height), Image.Resampling.LANCZOS)

            # Logo位置（参数左侧）
            logo_x = params_x - logo_width - logo_params_spacing
            logo_y = height + (border_height - logo_height) // 2

            print(f"  Logo缩放后: {logo_width}x{logo_height}, 位置: ({logo_x}, {logo_y})")

            # 确保logo不会超出左边界
            if logo_x < left_margin:
                print(f"  警告: Logo位置超出左边界，调整到左边距")
                logo_x = left_margin

            new_image.paste(logo, (logo_x, logo_y), logo if logo.mode == 'RGBA' else None)
        except Exception as e:
            print(f"  [警告] Logo加载失败: {e}")
            print(f"     提示：将使用文字水印替代")
            logo_x = params_x

    # ========== 左侧文字（超宽自动截断，避免与右侧Logo/参数重叠） ==========
    line1_text = format_template(TEMPLATE_LINE1, exif_data)
    line2_text = format_template(TEMPLATE_LINE2, exif_data)

    # 左侧文字可用宽度 = 左边界 到 Logo（或参数）左侧
    left_text_max_x = logo_x - logo_params_spacing
    if left_text_max_x <= left_margin + 30:
        left_text_max_x = logo_x
    left_avail = left_text_max_x - left_margin

    def _truncate(text, fnt):
        """超宽文本截断并加省略号，避免与Logo重叠"""
        if not text:
            return text
        bbox = draw.textbbox((0, 0), text, font=fnt)
        if bbox[2] - bbox[0] <= left_avail or left_avail < 40:
            return text
        result = text
        while result and draw.textbbox((0, 0), result + '…', font=fnt)[2] > left_avail:
            result = result[:-1]
        return result + '…'

    line1_text = _truncate(line1_text, font_bold)
    line2_text = _truncate(line2_text, font)

    # 垂直对齐计算
    if STRIP_VALIGN == '上':
        text_y = height + 4
    elif STRIP_VALIGN == '下':
        text_y = height + border_height - font_size * 2 - LINE_SPACING - 4
    else:  # 中
        text_y = margin_top

    # 第一行（深色）
    if line1_text:
        draw.text(
            (left_margin, text_y),
            line1_text,
            fill=COLOR_CAMERA,
            font=font_bold,
        )

    # 第二行（灰色）
    if line2_text:
        draw.text(
            (left_margin, text_y + font_size + LINE_SPACING),
            line2_text,
            fill=COLOR_LENS,
            font=font,
        )

    # ========== 右侧绘制：参数 + 日期 ==========
    # 绘制参数（第一行右侧，最前面）
    if params_text:
        draw.text(
            (params_x, margin_top),
            params_text,
            fill=COLOR_PARAMS,
            font=font_bold,
        )

    # 绘制日期时间 + 自定义文字（第二行右侧，整行右对齐；签名可换字体）
    # format_template 已把 {日期} 规范为 YYYY-MM-DD，这里不再二次替换/截断；
    # 否则自定义模板里日期以外的文字（含冒号或超 10 字）会被误伤
    date_runs = _signature_runs(datetime_text, '  ', custom_text, font)
    if date_runs:
        bbox = _measure_line(draw, date_runs)
        date_x = right_x - (bbox[2] - bbox[0])
        _draw_line(draw, date_runs, (date_x, margin_top + font_size + LINE_SPACING), COLOR_DATE)

    return new_image


def apply_transparent_watermark(
    image: Image.Image,
    text: str,
    position: str | tuple[float, float] = '',
    opacity: int = 0,
    font_ratio: float = 0.0,
    text_color: Tuple[int, int, int] = None,
    margin_ratio: float = 0.0,
    signature: str = '',
    *,
    _preview_layers: dict | None = None,
) -> Image.Image:
    """
    应用半透明水印样式

    Args:
        image: 原始图片
        text: 水印文字
        position: 四角位置，或可移动范围内的两个相对坐标
        opacity: 透明度（0-255）
        font_ratio: 字体大小比例（相对于图片宽度）
        text_color: 文字颜色 (R, G, B)，None则使用配置默认值
        margin_ratio: 边距比例（相对于图片宽度）
        signature: 签名，追加在 text 后面（空格隔开）；选了签名字体时单独成段

    Returns:
        添加水印后的图片
    """
    # 使用配置默认值
    if not position:
        position = TRANSPARENT_POSITION
    position = parse_position(position)
    if opacity <= 0:
        opacity = TRANSPARENT_OPACITY
    if font_ratio <= 0:
        font_ratio = TRANSPARENT_FONT_RATIO
    if text_color is None:
        text_color = TRANSPARENT_TEXT_COLOR
    if margin_ratio <= 0:
        margin_ratio = TRANSPARENT_MARGIN_RATIO

    # 创建透明图层
    overlay = Image.new('RGBA', image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    width, height = image.size
    font_size = max(16, int(width * font_ratio))
    font = get_font(font_size)

    # 签名追加在文字后面：跟随全局字体时并成一段（与旧版一致），否则签名单独成段
    runs = _signature_runs(text, ' ', signature, font)

    # 计算文字尺寸
    bbox = _measure_line(draw, runs)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]

    # 计算位置（带边距）
    margin = int(width * margin_ratio)
    positions = {
        'top-left': (margin, margin),
        'top-right': (width - text_width - margin, margin),
        'bottom-left': (margin, height - text_height - margin),
        'bottom-right': (width - text_width - margin, height - text_height - margin),
    }
    left = min(margin, max(0, (width - text_width) // 2))
    top = min(margin, max(0, (height - text_height) // 2))
    span_x = max(0, width - text_width - 2 * left)
    span_y = max(0, height - text_height - 2 * top)
    if position in positions:
        x, y = positions[position]
    else:
        px, py = position if isinstance(position, tuple) else POSITION_RATIOS[position]
        x = left + round(px * span_x) - bbox[0]
        y = top + round(py * span_y) - bbox[1]

    # 绘制阴影（透明度钳制在 0-255，防止输入超范围值时报错）
    opacity = max(0, min(255, int(opacity)))
    shadow_offset = max(1, font_size // 20)
    _draw_line(draw, runs, (x + shadow_offset, y + shadow_offset), (0, 0, 0, opacity // 2))

    # 绘制文字
    r, g, b = text_color
    _draw_line(draw, runs, (x, y), (r, g, b, opacity))

    if _preview_layers is not None and text_width > 0 and text_height > 0:
        _preview_layers.update(base=image, overlay=overlay, size=image.size,
                               bounds=(x + bbox[0], y + bbox[1], x + bbox[2], y + bbox[3]),
                               travel=(left, top, span_x, span_y))

    # 合并图层
    if image.mode != 'RGBA':
        image = image.convert('RGBA')
    result = Image.alpha_composite(image, overlay)

    # 转回RGB
    return result.convert('RGB')


def apply_color_border(
    image: Image.Image,
    exif_data: Dict[str, str],
    custom_text: str = '',
    border_color: Tuple[int, int, int] = None,
    text_color: Tuple[int, int, int] = None,
    border_side_ratio: float = 0.0,
    border_bottom_ratio: float = 0.0,
    *, with_text=True,
) -> Image.Image:
    """
    应用纯色边框+文字样式

    Args:
        image: 原始图片
        exif_data: EXIF数据
        custom_text: 自定义文字
        border_color: 边框颜色，None则使用配置默认值
        text_color: 文字颜色，None则使用配置默认值
        border_side_ratio: 左右两侧边框宽度比例
        border_bottom_ratio: 底部边框宽度比例

    Returns:
        添加边框后的图片
    """
    # 使用配置默认值
    if border_color is None:
        border_color = BORDER_FRAME_COLOR
    if text_color is None:
        text_color = BORDER_TEXT_COLOR
    if border_side_ratio <= 0:
        border_side_ratio = BORDER_SIDE_RATIO
    if border_bottom_ratio <= 0:
        border_bottom_ratio = BORDER_BOTTOM_RATIO

    width, height = image.size
    border_size = int(width * border_side_ratio)
    bottom_border = int(width * border_bottom_ratio)

    # 计算新图片尺寸
    new_width = width + 2 * border_size
    new_height = height + border_size + bottom_border

    # 创建新图片（底色支持自定义半透明背景图）
    new_image = create_frame_canvas((new_width, new_height), border_color)

    # 粘贴原图
    new_image.paste(image, (border_size, border_size))
    if not with_text:
        return new_image

    # 绘制文字
    draw = ImageDraw.Draw(new_image)
    font_size = max(12, bottom_border // 3)
    font = get_font(font_size)

    # 组合显示文本（使用模板）；签名跟在参数后面，选了签名字体时单独成段
    display_runs = _signature_runs(format_template(TEMPLATE_BORDER, exif_data), ' | ', custom_text, font)

    if display_runs:
        # 居中显示
        bbox = _measure_line(draw, display_runs)
        x = (new_width - (bbox[2] - bbox[0])) // 2
        y = height + border_size + (bottom_border - font_size) // 2
        _draw_line(draw, display_runs, (x, y), text_color)

    return new_image


def apply_blur_border(
    image: Image.Image,
    exif_data: Dict[str, str],
    custom_text: str = '',
    border_ratio: float = 0.0,
    blur_intensity: int = 0,
    text_color: Tuple[int, int, int] = None,
    text_shadow: bool = True,
    *, with_text=True,
) -> Image.Image:
    """
    应用模糊边框样式
    把原图放大做模糊背景，再把清晰原图叠上去

    Args:
        image: 原始图片
        exif_data: EXIF数据
        custom_text: 自定义文字
        border_ratio: 边框宽度比例（相对于图片宽度）
        blur_intensity: 背景模糊强度
        text_color: 文字颜色
        text_shadow: 是否添加文字阴影

    Returns:
        添加边框后的图片
    """
    from PIL import ImageEnhance, ImageFilter, ImageOps

    # 使用配置默认值
    if border_ratio <= 0:
        border_ratio = BLUR_BORDER_RATIO
    if blur_intensity <= 0:
        blur_intensity = BLUR_INTENSITY
    if text_color is None:
        text_color = BLUR_TEXT_COLOR

    width, height = image.size
    border_size = int(width * border_ratio)
    bottom_border = int(width * border_ratio * BLUR_BOTTOM_RATIO_MULTIPLIER)  # 底部更宽，放文字

    # 计算新图片尺寸
    new_width = width + 2 * border_size
    new_height = height + border_size + bottom_border

    # ========== 创建模糊背景 ==========

    # 背景按原比例铺满画布。模糊半径随短边缩放，使预览和高分辨率导出观感接近。
    scale = 1 / max(BLUR_DOWNSAMPLE_FACTOR, max(new_width, new_height) / 768)
    bg_size = (max(1, round(new_width * scale)), max(1, round(new_height * scale)))
    bg_image = ImageOps.fit(image, bg_size, method=Image.Resampling.LANCZOS)
    radius = blur_intensity * min(bg_size) / 320
    bg_image = bg_image.filter(ImageFilter.GaussianBlur(radius=radius))
    bg_image = ImageEnhance.Brightness(bg_image).enhance(BLUR_BRIGHTNESS_FACTOR)

    # 圆角照片向下投出一层软阴影，和背景一起低分辨率合成。
    corner_radius = int(min(width * BLUR_CORNER_RADIUS, min(width, height) / 2))
    shadow = Image.new('L', bg_size)
    offset = min(width, height) * 0.016
    shadow_box = tuple(round(coord * scale) for coord in (
        border_size, border_size + offset, border_size + width - 1,
        border_size + offset + height - 1,
    ))
    ImageDraw.Draw(shadow).rounded_rectangle(
        shadow_box, radius=round(corner_radius * scale), fill=100,
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(min(width, height) * scale * 0.026))
    bg_image.paste(0, (0, 0, *bg_size), shadow)
    bg_image = bg_image.resize((new_width, new_height), Image.Resampling.BICUBIC)

    # 主体以原尺寸贴回，只有圆角处露出背景。
    corner_mask = Image.new('L', (width, height), 0)
    mask_draw = ImageDraw.Draw(corner_mask)
    mask_draw.rounded_rectangle(
        [(0, 0), (width - 1, height - 1)],
        radius=corner_radius,
        fill=255
    )

    bg_image.paste(image, (border_size, border_size), corner_mask)
    if not with_text:
        return bg_image

    new_image = bg_image

    # ========== 绘制文字 ==========
    draw = ImageDraw.Draw(new_image)
    font_size = max(12, bottom_border // 5)
    font = get_font(font_size)

    # 使用模板格式化文本
    line1_text = format_template(TEMPLATE_BLUR, exif_data)
    line2_text = format_template(TEMPLATE_BLUR_LINE2, exif_data)

    # 计算垂直起始位置
    text_block_height = font_size * 2 + 8
    y_start = height + border_size + (bottom_border - text_block_height) // 2

    # ========== 绘制文字（阴影画在独立 RGBA 层再合成） ==========
    # 注意：bg_image 是 RGB 模式，直接 fill=(0,0,0,180) 会被丢弃 alpha，
    # 变成不透明黑色鬼影字；必须先在透明层上作画，模糊后 alpha_composite。
    if text_shadow:
        shadow_layer = Image.new('RGBA', new_image.size, (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow_layer)
    else:
        shadow_draw = None

    def _shadow(runs, x, y):
        if shadow_draw:
            offset = max(1, font_size // 15)
            _draw_line(shadow_draw, runs, (x + offset, y + offset), (0, 0, 0, 170))

    # 居中 x 只依赖这一行的内容，算一次存进行里，避免合成时重复 textbbox
    def _center_x(runs):
        bbox = _measure_line(draw, runs)
        return (new_width - (bbox[2] - bbox[0])) // 2

    rows = []
    if line1_text:
        runs = [(line1_text, font)]
        x1 = _center_x(runs)
        _shadow(runs, x1, y_start)
        rows.append((runs, x1, y_start))
    if line2_text:
        y2 = y_start + font_size + 6
        runs = [(line2_text, font)]
        x2 = _center_x(runs)
        _shadow(runs, x2, y2)
        rows.append((runs, x2, y2))
    if custom_text:
        # 第三行签名：比参数行小一号，可换签名字体
        custom_font = get_font(max(12, font_size - 2))
        runs = _signature_runs('', '', custom_text, custom_font)
        y3 = y_start + (font_size + 6) * 2
        x3 = _center_x(runs)
        _shadow(runs, x3, y3)
        rows.append((runs, x3, y3))

    if rows:
        # 阴影/文字墨迹只存在于底部文字条：只对该条带做 RGBA 转换、模糊与合成，
        # 避免整幅图 3 次全图遍历 + 全图高斯模糊（大图上每张可省 1-2 秒）
        blur_radius = max(1.5, font_size * 0.04)
        pad = int(blur_radius * 3) + max(4, font_size // 15) + 2  # 模糊扩散 + 阴影偏移余量
        strip_top = max(0, min(y for _, _, y in rows) - pad)

        strip = new_image.crop((0, strip_top, new_width, new_height)).convert('RGBA')
        if shadow_draw:
            shadow_strip = shadow_layer.crop((0, strip_top, new_width, new_height))
            strip.alpha_composite(shadow_strip.filter(ImageFilter.GaussianBlur(radius=blur_radius)))
        text_draw = ImageDraw.Draw(strip)
        for runs, x, y in rows:
            _draw_line(text_draw, runs, (x, y - strip_top), text_color)
        new_image.paste(strip.convert('RGB'), (0, strip_top))

    return new_image


# ========== 艺术字体样式（art） ==========

# 内置艺术字体（SIL OFL 许可，可再分发；exe 内嵌，exe 旁同名文件优先）
# Montserrat Italic（粗斜几何无衬线，风格接近相机品牌 LOGO 字样）
ART_BUNDLED_FONT = 'assets/fonts/Montserrat-Italic.ttf'
_art_font_cache = {}


def get_art_font(size: int, weight: float = 700.0):
    """
    获取艺术字体（品牌大字用）：
    1. 配置「艺术字体路径」指定的 TTF/OTF（绝对路径或相对程序目录）
    2. 否则用内置 Montserrat Italic（exe 内嵌，粗斜体，风格接近品牌 LOGO）
    3. 都失败时兜底用普通字体（get_font）
    可变字体会尝试加粗（wght 轴 = weight）。
    """
    size = int(max(10, size))
    candidates = []
    if ART_FONT_PATH:
        candidates.append(resource_path(ART_FONT_PATH))
    candidates.append(resource_path(ART_BUNDLED_FONT))
    key = (size, weight, tuple(candidates))
    if key in _art_font_cache:
        return _art_font_cache[key]

    font = None
    for fp in candidates:
        if fp and Path(fp).exists():
            try:
                f = ImageFont.truetype(fp, size)
                try:
                    f.set_variation_by_axes([weight])  # 可变字体加粗
                except Exception:
                    pass
                font = f
                break
            except Exception:
                continue
    if font is None:
        font = get_font(size)  # 兜底：普通字体
    _art_font_cache[key] = font
    return font


# 艺术字体下拉：显示文字 <-> 路径。内置 Montserrat 是留空时的默认，单列一项；
# 其余内置字体存相对程序目录的路径（assets/fonts/…），自定义路径原样显示和保存。
ART_BUNDLED_LABEL = '内置 Montserrat Italic'


def art_font_choices():
    """艺术字体下拉的选项：内置 Montserrat 在最前，之后是其余内置字体（按登记表顺序）"""
    return [ART_BUNDLED_LABEL] + [entry.label for entry in signature_fonts.SIGNATURE_FONTS
                                  # Montserrat 就是留空时的内置默认，不再重复列出
                                  if entry.filename and entry.key != 'montserrat']


def art_font_label(path):
    """艺术字体路径 -> 下拉显示文字：内置字体显示名字，自定义路径原样显示"""
    if not path:
        return ART_BUNDLED_LABEL
    target = os.path.normcase(os.path.abspath(get_base_dir() / path))
    for entry in signature_fonts.SIGNATURE_FONTS:
        if entry.filename and target == os.path.normcase(str(get_base_dir() / 'assets' / 'fonts' / entry.filename)):
            return entry.label
    return path


def art_font_path(label):
    """艺术字体下拉显示文字 -> 路径：内置 Montserrat 存空，其余内置字体存相对路径，自定义路径原样"""
    if label == ART_BUNDLED_LABEL:
        return ''
    for entry in signature_fonts.SIGNATURE_FONTS:
        if entry.filename and entry.label == label:
            return f'assets/fonts/{entry.filename}'
    return label


def _draw_text_with_soft_shadow(img, runs, xy, text_color, text_shadow, opacity=255):
    """在 RGBA 图上画一行带柔和阴影的文字（art/wordmark 样式共用）：
    黑色文字单独成层、高斯模糊后偏移合成，再画彩色文字。
    runs 是 [(文字, 字体), ...]，签名行可以由多段不同字体组成。
    注意 img 必须是 RGBA 模式（直接在 RGB 上画带 alpha 的颜色会丢 alpha）。"""
    from PIL import ImageFilter  # 阴影模糊用
    if not runs:
        return
    size = max(getattr(font, 'size', 0) or 20 for _, font in runs)
    if text_shadow:
        sh = Image.new('RGBA', img.size, (0, 0, 0, 0))
        _draw_line(ImageDraw.Draw(sh), runs, xy, (0, 0, 0, 200 * opacity // 255))
        sh = sh.filter(ImageFilter.GaussianBlur(radius=max(1.5, size * 0.03)))
        off = max(1, size // 25)
        img.alpha_composite(sh, (off, off))
    if opacity == 255:
        _draw_line(ImageDraw.Draw(img), runs, xy, tuple(text_color) + (opacity,))
    else:
        foreground = Image.new('RGBA', img.size)
        _draw_line(ImageDraw.Draw(foreground), runs, xy, tuple(text_color) + (opacity,))
        img.alpha_composite(foreground)


def apply_art_style(
    image: Image.Image,
    exif_data: Dict[str, str],
    custom_text: str = '',
    font_ratio: float = 0.0,
    params_ratio: float = 0.0,
    text_color: Tuple[int, int, int] = None,
    text_shadow: bool = None,
    *,
    position=None,
    _preview_layers=None,
) -> Image.Image:
    """
    应用艺术字体样式（art）
    无边框：照片底部中央叠品牌艺术字（第一行，艺术字体加粗，可自定义字体文件）
    + 拍摄参数（第二行，普通字体）+ 自定义文字（第三行，可选），带柔和阴影

    Args:
        image: 原始图片
        exif_data: EXIF数据
        custom_text: 自定义文字（第三行，可选）
        font_ratio: 第一行字体大小（相对图片宽度，0=用全局 ART_FONT_RATIO）
        params_ratio: 第二行字体大小（0=用全局 ART_PARAMS_RATIO）
        text_color: 文字颜色（None=用全局 ART_TEXT_COLOR）
        text_shadow: 是否柔和阴影（None=用全局 ART_TEXT_SHADOW）

    Returns:
        处理后的图片（尺寸不变）
    """
    if font_ratio <= 0:
        font_ratio = ART_FONT_RATIO
    if params_ratio <= 0:
        params_ratio = ART_PARAMS_RATIO
    if text_color is None:
        text_color = ART_TEXT_COLOR
    if text_shadow is None:
        text_shadow = ART_TEXT_SHADOW
    opacity = max(0, min(255, ART_OPACITY))

    # 第一行：品牌+相机（模板 {相机}，兜底 品牌 → 自定义文字）
    line1_text = format_template(TEMPLATE_ART, exif_data)
    if not line1_text:
        line1_text = exif_data.get('brand') or ''
    if not line1_text:
        line1_text = DEFAULT_TEXT or ''

    # 第二行：拍摄参数
    line2_text = format_template(TEMPLATE_ART_PARAMS, exif_data)

    if not line1_text and not line2_text and not custom_text:
        return image

    width, height = image.size
    img = image.convert('RGBA')
    draw = ImageDraw.Draw(img)

    font1 = get_art_font(max(16, int(width * font_ratio)))
    font2 = get_font(max(12, int(width * params_ratio)))

    # 布局：底部中央（参考图版式：品牌大字在上，参数小字在下）
    gap = max(4, int(width * 0.006))
    sig_runs = _signature_runs('', '', custom_text, font2)
    b1 = draw.textbbox((0, 0), line1_text, font=font1) if line1_text else (0, 0, 0, 0)
    b2 = draw.textbbox((0, 0), line2_text, font=font2) if line2_text else (0, 0, 0, 0)
    b3 = _measure_line(draw, sig_runs)
    h1, h2, h3 = b1[3] - b1[1], b2[3] - b2[1], b3[3] - b3[1]
    block_h = h1 + (gap + h2 if line2_text else 0) + (gap + h3 if custom_text else 0)
    bottom_margin = int(height * 0.045)

    y_cur = height - bottom_margin - block_h
    rows = []
    for runs, bounds in (([(line1_text, font1)] if line1_text else [], b1),
                         ([(line2_text, font2)] if line2_text else [], b2), (sig_runs, b3)):
        if not runs:
            continue
        row_w = bounds[2] - bounds[0]
        row_h = bounds[3] - bounds[1]
        x = (width - row_w) // 2
        rows.append((runs, bounds, x, y_cur, row_w, row_h))
        y_cur += row_h + gap
    left = min(row[2] for row in rows)
    top = rows[0][3]
    right = max(row[2] + row[4] for row in rows)
    bottom = rows[-1][3] + rows[-1][5]
    mx = min(bottom_margin, max(0, (width - (right - left)) // 2))
    my = min(bottom_margin, max(0, (height - (bottom - top)) // 2))
    span_x = max(0, width - (right - left) - 2 * mx)
    span_y = max(0, height - (bottom - top) - 2 * my)
    dx = dy = 0
    if position:
        anchor = parse_position(position)
        px, py = anchor if isinstance(anchor, tuple) else POSITION_RATIOS[anchor]
        dx, dy = mx + round(px * span_x) - left, my + round(py * span_y) - top
    layer = Image.new('RGBA', img.size) if _preview_layers is not None else None
    for runs, bounds, x, y, _, _ in rows:
        anchor = x + dx - bounds[0], y + dy - bounds[1]
        _draw_text_with_soft_shadow(img, runs, anchor, text_color, text_shadow, opacity)
        if layer is not None:
            _draw_text_with_soft_shadow(layer, runs, anchor, text_color, text_shadow, opacity)
    if layer is not None:
        _preview_layers.update(base=image, overlay=layer, size=image.size,
                               bounds=(left + dx, top + dy, right + dx, bottom + dy),
                               travel=(mx, my, span_x, span_y))

    return img.convert('RGB')


def apply_wordmark_style(
    image: Image.Image,
    exif_data: Dict[str, str],
    custom_text: str = '',
    size_ratio: float = 0.0,
    params_ratio: float = 0.0,
    text_color: Tuple[int, int, int] = None,
    text_shadow: bool = None,
) -> Image.Image:
    """
    应用官方LOGO字标样式（wordmark）
    无边框：照片底部中央叠品牌官方LOGO字标图（第一行，统一着色为文字颜色）
    + 机型文字（艺术字体，如 "Z7 2"）+ 拍摄参数（第二行）+ 自定义文字（第三行），带柔和阴影
    品牌未匹配到字标图时，回退为艺术字体文字（apply_art_style）

    Args:
        image: 原始图片
        exif_data: EXIF数据
        custom_text: 自定义文字（第三行，可选）
        size_ratio: 字标高度（相对图片宽度，0=用全局 WORDMARK_RATIO）
        params_ratio: 第二行字体大小（0=用全局 ART_PARAMS_RATIO，与艺术字体共用）
        text_color: 字标/文字颜色（None=用全局 WORDMARK_TEXT_COLOR）
        text_shadow: 是否柔和阴影（None=用全局 WORDMARK_TEXT_SHADOW）

    Returns:
        处理后的图片（尺寸不变）
    """
    if size_ratio <= 0:
        size_ratio = WORDMARK_RATIO
    if params_ratio <= 0:
        params_ratio = ART_PARAMS_RATIO
    if text_color is None:
        text_color = WORDMARK_TEXT_COLOR
    if text_shadow is None:
        text_shadow = WORDMARK_TEXT_SHADOW

    wm_path = get_wordmark_path(exif_data.get('brand', ''))
    if not wm_path:
        print(f"  [官方LOGO] 未找到品牌字标，回退艺术字体（品牌: {exif_data.get('brand', '')}）")
        return apply_art_style(image, exif_data, custom_text,
                               params_ratio=params_ratio,
                               text_color=text_color, text_shadow=text_shadow)

    # 机型部分：camera "NIKON Z7 2" → 去掉品牌前缀 → "Z7 2"
    model_part = ''
    camera = exif_data.get('camera', '')
    brand_core = _strip_company_suffixes((exif_data.get('brand', '') or '').upper())
    if brand_core and camera.upper().startswith(brand_core):
        model_part = camera[len(brand_core):].strip()

    # 第二行：拍摄参数
    line2_text = format_template(TEMPLATE_ART_PARAMS, exif_data)

    from PIL import ImageFilter  # 阴影模糊用

    width, height = image.size
    img = image.convert('RGBA')
    draw = ImageDraw.Draw(img)

    target_h = max(16, int(width * size_ratio))
    font2 = get_font(max(12, int(width * params_ratio)))

    try:
        wm = Image.open(wm_path).convert('RGBA')
        bb = wm.getchannel('A').getbbox()
        if bb:
            wm = wm.crop(bb)  # 紧凑裁剪（防御字标图内的透明留白，保证字高=字标实际高度）
        scale = target_h / wm.height
        wm = wm.resize((max(1, int(wm.width * scale)), target_h), Image.LANCZOS)
        # 统一着色（保留官方字标字形，照片上更可读）
        line1_image = Image.new('RGBA', wm.size, tuple(text_color) + (255,))
        line1_image.putalpha(wm.getchannel('A'))
    except Exception as e:
        print(f"  [官方LOGO] 字标加载失败，回退艺术字体: {e}")
        return apply_art_style(image, exif_data, custom_text,
                               params_ratio=params_ratio,
                               text_color=text_color, text_shadow=text_shadow)

    # 机型文字用艺术字体，视觉高度与字标一致（参考图版式：品牌与机型同高）
    font_model = get_art_font(target_h)
    if model_part:
        bb_m0 = draw.textbbox((0, 0), model_part, font=font_model)
        hh = bb_m0[3] - bb_m0[1]
        if hh > 0:
            font_model = get_art_font(int(round(target_h * target_h / hh)))

    def _draw_with_shadow(runs, xy: tuple):
        """柔和阴影：黑色文字单独层模糊后偏移合成，再画彩色文字（共用实现）"""
        _draw_text_with_soft_shadow(img, runs, xy, text_color, text_shadow)

    # 布局：底部中央（字标+机型 在上，参数在下，自定义文字最后）
    gap = max(4, int(width * 0.006))
    sig_runs = _signature_runs('', '', custom_text, font2)
    b_m = draw.textbbox((0, 0), model_part, font=font_model) if model_part else (0, 0, 0, 0)
    b2 = draw.textbbox((0, 0), line2_text, font=font2) if line2_text else (0, 0, 0, 0)
    b3 = _measure_line(draw, sig_runs)
    row1_w = line1_image.width + (gap + (b_m[2] - b_m[0]) if model_part else 0)
    h1, h2, h3 = line1_image.height, b2[3] - b2[1], b3[3] - b3[1]
    block_h = h1 + (gap + h2 if line2_text else 0) + (gap + h3 if custom_text else 0)
    bottom_margin = int(height * 0.045)

    y_cur = height - bottom_margin - block_h
    x1 = (width - row1_w) // 2
    # 字标阴影（黑色副本模糊偏移）
    if text_shadow:
        sh = Image.new('RGBA', img.size, (0, 0, 0, 0))
        off = max(1, h1 // 25)
        sh_black = Image.new('RGBA', line1_image.size, (0, 0, 0, 200))
        sh_black.putalpha(line1_image.getchannel('A'))
        sh.paste(sh_black, (x1 + off, y_cur + off))
        sh = sh.filter(ImageFilter.GaussianBlur(radius=max(1.5, h1 * 0.03)))
        img.alpha_composite(sh)
    img.alpha_composite(line1_image, (x1, y_cur))
    # 机型文字（底部对齐≈基线对齐）
    if model_part:
        x_m = x1 + line1_image.width + gap
        y_m = y_cur + h1 - b_m[3]
        _draw_with_shadow([(model_part, font_model)], (x_m, y_m))
    y_cur += h1 + gap
    if line2_text:
        x2 = (width - (b2[2] - b2[0])) // 2 - b2[0]
        _draw_with_shadow([(line2_text, font2)], (x2, y_cur - b2[1]))
        y_cur += h2 + gap
    if custom_text:
        x3 = (width - (b3[2] - b3[0])) // 2 - b3[0]
        _draw_with_shadow(sig_runs, (x3, y_cur - b3[1]))

    return img.convert('RGB')


def apply_parameter_card(image, exif_data, signature, *, leica=False, options=None, logo_path=''):
    """用当前配置与素材渲染参数卡，供预览和导出共用。"""
    local_pack = get_base_dir() / '.local-watermark-assets' / 'leica-card'
    logo_paths = (local_pack / 'badge.webp', resource_path('assets/wordmarks/leica.png')) if leica else (logo_path,)
    return render_parameter_card(
        image, exif_data, signature, leica=leica, options=CARD_OPTIONS if options is None else options,
        logo_paths=logo_paths, brand=_strip_company_suffixes((exif_data.get('brand') or '').upper()),
        get_font=get_font, leica_font=local_pack / 'parameters.ttf',
        signature_font=_signature_font,
    )


COMPOSE_FRAMES = {'blur': '模糊边框', 'border': '纯色边框', 'strip': '白底参数条', 'none': '无边框'}
COMPOSE_FIELDS = {'camera': '相机型号', 'params': '拍摄参数', 'signature': '签名'}
COMPOSE_ANCHORS = dict(zip(COMPOSE_FIELDS, ('bottom-left', 'bottom-center', 'bottom-right')))


def apply_composition(image, exif_data, signature, settings=None, positions=None):
    """先渲染画框，再按各自的位置渲染文字。"""
    settings = settings or {}
    frame = settings.get('frame', 'blur')
    if frame == 'blur':
        result = apply_blur_border(image, {}, with_text=False)
        bottom = int(image.width * BLUR_BORDER_RATIO * BLUR_BOTTOM_RATIO_MULTIPLIER)
    elif frame == 'border':
        color = (24, 26, 31) if settings.get('tone') == 'dark' else (250, 250, 250)
        result = apply_color_border(image, {}, border_color=color, with_text=False)
        bottom = int(image.width * BORDER_BOTTOM_RATIO)
    elif frame == 'strip':
        bottom = max(1, int(min(image.size) * BORDER_HEIGHT_RATIO))
        result = Image.new('RGB', (image.width, image.height + bottom), 'white')
        result.paste(image)
    else:
        result, bottom = image.copy(), 0
    text = {'camera': exif_data.get('camera', ''), 'params': format_template(TEMPLATE_PARAMS, exif_data),
            'signature': signature}
    draw = ImageDraw.Draw(result)
    width, height = result.size
    margin = max(1, round(min(image.size) * .022))
    size = max(8, round(min(image.size) * .029))
    visible = settings.get('fields', tuple(COMPOSE_FIELDS))
    for key in COMPOSE_FIELDS:
        if key not in visible or not text[key]:
            continue
        position = (positions or {}).get(f'compose_{key}', COMPOSE_ANCHORS[key])
        parsed = parse_position(position)
        rx, ry = POSITION_RATIOS[parsed] if isinstance(parsed, str) else parsed
        default_center = key == 'params' and parsed == 'bottom-center'
        in_footer = bool(bottom and ry == 1)
        available_width = max(1, width - 2 * margin)
        limit = available_width // 3 if parsed == COMPOSE_ANCHORS[key] and len(visible) > 1 else available_width
        font_size = min(size, max(5, bottom - 4)) if in_footer else size
        font = get_font(font_size)
        runs = _signature_runs('', '', text[key], font) if key == 'signature' else [(text[key], font)]
        left, top, right, lower = _measure_line(draw, runs)
        if right - left > limit:
            font = get_font(max(1, int(font_size * limit / (right - left))))
            runs = _signature_runs('', '', text[key], font) if key == 'signature' else [(text[key], font)]
            left, top, right, lower = _measure_line(draw, runs)
        x = margin + round(rx * max(0, available_width - (right - left)))
        if default_center:
            x = (width - (right - left)) // 2
        y = height - (bottom + lower - top) // 2 if in_footer else (
            margin + round(ry * max(0, height - 2 * margin - (lower - top))))
        on_light = in_footer and (frame == 'strip' or (frame == 'border' and settings.get('tone') != 'dark'))
        if not on_light:
            _draw_line(draw, runs, (x - left + 1, y - top + 1), '#202020')
        _draw_line(draw, runs, (x - left, y - top), '#22252b' if on_light else 'white')
    return result


def apply_single_style(image, style, exif_data, custom_text, logo_path, *, positions=None, **kwargs):
    """
    应用单个水印样式

    Args:
        image: PIL Image对象
        style: 样式名称
        exif_data: EXIF数据
        custom_text: 自定义文字
        logo_path: Logo路径
        **kwargs: 其他参数

    Returns:
        处理后的Image对象
    """
    if style in ('stamp', 'calendar') and kwargs.get('captured'):
        exif_data = dict(exif_data, captured=kwargs['captured'])
    if style == 'stamp':
        pos = parse_position((positions or {}).get(style, kwargs.get('position') or STAMP_POSITION))
        return capture_stamp.render_stamp(
            image, exif_data, custom_text, position=pos if isinstance(pos, tuple) else POSITION_RATIOS[pos],
            date_only=STAMP_DATE_ONLY, scale=STAMP_SCALE, ink=STAMP_INK,
            signature_runs=lambda text, size: _signature_runs('', '', text, get_font(size)),
            layers=kwargs.get('_preview_layers'))
    if style == 'compose':
        return apply_composition(image, exif_data, custom_text, kwargs.get('composition'), positions)
    if style == 'strip':
        return apply_white_border(
            image, exif_data, custom_text,
            logo_path=logo_path,
        )
    elif style == 'transparent':
        text = format_template(TEMPLATE_TRANSPARENT, exif_data)
        if not text and not custom_text:
            # 兜底：签名 → 相机 → 拍摄日期（日期始终存在）
            text = DEFAULT_TEXT or exif_data.get('camera') or ''
            if not text and exif_data.get('datetime'):
                text = exif_data['datetime'].replace(':', '-', 2)[:10]
            if not text:
                print("  [警告] 没有可显示的水印文字")
        # 模板参数 + 自定义签名（签名追加在参数后面，不替换参数；签名字体在函数内处理）
        return apply_transparent_watermark(
            image, text, signature=custom_text,
            position=(positions or {}).get(style, kwargs.get('position', '')),
            opacity=kwargs.get('opacity', 0),
            font_ratio=kwargs.get('font_ratio', 0.0),
            text_color=kwargs.get('text_color', None),
            margin_ratio=kwargs.get('margin_ratio', 0.0),
            _preview_layers=kwargs.get('_preview_layers'),
        )
    elif style == 'border':
        return apply_color_border(
            image, exif_data, custom_text,
            border_color=kwargs.get('border_color', None),
            text_color=kwargs.get('text_color', None),
            border_side_ratio=kwargs.get('border_side_ratio', 0.0),
            border_bottom_ratio=kwargs.get('border_bottom_ratio', 0.0),
        )
    elif style == 'blur':
        return apply_blur_border(
            image, exif_data, custom_text,
            border_ratio=kwargs.get('border_ratio', 0.0),
            blur_intensity=kwargs.get('blur_intensity', 0),
            text_color=kwargs.get('text_color', None),
            text_shadow=kwargs.get('text_shadow', True),
        )
    elif style == 'art':
        return apply_art_style(
            image, exif_data, custom_text,
            font_ratio=kwargs.get('font_ratio', 0.0),
            params_ratio=kwargs.get('params_ratio', 0.0),
            text_color=kwargs.get('text_color', None),
            text_shadow=kwargs.get('text_shadow', None),
            position=(positions or {}).get(style, ART_POSITION),
            _preview_layers=kwargs.get('_preview_layers'),
        )
    elif style == 'wordmark':
        return apply_wordmark_style(
            image, exif_data, custom_text,
            size_ratio=kwargs.get('size_ratio', 0.0),
            params_ratio=kwargs.get('params_ratio', 0.0),
            text_color=kwargs.get('text_color', None),
            text_shadow=kwargs.get('text_shadow', None),
        )
    elif style in ('parameter_card', 'leica_card'):
        return apply_parameter_card(image, exif_data, custom_text, leica=style == 'leica_card',
                                    logo_path=logo_path, options=kwargs.get('card_options'))
    elif style in FRAMES:
        return render_frame(image, style, exif_data, custom_text, sizes=FRAME_SIZES,
                            get_font=get_font, signature_font=_signature_font)
    elif style == 'none':
        # 无水印(仅压缩)：原图直通，缩放/编码策略由 process_single_image 的输出分支处理
        return image
    else:
        print(f"  [警告] 未知样式: {style}")
        return image


def unique_output_path(path) -> Path:
    """输出文件已存在时，追加 _2、_3… 生成唯一文件名"""
    path = Path(path)
    if not path.exists():
        return path
    n = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def current_grade():
    return (dict(GRADE_TEMPLATES.get(GRADE_TEMPLATE, {})) if GRADE_TEMPLATE != color_grade.OFF_TEMPLATE else {},
            GRADE_STRENGTH)


def _apply_grade(image, grade=None):
    """按当前全局设置（GRADE_TEMPLATE / GRADE_STRENGTH）给照片本体调色

    「原图」或强度 0 时原样返回。调用点都在画边框/水印之前，所以边框颜色、
    水印、Logo 不会被调色污染。失败时回退原图（不让调色阻断出图）。
    """
    params, strength = current_grade() if grade is None else grade
    if not params or strength <= 0:
        return image
    try:
        return color_grade.apply_grade(image, params, strength / 100.0)
    except Exception as e:
        print(f"  [警告] 调色失败，按原图输出: {e}")
        return image


def _render_raw(path, max_edge=0, *, preview=False, original=False, grade=None):
    """RAW 的曝光在显影时应用，其余调色在量化前处理。"""
    params, amount = ({}, 0) if original else (current_grade() if grade is None else grade)
    strength = max(0, min(100, amount)) / 100.0
    if not strength:
        params = {}
    exposure_ev = params.get('exposure', 0.0) * strength
    if exposure_ev:
        params = dict(params, exposure=0)
    pixels = develop_raw(path, max_edge, preview=preview, exposure_ev=exposure_ev,
                         recover_highlights=RAW_RECOVER_HIGHLIGHTS and not original)
    return color_grade.grade_rgb_to_image(pixels, params, strength)


@dataclass
class OutputSummary:
    """按本次实际写入、跳过和失败的输出统计。"""
    generated: int = 0
    skipped: int = 0
    failed: int = 0

    def message(self) -> str:
        return f"处理完成：生成 {self.generated} 张，跳过 {self.skipped} 张，失败 {self.failed} 张"


def process_single_image(
    input_path: str,
    output_path: str,
    style: str = 'strip',
    custom_text: str = '',
    *,
    output_summary: OutputSummary | None = None,
    directory_stems: dict | None = None,
    **kwargs,
) -> str:
    """
    处理单张图片

    Args:
        input_path: 输入图片路径
        output_path: 输出图片路径
        style: 边框样式（strip, transparent, border, blur，可逗号分隔多选）
        custom_text: 自定义文字
        **kwargs: 其他参数

    Returns:
        'ok' 已生成文件，'skipped' 已跳过，'failed' 处理失败。
    """
    if output_summary is None:
        output_summary = OutputSummary()
    initial_generated = output_summary.generated
    initial_skipped = output_summary.skipped
    edits = kwargs.get('photo_edits')
    edit = edits.get(photo_edit_key(input_path), {}) if edits else {}
    style = edit.get('style', style)
    custom_text = edit.get('text', custom_text)
    grade = edit.get('grade', kwargs.get('grade'))
    try:
        raw_input = is_raw(input_path)
        if raw_input:
            if Path(input_path).resolve() == Path(output_path).resolve() or is_raw(output_path):
                raise ValueError('请为 RAW 原片指定 JPG、PNG 或 TIFF 等图片输出路径')
            image = _render_raw(input_path, COMPRESS_MAX_EDGE, grade=grade)
        else:
            image = Image.open(input_path)

        # 检查图片尺寸是否过小
        if not raw_input and (image.width < 200 or image.height < 200):
            print(f"  [警告] 图片尺寸过小，跳过: {image.width}x{image.height}")
            output_summary.skipped += 1
            return 'skipped'

        # 原始元数据（无水印压缩输出需保留 EXIF/ICC/PNG 工作流，convert 后不保证还在）
        raw_info = dict(image.info)

        # 确保是RGB模式（带透明的 RGBA/LA/P 先合成白底，避免 JPEG 丢 alpha 后透明区域异常；
        # 覆盖 P 及灰度带透明 LA、16位灰度 I;16 等：这些模式会让 blur/art/wordmark
        # 样式抛 wrong-mode 或无法保存 JPEG）
        if image.mode != 'RGB':
            image = flatten_to_rgb(image)

        # 读取EXIF信息
        exif_data = read_exif(input_path)

        # 自动旋转图片（根据EXIF方向信息）
        orientation = exif_data.get('orientation', 1)
        if not raw_input and orientation != 1:
            image = auto_rotate_image(image, orientation)
            print(f"  图片已自动旋转 (方向: {orientation})")

        # 通用缩放（对所有样式生效；先缩放再画水印，保证边框比例正确，只缩不放）
        if COMPRESS_MAX_EDGE > 0:
            resized = resize_image(image, COMPRESS_MAX_EDGE)
            if resized is not image:
                print(f"  已缩放: {image.width}x{image.height} -> "
                      f"{resized.width}x{resized.height}（最大边长 {COMPRESS_MAX_EDGE}）")
                image = resized

        # 自动选择Logo（根据相机品牌）
        logo_path = kwargs.get('logo_path', '')
        if logo_path and not Path(logo_path).exists():
            # logo_path 不是有效路径，尝试当作品牌名匹配
            logo_path = get_logo_by_brand(logo_path)
            if logo_path:
                print(f"  指定Logo: {Path(logo_path).name}")
            else:
                print("  未找到匹配的品牌Logo")
        elif not logo_path:
            # logo_path 为空，优先用手动指定品牌，否则用EXIF品牌自动匹配
            brand = DEFAULT_BRAND or exif_data.get('brand', '')
            if brand:
                logo_path = get_logo_by_brand(brand)
                if logo_path:
                    if DEFAULT_BRAND:
                        print(f"  手动指定Logo: {Path(logo_path).name} (品牌: {brand})")
                    else:
                        print(f"  自动选择Logo: {Path(logo_path).name} (品牌: {brand})")
                else:
                    print(f"  未找到品牌Logo: {brand}")

        # 解析样式列表（支持逗号分隔多选，分别输出）
        styles = [s.strip() for s in style.split(',') if s.strip()]

        # 智能样式：按照片方向自动选择（需在旋转后判断；多样式/用户显式选择时不覆盖）
        force_name = False
        if SMART_STYLE == 'auto' and len(styles) == 1 and 'style' not in edit and not kwargs.get('explicit_style'):
            ratio = image.width / image.height
            if ratio > 1.2:
                resolved = LANDSCAPE_STYLE
            elif ratio < 0.8:
                resolved = PORTRAIT_STYLE
            else:
                resolved = SQUARE_STYLE
            if resolved != styles[0]:
                print(f"  [智能样式] 照片方向({image.width}x{image.height}) 自动使用「{resolved}」样式")
                styles = [resolved]
                force_name = True  # 文件名用实际样式，避免名实不符

        # 从kwargs中移除logo_path，避免重复传递
        kwargs_clean = {k: v for k, v in kwargs.items() if k not in ('logo_path', 'photo_positions', 'photo_edits')}
        photo_positions = kwargs.get('photo_positions')
        if photo_positions:
            kwargs_clean['positions'] = photo_positions.get(photo_edit_key(input_path))
        for key in ('positions', 'composition', 'captured'):
            if key in edit:
                kwargs_clean[key] = edit[key]

        # 调色模板：只作用于照片本体（边框/水印/Logo 在之后画，不受影响）
        if not raw_input:
            image = _apply_grade(image, grade)

        # 为每个样式分别生成文件
        output_dir = Path(output_path).parent
        output_dir.mkdir(parents=True, exist_ok=True)
        output_ext = Path(output_path).suffix
        if 'none' in styles:
            subfolder = sanitize_subfolder(COMPRESS_SUBFOLDER)
            none_out_dir = Path(input_path).parent / subfolder
            none_path = compression_output_path(
                input_path, none_out_dir, SUPPORTED_FORMATS, directory_stems=directory_stems)

        for i, single_style in enumerate(styles):
            # 为每个样式生成独立的文件名
            if single_style == 'none':
                # 无水印(仅压缩)：输出到源图旁的子文件夹，重名时带来源扩展名
                # （派生文件，重跑直接覆盖，不走 unique_output_path）
                style_output_path = none_path
                print(f"  应用样式 [{i+1}/{len(styles)}]: 无水印(仅压缩)")
            elif len(styles) > 1 or force_name:
                # 多样式/智能样式切换时，文件名包含实际样式名
                style_output_name = OUTPUT_FILENAME_FORMAT.format(
                    name=developed_stem(input_path),
                    style=single_style,
                )
                style_output_path = output_dir / f"{style_output_name}{output_ext}"
                print(f"  应用样式 [{i+1}/{len(styles)}]: {single_style}")
            else:
                # 单样式时，使用原始输出路径
                style_output_path = output_path

            # 文件已存在时自动追加 _2、_3… 生成唯一文件名（除非显式开启覆盖）
            # （无水印输出例外：直接覆盖旧输出，保证重跑幂等）
            style_output_path = Path(style_output_path)
            if single_style != 'none' and not OVERWRITE_EXISTING and style_output_path.exists():
                style_output_path = unique_output_path(style_output_path)
                print(f"    [唯一] 原文件已存在，改用新文件名: {style_output_path.name}")

            # 应用样式（每次都从原图开始，不叠加）
            with _PREVIEW_LOCK, _temporary_preview_settings(edit.get('look')):
                result = apply_single_style(image, single_style, exif_data, custom_text, logo_path, **kwargs_clean)

            # 保存图片
            if single_style == 'none':
                # 无水印：编码到内存（先知道大小再决定落盘），保留 EXIF/ICC
                exif_bytes = normalize_output_exif(raw_info.get('exif', b''), result.size)
                icc_profile = raw_info.get('icc_profile')
                if COMPRESS_TARGET_MB > 0:
                    data, used_q, met = encode_to_target_size(
                        result, COMPRESS_TARGET_MB, exif=exif_bytes, icc=icc_profile)
                    if met:
                        print(f"    目标体积 {COMPRESS_TARGET_MB:g}MB：质量{used_q}，"
                              f"实际 {len(data)/1048576:.1f}MB")
                    else:
                        print(f"    [提示] 无法压到目标 {COMPRESS_TARGET_MB:g}MB，"
                              f"已按质量{used_q}输出（{len(data)/1048576:.1f}MB）")
                else:
                    data = encode_jpeg_bytes(
                        result, kwargs.get('quality', JPEG_QUALITY) or JPEG_QUALITY,
                        exif=exif_bytes, icc=icc_profile)
                # 压缩后不小于原文件：跳过（源图不动，避免派生文件比源还大）
                src_size = Path(input_path).stat().st_size
                if not raw_input and len(data) >= src_size:
                    print(f"    [跳过] 压缩后不小于原文件"
                          f"（{len(data)/1024:.0f}KB >= {src_size/1024:.0f}KB），不输出")
                    output_summary.skipped += 1
                    continue
                # PNG 工作流元数据（ComfyUI 等）随输出存 sidecar
                none_out_dir.mkdir(parents=True, exist_ok=True)
                save_metadata_sidecar(raw_info, none_out_dir, style_output_path.stem)
                write_atomic(data, style_output_path)
                print(f"    -> 保存到: {subfolder}/{style_output_path.name}"
                      f"（{src_size/1048576:.1f}MB -> {len(data)/1048576:.1f}MB）")
            else:
                # 带水印的成品：保留拍摄参数（去掉定位和机身信息）。普通图片用原始 EXIF 字节过滤，
                # RAW 显影后没有原始字节，按读取到的拍摄参数重建；失败或关闭开关时不写。
                exif_out = None
                if KEEP_SHOOTING_EXIF:
                    exif_out = (output_exif.exif_from_metadata(exif_data, *result.size) if raw_input else
                                output_exif.filtered_exif(raw_info.get('exif', b''), *result.size))
                exif_kw = {'exif': exif_out} if exif_out else {}
                if output_ext.lower() in ('.jpg', '.jpeg'):
                    result.save(str(style_output_path), 'JPEG',
                                quality=kwargs.get('quality', JPEG_QUALITY),
                                subsampling=kwargs.get('subsampling', JPEG_SUBSAMPLING), **exif_kw)
                elif output_ext.lower() == '.png':
                    result.save(str(style_output_path), 'PNG', **exif_kw)
                else:
                    result.save(str(style_output_path))

            output_summary.generated += 1
            if single_style != 'none':  # none 分支已带体积信息打印过
                print(f"    -> 保存到: {style_output_path.name}")

        if output_summary.generated > initial_generated:
            return 'ok'
        if output_summary.skipped > initial_skipped:
            return 'skipped'
        raise ValueError('没有可处理的输出样式')

    except Image.DecompressionBombError:
        print(f"  [失败] 图片过大，内存不足: {input_path}")
    except Exception as e:
        print(f"  [失败] 处理失败: {e}")
    output_summary.failed += 1
    return 'failed'


def batch_process(
    input_dir: str,
    output_dir: str,
    style: str = 'strip',
    custom_text: str = '',
    **kwargs,
) -> Tuple[int, int, float]:
    """
    批量处理文件夹中的图片

    Args:
        input_dir: 输入文件夹路径
        output_dir: 输出文件夹路径
        style: 边框样式
        custom_text: 自定义文字
        **kwargs: 其他参数

    Returns:
        (成功数量, 总数量, 用时秒数)
    """
    input_path = Path(input_dir)
    output_path = Path(output_dir)

    # 确保输出目录存在
    output_path.mkdir(parents=True, exist_ok=True)

    # 查找所有支持的图片文件
    image_files = folder_photos(input_path)

    if not image_files:
        print(f"[警告] 在 {input_dir} 中没有找到支持的图片文件")
        print(f"   支持格式: {', '.join(SUPPORTED_FORMATS)}")
        # 必须与签名/其余返回点一致返回三元组：调用方按 `s, t, _ =` 解包，
        # 原 4 元组会让"空文件夹批量处理"直接 ValueError 崩溃
        return 0, 0, 0.0

    print(f"找到 {len(image_files)} 张图片")

    # 尝试导入进度条
    try:
        from tqdm import tqdm
        use_progress_bar = True
    except ImportError:
        use_progress_bar = False

    success_count = 0
    start_time = datetime.now()

    # 解析样式列表（移到循环外，避免重复解析）
    styles = [s.strip() for s in style.split(',') if s.strip()]
    kwargs.setdefault('directory_stems', {})

    # 使用进度条或普通循环
    if use_progress_bar:
        iterator = tqdm(image_files, desc="处理中", unit="张")
    else:
        iterator = image_files

    for i, img_file in enumerate(iterator, 1):
        # 为第一个样式生成输出路径（process_single_image会为多样式生成独立文件）
        first_style = styles[0] if styles else style
        output_name = OUTPUT_FILENAME_FORMAT.format(
            name=developed_stem(img_file),
            style=first_style,
        )
        output_file = output_path / f"{output_name}{developed_suffix(img_file)}"

        if not use_progress_bar:
            print(f"[{i}/{len(image_files)}] 处理: {img_file.name}")

        status = process_single_image(
            str(img_file), str(output_file), style, custom_text, **kwargs
        )
        if status == 'ok':
            success_count += 1
        elif status == 'failed':
            if not use_progress_bar:
                print(f"  -> 处理失败")

    # 计算用时
    elapsed_time = (datetime.now() - start_time).total_seconds()

    return success_count, len(image_files), elapsed_time


def get_smart_style(image_path: str) -> str:
    """
    根据照片方向智能选择水印样式（考虑EXIF旋转方向后的真实宽高）

    Args:
        image_path: 图片路径

    Returns:
        样式名称
    """
    try:
        if is_raw(image_path):
            width, height = raw_dimensions(image_path)
            ratio = width / height
            return LANDSCAPE_STYLE if ratio > 1.2 else PORTRAIT_STYLE if ratio < 0.8 else SQUARE_STYLE
        from PIL import ImageOps
        with Image.open(image_path) as img:
            img = ImageOps.exif_transpose(img)  # 应用EXIF方向，得到真实宽高
            width, height = img.size
            ratio = width / height

            if ratio > 1.2:
                return LANDSCAPE_STYLE  # 横版
            elif ratio < 0.8:
                return PORTRAIT_STYLE   # 竖版
            else:
                return SQUARE_STYLE     # 方形
    except Exception:
        return DEFAULT_STYLE


def color_to_name(color: Tuple[int, int, int]) -> str:
    """颜色元组转名称（用于设置窗口显示）"""
    names = {
        '黑色': (0, 0, 0), '白色': (255, 255, 255), '灰色': (128, 128, 128),
        '红色': (255, 0, 0), '绿色': (0, 128, 0), '蓝色': (0, 0, 255),
    }
    color = tuple(color)
    for name, c in names.items():
        if color == c:
            return name
    return ','.join(map(str, color))


def update_ini_value(section: str, key: str, value_str: str) -> bool:
    """
    保存设置到个人配置文件（用户设置.ini）

    不修改默认配置（水印设置.ini），这样更新程序时个人设置不会丢失；
    用户设置.ini 不存在时自动创建。

    Args:
        section: 配置段（如 基础设置）
        key: 键名（如 自定义文字）
        value_str: 新值（字符串形式）

    Returns:
        是否保存成功
    """
    user_path = get_base_dir() / '用户设置.ini'
    try:
        # interpolation=None + optionxform=str：
        # 值可能含 %，键名含大写（如「JPEG质量」「Logo高度」），
        # ConfigParser 默认行为会把键改成小写、对 % 抛插值异常
        # strict=False：容忍文件里已有的重复键，读取后随写随清理（见下）
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        cp.optionxform = str
        if user_path.exists():
            cp.read(user_path, encoding='utf-8')
        if not cp.has_section(section):
            cp.add_section(section)
        # 清理同节内仅大小写不同的旧键：旧版 optionxform 会把键折叠成小写
        # 写盘（如 jpeg质量），这里若直接 set 原样键（JPEG质量）会出现两个键，
        # strict 读取端会抛 DuplicateOptionError 导致个人配置整段丢失
        for opt in cp.options(section):
            if opt != key and opt.lower() == key.lower():
                cp.remove_option(section, opt)
        cp.set(section, key, value_str)
        user_path.parent.mkdir(parents=True, exist_ok=True)
        # 原子写：写一半崩溃/断电会留下半截 用户设置.ini，下次启动读取失败
        # 时全部个人设置静默丢失。先写临时文件再 os.replace（项目内
        # compressor.write_atomic / sr_suggest.record_done 同款惯例）
        import io as _io
        buf = _io.StringIO()
        buf.write('# ==========================================\n')
        buf.write('# 个人设置（由程序设置窗口自动生成，无需手动编辑）\n')
        buf.write('# 此文件不会被程序更新覆盖，请放心使用\n')
        buf.write('# ==========================================\n')
        cp.write(buf)
        tmp_path = user_path.with_suffix('.ini.tmp')
        tmp_path.write_text(buf.getvalue(), encoding='utf-8')
        tmp_path.replace(user_path)
        return True
    except Exception as e:
        print(f"[警告] 保存个人配置失败: {e}")
        return False


def fmt_float(value: float, digits: int = 3) -> str:
    """浮点格式化为ini值：去掉多余的尾随零（0.080 -> 0.08, 1.000 -> 1）
    digits 控制小数位上限；万分比字段（如参数字体大小）传 4 防止 round-trip 漂移"""
    s = f"{value:.{digits}f}".rstrip('0').rstrip('.')
    return s if s else '0'


def refresh_globals_from_ini():
    global CARD_OPTIONS, CARD_TEMPLATES, FRAME_SIZES
    global STAMP_POSITION, STAMP_DATE_ONLY, STAMP_SCALE, STAMP_INK
    global BLUR_BORDER_RATIO, BLUR_INTENSITY, BORDER_SIDE_RATIO, BORDER_BOTTOM_RATIO
    """设置窗口保存后，重新读取 ini 并更新程序内配置（立即生效）"""
    global _ini_config, DEFAULT_STYLE, DEFAULT_TEXT, JPEG_QUALITY, JPEG_SUBSAMPLING, AUTO_OPEN_OUTPUT, \
        SHOW_CONSOLE_WINDOW, BORDER_BACKGROUND_IMAGE, BORDER_BACKGROUND_OPACITY, \
        TRANSPARENT_POSITION, TRANSPARENT_OPACITY, TRANSPARENT_FONT_RATIO, \
        BORDER_FRAME_COLOR, BORDER_TEXT_COLOR, DEFAULT_BRAND, SMART_STYLE, LOGO_HEIGHT_RATIO, \
        ART_FONT_PATH, ART_FONT_RATIO, ART_PARAMS_RATIO, ART_TEXT_COLOR, ART_TEXT_SHADOW, \
        TRANSPARENT_TEXT_COLOR, ART_OPACITY, ART_POSITION, \
        WORDMARK_RATIO, WORDMARK_TEXT_COLOR, WORDMARK_TEXT_SHADOW, \
        BORDER_HEIGHT_RATIO, COMPRESS_MAX_EDGE, COMPRESS_TARGET_MB, COMPRESS_SUBFOLDER, \
        GRADE_TEMPLATE, GRADE_STRENGTH, GRADE_TEMPLATES, KEEP_SHOOTING_EXIF, SIGNATURE_FONT, RAW_RECOVER_HIGHLIGHTS
    _ini_config = load_ini_config()
    DEFAULT_STYLE = get_config_value('基础设置', '默认样式', DEFAULT_STYLE)
    DEFAULT_TEXT = get_config_value('基础设置', '自定义文字', DEFAULT_TEXT)
    SIGNATURE_FONT = get_config_value('基础设置', '签名字体', SIGNATURE_FONT)
    DEFAULT_BRAND = get_config_value('基础设置', '默认品牌', DEFAULT_BRAND)
    # 兜底用当前全局值（与模块加载的 config.py 继承口径一致），
    # 而不是硬编码 False——否则两份 ini 均缺该键时，保存一次设置就会
    # 把智能样式静默关掉
    SMART_STYLE = 'auto' if get_config_value('智能样式', '启用智能样式',
                                             SMART_STYLE == 'auto', 'bool') else 'off'
    JPEG_QUALITY = get_config_value('基础设置', 'JPEG质量', JPEG_QUALITY, 'int')
    JPEG_SUBSAMPLING = get_config_value('基础设置', 'JPEG色度采样', JPEG_SUBSAMPLING, 'int')
    BORDER_HEIGHT_RATIO = get_config_value('白条边框', '边框高度', BORDER_HEIGHT_RATIO, 'float')
    BLUR_BORDER_RATIO = get_config_value('模糊边框', '边框宽度', BLUR_BORDER_RATIO, 'float')
    BLUR_INTENSITY = get_config_value('模糊边框', '模糊强度', BLUR_INTENSITY, 'int')
    BORDER_SIDE_RATIO = get_config_value('纯色边框', '边框宽度', BORDER_SIDE_RATIO, 'float')
    BORDER_BOTTOM_RATIO = get_config_value('纯色边框', '底部宽度', BORDER_BOTTOM_RATIO, 'float')
    AUTO_OPEN_OUTPUT = get_config_value('基础设置', '自动打开输出', AUTO_OPEN_OUTPUT, 'bool')
    KEEP_SHOOTING_EXIF = get_config_value('基础设置', '保留拍摄参数', KEEP_SHOOTING_EXIF, 'bool')
    SHOW_CONSOLE_WINDOW = get_config_value('基础设置', '显示控制台窗口', SHOW_CONSOLE_WINDOW, 'bool')
    BORDER_BACKGROUND_IMAGE = get_config_value('基础设置', '边框背景图', BORDER_BACKGROUND_IMAGE)
    BORDER_BACKGROUND_OPACITY = get_config_value('基础设置', '边框背景图透明度', BORDER_BACKGROUND_OPACITY, 'int')
    TRANSPARENT_POSITION = parse_position(get_config_value('半透明水印', '位置', TRANSPARENT_POSITION))
    TRANSPARENT_OPACITY = get_config_value('半透明水印', '透明度', TRANSPARENT_OPACITY, 'int')
    TRANSPARENT_FONT_RATIO = get_config_value('半透明水印', '字体大小', TRANSPARENT_FONT_RATIO, 'float')
    TRANSPARENT_TEXT_COLOR = parse_color(get_config_value('半透明水印', '文字颜色', TRANSPARENT_TEXT_COLOR))
    BORDER_FRAME_COLOR = parse_color(get_config_value('颜色设置', '边框颜色', '黑色'))
    BORDER_TEXT_COLOR = parse_color(get_config_value('颜色设置', '边框文字颜色', '白色'))
    LOGO_HEIGHT_RATIO = get_config_value('白条边框', 'Logo高度', LOGO_HEIGHT_RATIO, 'float')
    ART_FONT_PATH = get_config_value('艺术字体', '艺术字体路径', ART_FONT_PATH)
    ART_FONT_RATIO = get_config_value('艺术字体', '字体大小', ART_FONT_RATIO, 'float')
    ART_PARAMS_RATIO = get_config_value('艺术字体', '参数字体大小', ART_PARAMS_RATIO, 'float')
    ART_TEXT_COLOR = parse_color(get_config_value('艺术字体', '文字颜色', '白色'))
    ART_POSITION = get_config_value('艺术字体', '位置', '')
    ART_OPACITY = get_config_value('艺术字体', '不透明度', 255, 'int')
    ART_TEXT_SHADOW = get_config_value('艺术字体', '文字阴影', ART_TEXT_SHADOW, 'bool')
    WORDMARK_RATIO = get_config_value('官方字标', '字标大小', WORDMARK_RATIO, 'float')
    WORDMARK_TEXT_COLOR = parse_color(get_config_value('官方字标', '文字颜色', '白色'))
    WORDMARK_TEXT_SHADOW = get_config_value('官方字标', '文字阴影', WORDMARK_TEXT_SHADOW, 'bool')
    COMPRESS_MAX_EDGE = get_config_value('压缩设置', '最大边长', COMPRESS_MAX_EDGE, 'int')
    COMPRESS_TARGET_MB = get_config_value('压缩设置', '目标体积MB', COMPRESS_TARGET_MB, 'float')
    COMPRESS_SUBFOLDER = get_config_value('压缩设置', '压缩输出子文件夹', COMPRESS_SUBFOLDER)
    GRADE_TEMPLATE = get_config_value('基础设置', '调色模板', GRADE_TEMPLATE)
    GRADE_STRENGTH = get_config_value('基础设置', '调色强度', GRADE_STRENGTH, 'int')
    RAW_RECOVER_HIGHLIGHTS = get_config_value('基础设置', 'RAW高光恢复', RAW_RECOVER_HIGHLIGHTS, 'bool')
    GRADE_TEMPLATES = color_grade.load_templates(_ini_config)
    CARD_OPTIONS, CARD_TEMPLATES = load_card_settings(_ini_config.get('参数卡', '预设', fallback=''))
    FRAME_SIZES = load_frame_sizes(_ini_config)
    STAMP_POSITION = parse_position(get_config_value('时间印', '位置', 'bottom-right'))
    STAMP_DATE_ONLY = get_config_value('时间印', '仅日期', False, 'bool')
    STAMP_SCALE = get_config_value('时间印', '字号百分比', 100, 'int')
    STAMP_INK = get_config_value('时间印', '颜色', '琥珀橙')
    _art_font_cache.clear()  # 字体可能变了，清缓存


# ========== 预览功能 ==========

# 预览渲染时允许临时覆盖的全局配置（key = 全局变量名）
PREVIEW_OVERRIDABLE = (
    'FRAME_SIZES', 'STAMP_DATE_ONLY', 'STAMP_SCALE', 'STAMP_INK',
    'BORDER_HEIGHT_RATIO', 'LOGO_HEIGHT_RATIO', 'FONT_SIZE_RATIO',
    'BLUR_BORDER_RATIO', 'BLUR_INTENSITY', 'BORDER_SIDE_RATIO', 'BORDER_BOTTOM_RATIO',
    'TRANSPARENT_OPACITY', 'TRANSPARENT_FONT_RATIO', 'TRANSPARENT_POSITION',
    'BORDER_BACKGROUND_IMAGE', 'BORDER_BACKGROUND_OPACITY',
    'BORDER_FRAME_COLOR', 'BORDER_TEXT_COLOR', 'COLOR_BORDER', 'SMART_STYLE',
    'ART_FONT_PATH', 'ART_FONT_RATIO', 'ART_PARAMS_RATIO',
    'ART_TEXT_COLOR', 'ART_TEXT_SHADOW', 'ART_POSITION', 'ART_OPACITY', 'TRANSPARENT_TEXT_COLOR',
    'WORDMARK_RATIO', 'WORDMARK_TEXT_COLOR', 'WORDMARK_TEXT_SHADOW',
    'GRADE_TEMPLATE', 'GRADE_STRENGTH', 'SIGNATURE_FONT', 'RAW_RECOVER_HIGHLIGHTS',
)

# 预览渲染互斥锁：防止后台线程并发改全局配置导致渲染错乱
_PREVIEW_LOCK = threading.Lock()


@contextmanager
def _temporary_preview_settings(overrides):
    values = {key: value for key, value in (overrides or {}).items() if key in PREVIEW_OVERRIDABLE}
    previous = {key: globals()[key] for key in values}
    globals().update(values)
    try:
        yield
    finally:
        globals().update(previous)


def get_demo_photo() -> str:
    """
    查找默认预览照片（带真实EXIF）：
    1. 配置指定的「默认预览照片」（绝对路径或相对程序目录；优先 exe 旁文件，其次 exe 内嵌）
    2. 否则用 input/ 文件夹里的第一张图片
    用于主窗口未选照片、或设置窗口预览时展示效果。找不到返回 ''。
    """
    # 1. 配置指定（exe 内嵌的演示图也能找到）
    if DEFAULT_PREVIEW_PHOTO:
        p = Path(resource_path(DEFAULT_PREVIEW_PHOTO))
        if p.is_file() and p.exists():
            return str(p)
    # 2. input/ 文件夹第一张（优先 exe 旁，其次内嵌）
    base = Path(resource_path('input'))
    if not base.exists():
        return ''
    candidates = []
    for ext in IMAGE_FORMATS:
        candidates.extend(base.glob(f'*{ext}'))
        candidates.extend(base.glob(f'*{ext.upper()}'))
    # 跳过已加水印的输出图（无EXIF，命名带 watermark）
    candidates = [p for p in candidates if 'watermark' not in p.stem.lower()]
    candidates = sorted(set(candidates))
    return str(candidates[0]) if candidates else ''


def folder_photos(folder):
    """枚举一层照片，支持大小写混用的扩展名。"""
    return sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in SUPPORTED_FORMATS and p.is_file())


def iter_preview_photos(paths):
    """展开选片供预览，保留顺序；同一文件夹内优先用普通图片首屏。"""
    seen = set()
    for path in paths or []:
        path = Path(path)
        if path.is_file() and path.suffix.lower() in SUPPORTED_FORMATS:
            photos = (path,)
        elif path.is_dir():
            try:
                photos = sorted(folder_photos(path), key=is_raw)
            except OSError:
                continue
        else:
            continue
        for photo in photos:
            key = os.path.normcase(os.path.abspath(photo))
            if key not in seen:
                seen.add(key)
                yield str(photo)


@dataclass(frozen=True)
class GuiExportItem:
    source: Path
    output: Path
    style: str
    destinations: tuple


def gui_export_plan(paths, style, output=None, edits=None, *, photos=None):
    """预估和执行共用同一批照片及目的地，显式选片优先于文件夹导入。"""
    sources = [Path(path).resolve() for path in paths]
    explicit = {path for path in sources if path.is_file()}
    planned = []
    for photo in (iter_preview_photos(sources) if photos is None else photos):
        source = Path(photo).resolve()
        chosen = (edits or {}).get(photo_edit_key(source), {}).get('style', style)
        styles = [item.strip() for item in chosen.split(',') if item.strip()]
        if not styles:
            continue
        base = source.parent if source in explicit else source.parent / 'watermark_output'
        if output and len(sources) == 1 and not explicit:
            base = Path(output).resolve()
        name = OUTPUT_FILENAME_FORMAT.format(name=developed_stem(source), style=styles[0])
        target = base / f'{name}{developed_suffix(source)}'
        if output and len(sources) == 1 and source in explicit:
            target = Path(output).resolve()
        destinations = tuple(source.parent / sanitize_subfolder(COMPRESS_SUBFOLDER) if item == 'none'
                             else target.parent for item in styles)
        planned.append(GuiExportItem(source, target, chosen, destinations))
    return planned


def pick_preview_photo(paths):
    """返回第一张可预览的照片。"""
    return next(iter_preview_photos(paths), None)


def preview_note_text(picked, has_selection: bool) -> str:
    """预览区说明文字。

    picked 为 pick_preview_photo 的结果：None 表示已选内容里没有可预览
    的图片，此时明确告知用户预览
    暂用示例图，而不是无声无息地换图。"""
    if not has_selection:
        return '未选照片时自动使用示例照片预览'
    if picked:
        kind = 'RAW 显影' if is_raw(picked) else '预览照片'
        return f'{kind}：{Path(picked).name}'
    return ('所选内容没有可预览的图片，'
            '预览暂用示例图')


def grid_shape(n_checked: int) -> tuple[int, int]:
    """全部视图网格形状：按勾选数分配行列，格子尽量大。

    1 个 → 1×1（整幅大图）；2 个 → 1×2；3-4 个 → 2×2；5-6 个 → 2×3；
    7 个 → 2×4。只排已勾选的样式——原来固定 2×4 排满 7 个样式，
    勾 2 个时 5 个空格子白白占掉大半高度，缩略图小到看不清。"""
    n = max(0, int(n_checked))
    if n == 0:
        return 0, 0
    if n == 1:
        return 1, 1
    return (n + 1) // 2, 2


def preview_styles(checked):
    """参与预览的样式：勾选样式去掉「无水印(仅压缩)」(none)。

    无水印不改变照片本体，预览与原图完全一样、没有信息量；其余
    水印样式全部参与预览。顺序沿用 STYLE_OPTIONS 定义顺序。"""
    checked_set = set(checked or ())
    return [k for k, _, _ in STYLE_OPTIONS if k in checked_set and k != 'none']


# ---- 全部视图网格的尺寸口径（选形与摆放共用一套，见 grid_cell_box）----
# 预览面板（LabelFrame padding=10）左右内边距合计
_GRID_PANEL_PAD_X = 20
# 每列固定开销：格子 padx=6 两侧共 12 + 画布高亮边框 1px 两侧共 2。
# 旧代码横向只减常数 44（= 面板内边距 20 + 两列 padx 24），列数一多就漏算：
# 6 列时光 padx 就比预留多出 28px，再摊进每格宽度必然横向溢出
_GRID_PER_COL_COST = 14
# 面板纵向固定占用：面板标题/内边距、视图切换行、底部说明与余量 ≈100px
_GRID_FIXED_H = 100
# 每行固定开销：图注高度 + pady 4×2 + 画布高亮 2 ≈43px
_GRID_PER_ROW_COST = 43
# 格子最小尺寸下限：选形与摆放必须用同一套下限。旧代码选形 80×60、
# 摆放 200×90 各说各话，小面板上「选出的形状」和「实际画出的形状」对不上
_GRID_MIN_CELL_W = 80.0
_GRID_MIN_CELL_H = 60.0


def grid_cell_box(rows, cols, panel_w, panel_h) -> tuple[float, float]:
    """rows×cols 网格在预览面板里的单格可用尺寸 (box_w, box_h)。

    横向按列数摊销面板内宽（每列再扣自己的 padx 与画布高亮开销），
    纵向减面板固定占用后按行均分、再扣每行图注/pady。grid_shape_auto
    的面积择优和 _apply_preview_layout 的实际摆放都用它——「选形时评估
    的格子」就是「实际画出的格子」，多列不会再溢出面板。"""
    rows = max(1, int(rows))
    cols = max(1, int(cols))
    box_w = max(_GRID_MIN_CELL_W,
                (panel_w - _GRID_PANEL_PAD_X - _GRID_PER_COL_COST * cols) / cols)
    box_h = max(_GRID_MIN_CELL_H,
                (panel_h - _GRID_FIXED_H) / rows - _GRID_PER_ROW_COST)
    return box_w, box_h


def grid_shape_auto(n: int, aspect, panel_w=None, panel_h=None) -> tuple[int, int]:
    """全部视图网格形状：在所有行列组合里挑「图片显示面积最大」的一种。

    决策依据 = 照片长宽比 × 面板实际形状：又窄又高的面板竖着排（每格占满
    面板宽）图最大，宽扁的面板横着排占优——自动适配，不写死方向。
    aspect = 照片宽/高；panel 尺寸拿不到（窗口未量好）时退回只看照片方向
    的启发式（横图→行多列少，竖图→行少列多）；再不行回退 grid_shape。"""
    n = max(0, int(n))
    if n == 0:
        return 0, 0
    if n == 1:
        return 1, 1
    if aspect is None:
        return grid_shape(n)
    if not panel_w or not panel_h or panel_w < 120 or panel_h < 120:
        # 尺寸不可信（窗口还没量好）才走启发式；真实窄面板照样面积择优
        landscape = float(aspect) >= 1.0
        if n == 2:
            return (2, 1) if landscape else (1, 2)
        if landscape:
            return (n + 1) // 2, 2
        return 2, (n + 1) // 2
    # 按面板形状择优：枚举行数（列数=放得下所需），算图片实际显示面积
    aspect = max(0.2, min(5.0, float(aspect)))
    best_shape, best_area = (1, n), -1.0
    for r in range(1, min(n, 6) + 1):
        c = -(-n // r)                       # ceil(n/r)
        box_w, box_h = grid_cell_box(r, c, panel_w, panel_h)
        w, h = fit_aspect_box(box_w, box_h, aspect)
        area = w * h
        if area > best_area:                 # 面积并列取行数少的（更紧凑）
            best_shape, best_area = (r, c), area
    return best_shape


def fit_aspect_box(box_w: float, box_h: float, aspect) -> tuple[float, float]:
    """在 box 内取照片长宽比的最大内接矩形（画布贴照片形状，消除空框）。

    aspect None（未知）时直接返回整个 box。"""
    if not aspect or box_w <= 0 or box_h <= 0:
        return box_w, box_h
    aspect = max(0.2, min(5.0, float(aspect)))
    w = min(box_w, box_h * aspect)
    return w, w / aspect


def image_aspect(path):
    """照片按 EXIF 方向转正后的宽/高；读不到返回 None（布局回退均衡模式）。

    相机竖拍普遍存成横向像素 + Orientation=6/8，预览渲染（render_preview）
    和样式合成（exif_transpose）都会把它转正；布局若按原始像素算长宽比，
    竖拍照片会被当成横图，永远排不出「竖图左右并排」。EXIF Orientation
    5-8 表示存储时旋转了 90°，宽高需互换。"""
    if not path:
        return None
    try:
        if is_raw(path):
            w, h = raw_dimensions(path)
            return w / h if h else None
        with Image.open(path) as im:
            w, h = im.size
            try:
                orientation = int(im.getexif().get(0x0112, 1) or 1)
            except Exception:
                orientation = 1
        if orientation in (5, 6, 7, 8):
            w, h = h, w
        return (w / h) if h else None
    except Exception:
        return None


def render_preview(
    photo_path: str,
    styles: list,
    brand: str = '',
    custom_text: str = '',
    overrides: dict = None,
    max_size: int = 1600,
    *,
    original=False,
    positions=None,
    composition=None,
    captured=None,
    grade=None,
    histogram=False,
    _preview_layers=None,
):
    """
    渲染一张照片的水印效果预览图（不保存文件）。

    Args:
        photo_path: 照片路径
        styles: 样式列表（如 ['strip', 'blur']），只渲染第一个
        brand: 强制品牌代码（如 'NIKON'），空则自动识别
        custom_text: 自定义文字
        overrides: 临时覆盖的全局配置，如 {'BORDER_HEIGHT_RATIO': 0.09}；渲染后自动恢复
        max_size: 输出图长边上限（预览图缩小，加快渲染与显示）

    Returns:
        PIL Image（缩小后的效果图）；失败返回 None
    """
    with _PREVIEW_LOCK, _temporary_preview_settings(overrides):
        try:
            # 2. 读取图片（统一规范为 RGB，非常规模式同样会导致部分样式渲染失败）
            raw_input = is_raw(photo_path)
            if raw_input:
                image = _render_raw(photo_path, max(256, max_size) if max_size else 0,
                                    preview=bool(max_size), original=original, grade=grade)
            else:
                with Image.open(photo_path) as opened:
                    image = flatten_to_rgb(opened)
                    image.load()

            # 3. EXIF + 自动旋转
            exif_data = read_exif(photo_path)
            orientation = exif_data.get('orientation', 1)
            if not raw_input and orientation != 1:
                image = auto_rotate_image(image, orientation)

            # 4. Logo：优先强制品牌，其次全局默认品牌，最后EXIF自动识别
            logo_path = ''
            if brand:
                logo_path = get_logo_by_brand(brand)
            if not logo_path and DEFAULT_BRAND:
                logo_path = get_logo_by_brand(DEFAULT_BRAND)
            if not logo_path and exif_data.get('brand'):
                logo_path = get_logo_by_brand(exif_data['brand'])

            # 5. 调色模板（照片本体；预览与导出一致）
            if not raw_input and not original:
                image = _apply_grade(image, grade)
            if histogram:
                # 只取调色后的照片本体，避免黑边、白底及文字造成额外波峰。
                sample = image.resize((min(320, image.width), min(320, image.height)), Image.Resampling.NEAREST)
                counts = tuple(sample.histogram())

            # 6. 渲染指定样式（预览按所选样式原样渲染，不做智能样式替换，
            #    让用户能直观对比各样式的差异）
            if not styles:
                return None
            result = image if original else apply_single_style(image, styles[0], exif_data, custom_text, logo_path,
                                                               card_options=(overrides or {}).get('CARD_OPTIONS'),
                                                               positions=positions, composition=composition, captured=captured,
                                                               _preview_layers=_preview_layers)

            # 7. 缩小到预览尺寸
            if result.size != image.size and 'preview_aperture' not in result.info:
                side = (result.width - image.width) / 2
                result.info['preview_aperture'] = (side / result.width, side / result.height,
                                                   image.width / result.width, image.height / result.height)
            if max_size:
                result.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            if histogram:
                result.info['grade_histogram'] = counts
            if not original and styles[0] in ('stamp', 'calendar'):
                result.info['missing_date'] = not (captured or capture_stamp.capture_time(exif_data))
            if _preview_layers and result.size != _preview_layers['size']:
                for name in ('base', 'overlay'):
                    _preview_layers[name] = _preview_layers[name].resize(result.size, Image.Resampling.LANCZOS)
            return result
        except Exception as e:
            print(f"  [预览] 渲染失败: {e}")
            return None


def make_preview_photoimage(win, pil_img, max_w=360, max_h=400):
    """把 PIL 预览图按比例缩小并转为 Tk PhotoImage（必须在主线程调用）"""
    from PIL import ImageTk
    if pil_img is None:
        return None
    img = pil_img.copy()
    img.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(img, master=win)


class ToolTip:
    """悬浮提示：鼠标悬停在控件上时显示黄色小气泡说明"""

    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tip = None
        widget.bind('<Enter>', self._show, add='+')
        widget.bind('<Leave>', self._hide, add='+')

    def _show(self, event=None):
        if self.tip is not None:
            return
        try:
            import tkinter as tk
            x = self.widget.winfo_rootx() + 14
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            self.tip = tk.Toplevel(self.widget)
            self.tip.wm_overrideredirect(True)
            self.tip.wm_geometry(f'+{x}+{y}')
            self.tip.wm_attributes('-topmost', True)
            lb = tk.Label(self.tip, text=self.text, bg='#ffffe1', fg='#333333',
                          justify='left', relief='solid', borderwidth=1,
                          padx=8, pady=5, font=('Microsoft YaHei UI', 9),
                          wraplength=320)
            lb.pack()
        except Exception:
            self.tip = None

    def _hide(self, event=None):
        if self.tip is not None:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None


def open_settings_window(parent=None, preview_photo='', preview_styles='', preview_brand='', *,
                         show_grade=False, focus=None, captured=None, local_grade=None) -> bool:
    """
    打开设置窗口，所有设置保存到个人配置 用户设置.ini（不覆盖默认配置
    水印设置.ini）并立即生效

    Args:
        parent: 父窗口（设置窗口作为其子窗口）
        preview_photo: 实时预览用的照片路径（空则自动用 input/ 里的示例照片）
        preview_styles: 主窗口勾选的样式列表（预览窗口默认显示第一个）
        preview_brand: 主窗口选择的品牌代码（预览优先使用）
        focus: 只打开指定样式的控件，或用 output 打开输出设置
        local_grade: 单张高级调色的 [参数, 强度]，确认保存才更新，不写整批设置

    Returns:
        True=已保存，False=取消
    """
    import tkinter as tk
    from tkinter import ttk, filedialog, font as tkfont

    win = tk.Toplevel(parent) if parent else tk.Tk()
    win.withdraw()
    win.title("Photo Watermark - 设置")
    win.resizable(True, True)
    ui_common.apply_theme(win)
    if parent:
        win.transient(parent)

    saved = {'flag': False}

    # ===== 配置变量 =====
    _brand_code = {n: c for n, c in BRAND_OPTIONS}
    _brand_name = {c: n for n, c in BRAND_OPTIONS}
    v_brand = tk.StringVar(value=_brand_name.get(DEFAULT_BRAND.upper(), '自动'))
    v_text = tk.StringVar(value=DEFAULT_TEXT)
    # 签名字体：下拉显示中文名，存 ini 和预览用 key
    _sig_key = {label: key for key, label in signature_fonts.font_choices()}
    v_sig_font = tk.StringVar(value=signature_fonts.label_of(SIGNATURE_FONT) or '跟随全局字体')
    # 样式用中文显示，保存时映射回代码
    _style_name = {k: lbl for k, lbl, _ in STYLE_OPTIONS}
    _style_code = {lbl: k for k, lbl, _ in STYLE_OPTIONS}
    style_focus = focus in _style_name and focus != 'none'
    focus_output = focus == 'output'
    v_style = tk.StringVar(value=_style_name.get(DEFAULT_STYLE.split(',')[0].strip(), '白底条形'))
    _sub_map = {0: '最高质量(文件最大)', 1: '平衡(推荐)', 2: '文件较小(画质略降)'}
    _sub_rev = {v: k for k, v in _sub_map.items()}
    v_sub_display = tk.StringVar(value=_sub_map.get(JPEG_SUBSAMPLING, _sub_map[0]))
    v_bg = tk.StringVar(value=BORDER_BACKGROUND_IMAGE)
    v_bg_alpha = tk.IntVar(value=BORDER_BACKGROUND_OPACITY)
    v_quality = tk.IntVar(value=JPEG_QUALITY)
    v_strip_h = tk.IntVar(value=int(BORDER_HEIGHT_RATIO * 1000))          # 千分比
    v_blur_side = tk.IntVar(value=round(BLUR_BORDER_RATIO * 1000))
    v_blur_intensity = tk.IntVar(value=BLUR_INTENSITY)
    v_border_side = tk.IntVar(value=round(BORDER_SIDE_RATIO * 1000))
    v_border_bottom = tk.IntVar(value=round(BORDER_BOTTOM_RATIO * 1000))
    frame_vars = {key: (tk.IntVar(value=round(side * 1000)), tk.IntVar(value=round(bottom * 1000)))
                  for key, (side, bottom) in FRAME_SIZES.items()}
    stamp_only = tk.BooleanVar(value=STAMP_DATE_ONLY)
    stamp_scale = tk.IntVar(value=STAMP_SCALE)
    stamp_ink = tk.StringVar(value=STAMP_INK)
    v_logo_h = tk.IntVar(value=int(LOGO_HEIGHT_RATIO * 100))             # 百分比（Logo高度占边框高度）
    position_names = POSITION_LABELS
    custom_position = TRANSPARENT_POSITION if isinstance(TRANSPARENT_POSITION, tuple) else None
    v_pos = tk.StringVar(value='自定义' if custom_position else position_names.get(TRANSPARENT_POSITION, '右下'))
    v_alpha = tk.IntVar(value=TRANSPARENT_OPACITY)
    v_font = tk.IntVar(value=int(TRANSPARENT_FONT_RATIO * 1000))          # 千分比
    v_border_color = tk.StringVar(value=color_to_name(BORDER_FRAME_COLOR))
    v_border_text = tk.StringVar(value=color_to_name(BORDER_TEXT_COLOR))
    v_auto = tk.BooleanVar(value=bool(AUTO_OPEN_OUTPUT))
    v_keep_exif = tk.BooleanVar(value=bool(KEEP_SHOOTING_EXIF))
    v_console = tk.BooleanVar(value=bool(SHOW_CONSOLE_WINDOW))
    v_smart = tk.BooleanVar(value=(SMART_STYLE == 'auto'))
    v_art_font = tk.IntVar(value=int(ART_FONT_RATIO * 1000))          # 千分比
    v_art_params = tk.IntVar(value=int(ART_PARAMS_RATIO * 10000))     # 万分比
    v_art_shadow = tk.BooleanVar(value=bool(ART_TEXT_SHADOW))
    v_art_color = tk.StringVar(value=color_to_name(ART_TEXT_COLOR))
    v_art_pick = tk.StringVar(value=art_font_label(ART_FONT_PATH))   # 显示文字，保存时转路径
    v_wm_ratio = tk.IntVar(value=int(WORDMARK_RATIO * 1000))           # 千分比
    v_wm_color = tk.StringVar(value=color_to_name(WORDMARK_TEXT_COLOR))
    v_wm_shadow = tk.BooleanVar(value=bool(WORDMARK_TEXT_SHADOW))

    # 压缩/转换（无水印样式）设置
    _edge_map = {0: '保持原尺寸', 7680: '8K (7680)', 3840: '4K (3840)', 2560: '2K (2560)'}
    _edge_rev = {v: k for k, v in _edge_map.items()}
    v_max_edge = tk.StringVar(value=_edge_map.get(COMPRESS_MAX_EDGE, str(COMPRESS_MAX_EDGE)))
    v_target_mb = tk.StringVar(value='%g' % COMPRESS_TARGET_MB)
    v_subfolder = tk.StringVar(value=COMPRESS_SUBFOLDER)

    # 调色模板（照片本体）：模板 + 强度 + 编辑用滑杆
    _grade_off = color_grade.OFF_TEMPLATE
    _local_name = '当前照片'
    initial_grade = GRADE_TEMPLATE if GRADE_TEMPLATE in GRADE_TEMPLATES else _grade_off
    initial_amount = GRADE_STRENGTH
    if local_grade is not None:
        initial_grade, initial_amount = _local_name, local_grade[1]
    v_grade = tk.StringVar(value=initial_grade)
    v_grade_strength = tk.IntVar(value=max(0, min(100, int(initial_amount))))
    v_raw_highlights = tk.BooleanVar(value=RAW_RECOVER_HIGHLIGHTS)
    v_grade_preview = tk.StringVar(value=v_grade.get())
    v_grade_name = tk.StringVar(value='我的模板')
    v_g_expo = tk.IntVar(value=0)
    v_g_cont = tk.IntVar(value=100)
    v_g_hi = tk.IntVar(value=0)
    v_g_sh = tk.IntVar(value=0)
    v_g_sat = tk.IntVar(value=100)
    v_g_temp = tk.IntVar(value=0)
    v_g_tint = tk.IntVar(value=0)
    v_g_black = tk.IntVar(value=0)
    v_g_mid = tk.IntVar(value=0)
    v_g_vibrance = tk.IntVar(value=0)
    v_g_whites = tk.IntVar(value=0)      # 白色色阶（滑杆 −100..100，内部 −1..1）
    v_g_blacks = tk.IntVar(value=0)      # 黑色色阶
    v_g_bright = tk.IntVar(value=0)      # 亮度
    v_color_mix = {f'{band}_{axis}': tk.IntVar(value=0)
                   for band, *_ in color_grade.COLOR_BANDS for axis, _ in color_grade.COLOR_AXES}
    v_original = tk.BooleanVar(value=False)
    card_templates = dict(CARD_TEMPLATES)
    card_flags = {key: tk.BooleanVar(value=key in CARD_OPTIONS.fields) for key in CARD_FIELDS}
    manual_camera = tk.StringVar(value=CARD_OPTIONS.manual_camera)
    card_theme = tk.StringVar(value=THEMES[CARD_OPTIONS.theme])
    card_name = tk.StringVar()

    def current_card():
        return CardOptions(tuple(key for key, flag in card_flags.items() if flag.get()),
                           manual_camera.get().strip()[:100],
                           next(key for key, label in THEMES.items() if label == card_theme.get()))
    v_g_auto = tk.BooleanVar(value=True)

    def _parse_max_edge(s: str) -> int:
        """「最大边长」显示值 -> 像素数：档位名查表，数字直读，非法回退 0（保持原尺寸）"""
        s = (s or '').strip()
        if s in _edge_rev:
            return _edge_rev[s]
        try:
            return max(0, int(float(s)))
        except ValueError:
            return 0

    def _parse_target_mb(s: str) -> float:
        """「目标体积」文本 -> MB 数：非法或负数回退 0（关闭）"""
        try:
            return max(0.0, float(s))
        except ValueError:
            return 0.0

    # ===== 实时预览（嵌入设置窗口右侧） =====
    preview_cards = [item for item in STYLE_OPTIONS if not style_focus or item[0] == focus]
    if show_grade:
        # 高级调色只预览当前样式，避免每次拖动都重复显影全部样式。
        selected = (preview_styles or DEFAULT_STYLE).split(',')[0].strip()
        preview_cards = [item for item in STYLE_OPTIONS if item[0] == selected] or [STYLE_OPTIONS[1]]
    card_w, card_h = (414, 390) if show_grade else (205, 140)
    preview_state = {
        'seq': 0,
        'photo': '' if focus_output else preview_photo or get_demo_photo(),
        'styles': [k for k, _, _ in preview_cards],
        'photo_img': {},   # style -> PhotoImage 保持引用
        'pending': None,   # 防抖用的 after id
    }
    def selected_position():
        return custom_position if v_pos.get() == '自定义' else parse_position(v_pos.get())

    def selected_frame_sizes():
        return {key: (side.get() / 1000, bottom.get() / 1000)
                for key, (side, bottom) in frame_vars.items()}

    def valid_frame_size(key, side, bottom):
        return (0 if key == 'cinema' else .001) <= side <= .5 and .001 <= bottom <= .5

    def build_preview_overrides() -> dict:
        """从设置窗口当前控件值收集临时覆盖配置（未保存也生效于预览）"""
        return {
            'BORDER_HEIGHT_RATIO': v_strip_h.get() / 1000.0,
            'BLUR_BORDER_RATIO': v_blur_side.get() / 1000,
            'BLUR_INTENSITY': v_blur_intensity.get(),
            'BORDER_SIDE_RATIO': v_border_side.get() / 1000,
            'BORDER_BOTTOM_RATIO': v_border_bottom.get() / 1000,
            'LOGO_HEIGHT_RATIO': v_logo_h.get() / 100.0,
            'TRANSPARENT_OPACITY': v_alpha.get(),
            'TRANSPARENT_FONT_RATIO': v_font.get() / 1000.0,
            'TRANSPARENT_POSITION': selected_position(),
            'BORDER_BACKGROUND_IMAGE': v_bg.get(),
            'BORDER_BACKGROUND_OPACITY': v_bg_alpha.get(),
            'BORDER_FRAME_COLOR': parse_color(v_border_color.get()),
            'BORDER_TEXT_COLOR': parse_color(v_border_text.get()),
            'SMART_STYLE': 'auto' if v_smart.get() else 'off',
            'ART_FONT_PATH': art_font_path(v_art_pick.get()),
            'ART_FONT_RATIO': v_art_font.get() / 1000.0,
            'ART_PARAMS_RATIO': v_art_params.get() / 10000.0,
            'ART_TEXT_COLOR': parse_color(v_art_color.get()),
            'ART_TEXT_SHADOW': v_art_shadow.get(),
            'WORDMARK_RATIO': v_wm_ratio.get() / 1000.0,
            'WORDMARK_TEXT_COLOR': parse_color(v_wm_color.get()),
            'WORDMARK_TEXT_SHADOW': v_wm_shadow.get(),
            'RAW_RECOVER_HIGHLIGHTS': v_raw_highlights.get(),
            'SIGNATURE_FONT': _sig_key.get(v_sig_font.get(), signature_fonts.DEFAULT_KEY),
            'CARD_OPTIONS': current_card(),
            'STAMP_DATE_ONLY': stamp_only.get(), 'STAMP_SCALE': stamp_scale.get(), 'STAMP_INK': stamp_ink.get(),
            'FRAME_SIZES': {key: (side, bottom) if valid_frame_size(key, side, bottom) else FRAME_SIZES[key]
                            for key, (side, bottom) in selected_frame_sizes().items()},
        }

    def refresh_preview():
        """防抖后后台线程渲染预览，结果回主线程显示"""
        if not preview_state['photo']:
            return
        # 取消上一次未执行的防抖回调，拖动滑杆时只保留最新一次渲染
        if preview_state['pending'] is not None:
            try:
                win.after_cancel(preview_state['pending'])
            except Exception:
                pass
            preview_state['pending'] = None
        preview_state['seq'] += 1
        seq = preview_state['seq']

        def fire():
            preview_state['pending'] = None
            _do_refresh_preview(seq)

        try:
            preview_state['pending'] = win.after(180, fire)
        except Exception:
            pass

    def _do_refresh_preview(seq):
        # 在主线程读取所有 tkinter 控件值，再交给后台线程渲染
        brand = _brand_code.get(v_brand.get(), '') or preview_brand
        custom_text = v_text.get()
        overrides = build_preview_overrides()
        grade = preview_grade()
        original = v_original.get()
        photo = preview_state['photo']
        # 无水印(仅压缩)不改变照片本体，预览没有信息量，不参与
        styles_list = [s for s in preview_state['styles'] if show_grade or s != 'none']
        done = {'results': {}, 'ready': False, 'cancel': False}
        # 取消上一次还在跑的渲染线程，避免拖动滑杆时线程越积越多
        prev = preview_state.get('inflight')
        if prev is not None:
            prev['cancel'] = True
        preview_state['inflight'] = done

        def work():
            original_image = None
            for st in styles_list:
                if done['cancel']:
                    return
                try:
                    img = original_image if original and original_image is not None else render_preview(
                        photo, [st],
                        brand=brand, custom_text=custom_text,
                        overrides=overrides, max_size=800, original=original, captured=captured,
                        grade=grade, histogram=True,
                    )
                except Exception as exc:
                    # 单样式失败不拖垮整组：该格标红提示，其余照常
                    img = None
                    print(f'  [预览] {st} 渲染失败: {exc}', flush=True)
                if original:
                    original_image = img
                done['results'][st] = img
            done['ready'] = True

        threading.Thread(target=work, daemon=True).start()

        # 主线程轮询渲染结果（不跨线程调 tkinter，绝对安全）
        def poll():
            if seq != preview_state['seq'] or done['cancel']:
                return  # 已有更新的渲染，放弃旧结果
            if not done['ready']:
                try:
                    win.after(40, poll)
                except Exception:
                    pass
                return
            _show_preview(done['results'])

        try:
            win.after(40, poll)
        except Exception:
            pass

    def _show_preview(results):
        first = next((img for img in results.values() if img is not None), None)
        advanced_curves.set_histogram(first.info.get('grade_histogram') if first else None)
        for st, (cv, cap_lb) in pv_cells.items():
            img = results.get(st)
            if img is None:
                preview_state['photo_img'][st] = None
                cv.itemconfig(pv_img_ids[st], image='')
                cap_lb.config(foreground='#999999')
                continue
            photo = make_preview_photoimage(win, img, max_w=card_w, max_h=card_h)
            preview_state['photo_img'][st] = photo  # 保持引用防止被回收
            cv.itemconfig(pv_img_ids[st], image=photo)
            cap_lb.config(foreground='#1f3a5f')

    def add_scale(parent, row, label, var, frm, to, fmt, divisor=1, tip='', neutral=None):
        """一行：文字 + 滑杆 + 可编辑数值框（可输入任意数值，滑杆范围不变，实时生效）"""
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky='w', pady=2)

        # 可编辑数值框：用 StringVar + trace 实现，输入即实时生效（不限制范围）
        evar = tk.StringVar(value=fmt % (var.get() / divisor))
        e_val = ttk.Entry(parent, textvariable=evar, width=8, justify='center')
        e_val.grid(row=row, column=2, sticky='e', padx=(4, 0), pady=2)

        sc = ttk.Scale(parent, from_=frm, to=to, variable=var, length=170,
                       command=lambda v: evar.set(fmt % (float(v) / divisor)))
        sc.grid(row=row, column=1, sticky='ew', pady=2)

        def _on_type(*a):
            """输入变化 → 写入变量（不做范围限制），滑杆位置自动适配"""
            try:
                val = float(evar.get())
                new_v = int(round(val * divisor))
                if new_v != var.get():   # 值未变则不写，避免循环
                    var.set(new_v)
            except (ValueError, AttributeError, OverflowError):
                pass  # 非法文本或 inf 等超界值：忽略本次输入

        def _normalize(event=None):
            """回车/失焦时把输入规范化为标准格式"""
            try:
                evar.set(fmt % (var.get() / divisor))
            except Exception:
                pass

        evar.trace_add('write', _on_type)
        e_val.bind('<Return>', _normalize)
        e_val.bind('<FocusOut>', _normalize)
        if neutral is not None:
            def reset():
                var.set(neutral)
                _normalize()
            ttk.Button(parent, text="复位", width=4, command=reset).grid(row=row, column=3, padx=(4, 0))
        if tip:
            ToolTip(sc, tip)
            ToolTip(e_val, tip + "\n可直接输入任意数值，不受滑杆范围限制。")

    def browse_bg():
        path = filedialog.askopenfilename(
            title="选择边框背景图",
            filetypes=[("照片与 RAW", PHOTO_FILE_FILTER), ("所有文件", "*.*")],
            parent=win,
        )
        if path:
            v_bg.set(path)

    def browse_art_font():
        path = filedialog.askopenfilename(
            title="选择艺术字体文件",
            filetypes=[("字体文件", "*.ttf *.otf *.ttc"), ("所有文件", "*.*")],
            parent=win,
        )
        if path:
            v_art_pick.set(path)

    def on_restore_defaults():
        """把所有设置重置为默认值（读 水印设置.ini 默认配置），预览立即更新"""
        nonlocal custom_position
        from tkinter import messagebox
        if not messagebox.askyesno(
                "恢复默认",
                "确定把所有设置恢复为默认值吗？\n预览会立即更新，点「保存」后生效。",
                parent=win):
            return
        try:
            cp = configparser.ConfigParser(interpolation=None)
            dp = Path(resource_path('水印设置.ini'))
            if dp.exists():
                cp.read(dp, encoding='utf-8')

            def gd(section, key, fallback, cast=str):
                try:
                    if cp.has_option(section, key):
                        v = cp.get(section, key)
                        if cast is int:
                            return int(float(v))
                        if cast is float:
                            return float(v)
                        return v
                except Exception:
                    pass
                return fallback

            v_text.set(gd('基础设置', '自定义文字', ''))
            v_sig_font.set(signature_fonts.label_of(gd('基础设置', '签名字体', 'default')) or '跟随全局字体')
            v_raw_highlights.set(str(gd('基础设置', 'RAW高光恢复', '是')).lower() in ('是', 'yes', 'true', '1'))
            v_style.set(_style_name.get(gd('基础设置', '默认样式', 'strip'), '白底条形'))
            v_brand.set(_brand_name.get(str(gd('基础设置', '默认品牌', '')).upper(), '自动'))
            v_bg.set(gd('基础设置', '边框背景图', ''))
            v_bg_alpha.set(gd('基础设置', '边框背景图透明度', 128, int))
            v_quality.set(gd('基础设置', 'JPEG质量', 98, int))
            v_sub_display.set(_sub_map.get(gd('基础设置', 'JPEG色度采样', 0, int), _sub_map[0]))
            _edge_def = gd('压缩设置', '最大边长', 0, int)
            v_max_edge.set(_edge_map.get(_edge_def, str(_edge_def)))
            v_target_mb.set('%g' % gd('压缩设置', '目标体积MB', 0, float))
            v_subfolder.set(gd('压缩设置', '压缩输出子文件夹', 'JPEG'))
            v_auto.set(str(gd('基础设置', '自动打开输出', '否')).lower() in ('是', 'yes', 'true', '1'))
            v_keep_exif.set(str(gd('基础设置', '保留拍摄参数', '是')).lower() in ('是', 'yes', 'true', '1'))
            v_console.set(str(gd('基础设置', '显示控制台窗口', '否')).lower() in ('是', 'yes', 'true', '1'))
            v_smart.set(str(gd('智能样式', '启用智能样式', '是')).lower() in ('是', 'yes', 'true', '1'))
            v_strip_h.set(int(round(gd('白条边框', '边框高度', 0.08, float) * 1000)))
            v_blur_side.set(round(gd('模糊边框', '边框宽度', 0.06, float) * 1000))
            v_blur_intensity.set(gd('模糊边框', '模糊强度', 15, int))
            v_border_side.set(round(gd('纯色边框', '边框宽度', 0.04, float) * 1000))
            v_border_bottom.set(round(gd('纯色边框', '底部宽度', 0.08, float) * 1000))
            for key, (side, bottom) in load_frame_sizes(cp).items():
                frame_vars[key][0].set(round(side * 1000))
                frame_vars[key][1].set(round(bottom * 1000))
            stamp_only.set(False)
            stamp_scale.set(100)
            stamp_ink.set('琥珀橙')
            v_logo_h.set(int(round(gd('白条边框', 'Logo高度', 0.7, float) * 100)))
            position = parse_position(gd('半透明水印', '位置', 'bottom-right'))
            if isinstance(position, tuple):
                custom_position = position
                cb_pos.configure(values=(*position_names.values(), '自定义'))
            v_pos.set(position_names.get(position, '自定义'))
            v_alpha.set(gd('半透明水印', '透明度', 128, int))
            v_font.set(int(round(gd('半透明水印', '字体大小', 0.02, float) * 1000)))
            v_border_color.set(color_to_name(parse_color(gd('颜色设置', '边框颜色', '黑色'))))
            v_border_text.set(color_to_name(parse_color(gd('颜色设置', '边框文字颜色', '白色'))))
            v_art_pick.set(art_font_label(gd('艺术字体', '艺术字体路径', '')))
            v_art_font.set(int(round(gd('艺术字体', '字体大小', 0.028, float) * 1000)))
            v_art_params.set(int(round(gd('艺术字体', '参数字体大小', 0.015, float) * 10000)))
            v_art_shadow.set(str(gd('艺术字体', '文字阴影', '是')).lower() in ('是', 'yes', 'true', '1'))
            v_art_color.set(color_to_name(parse_color(gd('艺术字体', '文字颜色', '白色'))))
            v_wm_ratio.set(int(round(gd('官方字标', '字标大小', 0.04, float) * 1000)))
            v_wm_color.set(color_to_name(parse_color(gd('官方字标', '文字颜色', '白色'))))
            v_wm_shadow.set(str(gd('官方字标', '文字阴影', '是')).lower() in ('是', 'yes', 'true', '1'))
            refresh_preview()
        except Exception as e:
            messagebox.showerror("恢复默认失败", f"恢复默认时出错：\n{e}", parent=win)

    def on_save():
        from tkinter import messagebox
        if local_grade is not None:
            local_grade[:] = preview_grade()
            if inflight := preview_state.get('inflight'):
                inflight['cancel'] = True
            saved['flag'] = True
            win.destroy()
            return
        sizes = selected_frame_sizes()
        for key, (side, bottom) in sizes.items():
            if (focus is None or focus == key) and not valid_frame_size(key, side, bottom):
                messagebox.showerror('保存失败', f'{FRAMES[key].label}的尺寸应在 0.001 到 0.5 之间，银幕侧边可设为 0。',
                                     parent=win)
                return
        selected_grade = v_grade.get()
        if v_grade_preview.get() == _EDIT:
            selected_grade = '当前调色'
            try:
                color_grade.save_template(get_base_dir(), selected_grade, _grade_edit_vars())
            except (OSError, ValueError) as error:
                messagebox.showerror('调色保存失败', str(error), parent=win)
                return
        save_items = [
            ('时间印', '仅日期', '是' if stamp_only.get() else '否'),
            ('时间印', '字号百分比', str(max(50, min(200, stamp_scale.get())))),
            ('时间印', '颜色', stamp_ink.get()),
            ('基础设置', '自定义文字', v_text.get()),
            ('基础设置', '签名字体', _sig_key.get(v_sig_font.get(), signature_fonts.DEFAULT_KEY)),
            ('基础设置', '默认样式', _style_code.get(v_style.get(), v_style.get())),
            ('基础设置', '默认品牌', _brand_code.get(v_brand.get(), '')),
            ('基础设置', '边框背景图', v_bg.get()),
            ('基础设置', '边框背景图透明度', str(v_bg_alpha.get())),
            ('基础设置', 'JPEG质量', str(v_quality.get())),
            ('基础设置', 'JPEG色度采样', str(_sub_rev.get(v_sub_display.get(), 0))),
            ('压缩设置', '最大边长', str(_parse_max_edge(v_max_edge.get()))),
            ('压缩设置', '目标体积MB', '%g' % _parse_target_mb(v_target_mb.get())),
            ('压缩设置', '压缩输出子文件夹', v_subfolder.get().strip() or 'JPEG'),
            ('基础设置', '自动打开输出', '是' if v_auto.get() else '否'),
            ('基础设置', '保留拍摄参数', '是' if v_keep_exif.get() else '否'),
            ('基础设置', '显示控制台窗口', '是' if v_console.get() else '否'),
            ('智能样式', '启用智能样式', '是' if v_smart.get() else '否'),
            ('白条边框', '边框高度', fmt_float(v_strip_h.get() / 1000)),
            ('白条边框', 'Logo高度', fmt_float(v_logo_h.get() / 100)),
            ('模糊边框', '边框宽度', fmt_float(v_blur_side.get() / 1000)),
            ('模糊边框', '模糊强度', str(v_blur_intensity.get())),
            ('纯色边框', '边框宽度', fmt_float(v_border_side.get() / 1000)),
            ('纯色边框', '底部宽度', fmt_float(v_border_bottom.get() / 1000)),
            ('半透明水印', '位置', watermark_position_setting(selected_position())),
            ('半透明水印', '透明度', str(v_alpha.get())),
            ('半透明水印', '字体大小', fmt_float(v_font.get() / 1000)),
            ('颜色设置', '边框颜色', v_border_color.get()),
            ('颜色设置', '边框文字颜色', v_border_text.get()),
            ('艺术字体', '艺术字体路径', art_font_path(v_art_pick.get())),
            ('艺术字体', '字体大小', fmt_float(v_art_font.get() / 1000)),
            ('艺术字体', '参数字体大小', fmt_float(v_art_params.get() / 10000, 4)),
            ('艺术字体', '文字颜色', v_art_color.get()),
            ('艺术字体', '文字阴影', '是' if v_art_shadow.get() else '否'),
            ('官方字标', '字标大小', fmt_float(v_wm_ratio.get() / 1000)),
            ('官方字标', '文字颜色', v_wm_color.get()),
            ('官方字标', '文字阴影', '是' if v_wm_shadow.get() else '否'),
            ('基础设置', '调色模板', selected_grade),
            ('基础设置', '调色强度', str(v_grade_strength.get())),
            ('基础设置', 'RAW高光恢复', '是' if v_raw_highlights.get() else '否'),
            ('参数卡', '预设', json.dumps({'current': current_card().to_dict(), 'templates': card_templates},
                                       ensure_ascii=False)),
        ]
        for key, (side, bottom) in sizes.items():
            section = FRAMES[key].label
            save_items.extend([(section, '边框宽度', fmt_float(side)), (section, '底栏高度', fmt_float(bottom))])
        if show_grade:
            save_items = [item for item in save_items if item[1] in {'调色模板', '调色强度', 'RAW高光恢复'}]
        elif focus_output:
            output_keys = {'JPEG质量', 'JPEG色度采样', '自动打开输出', '保留拍摄参数'}
            save_items = [item for item in save_items if item[0] == '压缩设置'
                          or (item[0] == '基础设置' and item[1] in output_keys)]
        elif style_focus:
            sections = {'strip': {'白条边框'}, 'transparent': {'半透明水印'}, 'stamp': {'时间印'},
                        'border': {'纯色边框', '颜色设置'}, 'blur': {'模糊边框'},
                        'art': {'艺术字体'}, 'wordmark': {'官方字标'},
                        'parameter_card': {'参数卡'}, 'leica_card': {'参数卡'}}
            sections.update({key: {frame.label} for key, frame in FRAMES.items()})
            save_items = [item for item in save_items if item[0] in sections.get(focus, ())
                          or item[:2] in (('基础设置', '自定义文字'), ('基础设置', '签名字体'))]
        failures = []
        for sec, key, val in save_items:
            if not update_ini_value(sec, key, val):
                failures.append(f'{sec}.{key}')
        if failures:
            messagebox.showerror(
                '保存失败',
                f'以下设置未能保存（exe 所在文件夹可能没有写入权限）：\n'
                f'{chr(10).join(failures)}\n\n'
                f'配置文件位置：\n{get_base_dir() / "用户设置.ini"}',
                parent=win)
            return  # 不关窗口，让用户知道保存失败
        if inflight := preview_state.get('inflight'):
            inflight['cancel'] = True
        with _PREVIEW_LOCK:
            refresh_globals_from_ini()
        saved['flag'] = True
        win.destroy()

    # ===== 布局 =====
    win.configure(bg='#f5f7fa')
    # 顶部深蓝标题栏
    s_hdr = tk.Frame(win, bg='#1e3a5f')
    s_hdr.pack(fill='x')
    title = ('本张调色' if local_grade is not None else '整批调色') if show_grade else '设置'
    tk.Label(s_hdr, text=title, font=('Microsoft YaHei UI', 13, 'bold'),
             bg='#1e3a5f', fg='#ffffff').pack(side='left', padx=14, pady=10)
    tk.Label(s_hdr, text=VERSION, font=('Microsoft YaHei UI', 9),
             bg='#2e5a8f', fg='#d9e7f6', padx=6, pady=1).pack(side='left', pady=10)
    tk.Label(s_hdr, text="调整后预览即时更新，点「保存」生效", font=('Microsoft YaHei UI', 9),
             bg='#1e3a5f', fg='#9db4d0').pack(side='right', padx=(6, 14), pady=10)
    reset_lb = tk.Label(s_hdr, text="恢复默认", font=('Microsoft YaHei UI', 9),
                        bg='#1e3a5f', fg='#d9e7f6', cursor='hand2')
    reset_lb.pack(side='right', padx=(0, 4), pady=10)
    reset_lb.bind('<Button-1>', lambda e: v_grade.set(_grade_off) if show_grade else on_restore_defaults())
    tk.Frame(win, height=2, bg='#2e5a8f').pack(fill='x')

    # 内容可横向、纵向滚动，小屏幕也能访问全部设置；保存按钮固定在底部。
    viewport = ttk.Frame(win)
    viewport.pack(fill='both', expand=True)
    viewport.rowconfigure(0, weight=1)
    viewport.columnconfigure(0, weight=1)
    settings_canvas = tk.Canvas(viewport, highlightthickness=0, background='#f5f7fa')
    settings_canvas.grid(row=0, column=0, sticky='nsew')
    settings_vscroll = ttk.Scrollbar(viewport, orient='vertical', command=settings_canvas.yview)
    settings_vscroll.grid(row=0, column=1, sticky='ns')
    settings_hscroll = ttk.Scrollbar(viewport, orient='horizontal', command=settings_canvas.xview)
    settings_hscroll.grid(row=1, column=0, sticky='ew')
    settings_canvas.configure(yscrollcommand=settings_vscroll.set, xscrollcommand=settings_hscroll.set)
    outer = ttk.Frame(settings_canvas, padding=10)
    settings_item = settings_canvas.create_window((0, 0), window=outer, anchor='nw')
    outer.bind('<Configure>', lambda event: settings_canvas.configure(
        scrollregion=settings_canvas.bbox('all')))
    settings_canvas.bind('<Configure>', lambda event: settings_canvas.itemconfigure(
        settings_item, width=max(event.width, outer.winfo_reqwidth())))
    outer.columnconfigure(0, weight=1)

    def scroll_settings(event):
        if event.widget.winfo_class() in ('TCombobox', 'TSpinbox', 'Spinbox', 'Scale', 'TScale'):
            return
        direction = -1 if event.delta > 0 else 1
        if event.state & 1:
            settings_canvas.xview_scroll(direction * 3, 'units')
        else:
            settings_canvas.yview_scroll(direction * 3, 'units')
        return 'break'

    win.bind('<MouseWheel>', scroll_settings)
    win.bind('<Shift-MouseWheel>', scroll_settings)

    # ===== 左侧：选项卡（总设置 / 样式设置） =====
    nb = ttk.Notebook(outer)
    nb.grid(row=0, column=0, sticky='nsew', padx=(0, 12))

    # ---------------- 总设置 ----------------
    tab_g = ttk.Frame(nb, padding=12)
    nb.add(tab_g, text="  总设置  ")
    ttk.Label(tab_g, text="这些设置对所有水印样式生效", foreground='#666666').pack(
        anchor='w', pady=(0, 8))
    # 总设置按用途分组
    g_wrap = ttk.Frame(tab_g)
    g_wrap.pack(fill='x')

    # 组1：水印文字与样式
    g1 = ttk.LabelFrame(g_wrap, text="水印文字与样式", padding=10)
    g1.grid(row=0, column=0, sticky='nsew', padx=(0, 6), pady=(0, 6))
    g1.columnconfigure(1, weight=1)
    ttk.Label(g1, text="自定义文字/签名:").grid(row=0, column=0, sticky='w', pady=5)
    e_text = ttk.Entry(g1, textvariable=v_text, width=24)
    e_text.grid(row=0, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(e_text, "显示在水印上的自定义文字（如摄影师名字）。\n留空则不显示。\n示例：©我的名字")
    ttk.Label(g1, text="签名字体:").grid(row=1, column=0, sticky='w', pady=5)
    cb_sig_font = ttk.Combobox(g1, textvariable=v_sig_font, state='readonly', width=22,
                               values=[label for _, label in signature_fonts.font_choices()])
    cb_sig_font.grid(row=1, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(cb_sig_font, "上面「自定义文字/签名」用的字体（exe 内置的开源字体）：\n"
                         "跟随全局字体 = 和参数文字一样；其余 8 款中英文都能写。\n"
                         "字体没收录的字自动用全局字体补上，不会出现方框。")
    ttk.Label(g1, text="默认样式:").grid(row=2, column=0, sticky='w', pady=5)
    cb_style = ttk.Combobox(g1, textvariable=v_style,
                            values=[_style_name[k] for k, _, _ in STYLE_OPTIONS],
                            state='readonly', width=22)
    cb_style.grid(row=2, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(cb_style, "默认使用的水印样式：\n白底条形 = 照片下方参数条（尼康/佳能风格）\n半透明 = 文字直接叠加在照片上\n纯色边框 = 边框包裹照片，底部显示参数\n模糊边框 = 边缘模糊背景，效果自然\n艺术字体 = 品牌艺术字+参数叠加照片底部")
    cb_smart = ttk.Checkbutton(g1, text="智能样式（按照片方向自动选）", variable=v_smart)
    cb_smart.grid(row=3, column=0, columnspan=3, sticky='w', pady=5)
    ToolTip(cb_smart, "根据照片方向自动选择样式：\n横版 = 白条边框，竖版 = 模糊边框，方形 = 半透明。\n竖版照片用白条会过粗，推荐开启。")
    ttk.Label(g1, text="默认品牌(无EXIF):").grid(row=4, column=0, sticky='w', pady=5)
    cb_brand = ttk.Combobox(g1, textvariable=v_brand,
                            values=[n for n, _ in BRAND_OPTIONS], state='readonly', width=22)
    cb_brand.grid(row=4, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(cb_brand, "照片没有EXIF品牌信息时兜底使用的Logo（全局默认）。\n与主界面「品牌Logo」的区别：主界面那个是「本次处理强制指定」，\n这里是「平时默认」；主界面选了的优先于这里。")

    # 组2：边框外观
    g2 = ttk.LabelFrame(g_wrap, text="边框外观", padding=10)
    g2.grid(row=0, column=1, sticky='nsew', padx=(6, 0), pady=(0, 6))
    g2.columnconfigure(1, weight=1)
    ttk.Label(g2, text="边框背景图:").grid(row=0, column=0, sticky='w', pady=5)
    e_bg = ttk.Entry(g2, textvariable=v_bg, width=22)
    e_bg.grid(row=0, column=1, sticky='ew', pady=5)
    ToolTip(e_bg, "用一张图片作为水印边框的底色（strip白条/纯色边框样式生效）。\n留空 = 纯色背景。")
    b_bg = ttk.Button(g2, text="浏览...", command=browse_bg)
    b_bg.grid(row=0, column=2, padx=(4, 0), pady=5)
    add_scale(g2, 1, "背景图透明度:", v_bg_alpha, 0, 255, "%d", 1,
              tip="边框背景图的浓淡：\n255=完全不透明，128=半透明（推荐），0=全透明。")
    ttk.Label(g2, text="（0=全透明 128=半透明 255=不透明）", foreground='#666666').grid(
        row=2, column=0, columnspan=3, sticky='w', pady=(0, 2))

    # 组3：输出设置
    g3 = ttk.LabelFrame(g_wrap, text="输出设置", padding=10)
    g3.grid(row=1, column=0, sticky='nsew', padx=(0, 6), pady=(6, 0))
    g3.columnconfigure(1, weight=1)
    add_scale(g3, 0, "JPEG质量:", v_quality, 50, 100, "%d", 1,
              tip="输出照片的画质（1-100）：\n98 接近原图质量且文件合理，100 文件更大。")
    ttk.Label(g3, text="（越大画质越好、文件越大）", foreground='#666666').grid(
        row=1, column=0, columnspan=3, sticky='w', pady=(0, 2))
    ttk.Label(g3, text="JPEG采样:").grid(row=2, column=0, sticky='w', pady=5)
    cb_sub = ttk.Combobox(g3, textvariable=v_sub_display,
                          values=[_sub_map[0], _sub_map[1], _sub_map[2]],
                          state='readonly', width=22)
    cb_sub.grid(row=2, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(cb_sub, "JPEG色彩采样方式（越靠前画质越好、文件越大）：\n最高质量(文件最大) = 4:4:4，适合摄影\n平衡(推荐) = 4:2:2\n文件较小 = 4:2:0，适合网络分享")
    ttk.Label(g3, text="最大边长:").grid(row=3, column=0, sticky='w', pady=5)
    cb_edge = ttk.Combobox(g3, textvariable=v_max_edge,
                           values=[_edge_map[k] for k in (0, 7680, 3840, 2560)],
                           width=22)
    cb_edge.grid(row=3, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(cb_edge, "输出图片长边的最大像素（只缩不放，对所有样式生效）：\n保持原尺寸 = 不缩放，只压体积（默认）\n8K/4K/2K = 长边超过档位时等比缩小\n也可直接输入自定义像素数（如 5120）\n12K 游戏截图压到 4K 后体积约为原来的 1/9")
    ttk.Label(g3, text="目标体积(MB):").grid(row=4, column=0, sticky='w', pady=5)
    e_target = ttk.Entry(g3, textvariable=v_target_mb, width=24)
    e_target.grid(row=4, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(e_target, "「无水印(仅压缩)」输出的目标文件大小：\n自动调整 JPEG 质量使文件不超过该值（范围 30-95）。\n0 = 关闭（默认），按「JPEG质量」的数值输出。\n仅对无水印输出生效，加水印输出不受影响。")
    ttk.Label(g3, text="压缩输出子文件夹:").grid(row=5, column=0, sticky='w', pady=5)
    e_subfolder = ttk.Entry(g3, textvariable=v_subfolder, width=24)
    e_subfolder.grid(row=5, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(e_subfolder, "勾选「无水印(仅压缩)」时，输出到源图旁的这个子文件夹\n（文件名保持原名，源图不动）。默认 JPEG。\n文件夹名中的非法字符会自动清除。")
    cb_auto = ttk.Checkbutton(g3, text="处理完自动打开输出文件夹", variable=v_auto)
    cb_auto.grid(row=6, column=0, columnspan=3, sticky='w', pady=5)
    ToolTip(cb_auto, "处理完成后自动用资源管理器打开输出文件夹。\n默认关闭，需要时勾选。")
    cb_keep_exif = ttk.Checkbutton(g3, text="成品保留拍摄参数（去掉定位和机身序列号）", variable=v_keep_exif)
    cb_keep_exif.grid(row=7, column=0, columnspan=3, sticky='w', pady=5)
    ToolTip(cb_keep_exif, "加水印的成品里保留相机、镜头、曝光、拍摄时间等信息，\n方便相册和后期软件读取。\n定位、机主和机身/镜头序列号一律不写入。\n只对加水印的输出生效，「无水印(仅压缩)」仍保留原文件的全部信息。\n默认开启。")

    # 组4：其他
    g4 = ttk.LabelFrame(g_wrap, text="其他", padding=10)
    g4.grid(row=1, column=1, sticky='nsew', padx=(6, 0), pady=(6, 0))
    cb_console = ttk.Checkbutton(g4, text="显示控制台窗口（exe）", variable=v_console)
    cb_console.grid(row=0, column=0, columnspan=3, sticky='w', pady=5)
    ToolTip(cb_console, "显示黑色的命令行窗口（仅exe生效）。\n一般保持关闭，出错提示会用弹窗显示。")

    # ---------------- 样式设置 ----------------
    tab_s = ttk.Frame(nb, padding=12)
    nb.add(tab_s, text="  样式设置  ")
    if not style_focus:
        ttk.Label(tab_s, text="每种水印样式的参数单独调整", foreground='#666666').pack(
            anchor='w', pady=(0, 8))

    # 半透明水印
    f2 = ttk.LabelFrame(tab_s, text="半透明水印（transparent）", padding=10)
    f2.pack(fill='x', pady=(0, 8))
    f2.columnconfigure(1, weight=1)
    ttk.Label(f2, text="位置:").grid(row=0, column=0, sticky='w', pady=5)
    cb_pos = ttk.Combobox(f2, textvariable=v_pos,
                          values=(*position_names.values(), '自定义') if custom_position else tuple(position_names.values()),
                          state='readonly', width=18)
    cb_pos.grid(row=0, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(cb_pos, "半透明水印文字显示在照片的哪个角落。")
    add_scale(f2, 1, "透明度:", v_alpha, 0, 255, "%d", 1,
              tip="水印文字的浓淡：\n0=完全透明（看不见），128=适中，255=完全不透明。")
    ttk.Label(f2, text="（128=适中 200=很清晰）", foreground='#666666').grid(
        row=2, column=0, columnspan=3, sticky='w', pady=(0, 2))
    add_scale(f2, 3, "字体大小:", v_font, 10, 60, "%.3f", 1000,
              tip="水印文字大小（相对照片宽度的比例）：\n0.010=小，0.030=中，0.060=大。")
    ttk.Label(f2, text="（0.020=小 0.030=中 0.040=大）", foreground='#666666').grid(
        row=4, column=0, columnspan=3, sticky='w', pady=(0, 2))

    # 白条边框
    f3 = ttk.LabelFrame(tab_s, text="白条边框（strip）", padding=10)
    f3.pack(fill='x', pady=(0, 8))
    f3.columnconfigure(1, weight=1)
    add_scale(f3, 0, "边框高度:", v_strip_h, 40, 150, "%.3f", 1000,
              tip="底部白色参数条的高度（占照片短边的比例）：\n0.05=窄，0.08=默认，0.10=宽。")
    ttk.Label(f3, text="（0.05=窄 0.08=默认 0.10=宽）", foreground='#666666').grid(
        row=1, column=0, columnspan=3, sticky='w', pady=(0, 2))
    add_scale(f3, 2, "Logo高度:", v_logo_h, 40, 100, "%.2f", 100,
              tip="品牌Logo的高度（占边框高度的比例）：\n0.50=小，0.70=默认，0.90=大。\n仅strip样式显示Logo。")
    ttk.Label(f3, text="（0.50=小 0.70=默认 0.90=大，仅strip样式）", foreground='#666666').grid(
        row=3, column=0, columnspan=3, sticky='w', pady=(0, 2))

    # 纯色边框
    f6 = ttk.LabelFrame(tab_s, text="纯色边框（border）", padding=10)
    f6.pack(fill='x', pady=(0, 8))
    f6.columnconfigure(1, weight=1)
    ttk.Label(f6, text="边框颜色:").grid(row=0, column=0, sticky='w', pady=5)
    cb_bc = ttk.Combobox(f6, textvariable=v_border_color, values=['黑色', '白色', '灰色', '红色', '绿色', '蓝色'],
                         state='readonly', width=18)
    cb_bc.grid(row=0, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(cb_bc, "纯色边框样式的边框颜色。")
    ttk.Label(f6, text="边框文字颜色:").grid(row=1, column=0, sticky='w', pady=5)
    cb_bt = ttk.Combobox(f6, textvariable=v_border_text, values=['黑色', '白色', '灰色', '红色', '绿色', '蓝色'],
                         state='readonly', width=18)
    cb_bt.grid(row=1, column=1, columnspan=2, sticky='ew', pady=5)
    ToolTip(cb_bt, "纯色边框样式里参数文字的颜色。")

    # 艺术字体
    f7 = ttk.LabelFrame(tab_s, text="艺术字体（art）", padding=10)
    f7.pack(fill='x')
    f7.columnconfigure(1, weight=1)
    ttk.Label(f7, text="品牌大字:").grid(row=0, column=0, sticky='w', pady=5)
    # 可编辑下拉：选内置字体，或直接填 / 浏览自己下载的字体文件
    e_art_path = ttk.Combobox(f7, textvariable=v_art_pick, values=art_font_choices(), width=26)
    e_art_path.grid(row=0, column=1, sticky='ew', pady=5)
    ToolTip(e_art_path, "品牌大字（第一行）用的字体：\n下拉里是 exe 内置的开源字体（SIL OFL 许可），\n"
                        "内置 Montserrat Italic = 粗斜几何体，风格接近相机品牌 LOGO；\n"
                        "也可以直接填或用「浏览...」选自己下载的任意字体文件（TTF/OTF）。")
    b_art_font = ttk.Button(f7, text="浏览...", command=browse_art_font)
    b_art_font.grid(row=0, column=2, padx=(4, 0), pady=5)
    add_scale(f7, 1, "大字大小:", v_art_font, 10, 60, "%.3f", 1000,
              tip="品牌大字的高度（相对照片宽度的比例）：\n0.020=小，0.028=默认，0.040=大。")
    ttk.Label(f7, text="（0.020=小 0.028=默认 0.040=大）", foreground='#666666').grid(
        row=2, column=0, columnspan=3, sticky='w', pady=(0, 2))
    add_scale(f7, 3, "参数字体大小:", v_art_params, 50, 400, "%.4f", 10000,
              tip="第二行拍摄参数文字的大小（相对照片宽度的比例）：\n0.0100=小，0.0150=默认，0.0200=大。")
    ttk.Label(f7, text="（0.0100=小 0.0150=默认 0.0200=大）", foreground='#666666').grid(
        row=4, column=0, columnspan=3, sticky='w', pady=(0, 2))
    ttk.Label(f7, text="文字颜色:").grid(row=5, column=0, sticky='w', pady=5)
    cb_art_color = ttk.Combobox(f7, textvariable=v_art_color,
                                values=['黑色', '白色', '灰色', '红色', '绿色', '蓝色'],
                                state='readonly', width=18)
    cb_art_color.grid(row=5, column=1, sticky='ew', pady=5)
    ToolTip(cb_art_color, "艺术字体样式里文字的颜色（默认白色）。")
    cb_art_shadow = ttk.Checkbutton(f7, text="柔和阴影（推荐开，白字更清晰）", variable=v_art_shadow)
    cb_art_shadow.grid(row=6, column=0, columnspan=3, sticky='w', pady=5)

    # 官方LOGO字标（wordmark 样式独立设置）
    f_wm = ttk.LabelFrame(tab_s, text="官方LOGO字标（wordmark）", padding=10)
    f_wm.pack(fill='x')
    f_wm.columnconfigure(1, weight=1)
    ToolTip(f_wm, "「官方LOGO」样式：第一行用品牌官方LOGO字标图\n（内置 16 品牌透明字标，统一着色+柔和阴影），机型跟在字标后（如 Nikon Z7 2）。\n未匹配到品牌LOGO时自动回退为艺术字体文字。\n参数行大小共用上方「艺术字体 → 参数字体大小」。")
    add_scale(f_wm, 0, "字标大小:", v_wm_ratio, 20, 80, "%.3f", 1000,
              tip="品牌LOGO字标的高度（相对照片宽度的比例）：\n0.030=小，0.040=默认，0.055=大。\n机型文字（如 Z7 2）用艺术字体，与字标同高。")
    ttk.Label(f_wm, text="（0.030=小 0.040=默认 0.055=大）", foreground='#666666').grid(
        row=1, column=0, columnspan=3, sticky='w', pady=(0, 2))
    ttk.Label(f_wm, text="文字颜色:").grid(row=2, column=0, sticky='w', pady=5)
    cb_wm_color = ttk.Combobox(f_wm, textvariable=v_wm_color,
                               values=['黑色', '白色', '灰色', '红色', '绿色', '蓝色'],
                               state='readonly', width=18)
    cb_wm_color.grid(row=2, column=1, sticky='ew', pady=5)
    ToolTip(cb_wm_color, "官方LOGO字标和文字的颜色（字标图统一着色，默认白色）。")
    cb_wm_shadow = ttk.Checkbutton(f_wm, text="柔和阴影（推荐开，白字更清晰）", variable=v_wm_shadow)
    cb_wm_shadow.grid(row=3, column=0, columnspan=3, sticky='w', pady=5)
    f_blur = ttk.LabelFrame(tab_s, text="模糊边框", padding=10)
    f_blur.pack(fill='x', pady=(8, 0))
    f_blur.columnconfigure(1, weight=1)
    add_scale(f_blur, 0, "边框宽度:", v_blur_side, 10, 160, "%.3f", 1000)
    add_scale(f_blur, 1, "模糊强度:", v_blur_intensity, 1, 100, "%d")
    add_scale(f6, 4, "边框宽度:", v_border_side, 10, 160, "%.3f", 1000)
    add_scale(f6, 5, "底部宽度:", v_border_bottom, 10, 220, "%.3f", 1000)
    stamp_group = ttk.LabelFrame(tab_s, text='时间印', padding=10)
    stamp_group.pack(fill='x', pady=(8, 0))
    stamp_group.columnconfigure(1, weight=1)
    ttk.Checkbutton(stamp_group, text='只显示日期，省略时分', variable=stamp_only).grid(
        row=0, column=0, columnspan=3, sticky='w')
    add_scale(stamp_group, 1, '字号 (%):', stamp_scale, 50, 200, '%d', neutral=100)
    ttk.Label(stamp_group, text='颜色').grid(row=2, column=0, sticky='w')
    ttk.Combobox(stamp_group, state='readonly', values=list(capture_stamp.INKS),
                 textvariable=stamp_ink, width=12).grid(row=2, column=1, sticky='w')
    ttk.Label(stamp_group, text='缺拍摄时间时不印日期，可在工作台「文字」里单张补填。').grid(
        row=3, column=0, columnspan=4, sticky='w', pady=(6, 0))
    frame_groups = {'stamp': stamp_group}
    for key, frame in FRAMES.items():
        group = ttk.LabelFrame(tab_s, text=frame.label, padding=10)
        group.pack(fill='x', pady=(8, 0))
        group.columnconfigure(1, weight=1)
        ttk.Label(group, text="按照片短边的比例设置，0.05 表示 5%。").grid(
            row=0, column=0, columnspan=4, sticky='w', pady=(0, 4))
        side, bottom = frame_vars[key]
        add_scale(group, 1, "边框宽度:", side, 0 if key == 'cinema' else 10, 160, "%.3f", 1000,
                  neutral=round(frame.side * 1000))
        label = {'sidebar': '侧栏宽度:', 'cinema': '上下黑边:'}.get(key, '底栏高度:')
        add_scale(group, 2, label, bottom, 70, 250, "%.3f", 1000, neutral=round(frame.bottom * 1000))
        frame_groups[key] = group

    # ===== 右侧：实时预览（2 列网格，全部样式同步更新） =====
    # ---------------- 调色 ----------------
    tab_card = ttk.Frame(nb, padding=12)
    nb.add(tab_card, text="  水印模板  ")
    ttk.Label(tab_card, text="用于取色参数卡和徕卡参数卡").pack(anchor='w')
    fields_frame = ttk.Frame(tab_card)
    fields_frame.pack(fill='x', pady=6)
    for number, (key, label) in enumerate(CARD_FIELDS.items()):
        ttk.Checkbutton(fields_frame, text=label, variable=card_flags[key]).grid(
            row=number // 3, column=number % 3, sticky='w', padx=(0, 15), pady=4)
    ttk.Label(tab_card, text="相机名缺失时显示").pack(anchor='w')
    ttk.Entry(tab_card, textvariable=manual_camera).pack(fill='x', pady=(4, 8))
    ttk.Label(tab_card, text="签名").pack(anchor='w')
    ttk.Entry(tab_card, textvariable=v_text).pack(fill='x', pady=(4, 8))
    ttk.Label(tab_card, text="配色").pack(anchor='w')
    ttk.Combobox(tab_card, values=list(THEMES.values()), state='readonly',
                 textvariable=card_theme).pack(anchor='w', pady=(4, 8))
    ttk.Label(tab_card, text="我的模板").pack(anchor='w')
    card_combo = ttk.Combobox(tab_card, values=sorted(card_templates), textvariable=card_name)
    card_combo.pack(fill='x', pady=(4, 6))

    def load_card_template():
        profile = card_templates.get(card_name.get().strip())
        if not isinstance(profile, dict):
            return
        option = CardOptions.from_dict(profile)
        for key, flag in card_flags.items():
            flag.set(key in option.fields)
        manual_camera.set(option.manual_camera)
        card_theme.set(THEMES[option.theme])
        v_text.set(str(profile.get('signature', v_text.get())))

    def save_card_template():
        name = card_name.get().strip()[:40]
        if name:
            card_templates[name] = dict(current_card().to_dict(), signature=v_text.get())
            card_combo.configure(values=sorted(card_templates))
            card_name.set(name)
            card_status.set(f'模板「{name}」已添加，点底部「保存」写入本机。')
        else:
            card_status.set('请输入模板名。')

    card_status = tk.StringVar(value='')
    card_actions = ttk.Frame(tab_card)
    card_actions.pack(fill='x')
    ttk.Button(card_actions, text="套用", command=load_card_template).pack(side='left')
    ttk.Button(card_actions, text="另存模板", command=save_card_template).pack(side='left', padx=5)
    ttk.Label(tab_card, textvariable=card_status, wraplength=330).pack(anchor='w', pady=5)
    for variable in (*card_flags.values(), manual_camera, card_theme, v_original):
        variable.trace_add('write', lambda *_: refresh_preview())

    tab_c = ttk.Frame(nb, padding=12)
    nb.add(tab_c, text="  调色  ")
    grade_help = ('保存只修改当前照片。另存为模板后可在其他照片上选用。' if local_grade is not None else
                  '调整仅作用于照片本体。可以把光线、分颜色和曲线一起另存为模板。')
    ttk.Label(tab_c, text=grade_help,
              foreground='#666666').pack(anchor='w', pady=(0, 8))

    _EDIT = '__编辑中__'

    def _grade_edit_vars():
        return dict(
            exposure=v_g_expo.get() / 100.0,
            contrast=v_g_cont.get() / 100.0,
            highlights=v_g_hi.get() / 100.0,
            shadows=v_g_sh.get() / 1000.0,
            saturation=v_g_sat.get() / 100.0,
            temp=v_g_temp.get() / 100.0,
            tint=v_g_tint.get() / 100.0,
            black=v_g_black.get() / 1000.0,
            midtones=v_g_mid.get() / 100.0,
            vibrance=v_g_vibrance.get() / 100.0,
            whites=v_g_whites.get() / 100.0,
            blacks=v_g_blacks.get() / 100.0,
            brightness=v_g_bright.get() / 100.0,
            curves=advanced_curves.curves,
            black_auto=bool(v_g_auto.get()),
            **{key: value.get() / 100.0 for key, value in v_color_mix.items()},
        )

    def grade_options():
        names = color_grade.template_names(GRADE_TEMPLATES)
        return [*names, _local_name] if local_grade is not None else names

    def selected_params(name):
        if local_grade is not None and name == _local_name:
            return local_grade[0]
        return GRADE_TEMPLATES.get(name)

    def preview_grade():
        # 后台只接收当前参数的快照，未保存的曲线不放入共享模板表。
        name = v_grade_preview.get()
        params = _grade_edit_vars() if name == _EDIT else dict(selected_params(name) or {})
        return params, v_grade_strength.get()

    def _load_grade_ui(name):
        p = selected_params(name)
        if p is None:
            if name != color_grade.OFF_TEMPLATE:
                return
            p = dict(color_grade.IDENTITY, black_auto=False)
        p = dict(color_grade.IDENTITY, **p)
        advanced_curves.load(p.get('curves'))
        v_g_expo.set(int(round(p['exposure'] * 100)))
        v_g_cont.set(int(round(p['contrast'] * 100)))
        v_g_hi.set(int(round(p['highlights'] * 100)))
        v_g_sh.set(int(round(p['shadows'] * 1000)))
        v_g_sat.set(int(round(p['saturation'] * 100)))
        v_g_temp.set(int(round(p['temp'] * 100)))
        v_g_tint.set(int(round(p['tint'] * 100)))
        v_g_black.set(int(round(p['black'] * 1000)))
        v_g_mid.set(int(round(p.get('midtones', 0) * 100)))
        v_g_vibrance.set(int(round(p.get('vibrance', 0) * 100)))
        v_g_whites.set(int(round(p.get('whites', 0) * 100)))
        v_g_blacks.set(int(round(p.get('blacks', 0) * 100)))
        v_g_bright.set(int(round(p.get('brightness', 0) * 100)))
        for key, value in v_color_mix.items():
            value.set(round(p.get(key, 0) * 100))
        v_g_auto.set(bool(p.get('black_auto')))
        v_grade_name.set('我的模板' if local_grade is not None and name == _local_name else name)

    def _on_grade_pick(*_a):
        _load_grade_ui(v_grade.get())
        v_grade_preview.set(v_grade.get())
        refresh_preview()

    def _on_grade_edit(*_a):
        v_grade_preview.set(_EDIT)
        refresh_preview()

    for _v in (v_g_expo, v_g_cont, v_g_hi, v_g_sh, v_g_sat, v_g_temp, v_g_tint,
               v_g_black, v_g_mid, v_g_vibrance, v_g_whites, v_g_blacks, v_g_bright,
               v_g_auto, *v_color_mix.values()):
        _v.trace_add('write', _on_grade_edit)
    v_grade.trace_add('write', _on_grade_pick)
    v_grade_strength.trace_add('write', lambda *a: refresh_preview())

    c_wrap = ttk.Frame(tab_c)
    c_wrap.pack(fill='x')
    c1 = ttk.LabelFrame(c_wrap, text="模板", padding=10)
    c1.grid(row=0, column=0, sticky='nsew', padx=(0, 6))
    c1.columnconfigure(1, weight=1)
    ttk.Label(c1, text="使用模板:").grid(row=0, column=0, sticky='w', pady=4)
    cb_grade = ttk.Combobox(c1, textvariable=v_grade, state='readonly', width=14,
                            values=grade_options())
    cb_grade.grid(row=0, column=1, sticky='ew', pady=4)
    ToolTip(cb_grade, "「原图」= 不调色。其余模板只作用于照片本体，\n"
                      "边框颜色、水印、Logo 不受影响。")
    add_scale(c1, 1, "强度:", v_grade_strength, 0, 100, "%d", 1,
              tip="0 = 不调色，100 = 模板原强度，50 = 一半效果。")
    ttk.Label(c1, text="另存为:").grid(row=2, column=0, sticky='w', pady=(10, 4))
    e_gname = ttk.Entry(c1, textvariable=v_grade_name, width=14)
    e_gname.grid(row=2, column=1, sticky='ew', pady=(10, 4))
    ToolTip(e_gname, "把右边滑杆的当前参数存成一个新模板（写进 用户设置.ini）。\n"
                     "同名模板会被覆盖；「原图」是保留名。")

    def _refresh_grade_combo():
        cb_grade['values'] = grade_options()

    def _save_grade_template():
        from tkinter import messagebox
        try:
            color_grade.save_template(get_base_dir(), v_grade_name.get(),
                                      _grade_edit_vars())
        except Exception as e:
            messagebox.showerror('保存失败', str(e), parent=win)
            return
        refresh_globals_from_ini()
        _refresh_grade_combo()
        v_grade.set(color_grade._clean_name(v_grade_name.get()))
        messagebox.showinfo('已保存', f"模板「{v_grade.get()}」已保存到 用户设置.ini",
                            parent=win)

    def _delete_grade_template():
        from tkinter import messagebox
        name = v_grade.get()
        if color_grade.is_builtin(name):
            messagebox.showinfo('内置模板', '内置模板不能删除，只能覆盖。', parent=win)
            return
        if name in (color_grade.OFF_TEMPLATE, _EDIT) or not name or (local_grade is not None and name == _local_name):
            return
        if not messagebox.askyesno('删除模板', f'删除模板「{name}」？', parent=win):
            return
        color_grade.delete_template(get_base_dir(), name)
        refresh_globals_from_ini()
        _refresh_grade_combo()
        v_grade.set(color_grade.OFF_TEMPLATE)

    b_row = ttk.Frame(c1)
    b_row.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))
    ttk.Button(b_row, text="另存为模板", command=_save_grade_template).pack(side='left')
    ttk.Button(b_row, text="删除", command=_delete_grade_template).pack(side='left', padx=6)

    c2 = ttk.LabelFrame(c_wrap, text="参数（编辑后用左上名字另存）", padding=10)
    c2.grid(row=0, column=1, sticky='nsew')
    c2.columnconfigure(1, weight=1)
    add_scale(c2, 0, "曝光(EV):", v_g_expo, -200, 200, "%.2f", 100,
              tip="整体明暗，单位 EV（0.5 ≈ 半档）。RAW 在显影时应用曝光。", neutral=0)
    add_scale(c2, 1, "对比:", v_g_cont, 50, 150, "%.2f", 100,
              tip="1.0 = 原样，越大反差越强（绕 18% 灰）。", neutral=100)
    add_scale(c2, 2, "高光:", v_g_hi, 0, 30, "%.2f", 100,
              tip="压暗亮部（天空/白墙不炸），0 = 不压。", neutral=0)
    add_scale(c2, 3, "阴影:", v_g_sh, 0, 50, "%.3f", 1000,
              tip="提亮暗部，0 = 不提。", neutral=0)
    add_scale(c2, 4, "饱和:", v_g_sat, 0, 160, "%.2f", 100,
              tip="1.0 = 原样，0 = 黑白；近中性色（肤色/灰面）自动保护。", neutral=100)
    add_scale(c2, 5, "色温:", v_g_temp, -100, 100, "%.2f", 100,
              tip="正 = 暖（偏黄），负 = 冷（偏蓝）。", neutral=0)
    add_scale(c2, 6, "色调:", v_g_tint, -100, 100, "%.2f", 100,
              tip="正 = 偏品红，负 = 偏绿。", neutral=0)
    add_scale(c2, 7, "黑点:", v_g_black, 0, 20, "%.3f", 1000,
              tip="切掉暗部底噪的线性黑点，白点保持不变。\n照片建议用下面的「自动」。", neutral=0)
    cb_gauto = ttk.Checkbutton(c2, text="黑点按图像自动（推荐）", variable=v_g_auto)
    cb_gauto.grid(row=8, column=0, columnspan=3, sticky='w', pady=(4, 0))
    ToolTip(cb_gauto, "按照片自身暗部（线性 P0.5）定黑点，上限 0.012。\n"
                      "视频那条 look 的固定黑点 0.012 会把照片暗部吃掉，故改自适应。")
    add_scale(c2, 9, "中间调:", v_g_mid, -100, 100, "%.2f", 100,
              tip="提亮或压暗中间调，保留纯白和纯黑。", neutral=0)
    add_scale(c2, 10, "自然饱和度:", v_g_vibrance, -100, 100, "%.2f", 100,
              tip="优先调整低饱和区域，减少鲜艳区域的变化。", neutral=0)
    add_scale(c2, 11, "白色色阶:", v_g_whites, -100, 100, "%d",
              tip="只动亮部：正 = 提亮白点，负 = 压白点；纯黑不动。", neutral=0)
    add_scale(c2, 12, "黑色色阶:", v_g_blacks, -100, 100, "%d",
              tip="只动暗部：正 = 抬黑（暗部发灰），负 = 压黑（更沉）；纯白不动。", neutral=0)
    add_scale(c2, 13, "亮度:", v_g_bright, -100, 100, "%d",
              tip="整张图明暗一起加减（±100 ≈ ±42/255），不改变对比。", neutral=0)
    raw_highlights = ttk.Checkbutton(c2, text="高光恢复（仅 RAW）", variable=v_raw_highlights,
                                     command=refresh_preview)
    raw_highlights.grid(row=14, column=0, columnspan=3, sticky='w', pady=(4, 0))
    ToolTip(raw_highlights, "在显影时重建过曝区域。可配合降低曝光，比较高光的颜色和层次。")
    tab_hsl = ttk.Frame(nb, padding=12)
    nb.add(tab_hsl, text="  分颜色  ")
    hsl_tabs = ttk.Notebook(tab_hsl)
    hsl_tabs.pack(fill='x')
    for band, label, _, _ in color_grade.COLOR_BANDS:
        page = ttk.Frame(hsl_tabs, padding=8)
        page.columnconfigure(1, weight=1)
        hsl_tabs.add(page, text=label)
        for row, (axis, axis_label) in enumerate(color_grade.COLOR_AXES):
            add_scale(page, row, axis_label, v_color_mix[f'{band}_{axis}'], -100, 100, "%d", neutral=0)
    ttk.Label(tab_hsl, text="设置随调色模板保存，可在「调色」页另存模板。", wraplength=325).pack(anchor='w', pady=8)
    from curve_editor import CurveEditor
    advanced_curves = CurveEditor(nb, _on_grade_edit, size=335)
    nb.add(advanced_curves, text="  曲线  ")
    if show_grade:
        nb.select(tab_c)
        for page in (tab_g, tab_s, tab_card):
            nb.hide(page)
        if local_grade is not None:
            raw_highlights.grid_remove()
    if focus_output or style_focus:
        if focus_output:
            for group in (g1, g2, g4):
                group.grid_remove()
            g3.grid_configure(row=0, column=0, columnspan=2, padx=0, pady=0)
            active_tab = tab_g
            tab_title = '输出设置'
        elif focus in ('parameter_card', 'leica_card'):
            active_tab = tab_card
            tab_title = _style_name[focus]
        else:
            groups = {'transparent': f2, 'strip': f3, 'border': f6, 'art': f7,
                      'wordmark': f_wm, 'blur': f_blur, **frame_groups}
            active_tab = tab_s
            tab_title = _style_name[focus]
            for key, group in groups.items():
                if key != focus:
                    group.pack_forget()
            signature_row = ttk.Frame(tab_s)
            signature_row.pack(fill='x', before=groups.get(focus), pady=(0, 8))
            ttk.Label(signature_row, text="签名").pack(side='left', padx=(0, 8))
            ttk.Entry(signature_row, textvariable=v_text).pack(side='left', fill='x', expand=True)
            ttk.Label(signature_row, text="字体:").pack(side='left', padx=(8, 0))
            ttk.Combobox(signature_row, textvariable=v_sig_font, state='readonly', width=12,
                         values=[label for _, label in signature_fonts.font_choices()]).pack(
                side='left', padx=(6, 0))
        nb.select(active_tab)
        nb.tab(active_tab, text=tab_title)
        for tab_id in nb.tabs():
            if tab_id != str(active_tab):
                nb.hide(tab_id)
    _load_grade_ui(v_grade.get())
    v_grade_preview.set(v_grade.get())

    f5 = ttk.LabelFrame(outer, text=" 实时预览 ", padding=8)
    if not focus_output:
        f5.grid(row=0, column=1, sticky='ns')
    original_button = ttk.Button(f5, text="按住看原图")
    original_button.pack(anchor='e')
    original_button.bind('<ButtonPress-1>', lambda _: v_original.set(True))
    original_button.bind('<ButtonRelease-1>', lambda _: v_original.set(False))
    original_button.bind('<Leave>', lambda _: v_original.set(False))
    pv_cells = {}     # style -> (canvas, caption_label)
    pv_img_ids = {}   # style -> canvas item id
    _pv_g = tk.Frame(f5)
    _pv_g.pack()
    for _i, (key, label, desc) in enumerate(preview_cards):
        _r, _c = _i // 2, _i % 2
        _cell = ttk.Frame(_pv_g)
        _cell.grid(row=_r, column=_c, padx=4, pady=4, sticky='n')
        _cv = tk.Canvas(_cell, width=card_w, height=card_h, bg='#f5f6f8',
                        highlightthickness=1, highlightbackground='#d5dce8', bd=0)
        _cv.pack()
        _cap = ttk.Label(_cell, text=label, anchor='center')
        _cap.pack(fill='x')
        pv_cells[key] = (_cv, _cap)
        pv_img_ids[key] = _cv.create_image(card_w // 2, card_h // 2, image='')

    # ===== 底部按钮 =====
    btns = ttk.Frame(win, padding=(10, 8))
    btns.pack(side='bottom', fill='x', before=viewport)
    ttk.Button(btns, text="取消", command=win.destroy, width=14).pack(side='right', padx=6)
    ttk.Button(btns, text="保存", command=on_save, width=14,
               style='Primary.TButton').pack(side='right', padx=6)

    # 居中于父窗口所在屏幕，超出工作区的内容通过滚动条访问。
    win.update_idletasks()
    ui_common.place_window(win, parent, (max(outer.winfo_reqwidth() + 24, 900),
                              max(outer.winfo_reqheight() + 120, 620)), (780, 520))
    if parent:
        win.grab_set()
    win.bind('<Escape>', lambda event: win.destroy())
    win.protocol('WM_DELETE_WINDOW', win.destroy)

    # ===== 实时预览绑定 =====
    # 有可用照片时嵌入预览，并让相关控件变化即时刷新
    if preview_state['photo']:
        refresh_preview()  # 首次渲染
        for _var in (v_text, v_bg, v_bg_alpha, v_strip_h, v_logo_h, v_blur_side, v_blur_intensity,
                     v_border_side, v_border_bottom,
                     *(var for pair in frame_vars.values() for var in pair),
                     stamp_only, stamp_scale, stamp_ink,
                     v_pos, v_alpha, v_font, v_border_color, v_border_text, v_brand, v_smart,
                     v_art_font, v_art_params, v_art_shadow, v_art_color, v_art_pick,
                     v_wm_ratio, v_wm_color, v_wm_shadow, v_sig_font):
            try:
                _var.trace_add('write', lambda *a: refresh_preview())
            except Exception:
                pass

    # 模态等待：窗口销毁后返回（wait_window 处理事件直到本窗口关闭）
    win.wait_window()
    return saved['flag']


# 水印样式选项（GUI勾选框/样式选择窗口共用）
STYLE_OPTIONS = [
    ('compose', '自由组合', '分别选择边框、相机型号、拍摄参数与签名'),
    ('strip', '白底条形', '照片下方参数条，尼康/佳能风格'),
    ('transparent', '半透明', '文字直接叠加在照片上'),
    ('border', '纯色边框', '边框包裹照片，底部显示参数'),
    ('blur', '模糊边框', '边缘模糊背景，效果自然'),
    ('art', '艺术字体', '品牌艺术字+参数，叠加照片底部（字体可自定义）'),
    ('wordmark', '官方LOGO', '品牌官方LOGO字标+机型+参数，叠加照片底部'),
    ('parameter_card', '取色参数卡', '从照片下缘取色，分开显示已有的拍摄参数'),
    ('leica_card', '徕卡参数卡', '加入徕卡标志，保留照片的机身与拍摄参数'),
    ('stamp', '时间印', '复古七段数字，读取拍摄时间，可拖动位置'),
    *((key, frame.label, frame.description) for key, frame in FRAMES.items()),
    ('none', '无水印(仅压缩)', '不加水印，压缩/转换输出 JPG 到子文件夹（游戏截图、批量减小体积）'),
]

# 品牌选项（显示名, 配置值）；空值=自动识别EXIF品牌
# 用于设置窗口（全局默认）和选择窗口（本次处理强制指定）
BRAND_OPTIONS = [
    ('自动', ''), ('尼康', 'NIKON'), ('佳能', 'CANON'), ('索尼', 'SONY'),
    ('富士', 'FUJI'), ('哈苏', 'HASSELBLAD'), ('徕卡', 'LEICA'), ('奥林巴斯', 'OLYMPUS'),
    ('宾得', 'PENTAX'), ('理光', 'RICOH'), ('松下', 'PANASONIC'), ('小米', 'XIAOMI'),
    ('华为', 'HUAWEI'), ('荣耀', 'HONOR'), ('苹果', 'APPLE'), ('大疆', 'DJI'),
    ('三星', 'SAMSUNG'), ('谷歌', 'GOOGLE'), ('vivo', 'VIVO'), ('OPPO', 'OPPO'),
]


def choose_style_gui(default_style: str = '') -> str:
    """
    弹出水印样式选择窗口（拖拽照片到exe后，跳过选图直接选择样式）

    Args:
        default_style: 默认勾选的样式（逗号分隔多选）

    Returns:
        (样式字符串, 品牌代码)；用户取消返回 ('', '')
    """
    import tkinter as tk
    from tkinter import ttk, font as tkfont

    root = tk.Tk()
    root.withdraw()
    root.title("Photo Watermark - 选择水印样式")
    root.resizable(False, False)

    # 中文字体
    try:
        families = set(tkfont.families(root))
        for name in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "微软雅黑"):
            if name in families:
                tkfont.nametofont("TkDefaultFont").configure(family=name, size=10)
                break
    except Exception:
        pass

    base_font = tkfont.nametofont("TkDefaultFont")
    small_font = base_font.copy()
    small_font.configure(size=9)

    default_styles = [s.strip() for s in (default_style or DEFAULT_STYLE).split(',') if s.strip()] or ['strip']
    style_vars = {}
    for key, _, _ in STYLE_OPTIONS:
        style_vars[key] = tk.BooleanVar(value=(key in default_styles))

    _brand_code = {n: c for n, c in BRAND_OPTIONS}
    brand_var = tk.StringVar(value='自动')

    result = {'style': '', 'brand': ''}

    def confirm():
        checked = [k for k, _, _ in STYLE_OPTIONS if style_vars[k].get()]
        result['style'] = ','.join(checked) if checked else 'strip'
        result['brand'] = _brand_code.get(brand_var.get(), '')
        root.destroy()

    # 布局
    frame = tk.Frame(root, padx=26, pady=18)
    frame.pack(fill='both', expand=True)

    tk.Label(frame, text="请选择水印样式（可多选）：", font=base_font).pack(anchor='w', pady=(0, 8))

    sf = ttk.LabelFrame(frame, text=" 水印样式 ", padding=10)
    sf.pack(fill='x', pady=(0, 12))
    columns = 3 if root.winfo_screenwidth() >= 960 else 2
    for i, (key, label, desc) in enumerate(STYLE_OPTIONS):
        row, col = divmod(i, columns)
        cell = ttk.Frame(sf)
        cell.grid(row=row, column=col, sticky='w', padx=(0, 30), pady=3)
        ttk.Checkbutton(cell, text=label, variable=style_vars[key]).pack(anchor='w')
        ttk.Label(cell, text=desc, foreground='#666666', font=small_font, wraplength=240).pack(
            anchor='w', padx=(20, 0))

    # 品牌Logo行（本次处理强制指定）
    brand_row = ttk.Frame(frame)
    brand_row.pack(fill='x', pady=(0, 12))
    ttk.Label(brand_row, text="品牌Logo:").pack(side='left', padx=(2, 6))
    ttk.Combobox(brand_row, textvariable=brand_var,
                 values=[n for n, _ in BRAND_OPTIONS],
                 state='readonly', width=14).pack(side='left')
    ttk.Label(brand_row, text="（自动=按EXIF识别）", foreground='#666666',
              font=small_font).pack(side='left', padx=8)

    btns = ttk.Frame(frame)
    btns.pack()
    ttk.Button(btns, text="开始处理", command=confirm, width=14).pack(side='left', padx=6)
    ttk.Button(btns, text="取消", command=root.destroy, width=14).pack(side='left', padx=6)

    # 版本 + GitHub 链接
    footer = tk.Frame(frame)
    footer.pack(fill='x', pady=(14, 0))
    gh_lb = tk.Label(footer, text="GitHub 主页（源码/更新）", fg='#2b579a', cursor='hand2',
                     font=small_font)
    gh_lb.pack(side='left')
    gh_lb.bind('<Button-1>', lambda e: webbrowser.open(PROJECT_URL))
    tk.Label(footer, text=VERSION, fg='#999999', font=small_font).pack(side='right')

    # 独立样式选择也复用工作区适配。
    root.update_idletasks()
    ui_common.place_window(root, size=(max(root.winfo_reqwidth(), 620),
                             max(root.winfo_reqheight(), 380)), min_size=(560, 360))
    root.bind('<Escape>', lambda event: root.destroy())

    root.mainloop()
    return result['style'], result['brand']


def select_paths_gui(on_process=None, *, on_export=None, output=None) -> tuple:
    """
    弹出图形界面让用户选择水印样式、照片文件（可多选）或文件夹

    窗口内容：
    - 水印样式选择（可多选，默认勾选配置中的样式）
    - 可直接把照片/文件夹拖到窗口上（tkinterdnd2），或点按钮选择
    - 品牌Logo下拉：本次处理可强制指定品牌Logo
    - 提供 on_process 时在后台处理，主窗口继续运行；回调返回界面状态文字

    Returns:
        (路径列表, 样式字符串, 品牌代码)；用户取消时返回 ([], '', '')
    """
    import tkinter as tk
    from tkinter import filedialog, font as tkfont

    # 启用窗口拖放（tkinterdnd2）；不支持时退回普通窗口
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        root = TkinterDnD.Tk()
        drop_supported = True
    except Exception:
        root = tk.Tk()
        drop_supported = False
    root.title("照片水印 · Photo Watermark")
    root.withdraw()
    work_area = ui_common.get_work_area(root)
    compact_ui = work_area[2] - work_area[0] < 1280
    # 允许自由缩放窗口；预览区通过 <Configure> 自适应（见 _fit_preview_to_window）
    root.resizable(True, True)

    # 尝试使用中文字体（微软雅黑），失败则用系统默认
    try:
        families = set(tkfont.families(root))
        for name in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "微软雅黑"):
            if name in families:
                tkfont.nametofont("TkDefaultFont", root=root).configure(family=name, size=10)
                break
    except Exception:
        pass

    # 命名字体（标题粗体、说明小字）
    base_font = tkfont.nametofont("TkDefaultFont", root=root)
    bold_font = base_font.copy()
    bold_font.configure(weight='bold')
    big_font = base_font.copy()
    big_font.configure(size=14, weight='bold')
    small_font = base_font.copy()
    small_font.configure(size=9)

    result = {'paths': None, 'style': '', 'brand': ''}
    processing = False
    burst_session = None
    from copy import deepcopy
    from preview_viewport import CanvasPreview, Viewport

    photo_positions, photo_grades, copied_watermarks = {}, {}, {}
    photo_times = {}
    compose_positions = {}
    viewport = Viewport()
    position_undo = []
    status_var = tk.StringVar(root, value="可直接拖入照片或文件夹" if drop_supported else "从左侧选择照片或文件夹")

    # 水印样式选项（可多选，默认勾选配置中的样式）
    styles = STYLE_OPTIONS
    default_styles = [s.strip() for s in DEFAULT_STYLE.split(',') if s.strip()] or ['strip']
    style_vars = {}
    for key, _, _ in styles:
        style_vars[key] = tk.BooleanVar(root, value=(key in default_styles))

    # 品牌Logo选择（本次处理强制使用，自动=按EXIF品牌识别）
    _brand_code = {n: c for n, c in BRAND_OPTIONS}
    brand_var = tk.StringVar(root, value='自动')

    # ===== 右侧实时预览（全部视图 2 列网格 / 单个视图大图） =====
    # photo_img: {style: PhotoImage} 保持引用；pending: 防抖 after id
    pv_state = {'seq': 0, 'photo': get_demo_photo(), 'photo_img': {}, 'pending': None,
                'view': 'all', 'single_style': '', 'shown': [],
                'photo_aspect': None, 'grid_rows': 0, 'grid_cols': 0}
    # 预览区说明文字（动态：未选 / 预览中 / 选了不支持的格式）。固定 name 方便
    # 冒烟脚本用 getvar 读取
    pv_note_var = tk.StringVar(master=root, name='pv_note_var',
                               value=preview_note_text(None, False))
    pv_placeholder_ids = {}  # style -> '未勾选' 文字 item id
    pv_cells = {}            # style -> (canvas, caption_label)
    pv_img_ids = {}          # style -> canvas item id

    def positions_for(photo):
        return photo_positions.get(photo_edit_key(photo)) if photo_positions and photo else None

    def effective_positions(photo):
        return dict(compose_positions, **(positions_for(photo) or {}))

    def current_photo_key():
        return pv_state.get('photo_key')

    def selected_composition():
        return {'frame': frame_ids[frame_choice.get()], 'tone': 'dark' if frame_dark.get() else 'light',
                'fields': tuple(key for key, var in layer_choices.items() if var.get())}

    def batch_look():
        return {key: globals()[key] for key in PREVIEW_OVERRIDABLE
                if key not in ('GRADE_TEMPLATE', 'GRADE_STRENGTH', 'RAW_RECOVER_HIGHLIGHTS', 'SMART_STYLE')}

    def copy_edit():
        key = current_photo_key()
        if processing or key is None or not get_style():
            return
        targets = [photo_edit_key(path) for path in photo_strip.selection() if path != pv_state.get('picked')]
        if not targets:
            return
        watermark = copied_watermarks.get(key) or dict(style=get_style(), text=DEFAULT_TEXT,
                                                        composition=selected_composition(), look=batch_look(),
                                                        brand=_brand_code.get(brand_var.get(), ''))
        positions = {f'compose_{layer}': anchor for layer, anchor in COMPOSE_ANCHORS.items()}
        positions.update(effective_positions(pv_state['photo']))
        grade = photo_grades.get(key) or current_grade()
        for target in targets:
            copied_watermarks[target] = deepcopy(watermark)
            photo_positions[target] = dict(positions)
            photo_grades[target] = deepcopy(grade)
        update_export_preview()
        status_var.set(f'已将当前照片的水印和调色复制给 {len(targets)} 张照片')

    def reset_photo_edit():
        key = current_photo_key()
        if processing or key is None:
            return
        for edits in (copied_watermarks, photo_positions, photo_grades, photo_times):
            edits.pop(key, None)
        update_preview_photo(pv_state['photo'])
        update_export_preview()

    def _checked_styles():
        return [k for k, _, _ in styles if style_vars[k].get()] or ['strip']

    def _preview_checked():
        """参与预览的勾选样式（无水印(仅压缩)不改变照片本体，不预览）。"""
        copied = copied_watermarks.get(current_photo_key())
        if copied:
            return preview_styles(copied['style'].split(','))
        return preview_styles([k for k, _, _ in styles if style_vars[k].get()])

    def _sync_single_style():
        """确保单个视图的样式是已勾选的（无水印不参与预览），并刷新下拉列表"""
        checked = _preview_checked()
        if pv_state['single_style'] not in checked:
            pv_state['single_style'] = checked[0] if checked else ''
        try:
            _lbls = [lbl for k, lbl, _ in styles if k in checked]
            pv_single_cb['values'] = _lbls
            cur = pv_single_name.get()
            if cur not in _lbls:
                pv_single_name.set(next((lbl for k, lbl, _ in styles if k == pv_state['single_style']), ''))
        except Exception:
            pass
        sync_appearance()

    def _apply_view(mode):
        """切换预览视图并同步单选按钮：all=全部网格，single=单个大图"""
        pv_state['view'] = mode
        try:
            pv_view_var.set({'single': '单个视图', 'all': '全部视图', 'compare': '原图对比'}[mode])
        except Exception:
            pass
        _sync_single_style()
        if mode == 'compare':
            pv_grid_frame.pack_forget()
            pv_single_frame.pack_forget()
            pv_compare_frame.pack(fill='both', expand=True)
        elif mode == 'single':
            pv_compare_frame.pack_forget()
            pv_grid_frame.pack_forget()
            pv_single_frame.pack(fill='both', expand=True)
        else:
            pv_compare_frame.pack_forget()
            pv_single_frame.pack_forget()
            _relayout_grid()          # 单个视图期间可能改过勾选，回全部视图先重排
            pv_grid_frame.pack()
        # 切换视图后按当前面板实际尺寸重新自适应（_fit_state 在构建期定义，调用时已存在）；
        # 只重排几何，重渲由调用方 set_view 显式做（这里原来顺带排队一次
        # 250ms 刷新，会把调用方刚排的渲染取消再重算一遍）
        try:
            _fit_state['size'] = None
            _apply_preview_layout()
        except Exception:
            pass

    def set_view(mode):
        """单选按钮手动切换视图"""
        _apply_view(mode)
        refresh_main_preview()

    def on_style_changed():
        """样式勾选变化：预览样式只剩一种时自动用单个视图，多选回全部视图"""
        _sync_single_style()
        show_composition_settings()
        # 勾选数变了，格子按实际数量重排（单个视图下网格隐藏，先排好备用）；
        # 切回全部视图时 _apply_view 内部会再排一次，幂等
        _relayout_grid()
        target = 'single' if len(_preview_checked()) == 1 else 'all'
        if pv_state['view'] != 'compare' and pv_state['view'] != target:
            _apply_view(target)
        refresh_main_preview()
        update_copy_controls()
        update_export_preview()

    def refresh_main_preview():
        """防抖后按当前视图后台渲染预览"""
        if not pv_state['photo']:
            return
        if pv_state['pending'] is not None:
            try:
                root.after_cancel(pv_state['pending'])
            except Exception:
                pass
            pv_state['pending'] = None
        pv_state['seq'] += 1
        seq = pv_state['seq']

        def fire():
            pv_state['pending'] = None
            _do_main_render(seq)

        pv_state['pending'] = root.after(150, fire)

    def _do_main_render(seq):
        photo = pv_state['photo']
        brand = _brand_code.get(brand_var.get(), '')
        key = current_photo_key()
        edit = copied_watermarks.get(key, {})
        brand = edit.get('brand', brand)
        custom_text = edit.get('text', DEFAULT_TEXT)
        render_options = dict(composition=edit.get('composition', selected_composition()),
                              captured=photo_times.get(key), histogram=True,
                              overrides=edit.get('look'), grade=deepcopy(photo_grades.get(key)))
        original = pv_state.get('original', False)
        positions = effective_positions(photo)
        done = {'results': {}, 'single': None, 'ready': False, 'cancel': False}
        # 取消上一次还在跑的渲染：勾选连点会堆积渲染线程（45MP 原图单次全量
        # 渲染约 7 秒），最新一次排最后反而最慢；置 cancel 后旧线程在样式
        # 边界提前收工，结果本来也会被 seq 轮询丢弃
        prev = pv_state.get('inflight')
        if prev is not None:
            prev['cancel'] = True
        pv_state['inflight'] = done

        if pv_state['view'] == 'all':
            styles_list = _preview_checked()

            def work():
                original_image = None
                for st in styles_list:
                    if done['cancel']:
                        return
                    try:
                        img = original_image if original and original_image is not None else render_preview(
                            photo, [st], brand=brand, custom_text=custom_text, max_size=800,
                            original=original, positions=positions, **render_options)
                    except Exception as exc:
                        # 单样式失败不拖垮整组：格子标红提示，其余照常渲染
                        img = None
                        print(f'  [预览] {st} 渲染失败: {exc}', flush=True)
                    if original:
                        original_image = img
                    done['results'][st] = img
                done['ready'] = True
        else:
            style = pv_state['single_style'] or (_preview_checked() or ['strip'])[0]
            compare = pv_state['view'] == 'compare'
            detail = viewport.zoomed
            maximum = 0 if detail else 1600
            layers = {} if style in ('transparent', 'art', 'stamp') and not original and not compare else None

            def work():
                try:
                    editor = {'_preview_layers': layers} if layers is not None else {}
                    img = render_preview(photo, [style], brand=brand, custom_text=custom_text,
                                         max_size=maximum, original=original, positions=positions,
                                         **editor, **render_options)
                    if compare and not done['cancel']:
                        done['before'] = render_preview(photo, [style], max_size=maximum, original=True)
                except Exception as exc:
                    img = None
                    print(f'  [预览] {style} 渲染失败: {exc}', flush=True)
                done['single'] = img
                done['watermark_layers'] = layers
                done['ready'] = True

        threading.Thread(target=work, daemon=True).start()

        # 主线程轮询渲染结果（不跨线程调 tkinter）。
        # 渐进显示：每算完一个样式就先上屏，45MP 原图六样式全量约 7 秒，
        # 不必等最后一个 wordmark(≈3s) 才见图
        shown = {'n': -1}

        def poll():
            if seq != pv_state['seq'] or done['cancel']:
                return  # 过期结果丢弃
            n = len(done['results'])
            if pv_state['view'] == 'all':
                if n != shown['n']:
                    sample = next((im for im in tuple(done['results'].values()) if im is not None), None)
                    if sample or done['ready']:
                        curve_editor.set_histogram(sample.info.get('grade_histogram') if sample else None)
                    _show_main_preview_all(dict(done['results']), final=done['ready'])
                    shown['n'] = n
            elif done['ready']:
                pv_state['detail'] = detail
                sample = done['single']
                curve_editor.set_histogram(sample.info.get('grade_histogram') if sample else None)
                if pv_state['view'] == 'compare':
                    _show_main_preview_compare(done.get('before'), done['single'])
                else:
                    _show_main_preview_single(done['single'], done['watermark_layers'], seq)
            if not done['ready']:
                try:
                    root.after(40, poll)
                except Exception:
                    pass

        try:
            root.after(40, poll)
        except Exception:
            pass

    def _show_main_preview_all(results, final=False):
        """results: {style: PIL图或None}；只包含已算完的样式。final=False 时
        是渐进中间态——没出现在 results 里的格子保持原样（还在渲染）；
        final=True 时缺项即渲染失败 → 红色提示。"""
        for st, (cv, cap_lb) in pv_cells.items():
            if st not in results:
                if not final:
                    continue          # 渐进中：未完成的格子不动
                img = None
            else:
                img = results[st]
            checked = style_vars[st].get()
            if img is None:
                pv_state['photo_img'][st] = None
                cv.itemconfig(pv_img_ids[st], image='')
                # 未勾选 → 灰色标注；已勾选但渲染失败 → 红色提示
                cap_lb.config(style='WorkspaceError.TLabel' if checked else 'WorkspaceMuted.TLabel')
                continue
            # 删除“未勾选”占位文字
            ph_id = pv_placeholder_ids.get(st)
            if ph_id is not None:
                try:
                    cv.delete(ph_id)
                except Exception:
                    pass
                pv_placeholder_ids[st] = None
            photo = make_preview_photoimage(root, img, max_w=pv_grid_canvas_w - 10,
                                            max_h=max(80, pv_grid_canvas_h - 5))
            pv_state['photo_img'][st] = photo  # 保持引用防止被回收
            cv.itemconfig(pv_img_ids[st], image=photo)
            cap_lb.config(style='Workspace.TLabel' if checked else 'WorkspaceMuted.TLabel')

    def _clear_watermark_drag():
        drag = pv_state.pop('watermark_drag', None)
        if drag is not None:
            pv_single_cv.delete(drag['item'])
            single_surface.redraw()

    def _show_main_preview_compare(before, after):
        before_surface.image, after_surface.image = before, after
        redraw_surfaces()

    def _show_main_preview_single(img, layers, seq):
        _clear_watermark_drag()
        pv_single_cv.delete('watermark_outline')
        pv_state['watermark_layers'] = (seq, layers) if img is not None and layers else None
        missing_date = img is not None and img.info.get('missing_date')
        if pv_state['watermark_layers']:
            watermark_hint.configure(text='拖动水印 · 仅调整这张' if local_position.get() else '拖动水印 · 应用到同批')
            watermark_hint.pack(side='left', padx=(8, 0))
            btn_reset_position.configure(text='恢复底部' if pv_state['single_style'] == 'art' else '恢复右下')
            btn_reset_position.pack(side='right')
        else:
            watermark_hint.pack_forget()
            btn_reset_position.pack_forget()
        if missing_date:
            watermark_hint.configure(text='缺拍摄日期，可在「文字」中补填')
            watermark_hint.pack(side='left', padx=(8, 0))
        single_surface.image = img
        redraw_surfaces()

    def redraw_surfaces():
        if pv_state['view'] == 'compare':
            pair = (before_surface, after_surface)
            if all(item.image for item in pair):
                widths = [item.image.width * item.aperture[2] for item in pair]
                displayed = min(width * viewport.fit_scale(item.size, item.image.size)
                                for item, width in zip(pair, widths))
                for item, width in zip(pair, widths):
                    item.shared_fit = displayed / width
            for item in pair:
                item.redraw()
            surface = after_surface
        else:
            single_surface.redraw()
            surface = single_surface
        if not viewport.zoomed:
            zoom_status.set('适应窗口')
        elif not pv_state.get('detail'):
            zoom_status.set('正在载入原尺寸…')
        elif surface.image:
            zoom_status.set(f'{viewport.scale(surface.size, surface.image.size, surface.shared_fit):.0%}')
        pv_single_cv.delete('watermark_outline')
        shown = pv_state.get('watermark_layers')
        if pv_state['view'] == 'single' and shown and single_surface.image and dock.select() == str(text_page):
            layers = shown[1]
            x, y, w_on_screen, h_on_screen = viewport.box(single_surface.size, single_surface.image.size)
            w, h = layers['size']
            left, top, right, bottom = layers['bounds']
            pv_single_cv.create_rectangle(x + left * w_on_screen / w - 5, y + top * h_on_screen / h - 4,
                                          x + right * w_on_screen / w + 5, y + bottom * h_on_screen / h + 4,
                                          outline='white', dash=(5, 4), tags='watermark_outline')

    def change_zoom(action=None, surface=None, event=None):
        _clear_watermark_drag()
        if pv_state['view'] == 'all' and action != 'fit':
            _apply_view('single')
            pv_state['detail'] = False
        if action == 'fit' or (action == 'toggle' and viewport.zoomed):
            viewport.fit()
        elif action in ('native', 'toggle'):
            viewport.actual_size()
        elif surface.image is not None:
            factor = 1.25 if event.delta > 0 else .8
            viewport.zoom_at(surface.size, surface.image.size, (event.x, event.y), factor,
                             surface.aperture, surface.shared_fit)
        redraw_surfaces()
        if viewport.zoomed and not pv_state.get('detail'):
            refresh_main_preview()
        return 'break'

    def start_pan(surface, event):
        if surface.image and viewport.zoomed:
            pv_state['pan'] = (surface, event.x, event.y)
            surface.canvas.configure(cursor='fleur')
            return 'break'

    def move_pan(surface, event):
        previous = pv_state.get('pan')
        if previous and previous[0] is surface and surface.image:
            viewport.pan(surface.size, surface.image.size, (event.x - previous[1], event.y - previous[2]),
                         surface.aperture, surface.shared_fit)
            pv_state['pan'] = (surface, event.x, event.y)
            redraw_surfaces()
            return 'break'

    def end_pan(surface, _event=None):
        if pv_state.pop('pan', None):
            surface.canvas.configure(cursor='')
            return 'break'

    def _start_watermark_drag(event):
        if processing:
            return
        shown = pv_state.get('watermark_layers')
        if not shown or shown[0] != pv_state['seq']:
            return
        layers = shown[1]
        if single_surface.image is None:
            return
        left, top, dw, dh = viewport.box(single_surface.size, single_surface.image.size)
        right, bottom = left + dw, top + dh
        width, height = layers['size']
        sx, sy = dw / width, dh / height
        x0, y0, x1, y1 = layers['bounds']
        hit = 10
        if not (left <= event.x < right and top <= event.y < bottom
                and left + x0 * sx - hit <= event.x <= left + x1 * sx + hit
                and top + y0 * sy - hit <= event.y <= top + y1 * sy + hit):
            return
        from PIL import ImageTk
        base, base_xy = single_surface.tile(layers['base'])
        ink = layers['overlay']
        crop = ink.getbbox()
        if not crop:
            return
        fx, fy = dw / ink.width, dh / ink.height
        overlay_size = (max(1, round((crop[2] - crop[0]) * fx)), max(1, round((crop[3] - crop[1]) * fy)))
        overlay = ImageTk.PhotoImage(ink.crop(crop).resize(overlay_size, Image.Resampling.LANCZOS), master=root)
        ox, oy = left + crop[0] * fx, top + crop[1] * fy
        item = pv_single_cv.create_image(ox, oy, image=overlay, anchor='nw')
        pv_single_cv.delete('watermark_outline')
        pv_single_cv.coords(pv_single_img_id, *base_xy)
        pv_single_cv.itemconfig(pv_single_img_id, image=base)
        pv_state['watermark_drag'] = dict(item=item, images=(base, overlay), start=(event.x, event.y),
                                         origin=(x0, y0), screen=(ox, oy, sx, sy), travel=layers['travel'])
        pv_single_cv.focus_set()
        return 'break'

    def _move_watermark_drag(event):
        drag = pv_state.get('watermark_drag')
        if drag is None:
            return
        left, top, sx, sy = drag['screen']
        x0, y0 = drag['origin']
        dx, dy = event.x - drag['start'][0], event.y - drag['start'][1]
        if not drag.get('position') and max(abs(dx), abs(dy)) < 3:
            return
        offset_x, offset_y, span_x, span_y = drag['travel']
        position = watermark_position_from_pixel(drag['travel'], x0 + dx / sx, y0 + dy / sy)
        moved_x = offset_x + round(position[0] * span_x) - x0
        moved_y = offset_y + round(position[1] * span_y) - y0
        pv_single_cv.coords(drag['item'], left + moved_x * sx, top + moved_y * sy)
        drag['position'] = position
        return 'break'

    def _write_batch_position(active, position):
        global TRANSPARENT_POSITION, ART_POSITION, STAMP_POSITION
        if active.startswith('compose_'):
            if position is None:
                compose_positions.pop(active, None)
            else:
                compose_positions[active] = position
            return
        scope = {'art': '艺术字体', 'stamp': '时间印'}.get(active, '半透明水印')
        with _PREVIEW_LOCK:
            if active == 'art':
                ART_POSITION = position
            elif active == 'stamp':
                STAMP_POSITION = position
            else:
                TRANSPARENT_POSITION = position
        if not update_ini_value(scope, '位置', watermark_position_setting(position)):
            status_var.set('水印位置已用于本次处理，写入设置失败')

    def _set_watermark_position(position):
        if processing:
            return
        active = position_layer()
        if active is None:
            status_var.set('选择自由组合、半透明、时间印或艺术字体，即可调整文字位置')
            return
        photo = pv_state['photo']
        if local_position.get() and result['paths'] and photo:
            key = photo_edit_key(photo)
            edits = photo_positions.setdefault(key, {})
            position_undo[:] = [(key, active, edits.get(active))]
            edits[active] = position
        else:
            previous = {'art': ART_POSITION, 'transparent': TRANSPARENT_POSITION,
                        'stamp': STAMP_POSITION}.get(active, compose_positions.get(active))
            position_undo[:] = [(None, active, previous)]
            _write_batch_position(active, position)
        refresh_main_preview()
        update_copy_controls()

    def undo_watermark_position(_event=None):
        if processing or not position_undo:
            return
        key, active, old = position_undo.pop()
        if key is None:
            _write_batch_position(active, old)
        elif old is None:
            edits = photo_positions.get(key, {})
            edits.pop(active, None)
            if not edits:
                photo_positions.pop(key, None)
        else:
            photo_positions.setdefault(key, {})[active] = old
        local_position.set(bool(positions_for(pv_state['photo'])))
        refresh_main_preview()
        return 'break'

    def _finish_watermark_drag(event):
        drag = pv_state.get('watermark_drag')
        if drag is None:
            return
        _move_watermark_drag(event)
        position = drag.get('position')
        if position is None:
            _clear_watermark_drag()
        else:
            _set_watermark_position(position)
        return 'break'

    def _cancel_watermark_drag(_event):
        if pv_state.get('watermark_drag') is not None:
            _clear_watermark_drag()
            return 'break'

    def update_preview_photo(picked=None):
        if pv_state.get('picked') != picked:
            viewport.fit()
            pv_state['detail'] = False
        pv_state['picked'] = picked
        pv_state['photo_key'] = photo_edit_key(picked) if picked else None
        pv_state['photo'] = picked or get_demo_photo()
        local_position.set(bool(positions_for(picked)))
        sync_grade_scope()
        update_copy_controls()
        _sync_single_style()
        # 照片长宽比决定全部视图的行列方向（横图上下堆、竖图左右排）；
        # 只读图片头取尺寸（含 EXIF 方向转正，模块级 image_aspect），几乎
        # 零开销；读不到回退均衡布局
        pv_state['photo_aspect'] = image_aspect(pv_state['photo'])
        pv_note_var.set(preview_note_text(picked, bool(result['paths'])))
        _relayout_grid()
        # 重排不再顺带排队渲染（见 _relayout_grid），换图后自己刷新一次；
        # 原来换图依赖 _fit 排队的那次隐式刷新，要等 150+250ms 才开始渲染
        refresh_main_preview()

    # ===== 全屏预览 =====
    fs_state = {'win': None, 'img': None, 'idx': 0}

    def open_fullscreen():
        """全屏预览当前照片的水印效果，◀ ▶ 切换样式，ESC 关闭"""
        if fs_state['win'] is not None:
            try:
                fs_state['win'].lift()
                return
            except Exception:
                fs_state['win'] = None
        # 口径必须和 fs_render 一致（_fs_checked → _preview_checked，不含
        # 无水印也不兜底）：原来用 _checked_styles()（含无水印、空时兜底
        # ['strip']），守卫永远过 → 只勾无水印/全不勾时也开出纯黑 Toplevel
        checked = _preview_checked()
        if not checked:
            return
        win = tk.Toplevel(root)
        win.attributes('-fullscreen', True)
        theme.bind_colors(win, background='canvas')
        fs_state['win'] = win
        fs_state['idx'] = 0
        fs_state['img'] = None

        # 顶部工具栏
        bar = ttk.Frame(win, style='Workspace.TFrame')
        bar.pack(fill='x')
        ttk.Label(bar, text='全屏预览', font=small_font, style='WorkspaceMuted.TLabel').pack(
            side='left', padx=12, pady=6)
        fs_style_lb = ttk.Label(bar, text='', font=base_font, style='Workspace.TLabel')
        fs_style_lb.pack(side='left', padx=8, pady=6)
        ttk.Button(bar, text='◀ 上一个样式', command=fs_prev, style='Workspace.TButton').pack(
            side='left', padx=(24, 4), pady=6)
        ttk.Button(bar, text='下一个样式 ▶', command=fs_next, style='Workspace.TButton').pack(
            side='left', padx=4, pady=6)
        ttk.Button(bar, text='✕ 关闭 (ESC)', command=fs_close, style='Workspace.TButton').pack(
            side='right', padx=12, pady=6)

        # 图片画布（铺满剩余空间）
        cv = theme.bind_colors(tk.Canvas(win, highlightthickness=0), background='canvas')
        cv.pack(fill='both', expand=True)
        fs_state['cv'] = cv
        fs_state['img_id'] = cv.create_image(0, 0, image='', anchor='nw')
        fs_state['style_lb'] = fs_style_lb

        win.bind('<Escape>', lambda e: fs_close())
        win.bind('<Left>', lambda e: fs_prev())
        win.bind('<Right>', lambda e: fs_next())
        win.protocol('WM_DELETE_WINDOW', fs_close)
        fs_render()

    def _fs_checked():
        return _preview_checked()

    def fs_render():
        checked = _fs_checked()
        if not checked or fs_state['win'] is None:
            return
        fs_state['idx'] %= len(checked)
        style = checked[fs_state['idx']]
        brand = _brand_code.get(brand_var.get(), '')
        photo = pv_state['photo']
        placements = effective_positions(photo)
        edit = copied_watermarks.get(current_photo_key(), {})
        brand = edit.get('brand', brand)
        custom_text = edit.get('text', DEFAULT_TEXT)
        settings = edit.get('composition', selected_composition())
        grade = deepcopy(photo_grades.get(current_photo_key()))
        captured = photo_times.get(current_photo_key())
        win = fs_state['win']
        try:
            fs_state['style_lb'].config(
                text=f"{fs_state['idx'] + 1}/{len(checked)} · {_style_lbl.get(style, style)}")
        except Exception:
            pass
        done = {'img': None, 'ready': False}

        def work():
            done['img'] = render_preview(photo, [style], brand=brand,
                                         custom_text=custom_text, max_size=2400, positions=placements,
                                         composition=settings, overrides=edit.get('look'), grade=grade, captured=captured)
            done['ready'] = True

        threading.Thread(target=work, daemon=True).start()

        def poll():
            if fs_state['win'] is None:
                return
            if not done['ready']:
                try:
                    win.after(40, poll)
                except Exception:
                    pass
                return
            img = done['img']
            if img is None:
                return
            sw = win.winfo_screenwidth() - 40
            sh = win.winfo_screenheight() - 80
            photo_img = make_preview_photoimage(win, img, max_w=sw, max_h=sh)
            fs_state['img'] = photo_img
            # 居中显示
            cv = fs_state.get('cv')
            if cv is not None:
                cv.delete('all')
                fs_state['img_id'] = cv.create_image(
                    (cv.winfo_width() - photo_img.width()) // 2,
                    (cv.winfo_height() - photo_img.height()) // 2,
                    image=photo_img, anchor='nw')

        try:
            win.after(40, poll)
        except Exception:
            pass

    def fs_prev():
        checked = _fs_checked()
        if checked:
            fs_state['idx'] = (fs_state['idx'] - 1) % len(checked)
            fs_render()

    def fs_next():
        checked = _fs_checked()
        if checked:
            fs_state['idx'] = (fs_state['idx'] + 1) % len(checked)
            fs_render()

    def fs_close():
        if fs_state['win'] is not None:
            try:
                fs_state['win'].destroy()
            except Exception:
                pass
            fs_state['win'] = None
            fs_state['img'] = None

    _style_lbl = {k: lbl for k, lbl, _ in styles}

    def get_style():
        return ','.join(k for k, _, _ in styles if style_vars[k].get())

    def set_files(paths):
        """设置选中的路径并更新界面（按钮选择或窗口拖放）"""
        if processing:
            return
        result['paths'] = list(paths)
        position_undo.clear()
        photos = list(iter_preview_photos(result['paths']))
        imported = {photo_edit_key(path) for path in photos}
        for edits in (photo_positions, copied_watermarks, photo_grades, photo_times):
            for key in set(edits) - imported:
                edits.pop(key)
        if photos:
            welcome.pack_forget()
            selection_actions.pack(side='bottom', fill='x')
            photo_strip.pack(fill='both', expand=True)
            status_var.set('「开始处理」会导出整批照片。点击「导出预览」查看保存位置。')
        else:
            photo_strip.pack_forget()
            selection_actions.pack_forget()
            welcome.pack(fill='both', expand=True)
            status_var.set('没有找到支持的照片，请重新选择 JPG、PNG 或相机 RAW 等文件。')
        photo_strip.set_photos(photos)
        count_photos.set(f'{len(photos)} 张照片' if photos else '导入照片')
        update_preview_photo(photos[0] if photos else None)
        update_export_preview()

    def pick_files():
        filetypes = [
            ("照片与 RAW", PHOTO_FILE_FILTER),
            ("所有文件", "*.*"),
        ]
        files = filedialog.askopenfilenames(
            title="选择要处理的照片（可多选）",
            filetypes=filetypes,
            parent=root,
        )
        if files:
            set_files(files)

    def pick_folder():
        folder = filedialog.askdirectory(
            title="选择要批量处理的文件夹",
            parent=root,
        )
        if folder:
            set_files([folder])

    def on_drop(event):
        """窗口拖放：接收拖入的照片/文件夹路径"""
        try:
            paths = root.tk.splitlist(event.data)
        except Exception:
            paths = [p for p in event.data.split() if p]
        if paths:
            set_files(paths)

    def confirm_start():
        """收集本次选择，在后台处理并通过主线程更新界面。"""
        nonlocal processing
        if processing or not photo_strip.photos or not get_style():
            return
        _persist_quick_grade()
        if text_vars['saved'] != signature_value.get():
            save_signature()
        _clear_watermark_drag()
        result['style'] = get_style()
        result['brand'] = _brand_code.get(brand_var.get(), '')
        if on_process is None and on_export is None:
            root.destroy()
            return

        from queue import Empty, SimpleQueue

        selection = (result['paths'].copy(), result['style'], result['brand'])
        batch_edit = dict(style=selection[1], text=DEFAULT_TEXT, look=batch_look(),
                          composition=selected_composition(), grade=current_grade(), brand=selection[2])
        edits = {}
        for source in photo_strip.photos:
            key = photo_edit_key(source)
            edits[key] = batch_edit.copy()
            edits[key].update(copied_watermarks.get(key, {}))
            edits[key].update(grade=photo_grades.get(key, batch_edit['grade']), positions=effective_positions(source))
            if key in photo_times:
                edits[key]['captured'] = photo_times[key]
        edits = deepcopy(edits)
        plan = gui_export_plan(selection[0], selection[1], output, edits, photos=photo_strip.photos)
        if not plan:
            status_var.set('当前没有可导出的照片')
            return
        completed = SimpleQueue()
        controls = (btn_start, btn_cancel, btn_settings, btn_blur, btn_sr, btn_burst, btn_selected_sr,
                    btn_files, btn_folder, grade_cb, grade_sc, btn_advanced, btn_adjust, btn_output,
                    btn_reset_position, btn_quick_grade, signature_entry, font_cb, color_cb,
                    band_picker, copy_button, reset_edit_button, frame_cb, frame_tone,
                    layer_picker, grade_scope_picker, *layer_buttons, *style_checks,
                    *position_buttons, *look_sliders, *scope_buttons)
        previous_states = [(control, control.cget('state')) for control in controls]

        def work():
            try:
                completed.put(on_export(plan, selection[2], edits) if on_export else on_process(*selection))
            except Exception as exc:
                print(f"处理失败：{exc}")
                completed.put(f"处理失败：{exc}")

        def poll():
            nonlocal processing
            try:
                message = completed.get_nowait()
            except Empty:
                root.after(50, poll)
                return
            processing = False
            quick_grade.set_enabled(True)
            curve_editor.set_enabled(True)
            for panel in mix_panels.values():
                panel.set_enabled(True)
            for control, state in previous_states:
                control.configure(state=state)
            update_copy_controls()
            status_var.set(message)

        processing = True
        quick_grade.set_enabled(False)
        curve_editor.set_enabled(False)
        for panel in mix_panels.values():
            panel.set_enabled(False)
        for control in controls:
            control.configure(state='disabled')
        status_var.set(f"正在处理 {len(plan)} 张照片…")
        threading.Thread(target=work).start()
        root.after(50, poll)

    def close_main():
        if not processing:
            root.destroy()

    root.protocol('WM_DELETE_WINDOW', close_main)

    if drop_supported:
        root.drop_target_register(DND_FILES)
        root.dnd_bind('<<Drop>>', on_drop)

    def output_label():
        edge = {0: '原尺寸', 2560: '2K', 3840: '4K', 7680: '8K'}.get(
            COMPRESS_MAX_EDGE, f'{COMPRESS_MAX_EDGE}px')
        return f'{edge} · JPEG {JPEG_QUALITY}'

    def export_plan():
        if not get_style():
            return []
        return gui_export_plan(result['paths'] or [], get_style(), output,
                               copied_watermarks, photos=photo_strip.photos)

    def update_export_preview():
        plan = export_plan()
        dirs = {folder for entry in plan for folder in entry.destinations}
        count = sum(len(entry.destinations) for entry in plan)
        location = str(next(iter(dirs))) if len(dirs) == 1 else f'{len(dirs)} 个目录'
        if not get_style():
            export_status.set('请在右侧勾选样式，只压缩可选「无水印(仅压缩)」')
        elif count:
            export_status.set(f'预计导出 {count} 张 · {location}')
        else:
            export_status.set('尚未导入照片 · 成品将另存')
        btn_start.configure(state='normal' if plan and not processing else 'disabled')
        export_review.configure(state='normal' if plan else 'disabled')

    def show_export_preview():
        plan = export_plan()
        folders = {}
        for entry in plan:
            for path in entry.destinations:
                folders[path] = folders.get(path, 0) + 1
        if not folders:
            return
        win = tk.Toplevel(root)
        win.title('导出预览')
        win.transient(root)
        body = ttk.Frame(win, style='Workspace.TFrame', padding=14)
        body.pack(fill='both', expand=True)
        ttk.Label(body, style='Workspace.TLabel',
                  text=f'{len(plan)} 张原片，预计 {sum(folders.values())} 张成片').pack(anchor='w', pady=(0, 8))
        listing = theme.bind_colors(tk.Text(body, height=min(12, len(folders) + 2), width=65,
                                            relief='flat', wrap='char', padx=6, pady=6),
                                    background='field', foreground='field_text')
        listing.pack(fill='both', expand=True)
        for folder, count in folders.items():
            listing.insert('end', f'{count} 张  {folder}\n')
        listing.config(state='disabled')
        ttk.Label(body, text='实际数量可能因原片尺寸或压缩跳过而减少。',
                  style='WorkspaceMuted.TLabel').pack(anchor='w', pady=7)
        ttk.Button(body, text='关闭', command=win.destroy, style='Workspace.TButton').pack(anchor='e')
        win.bind('<Escape>', lambda _: win.destroy())
        ui_common.place_window(win, root, min_size=(380, 250))

    def open_settings(*, show_grade=False, focus=None):
        """按入口打开完整设置、当前样式或输出设置。"""
        if processing:
            return
        _persist_quick_grade()
        if text_vars['saved'] != signature_value.get():
            save_signature()
        key = current_photo_key()
        local = list(photo_grades[key]) if show_grade and key in photo_grades else None
        changed = open_settings_window(
            root,
            preview_photo=pv_state['photo'] or get_demo_photo(),
            preview_styles=(pv_state['single_style'] if show_grade and pv_state['view'] != 'all'
                            else ','.join(_checked_styles())),
            preview_brand=_brand_code.get(brand_var.get(), ''),
            show_grade=show_grade,
            focus=focus,
            captured=photo_times.get(key), local_grade=local,
        )
        if changed:
            if local is not None:
                photo_grades[key] = tuple(local)
            if focus is None and not show_grade:
                new_defaults = [s.strip() for s in DEFAULT_STYLE.split(',') if s.strip()] or ['strip']
                for key, _, _ in styles:
                    style_vars[key].set(key in new_defaults)
            btn_output.configure(text=output_label())
            sync_grade_scope()
            signature_value.set(DEFAULT_TEXT)
            text_vars['saved'] = DEFAULT_TEXT
            font_value.set(name_for_font.get(SIGNATURE_FONT, '跟随全局字体'))
            sync_appearance()
            refresh_main_preview()

    def adjust_style():
        choices = _checked_styles()
        if pv_state['view'] == 'single' and pv_state['single_style']:
            choices = [pv_state['single_style']]
        if len(choices) == 1:
            open_settings(focus='output' if choices[0] == 'none' else choices[0])
            return
        menu = tk.Menu(btn_adjust, tearoff=False)
        for key, label, _ in styles:
            if key in choices:
                menu.add_command(label=label, command=lambda style=key: open_settings(
                    focus='output' if style == 'none' else style))
        try:
            menu.tk_popup(btn_adjust.winfo_rootx(), btn_adjust.winfo_rooty() + btn_adjust.winfo_height())
        finally:
            menu.grab_release()

    def open_exif_viewer(paths=None):
        """打开 EXIF 信息查看窗口（快门数/拍摄参数），带当前已选路径"""
        if open_exif_window is None:
            notify("EXIF 查看器不可用", "exif_viewer 模块加载失败，请检查安装", is_error=True)
            return
        try:
            open_exif_window(root, initial_paths=paths if paths else (result['paths'] or None))
        except Exception as e:  # noqa: BLE001
            notify("打开 EXIF 查看器失败", str(e), is_error=True)

    def open_sr_tool(files=None):
        """打开多帧超分合成窗口（连拍分组版；cv2/rawpy 依赖重，点开时才导入）"""
        try:
            from sr_gui import open_sr_window
        except ImportError as e:
            notify("超分工具不可用",
                   "sr_gui 模块加载失败，需安装 rawpy/opencv-python/tifffile/piexif:\n" + str(e),
                   is_error=True)
            return
        try:
            open_sr_window(root, files=files)
        except Exception as e:  # noqa: BLE001
            notify("打开超分工具失败", str(e), is_error=True)

    def open_blur_tool():
        """打开清糊片窗口（连拍选帧；rawpy/cv2 依赖重，点开时才导入）"""
        try:
            from blur_gui import open_blur_window
        except ImportError as e:
            notify("清糊片工具不可用",
                   "blur_gui 模块加载失败，需安装 rawpy/opencv-python:\n" + str(e),
                   is_error=True)
            return
        try:
            open_blur_window(root)
        except Exception as e:  # noqa: BLE001
            notify("打开清糊片工具失败", str(e), is_error=True)

    def open_burst_tool():
        """从当前目录或主窗口选中项开始选目录，再打开本机浏览器。"""
        nonlocal burst_session
        initial_dir = burst_session.folder if burst_session is not None else None
        if initial_dir is None and result['paths']:
            selected = Path(result['paths'][0])
            initial_dir = selected if selected.is_dir() else selected.parent
        folder = filedialog.askdirectory(parent=root, title='选择连拍照片目录',
                                         mustexist=True,
                                         initialdir=str(initial_dir) if initial_dir else None)
        if not folder:
            return
        try:
            from burst_web import BurstWebSession

            if burst_session is None:
                burst_session = BurstWebSession()
            url = burst_session.open(folder)
            if webbrowser.open(url):
                status_var.set(f'已在浏览器打开连拍工作台 · {burst_session.folder.name}')
            else:
                status_var.set(f'请在浏览器打开 {url}')
        except (ImportError, OSError, RuntimeError, webbrowser.Error) as exc:
            notify('打开连拍工作台失败', str(exc), is_error=True)

    # ========== 界面布局 ==========
    from tkinter import ttk

    from workspace_appearance import CONFIG_KEY, CONFIG_SECTION, WorkspaceTheme, open_appearance_window

    theme = WorkspaceTheme(root, _ini_config.get(CONFIG_SECTION, CONFIG_KEY, fallback=''), base_font)
    theme.style.configure('Desc.TLabel', font=small_font, foreground='#4a4a4a')
    theme.style.configure('Primary.TButton', font=base_font, padding=(16, 9))
    theme.style.configure('Normal.TButton', font=base_font, padding=(14, 9))

    # 主窗口全屏切换（⛶ 按钮 / F11）：进全屏时网格画布拉伸填满，退出还原
    # （函数在此提前定义；pv_cells 等名字在调用时解析，届时已构建完成）
    _normal_geom = {'value': None}

    def _set_grid_canvas_size(box_w, box_h):
        """全部视图：画布取格内「照片长宽比的最大内接矩形」并居中图片。

        画布贴照片形状（横图宽扁、竖图窄高），不再出现又高又窄的空格子；
        图片由 make_preview_photoimage 按同一比例缩放，铺满画布。"""
        nonlocal pv_grid_canvas_h, pv_grid_canvas_w
        aspect = pv_state.get('photo_aspect')
        new_w, new_h = fit_aspect_box(box_w, box_h, aspect)
        if new_w <= 0 or new_h <= 0:
            return
        pv_grid_canvas_w, pv_grid_canvas_h = int(new_w), int(new_h)
        for key, (cv, _cap) in pv_cells.items():
            cv.configure(width=pv_grid_canvas_w, height=pv_grid_canvas_h)
            cv.coords(pv_img_ids[key], pv_grid_canvas_w // 2, pv_grid_canvas_h // 2)

    def toggle_fullscreen():
        """全屏/还原；内容自适应统一由 <Configure> 事件处理"""
        try:
            if root.attributes('-fullscreen'):
                root.attributes('-fullscreen', False)
                if _normal_geom['value']:
                    root.geometry(_normal_geom['value'])
            else:
                _normal_geom['value'] = root.geometry()
                root.attributes('-fullscreen', True)
        except Exception as e:
            print(f"  [全屏切换失败] {e}")

    root.bind('<F11>', lambda e: toggle_fullscreen())

    # 标题区
    theme.bind_colors(root, background='window')
    header = theme.bind_colors(tk.Frame(root), background='header')
    header.pack(fill='x')
    title_row = theme.bind_colors(tk.Frame(header), background='header')
    title_row.pack(fill='x', pady=(6, 5))
    theme.bind_colors(tk.Label(title_row, text='照片水印', font=big_font),
                      background='header', foreground='header_text').pack(side='left', padx=(16, 0))
    theme.bind_colors(tk.Label(title_row, text=VERSION, font=small_font),
                      background='header', foreground='header_text').pack(side='left', padx=(8, 0))
    btn_start = ttk.Button(title_row, text='开始处理', command=confirm_start,
                           style='WorkspacePrimary.TButton', state='disabled')
    btn_start.pack(side='right', padx=(10, 14))

    def toolbar_button(text, action):
        button = tk.Button(title_row, text=text, font=base_font, relief='flat', bd=0,
                           cursor='hand2', padx=7 if compact_ui else 11, pady=5, command=action)
        theme.bind_colors(button, background='panel', foreground='text', disabledforeground='muted',
                          activebackground='hover', activeforeground='text')
        button.pack(side='right', padx=(2, 0))
        return button

    ttk.Button(title_row, text='配色', style='Workspace.TButton',
               command=lambda: open_appearance_window(theme, update_ini_value)).pack(side='right', padx=(6, 0))
    btn_settings = toolbar_button('⚙ 设置', open_settings)
    toolbar_button('📷 EXIF', open_exif_viewer)
    btn_blur = toolbar_button('🧹 清糊片', open_blur_tool)
    btn_sr = toolbar_button('超分合成', open_sr_tool)
    btn_burst = toolbar_button('连拍工作台', open_burst_tool)
    ToolTip(btn_burst, '在本机浏览器并排对比连拍，挑选清晰的单张照片。')
    ToolTip(btn_sr, '把同一场景的多张连拍合成一张，降低噪点或提高分辨率。')
    toolbar_button('⛶ 全屏', toggle_fullscreen)
    github = theme.bind_colors(tk.Label(title_row, text='GitHub', font=small_font, cursor='hand2', padx=8),
                               background='header', foreground='header_text')
    github.pack(side='right')
    github.bind('<Button-1>', lambda _: webbrowser.open(PROJECT_URL))
    theme.bind_colors(tk.Frame(header, height=1), background='border').pack(fill='x')
    frame = ttk.Panedwindow(root, orient='horizontal', style='Workspace.TPanedwindow')
    frame.pack(fill='both', expand=True, padx=8, pady=8)

    from preview_strip import PreviewStrip
    from workspace_pane import ScrollPane

    left_col = ttk.Frame(frame, style='Workspace.TFrame', padding=8)
    frame.add(left_col, weight=0)
    count_photos = tk.StringVar(root, value='导入照片')
    ttk.Label(left_col, textvariable=count_photos, style='Workspace.TLabel',
              font=bold_font).pack(anchor='w', pady=(3, 8))
    pick_row = ttk.Frame(left_col, style='Workspace.TFrame')
    pick_row.pack(fill='x')
    btn_files = ttk.Button(pick_row, text='选择照片（可多选）', command=pick_files, style='WorkspacePrimary.TButton')
    btn_files.pack(fill='x')
    btn_folder = ttk.Button(pick_row, text='选择文件夹（批量处理）', command=pick_folder, style='Workspace.TButton')
    btn_folder.pack(fill='x', pady=(5, 8))
    root.bind('<Control-o>', lambda _: btn_files.invoke())
    root.bind('<Control-Shift-O>', lambda _: btn_folder.invoke())
    ToolTip(btn_files, 'Ctrl + O  选择一张或多张照片，替换当前批次')
    ToolTip(btn_folder, 'Ctrl + Shift + O  导入文件夹，替换当前批次')

    # 未导入时用缩略图栏说明操作，开始选片后把空间全部还给照片。
    welcome = ttk.Frame(left_col, style='Workspace.TFrame', padding=(4, 6))
    welcome.pack(fill='both', expand=True)
    for step, title, detail in (
            ('01', '选照片', 'Ctrl + O 选择照片\nCtrl + Shift + O 选文件夹'),
            ('02', '试样式', '在右侧勾选水印样式。\n多选时每款单独出图。'),
            ('03', '导出成片', '点「导出预览」确认目录，\n再点「开始处理」。')):
        row = ttk.Frame(welcome, style='Workspace.TFrame')
        row.pack(fill='x', pady=(12, 4))
        theme.bind_colors(tk.Label(row, text=step, font=bold_font),
                          foreground='accent', background='panel').pack(side='left', padx=(0, 7))
        ttk.Label(row, text=title, style='Workspace.TLabel', font=bold_font).pack(side='left')
        ttk.Label(welcome, text=detail, style='WorkspaceMuted.TLabel',
                  wraplength=182, justify='left').pack(anchor='w')
    photo_strip = PreviewStrip(left_col, update_preview_photo, vertical=True, on_selection=lambda: update_copy_controls())
    theme.subscribe(photo_strip.set_palette)
    selection_actions = ttk.Frame(left_col, style='Workspace.TFrame')
    selection_status = tk.StringVar(root, value='Ctrl / Shift 多选照片')
    ttk.Label(selection_actions, textvariable=selection_status, style='WorkspaceMuted.TLabel').pack(anchor='w', pady=(6, 2))
    btn_selected_sr = ttk.Button(selection_actions, text='合成所选连拍', state='disabled',
                                 command=lambda: open_sr_tool(photo_strip.selection()), style='Workspace.TButton')
    ToolTip(btn_selected_sr, 'Ctrl / Shift 选择同一场景的至少 4 张连拍。只分析所选照片，确认后再合成。')
    copy_button = ttk.Button(selection_actions, text='复制水印和调色到所选', command=copy_edit,
                             state='disabled', style='Workspace.TButton')
    copy_button.pack(fill='x', pady=(3, 2))
    reset_edit_button = ttk.Button(selection_actions, text='此照片恢复随整批', command=reset_photo_edit,
                                   state='disabled', style='Workspace.TButton')
    reset_edit_button.pack(fill='x')

    def update_copy_controls():
        selecting = photo_strip.selection()
        key = current_photo_key()
        targets = sum(path != pv_state.get('picked') for path in selecting) if key else 0
        selection_status.set(f'已选 {len(selecting)} 张 · Ctrl / Shift 多选')
        if len(photo_strip.photos) >= 4:
            btn_selected_sr.pack(fill='x', before=copy_button, pady=(2, 0))
        else:
            btn_selected_sr.pack_forget()
        btn_selected_sr.configure(state='normal' if len(selecting) >= 4 and not processing else 'disabled')
        copy_button.configure(state='normal' if targets and get_style() and not processing else 'disabled')
        custom = key in copied_watermarks or key in photo_positions or key in photo_grades or key in photo_times
        reset_edit_button.configure(state='normal' if custom and not processing else 'disabled')

    pv_panel = ttk.Frame(frame, style='Workspace.TFrame', padding=8)
    frame.add(pv_panel, weight=1)

    dock = ttk.Notebook(frame, style='Workspace.TNotebook')
    frame.add(dock, weight=0)
    style_page, text_page, grade_page = (ScrollPane(dock, theme) for _ in range(3))
    style_tab, text_tab, grade_tab = style_page.body, text_page.body, grade_page.body
    for pane, label in ((style_page, '样式'), (text_page, '文字'), (grade_page, '调色')):
        dock.add(pane, text=label)

    ttk.Label(style_tab, text='水印样式（可多选）', style='Workspace.TLabel',
              font=base_font).pack(anchor='w', pady=(2, 7))
    style_checks = []
    for key, label, desc in styles:
        checkbox = ttk.Checkbutton(style_tab, text=label, variable=style_vars[key], style='Workspace.TCheckbutton')
        checkbox.pack(anchor='w', pady=3)
        style_checks.append(checkbox)
        ToolTip(checkbox, desc)
        style_vars[key].trace_add('write', lambda *a: on_style_changed())

    frame_ids = {label: key for key, label in COMPOSE_FRAMES.items()}
    frame_choice = tk.StringVar(root, value=COMPOSE_FRAMES['blur'])
    frame_dark = tk.BooleanVar(root, value=False)
    layer_choices = {key: tk.BooleanVar(root, value=True) for key in COMPOSE_FIELDS}
    composition_box = ttk.LabelFrame(style_tab, text='自由组合', padding=6, style='Workspace.TLabelframe')
    frame_cb = ttk.Combobox(composition_box, textvariable=frame_choice, state='readonly', width=12,
                            values=tuple(frame_ids), style='Workspace.TCombobox')
    frame_cb.pack(fill='x', pady=(0, 4))
    frame_tone = ttk.Checkbutton(composition_box, text='深色纯色边框', variable=frame_dark,
                                 style='Workspace.TCheckbutton', state='disabled')
    frame_tone.pack(anchor='w')
    layer_buttons = []
    for key, label in COMPOSE_FIELDS.items():
        button = ttk.Checkbutton(composition_box, text=label, variable=layer_choices[key], style='Workspace.TCheckbutton')
        button.pack(anchor='w')
        layer_buttons.append(button)

    def show_composition_settings():
        if style_vars['compose'].get():
            composition_box.pack(fill='x', pady=(0, 6), before=style_checks[1])
        else:
            composition_box.pack_forget()

    show_composition_settings()

    def composition_changed(*_):
        frame_tone.state(['!disabled' if selected_composition()['frame'] == 'border' else 'disabled'])
        if not style_vars['compose'].get():
            style_vars['compose'].set(True)
        if 'compose' in _preview_checked():
            _apply_view('single')
            pv_state['single_style'] = 'compose'
            pv_single_name.set(_style_lbl['compose'])
            sync_appearance()
        refresh_main_preview()

    for item in (frame_choice, frame_dark, *layer_choices.values()):
        item.trace_add('write', composition_changed)
    ttk.Label(style_tab, text='品牌 Logo（本次）', style='Workspace.TLabel').pack(anchor='w', pady=(15, 4))
    brand_cb = ttk.Combobox(style_tab, textvariable=brand_var, style='Workspace.TCombobox',
                            values=[n for n, _ in BRAND_OPTIONS], state='readonly')
    brand_cb.pack(fill='x')
    brand_var.trace_add('write', lambda *a: refresh_main_preview())

    # 调色模板（只作用于照片本体；「原图」=关闭）
    from quick_grade_panel import QuickGradePanel
    from curve_editor import CurveEditor

    quick_grade_name = '当前调色'
    photo_grade_name = '当前照片'
    grade_local = tk.BooleanVar(root)

    def update_grade_choices():
        names = color_grade.template_names(GRADE_TEMPLATES)
        grade_cb.configure(values=(*names, photo_grade_name) if grade_local.get() else names)

    def sync_grade_scope():
        key = current_photo_key()
        grade_local.set(key in photo_grades)
        grade_scope_picker.configure(state='normal' if key and not processing else 'disabled')
        update_grade_choices()
        grade_var_local.set(photo_grade_name if grade_local.get() else GRADE_TEMPLATE or color_grade.OFF_TEMPLATE)
        _, amount = photo_grades.get(key) or current_grade()
        grade_sv.set(amount)
        grade_lb.config(text=str(amount))
        load_grade_panels()

    def choose_grade_scope():
        if processing:
            return
        key = current_photo_key()
        if key:
            if grade_local.get():
                photo_grades.setdefault(key, current_grade())
            else:
                photo_grades.pop(key, None)
        sync_grade_scope()
        update_copy_controls()
        refresh_main_preview()
    quick_state = {'pending': None}

    def _persist_quick_grade():
        global GRADE_TEMPLATE
        params = quick_state['pending']
        if params is None:
            return
        with _PREVIEW_LOCK:
            GRADE_TEMPLATES[quick_grade_name] = params
            GRADE_TEMPLATE = quick_grade_name
        try:
            color_grade.save_template(get_base_dir(), quick_grade_name, params)
            if not update_ini_value('基础设置', '调色模板', quick_grade_name):
                raise OSError('无法更新模板选择')
        except OSError as exc:
            status_var.set(f'当前调色已用于本次处理，保存失败：{exc}')
            return
        quick_state['pending'] = None
        update_grade_choices()

    def _on_quick_grade(key, value):
        global GRADE_TEMPLATE
        if processing:
            return
        default = tone_curves.EMPTY if key == 'curves' else color_grade.IDENTITY[key]
        if grade_local.get():
            current = current_photo_key()
            params, amount = photo_grades[current]
            if value != params.get(key, default):
                photo_grades[current] = (dict(params, **{key: value}), amount)
                grade_var_local.set(photo_grade_name)
                refresh_main_preview()
            return
        source = quick_state['pending']
        if source is None:
            source = GRADE_TEMPLATES.get(GRADE_TEMPLATE, {})
        if value == source.get(key, default):
            return
        params = dict(source, **{key: value})
        quick_state['pending'] = params
        GRADE_TEMPLATES[quick_grade_name] = params
        GRADE_TEMPLATE = quick_grade_name
        grade_var_local.set(quick_grade_name)
        refresh_main_preview()

    def _on_grade_template(*_a):
        global GRADE_TEMPLATE
        name = grade_var_local.get()
        if grade_local.get():
            if name != photo_grade_name:
                key = current_photo_key()
                photo_grades[key] = (dict(GRADE_TEMPLATES.get(name, {})), photo_grades[key][1])
                grade_var_local.set(photo_grade_name)
                load_grade_panels()
                refresh_main_preview()
            return
        if name == GRADE_TEMPLATE:
            return
        _persist_quick_grade()
        quick_state['pending'] = None
        GRADE_TEMPLATE = name
        load_grade_panels()
        refresh_main_preview()
        update_ini_value('基础设置', '调色模板', name)

    def _on_grade_strength(v):
        global GRADE_STRENGTH
        val = int(round(float(v)))
        if grade_local.get():
            key = current_photo_key()
            params, amount = photo_grades[key]
            if val != amount:
                photo_grades[key] = params, val
                grade_lb.config(text=f'{val}')
                refresh_main_preview()
            return
        if val == GRADE_STRENGTH:
            return
        GRADE_STRENGTH = val
        grade_lb.config(text=f"{val}")
        refresh_main_preview()

    def _persist_grade_strength(_e=None):
        if not grade_local.get():
            update_ini_value('基础设置', '调色强度', str(GRADE_STRENGTH))

    grade_scope_picker = ttk.Checkbutton(grade_tab, text='调色仅用于当前照片', variable=grade_local,
                                         style='Workspace.TCheckbutton', command=choose_grade_scope, state='disabled')
    grade_scope_picker.pack(anchor='w', pady=(0, 5))

    grade_row = ttk.Frame(grade_tab, style='Workspace.TFrame')
    grade_row.pack(fill='x', pady=(2, 6))
    ttk.Label(grade_row, text='模板', style='Workspace.TLabel').pack(side='left')
    grade_var_local = tk.StringVar(root, value=GRADE_TEMPLATE or color_grade.OFF_TEMPLATE)
    grade_cb = ttk.Combobox(grade_row, textvariable=grade_var_local, style='Workspace.TCombobox',
                            values=color_grade.template_names(GRADE_TEMPLATES), state='readonly', width=15)
    grade_cb.pack(side='right', expand=True, fill='x', padx=(8, 0))
    strength_row = ttk.Frame(grade_tab, style='Workspace.TFrame')
    strength_row.pack(fill='x', pady=(2, 6))
    ttk.Label(strength_row, text='强度', style='Workspace.TLabel').pack(side='left')
    grade_sv = tk.IntVar(root, value=GRADE_STRENGTH)
    grade_sc = ttk.Scale(strength_row, from_=0, to=100, variable=grade_sv, length=120,
                         command=_on_grade_strength, style='Workspace.TScale')
    grade_sc.pack(side='left', fill='x', expand=True, padx=(8, 5))
    grade_lb = ttk.Label(strength_row, text=str(GRADE_STRENGTH), width=3, style='Workspace.TLabel')
    grade_lb.pack(side='right')
    grade_sc.bind('<ButtonRelease-1>', _persist_grade_strength)
    grade_tools = ttk.Notebook(grade_tab, style='Workspace.TNotebook')
    grade_tools.pack(fill='x', pady=(6, 8))
    light_tab = ttk.Frame(grade_tools, style='Workspace.TFrame', padding=7)
    mix_tab = ttk.Frame(grade_tools, style='Workspace.TFrame', padding=7)
    grade_tools.add(light_tab, text='光线')
    grade_tools.add(mix_tab, text='分颜色')
    curve_editor = CurveEditor(grade_tools, lambda curves: _on_quick_grade('curves', curves),
                               _persist_quick_grade, style_prefix='Workspace.')
    grade_tools.add(curve_editor, text='曲线')
    light_fields = tuple(field for field in color_grade.PARAM_DEFS
                         if field[1] in {'exposure', 'contrast', 'highlights', 'shadows', 'whites',
                                         'blacks', 'brightness', 'saturation', 'temp', 'tint', 'vibrance', 'midtones'})
    quick_grade = QuickGradePanel(light_tab, _on_quick_grade, _persist_quick_grade, stack=True,
                                  fields=light_fields,
                                  style_prefix='Workspace.')
    quick_grade.pack(fill='x', pady=(7, 12))
    quick_grade.load(GRADE_TEMPLATES.get(GRADE_TEMPLATE))
    grade_cb.bind('<<ComboboxSelected>>', _on_grade_template)
    band_var = tk.StringVar(root, value=color_grade.COLOR_BANDS[0][1])
    band_picker = ttk.Combobox(mix_tab, textvariable=band_var, state='readonly',
                               values=[label for _, label, *_ in color_grade.COLOR_BANDS],
                               style='Workspace.TCombobox')
    band_picker.pack(fill='x', pady=(2, 5))
    mix_panels = {}
    for band, band_label, *_ in color_grade.COLOR_BANDS:
        fields = [(label, f'{band}_{axis}', 0., -1., 1.) for axis, label in color_grade.COLOR_AXES]
        mix_panels[band_label] = QuickGradePanel(mix_tab, _on_quick_grade, _persist_quick_grade,
                                                stack=True, style_prefix='Workspace.', fields=fields)

    def load_grade_panels():
        params, _ = photo_grades.get(current_photo_key()) or current_grade()
        quick_grade.load(params)
        curve_editor.load(params.get('curves'))
        for label, panel in mix_panels.items():
            if label == band_var.get():
                panel.load(params)
                panel.pack(fill='x')
            else:
                panel.pack_forget()

    band_picker.bind('<<ComboboxSelected>>', lambda _: load_grade_panels())
    load_grade_panels()
    btn_advanced = ttk.Button(grade_tab, text='高级调色', command=lambda: open_settings(show_grade=True),
                              style='Workspace.TButton')
    btn_advanced.pack(fill='x')

    local_position = tk.BooleanVar(root)

    def choose_scope(local):
        if local and current_photo_key() is None:
            local_position.set(False)
            return
        if not local and pv_state['photo'] and photo_positions:
            photo_positions.pop(photo_edit_key(pv_state['photo']), None)
        update_copy_controls()
        refresh_main_preview()

    text_vars = {}
    signature_value = tk.StringVar(root, value=DEFAULT_TEXT)

    def save_signature(_event=None):
        if update_ini_value('基础设置', '自定义文字', signature_value.get()):
            text_vars['saved'] = signature_value.get()

    def edit_signature(*_args):
        global DEFAULT_TEXT
        DEFAULT_TEXT = signature_value.get()
        refresh_main_preview()

    ttk.Label(text_tab, text='签名', style='Workspace.TLabel', font=base_font).pack(anchor='w', pady=(2, 4))
    signature_entry = ttk.Entry(text_tab, textvariable=signature_value, style='Workspace.TEntry')
    signature_entry.pack(fill='x', pady=(0, 10))
    text_vars['saved'] = signature_value.get()
    signature_value.trace_add('write', edit_signature)
    signature_entry.bind('<FocusOut>', lambda event: save_signature(event)
                         if text_vars['saved'] != signature_value.get() else None)
    signature_entry.bind('<Return>', save_signature)
    name_for_font = dict(signature_fonts.font_choices())
    font_for_name = {label: name for name, label in name_for_font.items()}
    font_value = tk.StringVar(root, value=name_for_font.get(SIGNATURE_FONT, '跟随全局字体'))

    def edit_font(_event):
        global SIGNATURE_FONT
        SIGNATURE_FONT = font_for_name[font_value.get()]
        update_ini_value('基础设置', '签名字体', SIGNATURE_FONT)
        refresh_main_preview()

    ttk.Label(text_tab, text='签名字体', style='Workspace.TLabel').pack(anchor='w', pady=(0, 4))
    font_cb = ttk.Combobox(text_tab, style='Workspace.TCombobox', textvariable=font_value,
                           values=tuple(font_for_name), state='readonly', width=22)
    font_cb.pack(fill='x', pady=(0, 14))
    font_cb.bind('<<ComboboxSelected>>', edit_font)

    def edit_capture_time():
        from tkinter import messagebox, simpledialog
        key = current_photo_key()
        if processing or not key:
            status_var.set('请先选中一张照片')
            return
        value = photo_times.get(key, '')
        if not value:
            value = capture_stamp.capture_time(read_exif(pv_state['photo']))
        while True:
            value = simpledialog.askstring('本张拍摄时间', '格式为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM\n'
                                           '只用于本张的时间印和日历卡，留空恢复自动读取。',
                                           initialvalue=value, parent=root)
            if value is None:
                return
            if not value.strip():
                photo_times.pop(key, None)
                break
            normalized = capture_stamp.normalize(value)
            if normalized:
                photo_times[key] = normalized
                break
            messagebox.showerror('日期无效', '请检查年月日和时分，例如 2026-12-18 15:30。', parent=root)
        status_var.set('拍摄时间已设为 ' + photo_times[key] if key in photo_times else '已恢复自动读取拍摄时间')
        refresh_main_preview()
        update_copy_controls()

    ttk.Button(text_tab, text='本张拍摄时间…', style='Workspace.TButton',
               command=edit_capture_time).pack(fill='x', pady=(0, 8))
    ttk.Label(text_tab, text='位置', style='Workspace.TLabel', font=base_font).pack(anchor='w')
    layer_name = tk.StringVar(root, value=COMPOSE_FIELDS['signature'])
    layer_ids = {value: key for key, value in COMPOSE_FIELDS.items()}
    layer_picker = ttk.Combobox(text_tab, textvariable=layer_name, values=tuple(layer_ids),
                                state='disabled', style='Workspace.TCombobox', width=14)
    layer_picker.pack(fill='x', pady=(4, 5))

    def position_layer():
        selected = pv_state['single_style']
        if selected == 'compose':
            return 'compose_' + layer_ids[layer_name.get()]
        return selected if selected in ('transparent', 'art', 'stamp') else None

    scope_buttons = []
    for label, value in (('跟随整批', False), ('仅调整这张', True)):
        choice = ttk.Radiobutton(text_tab, text=label, variable=local_position, value=value,
                                 command=lambda local=value: choose_scope(local), style='Workspace.TRadiobutton')
        choice.pack(anchor='w')
        scope_buttons.append(choice)
    positions_grid = ttk.Frame(text_tab, style='Workspace.TFrame')
    positions_grid.pack(fill='x', pady=(5, 7))
    position_buttons = []
    for i, (anchor, label) in enumerate(POSITION_LABELS.items()):
        button = ttk.Button(positions_grid, text=label, width=5, style='Workspace.TButton',
                            command=lambda anchor=anchor: _set_watermark_position(anchor))
        button.grid(row=i//3, column=i%3, sticky='ew', padx=2, pady=2)
        positions_grid.columnconfigure(i%3, weight=1)
        position_buttons.append(button)
    ttk.Label(text_tab, text='组合水印可分别定位。半透明、时间印和艺术字体支持拖动。',
              style='Workspace.TLabel', wraplength=225).pack(anchor='w', pady=(2, 8))
    ttk.Label(text_tab, text='外观', style='Workspace.TLabel', font=base_font).pack(anchor='w', pady=(5, 4))
    color_value = tk.StringVar(root)
    size_value = tk.DoubleVar(root)
    opacity_value = tk.DoubleVar(root)
    palette = {'白色': (255, 255, 255), '黑色': (0, 0, 0), '象牙白': (255, 241, 214), '暖金色': (246, 199, 106)}
    color_cb = ttk.Combobox(text_tab, style='Workspace.TCombobox', textvariable=color_value,
                            values=tuple(palette), state='readonly')
    color_cb.pack(fill='x')

    def look_settings():
        if pv_state['single_style'] == 'art':
            return '艺术字体', ART_TEXT_COLOR, ART_FONT_RATIO, ART_OPACITY
        return '半透明水印', TRANSPARENT_TEXT_COLOR, TRANSPARENT_FONT_RATIO, TRANSPARENT_OPACITY

    def sync_appearance():
        _, color, size, opacity = look_settings()
        color_value.set(next((label for label, rgb in palette.items() if rgb == color), color_to_name(color)))
        size_value.set(size * 1000)
        opacity_value.set(opacity)
        enabled = pv_state['single_style'] in ('art', 'transparent')
        color_cb.configure(state='readonly' if enabled else 'disabled')
        layer_picker.configure(state='readonly' if pv_state['single_style'] == 'compose' else 'disabled')
        for widget in look_sliders:
            widget.state(['!disabled' if enabled else 'disabled'])
        for widget in position_buttons:
            widget.state(['!disabled' if position_layer() else 'disabled'])

    def edit_look(key):
        global ART_TEXT_COLOR, ART_FONT_RATIO, ART_OPACITY
        global TRANSPARENT_TEXT_COLOR, TRANSPARENT_FONT_RATIO, TRANSPARENT_OPACITY
        if processing or pv_state['single_style'] not in ('art', 'transparent'):
            return
        section, _, _, _ = look_settings()
        if key == '文字颜色' and color_value.get() in palette:
            chosen = palette[color_value.get()]
            if section == '艺术字体':
                ART_TEXT_COLOR = chosen
            else:
                TRANSPARENT_TEXT_COLOR = chosen
            update_ini_value(section, key, ','.join(map(str, chosen)))
        elif key == '字体大小':
            size = size_value.get() / 1000
            if section == '艺术字体':
                ART_FONT_RATIO = size
            else:
                TRANSPARENT_FONT_RATIO = size
        elif key == '不透明度':
            if section == '艺术字体':
                ART_OPACITY = round(opacity_value.get())
            else:
                TRANSPARENT_OPACITY = round(opacity_value.get())
        refresh_main_preview()

    color_cb.bind('<<ComboboxSelected>>', lambda _: edit_look('文字颜色'))
    look_sliders = []
    for caption, key, var, low, high in (('字号', '字体大小', size_value, 8, 80),
                                         ('不透明度', '不透明度', opacity_value, 0, 255)):
        ttk.Label(text_tab, text=caption, style='Workspace.TLabel').pack(anchor='w', pady=(6, 0))
        slider = ttk.Scale(text_tab, from_=low, to=high, variable=var, style='Workspace.TScale',
                           command=lambda _, key=key: edit_look(key))
        slider.pack(fill='x')
        slider.bind('<ButtonRelease-1>', lambda _, key=key: update_ini_value(
            look_settings()[0], '透明度' if key == '不透明度' and look_settings()[0] == '半透明水印' else key,
            str(look_settings()[2 if key == '字体大小' else 3])))
        look_sliders.append(slider)

    status_row = ttk.Frame(root, style='Workspace.TFrame', padding=(10, 4))
    status_row.pack(side='bottom', fill='x', before=frame)
    btn_output = ttk.Button(status_row, text=output_label(), command=lambda: open_settings(focus='output'),
                            style='Workspace.TButton')
    btn_output.pack(side='right')
    btn_cancel = ttk.Button(status_row, text='取消', command=close_main, style='Workspace.TButton')
    btn_cancel.pack(side='right', padx=6)
    export_review = ttk.Button(status_row, text='导出预览', command=show_export_preview,
                               state='disabled', style='Workspace.TButton')
    export_review.pack(side='right')
    export_status = tk.StringVar(root)
    ttk.Label(status_row, textvariable=export_status, style='Workspace.TLabel').pack(anchor='w')
    ttk.Label(status_row, textvariable=status_var, style='WorkspaceMuted.TLabel').pack(anchor='w')

    # 中央大图与对比视图
    # 视图切换（默认全部视图）+ 全屏按钮
    pv_view_var = tk.StringVar(root, value='全部视图')
    view_row = ttk.Frame(pv_panel, style='Workspace.TFrame')
    view_row.pack(fill='x', pady=(0, 6))
    ttk.Radiobutton(view_row, text="全部视图", variable=pv_view_var, value='全部视图',
                    command=lambda: set_view('all'), style='Workspace.TRadiobutton').pack(side='left', padx=(0, 12))
    ttk.Radiobutton(view_row, text="单个视图", variable=pv_view_var, value='单个视图',
                    command=lambda: set_view('single'), style='Workspace.TRadiobutton').pack(side='left')
    ttk.Radiobutton(view_row, text='原图对比', variable=pv_view_var, value='原图对比',
                    command=lambda: set_view('compare'), style='Workspace.TRadiobutton').pack(side='left', padx=6)
    zoom_status = tk.StringVar(root, value='适应窗口')
    actual_size_button = ttk.Button(view_row, text='1:1', command=lambda: change_zoom('native'), width=3,
                                    style='Workspace.TButton')
    actual_size_button.pack(side='left', padx=(4, 2))
    ToolTip(actual_size_button, '显示原尺寸。滚轮缩放，放大后拖动平移，双击切换适应窗口。')
    ttk.Button(view_row, text='适应', command=lambda: change_zoom('fit'), width=4,
               style='Workspace.TButton').pack(side='left')
    ttk.Label(view_row, textvariable=zoom_status, style='WorkspaceMuted.TLabel').pack(side='left', padx=5)
    actions_row = ttk.Frame(pv_panel, style='Workspace.TFrame')
    actions_row.pack(fill='x', pady=(0, 5))
    btn_quick_grade = ttk.Button(actions_row, text='快捷调色', command=lambda: dock.select(grade_page),
                                 style='Workspace.TButton')
    btn_quick_grade.pack(side='left', padx=4)
    btn_adjust = ttk.Button(actions_row, text="调整样式", command=adjust_style, style='Workspace.TButton')
    btn_adjust.pack(side='left', padx=(8, 0))
    ttk.Button(actions_row, text="⛶ 全屏", command=open_fullscreen, width=6, style='Workspace.TButton').pack(
        side='right')
    peek = ttk.Button(actions_row, text="按住看原图", style='Workspace.TButton')
    peek.pack(side='right', padx=(0, 5))

    def change_original(enabled):
        if enabled != pv_state.get('original', False):
            pv_state['original'] = enabled
            refresh_main_preview()

    peek.bind('<ButtonPress-1>', lambda _: change_original(True))
    peek.bind('<ButtonRelease-1>', lambda _: change_original(False))
    peek.bind('<Leave>', lambda _: change_original(False))

    pv_footer = ttk.Frame(pv_panel, style='Workspace.TFrame')
    pv_footer.pack(side='bottom', fill='x')
    pv_note = ttk.Label(pv_footer, textvariable=pv_note_var, style='Workspace.TLabel')
    pv_note.pack(anchor='w', pady=(6, 0))
    pv_compare_frame = ttk.Frame(pv_panel, style='Workspace.TFrame')
    pv_compare_frame.rowconfigure(1, weight=1)
    pv_compare_frame.columnconfigure((0, 1), weight=1, uniform='compare')
    pv_compare_before = theme.bind_colors(tk.Canvas(pv_compare_frame, width=160, height=160,
                                                     highlightthickness=0), background='canvas')
    pv_compare_after = theme.bind_colors(tk.Canvas(pv_compare_frame, width=160, height=160,
                                                    highlightthickness=0), background='canvas')
    before_surface, after_surface = [CanvasPreview(canvas, viewport, compare=True)
                                     for canvas in (pv_compare_before, pv_compare_after)]
    for col, (label, image) in enumerate((('原图', pv_compare_before), ('调整后', pv_compare_after))):
        ttk.Label(pv_compare_frame, text=label, style='Workspace.TLabel').grid(row=0, column=col, pady=(4, 8))
        image.grid(row=1, column=col, sticky='nsew', padx=4)

    # ---- 全部视图：网格（只排已勾选样式；画布高度自适应，屏幕放不下时才缩小）----
    # 实测固定占用：标题栏+头部+面板到网格顶 ≈259px，每行图注/边距 ≈43px，底部 ≈10px。
    # 行数按默认勾选数算（初始窗口不再为 7 格预留高度）
    # 初始窗口高度按默认勾选的预览样式数算（无水印(仅压缩)不预览）
    _init_checked = preview_styles([k for k, _, _ in styles if style_vars[k].get()])
    _rows0, _cols0 = grid_shape(len(_init_checked) or 1)
    full_h = 259 + _rows0 * (210 + 43)
    # 目标窗口高度 = 内容完整高度 与 屏幕可用高度 的较小值（小屏才压缩画布）
    target_h = max(620, min(root.winfo_screenheight() - 40, full_h))
    pv_grid_canvas_h = max(100, min(210, (target_h - 259) // _rows0 - 43))
    pv_grid_canvas_w = 320
    pv_grid_frame = theme.bind_colors(tk.Frame(pv_panel), background='panel')
    pv_grid_frame.pack()
    _cell_frames = {}                      # style -> 格子 Frame（建一次，重排复用）
    for key, label, desc in styles:
        _cell = ttk.Frame(pv_grid_frame, style='Workspace.TFrame')
        _cv = theme.bind_colors(tk.Canvas(_cell, width=pv_grid_canvas_w, height=pv_grid_canvas_h,
                                         highlightthickness=1, bd=0),
                                background='canvas', highlightbackground='border', highlightcolor='accent')
        _cv.pack()
        _cap = ttk.Label(_cell, text=label, anchor='center', style='Workspace.TLabel')
        _cap.pack(fill='x')
        pv_cells[key] = (_cv, _cap)
        pv_img_ids[key] = _cv.create_image(160, pv_grid_canvas_h // 2, image='')
        _cell_frames[key] = _cell
    # 未勾选任何样式时的空态提示（替代原来的 7 个常驻格子/未勾选占位）
    _grid_hint = ttk.Label(pv_grid_frame, style='WorkspaceMuted.TLabel', padding=(0, 30), wraplength=230)

    def _place_grid(rows, cols, shown):
        """把参与预览的样式摆到 rows×cols 网格；空列表显示提示文案。"""
        pv_state['grid_rows'], pv_state['grid_cols'] = rows, cols
        for f in _cell_frames.values():
            f.grid_remove()
        if not shown:
            raw = [k for k, _, _ in styles if style_vars[k].get()]
            _grid_hint.config(text=('「无水印(仅压缩)」不改变照片本体，没有可预览的效果' if raw
                                    else '在右侧「样式」勾选一款水印，即可预览和导出'))
            _grid_hint.grid(row=0, column=0, padx=6, pady=4)
            return
        _grid_hint.grid_remove()
        for i, k in enumerate(shown):
            _cell_frames[k].grid(row=i // cols, column=i % cols, padx=6, pady=4, sticky='n')

    def _relayout_grid():
        """全部视图只排参与预览的勾选样式；行列按照片比例×面板形状择优
        （图片显示面积最大），画布贴合照片形状。"""
        shown = _preview_checked()
        pv_state['shown'] = shown
        pw = pv_panel.winfo_width()
        ph = pv_panel.winfo_height() - photo_strip.reserved_height
        dims = (pw, ph) if pw >= 120 and ph >= 120 else (None, None)
        rows, cols = grid_shape_auto(len(shown), pv_state.get('photo_aspect'), *dims)
        _place_grid(rows, cols, shown)
        # 行列可能变了，画布尺寸要按新形状重算：清缓存让下一次 <Configure>
        # 照常重算。这里只重排几何、不排队渲染——原来顺带排队的 250ms 刷新
        # 会把调用方（勾选/换图）刚排的 150ms 渲染拦腰取消，等锁后全量重算，
        # 每次勾样式都跑两遍渲染还在屏上留半成品
        _fit_state['size'] = None
        _apply_preview_layout()

    # ---- 预览区自适应窗口尺寸（自由缩放 / 全屏通用）----
    # 预览区自适应：以预览面板的“实际”尺寸为准（自由缩放 / 全屏通用）
    _fit_state = {'size': None, 'job': None}

    def _apply_preview_layout():
        """按预览面板当前实际尺寸重排（纯几何，不排队任何重渲）。

        全部视图：重算行列摆格、按新形状定画布尺寸；单个视图：大图铺满。
        拆自 _fit_preview_to_window：拖拽缩放走 <Configure>（几何即时跟随
        + 停止 250ms 后重渲一次）；勾选/切视图/换图等显式路径只调这里，
        重渲由调用方自己 refresh_main_preview，同一动作不再排两次渲染。"""
        pw = pv_panel.winfo_width()
        ph = pv_panel.winfo_height() - photo_strip.reserved_height
        if pw <= 1 or ph <= 1:
            return
        if pv_state['view'] != 'all':
            return
        shown = pv_state.get('shown') or []
        # 按面板实际形状重算行列（窗口拉高拉宽会翻转方向），
        # 与 _relayout_grid 用同一个「面积最大」纯函数
        rows, cols = grid_shape_auto(len(shown), pv_state.get('photo_aspect'), pw, ph)
        if (rows, cols) != (pv_state.get('grid_rows'), pv_state.get('grid_cols')):
            _place_grid(rows, cols, shown)
        if not shown:
            # 空态提示已就位，没有格子可算尺寸（原来继续往下会 (ph-100)//0
            # 除零，被宽 except 吞成 [内容自适应失败] 每次重排/缩放刷一遍）
            return
        # 选形与摆放共用 grid_cell_box（口径含面板内边距、每列 padx 与画布
        # 高亮、每行图注/pady）：旧代码按 2 列写死格宽，3 列以上直接溢出面板
        box_w, box_h = grid_cell_box(rows, cols, pw, ph - actions_row.winfo_height())
        _set_grid_canvas_size(box_w, box_h)

    def _fit_preview_to_window(event=None):
        """<Configure>：面板尺寸变了才重排几何；停止缩放 250ms 后重渲一次"""
        try:
            pw = pv_panel.winfo_width()
            ph = pv_panel.winfo_height()
            # 只跳过未映射的假尺寸；窄窗口（面板可能 <300px）必须照常收缩，
            # 否则格子保持宽窗口的尺寸、横向溢出窗口边缘也永不修正
            if pw <= 1 or ph <= 1 or (pw, ph) == _fit_state['size']:
                return
            _fit_state['size'] = (pw, ph)
            _apply_preview_layout()
            if pv_state['view'] != 'all':
                return
            # 拖拽缩放期间 Configure 连续触发，重渲整组预览很重（大图 × 多样式）；
            # 画布尺寸实时跟随，重渲只取「停止缩放 250ms 后」的最终尺寸
            if _fit_state['job'] is not None:
                root.after_cancel(_fit_state['job'])
            _fit_state['job'] = root.after(250, lambda: (_fit_state.update(job=None),
                                                         refresh_main_preview()))
        except Exception as e:
            print(f"  [内容自适应失败] {e}")

    # 只绑面板：root 级绑定会因 bindtags 对每个子部件的 Configure 都触发一遍；
    # 面板 sticky='nsew' 随窗口缩放必然触发 Configure，已覆盖所有时序
    pv_panel.bind('<Configure>', _fit_preview_to_window)

    # ---- 单个视图：大图 + 样式下拉 ----
    pv_single_frame = theme.bind_colors(tk.Frame(pv_panel), background='panel')
    _single_top = ttk.Frame(pv_single_frame, style='Workspace.TFrame')
    _single_top.pack(fill='x', pady=(0, 6))
    ttk.Label(_single_top, text="样式", style='Workspace.TLabel').pack(side='left', padx=(0, 4))
    pv_single_name = tk.StringVar(root, value='')
    pv_single_cb = ttk.Combobox(_single_top, textvariable=pv_single_name,
                                state='readonly', width=12, style='Workspace.TCombobox')
    pv_single_cb.pack(side='left')
    pv_single_cb.bind(
        '<<ComboboxSelected>>',
        lambda e: (pv_state.update(single_style=_style_code_single.get(pv_single_name.get(), '')),
                   sync_appearance(), refresh_main_preview()),
    )
    watermark_hint = ttk.Label(_single_top, text='拖动水印 · 应用到同批', style='Workspace.TLabel')
    btn_reset_position = ttk.Button(_single_top, text='恢复右下', style='Workspace.TButton',
                                    command=lambda: _set_watermark_position(
                                        '' if pv_state['single_style'] == 'art' else 'bottom-right'))
    _style_code_single = {lbl: k for k, lbl, _ in styles}
    pv_single_cv = theme.bind_colors(tk.Canvas(pv_single_frame, width=420, height=260,
                                              highlightthickness=1, bd=0),
                                     background='canvas', highlightbackground='border', highlightcolor='accent')
    pv_single_cv.pack(fill='both', expand=True)
    single_surface = CanvasPreview(pv_single_cv, viewport)
    pv_single_img_id = single_surface.item
    pv_single_cv.bind('<ButtonPress-1>', _start_watermark_drag)
    pv_single_cv.bind('<B1-Motion>', _move_watermark_drag)
    pv_single_cv.bind('<ButtonRelease-1>', _finish_watermark_drag)
    pv_single_cv.bind('<Escape>', _cancel_watermark_drag)
    pv_single_cv.bind('<Control-z>', undo_watermark_position)
    for surface in (single_surface, before_surface, after_surface):
        canvas = surface.canvas
        canvas.bind('<MouseWheel>', lambda event, item=surface: change_zoom(None, item, event))
        canvas.bind('<Double-Button-1>', lambda event: change_zoom('toggle'))
        canvas.bind('<ButtonPress-1>', lambda event, item=surface: start_pan(item, event), add='+')
        canvas.bind('<B1-Motion>', lambda event, item=surface: move_pan(item, event), add='+')
        canvas.bind('<ButtonRelease-1>', lambda event, item=surface: end_pan(item, event), add='+')
        canvas.bind('<Configure>', lambda _: redraw_surfaces())
    dock.bind('<<NotebookTabChanged>>', lambda _: refresh_main_preview())

    # 初始化预览视图（只勾了一种样式 → 自动单个视图）并首次渲染
    _sync_single_style()
    pv_state['photo_aspect'] = image_aspect(pv_state['photo'])
    _relayout_grid()                  # 首排：只摆默认勾选的样式
    if len(_preview_checked()) == 1:
        _apply_view('single')
    update_export_preview()
    refresh_main_preview()

    # 窗口初始尺寸：内容自然大小（有下限），但高度不超过屏幕可用高度的 88%（小屏不超出）
    # 窗口可自由拖拽缩放（resizable），内容自适应由 <Configure> 统一处理；
    # 全屏（F11/⛶）与还原也都走同一条自适应链路
    root.update_idletasks()
    scr_w = root.winfo_screenwidth()
    scr_h = root.winfo_screenheight()
    w = min(max(root.winfo_reqwidth(), 1240), scr_w - 40)
    h = min(max(root.winfo_reqheight(), 760), int(scr_h * 0.88))
    # minsize 也不能超过屏幕可用大小，否则小屏/高缩放屏上窗口会被强制放大、
    # 位置仍按较小尺寸居中 → 底部控件出屏且无法缩回
    ui_common.place_window(root, size=(w, h), min_size=(1000, 600))

    try:
        root.mainloop()
    finally:
        if burst_session is not None:
            burst_session.close()
    return result['paths'] or [], result['style'], result['brand']


def render_cli_preview(
    input_path,
    style: str,
    custom_text: str,
    logo_path: str = '',
    **kwargs,
):
    """
    命令行 --preview 模式：渲染单张照片的水印效果，返回 PIL 图像（不保存文件）

    读图/EXIF/旋转与批处理流程保持一致；渲染统一委托 apply_single_style，
    保证预览效果与实际输出完全一致（此前手写 elif 分派漏掉 art/wordmark、
    transparent 文字组装也和批处理不同，曾导致「预览看到的效果 ≠ 落盘效果」）。
    """
    # 读取图片（与 process_single_image / render_preview 一致：非 RGB 一律规范，
    # 否则 LA/I;16 等模式会让部分样式抛 wrong-mode）
    raw_input = is_raw(input_path)
    if raw_input:
        image = _render_raw(input_path, COMPRESS_MAX_EDGE)
    else:
        with Image.open(input_path) as opened:
            image = flatten_to_rgb(opened)
            image.load()

    # EXIF + 自动旋转
    exif_data = read_exif(str(input_path))
    orientation = exif_data.get('orientation', 1)
    if not raw_input and orientation != 1:
        image = auto_rotate_image(image, orientation)

    if not raw_input:
        image = _apply_grade(image)
    return apply_single_style(image, style, exif_data, custom_text,
                              logo_path=logo_path, **kwargs)


def split_selected_paths(paths) -> tuple:
    """
    把一批选择的路径分流为 (文件列表, 文件夹列表)，各自排序。
    不存在的路径两边都不进。GUI 多选可能混合「文件夹+照片」，
    全按图片处理会逐个 IsADirectoryError 失败。
    """
    existing = [Path(p) for p in paths if p]
    files = sorted([p for p in existing if p.is_file()])
    dirs = sorted([p for p in existing if p.is_dir()])
    return files, dirs


def notify(title: str, message: str, is_error: bool = False):
    """
    完成/错误提示：控制台隐藏时用弹窗，否则打印到控制台

    Args:
        title: 弹窗标题
        message: 提示内容
        is_error: 是否为错误提示
    """
    if CONSOLE_HIDDEN:
        try:
            import tkinter as tk
            from tkinter import messagebox
            tip = tk.Tk()
            tip.withdraw()
            tip.attributes('-topmost', True)
            if is_error:
                messagebox.showerror(title, message, parent=tip)
            else:
                messagebox.showinfo(title, message, parent=tip)
            tip.destroy()
        except Exception:
            pass
    else:
        print(message)


def process_multiple_files(
    file_list: list,
    style: str = 'strip',
    custom_text: str = '',
    **kwargs,
) -> Tuple[int, int, float]:
    """
    处理多张图片，输出到各自所在目录（与照片放一起，自动命名）

    Args:
        file_list: 图片文件路径列表
        style: 边框样式
        custom_text: 自定义文字
        **kwargs: 其他参数

    Returns:
        (成功数量, 总数量, 用时秒数)
    """
    files = sorted(Path(p) for p in file_list)
    success_count = 0
    start_time = datetime.now()

    first_style = style.split(',')[0].strip() if style else 'strip'
    kwargs.setdefault('directory_stems', {})

    for i, img_file in enumerate(files, 1):
        print(f"[{i}/{len(files)}] 处理: {img_file.name}")
        output_name = OUTPUT_FILENAME_FORMAT.format(name=developed_stem(img_file), style=first_style)
        output_file = img_file.parent / f"{output_name}{developed_suffix(img_file)}"

        status = process_single_image(str(img_file), str(output_file), style, custom_text, **kwargs)
        if status == 'ok':
            success_count += 1
        elif status == 'failed':
            print(f"  -> 处理失败")

    elapsed_time = (datetime.now() - start_time).total_seconds()
    return success_count, len(files), elapsed_time


def _process_photo_paths(input_path, multi_files, multi_dirs, style, custom_text,
                         output, kwargs, *, gui_mode=False):
    """处理一批路径，返回状态文字及命令行是否应正常退出。"""
    if not input_path and not multi_files and not multi_dirs:
        # 选中的路径可能已全部失效（如选择后被删除/移动）：
        # split_selected_paths 会把不存在的路径静默丢弃，这里兜底避免
        # 落到 input_path.is_file() 上抛 AttributeError 崩溃
        message = "所选路径均无效（可能已被删除或移动）"
        if not gui_mode:
            notify("错误", message, is_error=True)
        return message, False
    summary = OutputSummary()
    kwargs = dict(kwargs, output_summary=summary, directory_stems={})
    if multi_files or multi_dirs:
        # 多文件/多文件夹处理（图形界面多选或拖拽传入）
        total_photos = 0
        start_time = datetime.now()

        if multi_files:
            print(f"批量处理 {len(multi_files)} 张照片（输出到照片所在目录）")
            print("-" * 50)
            _, count, _ = process_multiple_files(multi_files, style, custom_text, **kwargs)
            total_photos += count

        for d in (multi_dirs or []):
            print(f"批量处理文件夹: {d}")
            print(f"输出目录: {d / 'watermark_output'}")
            print("-" * 50)
            _, count, _ = batch_process(
                str(d), str(d / 'watermark_output'), style, custom_text, **kwargs
            )
            total_photos += count

        elapsed_time = (datetime.now() - start_time).total_seconds()
        print("-" * 50)
        message = summary.message() if total_photos else "文件夹中没有支持的照片"
        print(message)
        print(f"[用时]  用时: {elapsed_time:.1f} 秒")

        # 控制台隐藏时自动打开所在文件夹，方便查看结果
        if summary.generated and CONSOLE_HIDDEN and AUTO_OPEN_OUTPUT and sys.platform == 'win32':
            first_dir = Path(multi_files[0]).parent if multi_files else multi_dirs[0]
            os.startfile(os.path.abspath(str(first_dir)))
        # 控制台隐藏时提示结果（有失败时）
        if not gui_mode and CONSOLE_HIDDEN and summary.failed:
            notify("完成", message)
        return message, True

    elif input_path.is_file():
        # 单张图片处理
        # 智能样式：仅当未显式选择样式时按方向自动选择（显式选择/多选尊重用户）
        if SMART_STYLE == 'auto' and len(style.split(',')) == 1 and not kwargs.get('explicit_style'):
            style = get_smart_style(str(input_path))
            print(f"  智能样式: {style}（根据照片方向）")
        if output:
            output_path = output
        else:
            # 使用配置的命名格式
            output_name = OUTPUT_FILENAME_FORMAT.format(
                name=developed_stem(input_path),
                style=style,
            )
            output_path = str(input_path.parent / f"{output_name}{developed_suffix(input_path)}")

        print(f"处理图片: {input_path.name}")
        status = process_single_image(
            str(input_path), output_path, style, custom_text, **kwargs
        )
        message = summary.message()
        if status == 'failed':
            message += f"（{input_path.name}）"
            if not gui_mode:
                notify("处理失败", message, is_error=True)
        print(message)
        # 控制台隐藏时自动打开所在文件夹，方便查看结果
        if summary.generated and CONSOLE_HIDDEN and AUTO_OPEN_OUTPUT and sys.platform == 'win32':
            os.startfile(os.path.abspath(str(Path(output_path).parent)))
        return message, status != 'failed'

    elif input_path.is_dir():
        # 批量处理
        if output:
            output_dir = output
        else:
            output_dir = str(input_path / "watermark_output")

        print(f"批量处理文件夹: {input_path}")
        print(f"输出目录: {output_dir}")
        print("-" * 50)

        _, total, elapsed_time = batch_process(
            str(input_path), output_dir, style, custom_text, **kwargs
        )

        print("-" * 50)
        message = summary.message() if total else "文件夹中没有支持的照片"
        print(message)
        print(f"[用时]  用时: {elapsed_time:.1f} 秒")
        print(f"[目录] 输出目录: {output_dir}")

        # 自动打开输出目录（Windows）
        if summary.generated and AUTO_OPEN_OUTPUT and sys.platform == 'win32':
            os.startfile(os.path.abspath(output_dir))
        # 控制台隐藏时提示结果（有失败时）
        if not gui_mode and CONSOLE_HIDDEN and summary.failed:
            notify("完成", message)
        return message, True

    message = f"无效的输入路径 - {input_path}"
    if not gui_mode:
        notify("错误", message, is_error=True)
    return message, False


def main():
    global TRANSPARENT_POSITION
    # exe 旁边没有配置文件时自动生成（单独发 exe 也能保存设置）
    ensure_external_configs()

    # 显示项目信息
    print("=" * 50)
    print("  Photo Watermark - 相机照片水印边框生成器")
    print(f"  版本: {VERSION}")
    print(f"  项目: {PROJECT_URL}")
    print("=" * 50)
    print()

    # 显示配置状态提示
    tips = []
    if not DEFAULT_INPUT:
        tips.append("默认输入路径未设置，将弹出窗口选择照片")
    if not DEFAULT_OUTPUT:
        tips.append("默认输出路径未设置，将自动保存（照片旁/watermark_output）")
    if not DEFAULT_LOGO:
        tips.append("DEFAULT_LOGO 未设置，将根据品牌自动匹配")
    if DEFAULT_TEXT:
        tips.append(f"自定义文字: {DEFAULT_TEXT}")

    if tips:
        print("[提示] 提示（可在 水印设置.ini 中修改）:")
        for tip in tips:
            print(f"   - {tip}")
        print()

    parser = argparse.ArgumentParser(
        description='相机照片水印边框生成器',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 白底黑字条形边框样式
  python photo_watermark.py input.jpg --style strip --text "©摄影师"

  # 半透明水印
  python photo_watermark.py input.jpg --style transparent --position bottom-right

  # 纯色边框样式
  python photo_watermark.py input.jpg --style border --border-color black --text "©摄影师"

  # 批量处理
  python photo_watermark.py ./photos/ --style strip --text "©摄影师" --output ./output/
        """,
    )

    def _int_range(lo, hi, name):
        """argparse 数值参数范围校验：非法输入给可读的中文提示，
        而不是把超范围值传给 PIL 后在处理阶段报一长串错误"""
        def _check(value):
            try:
                iv = int(value)
            except ValueError:
                raise argparse.ArgumentTypeError(f'{name} 需要是整数，收到: {value!r}')
            if not lo <= iv <= hi:
                raise argparse.ArgumentTypeError(f'{name} 需在 {lo}-{hi} 之间，收到: {iv}')
            return iv
        return _check

    parser.add_argument(
        'input',
        nargs='*',
        default=None,
        help='输入图片路径或文件夹路径（可多个，支持直接把照片/文件夹拖到exe上；留空则弹出窗口选择）',
    )
    parser.add_argument(
        '-o', '--output',
        default=DEFAULT_OUTPUT if DEFAULT_OUTPUT else None,
        help='输出路径（留空则自动处理：照片输出到所在目录，文件夹输出到其下watermark_output）',
    )
    parser.add_argument(
        '-s', '--style',
        default=argparse.SUPPRESS,
        help='水印样式，可用逗号分隔多选：' + '、'.join(f'{key}（{label}）' for key, label, _ in STYLE_OPTIONS),
    )
    parser.add_argument(
        '-t', '--text',
        default=None,
        help='自定义水印文字（如摄影师名字），默认读取config.py的DEFAULT_TEXT',
    )
    parser.add_argument(
        '-p', '--position',
        choices=['top-left', 'top-right', 'bottom-left', 'bottom-right'],
        default=None,
        help='半透明水印或时间印的位置',
    )
    parser.add_argument(
        '--border-color',
        default=None,
        help='边框颜色（black/white/gray或RGB格式如255,255,255），默认使用config.py配置',
    )
    parser.add_argument(
        '--text-color',
        default=None,
        help='文字颜色，默认使用config.py配置',
    )
    parser.add_argument(
        '--opacity',
        type=_int_range(0, 255, '--opacity 透明度'),
        default=None,
        help='半透明水印的透明度（0-255）',
    )
    parser.add_argument(
        '--quality',
        type=_int_range(1, 100, '--quality JPEG质量'),
        default=None,
        help='JPEG输出质量（1-100）',
    )
    parser.add_argument(
        '--logo',
        default=DEFAULT_LOGO,
        help='Logo图片路径（留空则根据品牌自动匹配）',
    )
    parser.add_argument(
        '--preview',
        action='store_true',
        help='预览模式：显示效果但不保存文件',
    )
    parser.add_argument(
        '--grade',
        default=None,
        metavar='模板名',
        help='调色模板（如 标准/清新/电影冷调/复古暖调/高反差黑白，或自定义模板名；原图=不调色）',
    )
    parser.add_argument(
        '--grade-strength',
        type=int,
        default=None,
        metavar='0-100',
        help='调色强度（0-100，默认读配置）',
    )

    args = parser.parse_args()

    # 调色模板：命令行优先，其次 ini（原图/未知名 → 不调色）
    if args.grade is not None or args.grade_strength is not None:
        global GRADE_TEMPLATE, GRADE_STRENGTH
        if args.grade is not None:
            GRADE_TEMPLATE = args.grade
            if (args.grade != color_grade.OFF_TEMPLATE
                    and args.grade not in GRADE_TEMPLATES):
                # _apply_grade 对未知名静默跳过：不提示的话用户以为调色已生效
                names = '、'.join(color_grade.template_names(GRADE_TEMPLATES))
                print(f"[警告] 未找到调色模板「{args.grade}」，本次不调色")
                print(f"   可用模板: {names}")
        if args.grade_strength is not None:
            GRADE_STRENGTH = max(0, min(100, int(args.grade_strength)))
        print(f"  调色模板: {GRADE_TEMPLATE}（强度 {GRADE_STRENGTH}）")

    # 是否显式指定了样式（未指定且拖入多个文件时，弹出样式选择窗口）
    style_explicit = hasattr(args, 'style')
    if not style_explicit:
        args.style = DEFAULT_STYLE
    # ===== 解析输入路径（支持多个，可把照片/文件夹拖到exe上） =====
    input_path = None
    multi_files = None
    multi_dirs = None
    gui_mode = False  # 命令行预览也可通过窗口选图

    raw_inputs = args.input
    if isinstance(raw_inputs, str):
        raw_inputs = [raw_inputs]
    inputs = [p for p in (raw_inputs or []) if p]
    if not inputs and DEFAULT_INPUT:
        inputs = [DEFAULT_INPUT]

    if inputs:
        paths = [Path(p) for p in inputs]
        for m in [p for p in paths if not p.exists()]:
            print(f"路径不存在: {m}")
        existing = [p for p in paths if p.exists()]
        if existing:
            multi_files, multi_dirs = split_selected_paths(existing)

    # 命令行和图形界面共享输出选项。
    border_color = parse_color(args.border_color) if args.border_color else None
    text_color = parse_color(args.text_color) if args.text_color else None
    kwargs = {
        'border_color': border_color,
        'text_color': text_color,
        'logo_path': args.logo,
    }
    for option in ('position', 'opacity', 'quality'):
        if (value := getattr(args, option)) is not None:
            kwargs[option] = value

    # 无有效输入 → 弹出图形界面选择照片/文件夹
    gui_brand = ''  # GUI中选择的强制品牌Logo（本次处理生效）
    drag_brand = ''  # 拖拽弹窗中选择的强制品牌Logo
    if not input_path and not multi_files and not multi_dirs and not args.preview:
        if args.position is not None:
            TRANSPARENT_POSITION = parse_position(args.position)

        def process_selection(plan, brand, edits):
            summary = OutputSummary()
            options = dict(kwargs, logo_path=brand or args.logo, explicit_style=True, photo_edits=edits,
                           output_summary=summary, directory_stems={})
            options.pop('position', None)  # 图形界面预览与导出共用最新位置
            if args.text is not None:
                for edit in edits.values():
                    edit['text'] = args.text
            for entry in plan:
                edit = edits[photo_edit_key(entry.source)]
                photo_options = dict(options, logo_path=edit.get('brand', brand) or args.logo)
                process_single_image(str(entry.source), str(entry.output), entry.style, edit['text'], **photo_options)
            if summary.generated and CONSOLE_HIDDEN and AUTO_OPEN_OUTPUT and sys.platform == 'win32':
                for folder in dict.fromkeys(folder for entry in plan for folder in entry.destinations):
                    if folder.is_dir():
                        os.startfile(str(folder))
                        break
            return summary.message()

        try:
            select_paths_gui(on_export=process_selection, output=args.output)
        except ImportError:
            print("错误: 未指定输入路径，请通过命令行参数或在 水印设置.ini 中设置「默认输入路径」")
            sys.exit(1)
        return

    if args.text is None:
        args.text = DEFAULT_TEXT

    if not input_path and not multi_files and not multi_dirs:
        try:
            selected, selected_style, gui_brand = select_paths_gui()
        except ImportError:
            print("错误: 未指定输入路径，请通过命令行参数或在 水印设置.ini 中设置「默认输入路径」")
            sys.exit(1)

        if not selected:
            print("未选择任何内容，程序退出")
            sys.exit(0)

        gui_mode = True

        # 弹窗中选择的样式覆盖默认样式
        if selected_style:
            args.style = selected_style
            print(f"已选择样式: {args.style}")

        if len(selected) == 1:
            # 单选也要区分文件/文件夹：文件夹走批量流程
            input_path = Path(selected[0])
            print(f"已选择: {input_path}")
        else:
            # 多选可能混合文件夹与照片，必须分流，否则文件夹按图片处理逐个报错
            multi_files, multi_dirs = split_selected_paths(selected)
            n = len(multi_files) + len(multi_dirs)
            print(f"已选择 {n} 个路径（{len(multi_files)} 张照片 / {len(multi_dirs)} 个文件夹）")

    # 拖拽/命令行传入多个路径且未显式指定样式 → 弹出样式选择窗口（跳过选图）
    total_inputs = (len(multi_files) if multi_files else 0) + (len(multi_dirs) if multi_dirs else 0)
    if total_inputs > 1 and not style_explicit and not gui_mode:
        print(f"收到 {total_inputs} 个路径，请选择水印样式...")
        try:
            style_choice, drag_brand = choose_style_gui(args.style)
        except ImportError:
            style_choice = ''
            drag_brand = ''
        if style_choice:
            args.style = style_choice
            style_explicit = True  # 拖拽弹窗里选过样式 → 视为显式选择
            print(f"已选择样式: {args.style}")
        else:
            print("已取消，退出")
            sys.exit(0)

    # 验证样式参数
    valid_styles = [key for key, _, _ in STYLE_OPTIONS]
    for s in args.style.split(','):
        if s.strip() not in valid_styles:
            print(f"错误: 未知样式 '{s.strip()}'，支持的样式: {', '.join(valid_styles)}")
            sys.exit(1)

    # 显式选择了样式（GUI勾选 / 拖拽弹窗 / 命令行 --style）→ 智能样式不覆盖
    kwargs['explicit_style'] = bool(style_explicit or gui_mode or drag_brand or gui_brand)
    # GUI/拖拽弹窗中强制指定的品牌Logo（本次处理覆盖自动识别）
    if gui_brand or drag_brand:
        kwargs['logo_path'] = gui_brand or drag_brand
        print(f"强制品牌Logo: {kwargs['logo_path']}")

    # 显示当前使用的配置
    print(f"[配置] 当前配置:")
    print(f"   样式: {args.style}")
    if multi_files or multi_dirs:
        n = (len(multi_files) if multi_files else 0) + (len(multi_dirs) if multi_dirs else 0)
        if gui_mode:
            print(f"   输入: {n} 个路径（图形界面选择）")
        else:
            print(f"   输入: {n} 个路径（拖拽/命令行传入）")
    else:
        print(f"   输入: {input_path}")
    if args.text:
        print(f"   自定义文字: {args.text}")
    if args.preview:
        print(f"   模式: 预览（不保存）")
    print()

    # 预览模式：只处理一张图片并显示
    # 命令行/拖拽传入的路径在上方只写入 multi_files/multi_dirs（input_path 为 None），
    # 这里把「恰好一个文件」的情况归一到 input_path，让 --preview 对 CLI 输入同样生效
    if (args.preview and input_path is None
            and multi_files and len(multi_files) == 1 and not multi_dirs):
        input_path = multi_files[0]
        multi_files = None

    if args.preview and not (input_path and input_path.is_file()):
        # 明确报错而不是继续批量落盘：预览模式的承诺就是「不保存文件」
        notify("预览失败", "预览模式仅支持单张照片，请只传入/选择一张图片后重试",
               is_error=True)
        sys.exit(1)

    if args.preview:
        print("预览模式：显示效果但不保存")

        # 多样式组合（如 GUI 勾选多种 / --style "strip,border"）只渲染第一种
        style = args.style.split(',')[0].strip()
        if style != args.style:
            print(f"  [预览] 预览仅渲染第一种样式: {style}")

        # 智能样式选择
        if SMART_STYLE == 'auto':
            style = get_smart_style(str(input_path))
            print(f"  智能样式: {style}（根据照片方向）")

        # 统一渲染入口：委托 apply_single_style，预览与实际输出保证一致；
        # 只传 CLI 真正支持的参数，其余用各样式全局配置默认值
        result = render_cli_preview(
            input_path, style, args.text,
            logo_path=args.logo,
            position=args.position if args.position is not None else (STAMP_POSITION if style == 'stamp' else TRANSPARENT_POSITION),
            border_color=border_color,
            text_color=text_color,
            opacity=TRANSPARENT_OPACITY if args.opacity is None else args.opacity,
        )

        # 显示预览
        if result is None:
            notify("预览失败", f"无法预览: {input_path.name}", is_error=True)
            sys.exit(1)
        result.show()
        print("预览窗口已打开，关闭后程序继续")
        sys.exit(0)

    _, success = _process_photo_paths(
        input_path, multi_files, multi_dirs, args.style, args.text, args.output, kwargs,
    )
    if not success:
        sys.exit(1)

    # exe命令行模式：等待用户确认（隐藏控制台时用弹窗提示完成）
    if getattr(sys, 'frozen', False) and not gui_mode:
        if CONSOLE_HIDDEN:
            notify("完成", "处理完成！")
        else:
            print()
            print("=" * 50)
            print("处理完成！")
            print("=" * 50)
            try:
                input("按回车键关闭...")
            except (EOFError, OSError):
                # stdin 不可用（管道/无控制台启动）时跳过等待，避免裸 traceback
                pass


if __name__ == '__main__':
    main()
