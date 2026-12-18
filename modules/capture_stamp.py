"""照片拍摄时间校验与七段数字时间印，沿用安卓 CaptureStamp 和 StampDigits。"""
import re
from datetime import datetime

from PIL import Image, ImageDraw, ImageFilter

import signature_fonts


INKS = {'琥珀橙': '#ffa647', '暖金色': '#f8d489', '白色': '#ffffff', '黑色': '#141414'}
DIGITS = (0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f)
BARS = ((.09, .05, .47, .05), (.52, .11, .52, .44), (.52, .56, .52, .89),
        (.09, .95, .47, .95), (.04, .56, .04, .89), (.04, .11, .04, .44), (.09, .50, .47, .50))


def normalize(value):
    """只接受真实日历日期，日期中没有时分就不补零。"""
    value = ' '.join(str(value or '').split())
    if not re.fullmatch(r'[0-9]{4}[-:/][0-9]{2}[-:/][0-9]{2}( [0-9]{2}:[0-9]{2}(:[0-9]{2})?)?', value):
        return ''
    value = value[:10].replace(':', '-').replace('/', '-') + value[10:]
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return ''
    return value[:16]


def capture_time(exif):
    # read_exif 的 datetime 可能是文件创建时间，显式空值也必须优先。
    if 'captured' in exif:
        return normalize(exif['captured'])
    return normalize(exif.get('datetime') or exif.get('capture_date'))


def display(captured, date_only):
    return "'" + captured[2:10 if date_only else 16].replace('-', ' ') if captured else ''


def _digits(text, size):
    """只在数字占用的小区域做超采样，七段灯的线端为圆头。"""
    advances = [(.45 if c == ' ' else .24 if c in "':" else .72) for c in text]
    width = max(1, round((sum(advances) - .16) * size))
    scale = size * 3
    mask = Image.new('L', (width * 3, scale))
    draw = ImageDraw.Draw(mask)
    stroke = max(1, round(scale * .081))

    def dot(cx, cy, radius):
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=255)

    x = 0
    for c, advance in zip(text, advances):
        if c == ':':
            for y in (.28, .72):
                dot(x + .04 * scale, y * scale, .055 * scale)
        if c == "'":
            bars = ((.08, .04, .04, .24),)
        elif c.isdigit():
            bars = [bar for i, bar in enumerate(BARS) if DIGITS[int(c)] & (1 << i)]
        else:
            bars = ()
        for x1, y1, x2, y2 in bars:
            a, b = (x + x1 * scale, y1 * scale), (x + x2 * scale, y2 * scale)
            draw.line((a, b), fill=255, width=stroke)
            dot(*a, stroke / 2)
            dot(*b, stroke / 2)
        x += advance * scale
    return mask.resize((width, size), Image.Resampling.LANCZOS)


def render_stamp(image, exif, signature, *, position, date_only, scale, ink, signature_runs, layers=None):
    """整块移动日期和签名。原片无有效日期时，不印推测的时间。"""
    text = display(capture_time(exif), date_only)
    short = min(image.size)
    size = max(1, round(short * .039 * max(50, min(200, scale)) / 100))
    digits = _digits(text, size) if text else None
    signature = ' '.join((signature or '').split())
    if not text and not signature:
        return image
    # 先按可用宽度调整字号，避免长签名分配超宽蒙版。
    font_size = max(1, round(size * .73))
    runs = signature_runs(signature, font_size) if signature else []
    x0, y0, x1, y1 = signature_fonts.measure_runs(runs)
    max_width = max(1, round(image.width * .86))
    if x1 - x0 > max_width:
        runs = signature_runs(signature, max(1, int(font_size * max_width / (x1 - x0))))
        x0, y0, x1, y1 = signature_fonts.measure_runs(runs)
    label = None
    if x1 > x0 and y1 > y0:
        label = Image.new('L', (x1 - x0, y1 - y0))
        signature_fonts.draw_runs(ImageDraw.Draw(label), (-x0, -y0), runs, 255)
        label.thumbnail((max_width, size), Image.Resampling.LANCZOS)
    if not digits and not label:
        return image
    gap = round(size * .22) if digits and label else 0
    width = max(digits.width if digits else 0, label.width if label else 0)
    height = (size if digits else 0) + gap + (label.height if label else 0)
    pad = max(1, round(size * .4))
    mask = Image.new('L', (width + 2 * pad, height + 2 * pad))
    px, py = position
    if digits:
        mask.paste(digits, (pad + round((width - digits.width) * px), pad))
    if label:
        mask.paste(label, (pad + round((width - label.width) * px), pad + height - label.height))
    glow = mask.filter(ImageFilter.GaussianBlur(size * .14))
    patch = Image.new('RGBA', mask.size, '#9c3400' if ink != '黑色' else '#ffffff')
    patch.putalpha(glow)
    patch.paste(INKS.get(ink, INKS['琥珀橙']), (0, 0, *mask.size), mask)
    margin = round(short * .05)
    dx, dy = max(0, image.width - width - 2 * margin), max(0, image.height - height - 2 * margin)
    x, y = margin + round(dx * px), margin + round(dy * py)
    result = image.copy()
    result.paste(patch, (x - pad, y - pad), patch)
    if layers is not None:
        overlay = Image.new('RGBA', image.size)
        overlay.paste(patch, (x - pad, y - pad))
        layers.update(base=image, overlay=overlay, size=image.size, bounds=(x, y, x + width, y + height),
                      travel=(margin, margin, dx, dy))
    return result
