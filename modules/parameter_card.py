"""取色和徕卡参数卡的版式渲染。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import signature_fonts


def _load_logo(paths):
    for path in paths:
        if not path:
            continue
        try:
            with Image.open(path) as opened:
                mark = opened.convert('RGBA')
            if mark.getbbox():
                return mark, path
        except OSError:
            continue
    return None, None


def _model_beside_logo(camera, brand, logo_path):
    # 只有确实绘制同品牌的字标，才省略机身名开头完整的品牌词。
    logo_brand = Path(logo_path).stem.casefold().removesuffix('_logo')
    folded_brand = brand.casefold()
    if not brand or (logo_brand != folded_brand and (logo_brand, folded_brand) != ('fuji', 'fujifilm')):
        return camera
    size = len(brand)
    if camera[:size].casefold() == folded_brand and (
            len(camera) == size or camera[size:size + 1].isspace()):
        return camera[size:].strip()
    return camera


def exposure_values(exif_data):
    """参数卡与相框共用的焦距、光圈、快门和感光度，缺项不占位。"""
    focal, aperture, shutter, iso = (
        (exif_data.get(key) or '').strip() for key in ('focal_length', 'aperture', 'shutter', 'iso')
    )
    if aperture.startswith('F'):
        aperture = 'f/' + aperture[1:].lstrip('/')
    if shutter and not shutter.endswith('s'):
        shutter += 's'
    if iso.startswith('ISO'):
        iso = 'ISO ' + iso[3:].lstrip()
    return [value for value in (focal, aperture, shutter, iso) if value]


def render_parameter_card(image, exif_data, signature, *, leica, options, logo_paths,
                          brand, get_font, leica_font, signature_font=None):
    """从照片下缘取色，用独立胶囊显示实际读取到的参数。

    signature_font(reference_font) 按参考字体的字号返回签名字体和兜底字体
    (font, fallback)；返回 (None, None) 或不传时签名沿用 get_font。"""
    fields = options.fields
    mark, mark_path = _load_logo(logo_paths) if 'logo' in fields else (None, None)
    camera = options.camera(exif_data)
    if mark is not None and not leica:
        camera = _model_beside_logo(camera, brand, mark_path)
    signature = ' '.join((signature or '').split()) if 'signature' in fields else ''
    details = '  ·  '.join(value for key, value in
                           (('lens', exif_data.get('lens')), ('date', exif_data.get('capture_date')))
                           if key in fields and value)
    badges = exposure_values(exif_data) if 'parameters' in fields else []
    use_logo = mark is not None
    if not (use_logo or camera or signature or badges or details):
        return image

    width, height = image.size
    short = min(width, height)
    has_heading = bool(use_logo or camera or signature)
    row_count = sum((has_heading, bool(details), bool(badges)))
    footer = max(1, round(short * (.19 if row_count == 3 else .145)))
    if options.theme == 'dark':
        paper, tint = (24, 26, 31), (49, 52, 59)
    elif leica or options.theme == 'light':
        paper, tint = (252, 250, 249), (246, 231, 230)
    else:
        source = image.resize((1, 1), Image.Resampling.BOX, box=(0, height * .72, width, height)).getpixel((0, 0))
        paper = tuple(round(255 * .92 + channel * .08) for channel in source)
        tint = tuple(round(255 * .80 + channel * .20) for channel in source)
    ink = (248, 245, 241) if options.theme == 'dark' else (32, 30, 37)
    result = Image.new('RGB', (width, height + footer), paper)
    result.paste(image, (0, 0))
    draw = ImageDraw.Draw(result)
    inset = short * .04
    inner = width - 2 * inset

    def draw_label(text, x, y, max_width, size, bold, anchor, *, parameter=False, is_signature=False):
        if not text or max_width <= 0:
            return
        font_size = max(1, round(size))
        font = get_font(font_size, bold)
        fallback = None
        if is_signature and signature_font is not None:
            # 参考字体决定签名字号，也是缺字时的兜底
            font, fallback = signature_font(font)
            if font is None:
                font = get_font(font_size, bold)
        if leica and parameter:
            try:
                font = ImageFont.truetype(str(leica_font), font_size)
            except OSError:
                pass
        # 混排签名（签名字体缺的字落到 fallback）按墨迹并集量宽，其余按整段推进宽度
        def length(value):
            if fallback is None:
                return font.getlength(value)
            return signature_fonts.measure_text_with_fallback(value, font, fallback)
        measured = length(text)
        if measured > max_width:
            font_size = max(1, round(size * max(.74, max_width / measured)))
            font = font.font_variant(size=font_size) if isinstance(font, ImageFont.FreeTypeFont) else get_font(font_size, bold)
            if fallback is not None:
                fallback = fallback.font_variant(size=font_size)   # 兜底字体跟着缩小
            if length(text) > max_width:
                left, right = 0, len(text)
                while left < right:
                    middle = (left + right + 1) // 2
                    if length(text[:middle] + '…') <= max_width:
                        left = middle
                    else:
                        right = middle - 1
                text = text[:left] + '…' if left else ''
        if fallback is None:
            draw.text((x, y), text, font=font, fill=ink, anchor=anchor)
        else:
            signature_fonts.draw_text_with_fallback(draw, (x, y), text, font, fallback, ink, anchor)

    positions = iter({1: (.5,), 2: (.29, .71), 3: (.21, .50, .78)}[row_count])
    if has_heading:
        y = height + footer * next(positions)
        start = inset
        if use_logo:
            edge = max(1, round(footer * (.31 if row_count == 3 else .44 if row_count == 2 else .66)))
            mark.thumbnail((edge * 2, edge), Image.Resampling.LANCZOS)
            result.paste(mark, (round(start), round(y - mark.height / 2)), mark)
            start += mark.width + footer * .15
        room = width - inset - start
        draw_label(camera, start, y, room * .56 if signature else room, footer * .23, True, 'lm')
        draw_label(signature, width - inset, y, room * .40 if camera else room, footer * .20, False, 'rm',
                   is_signature=True)
    if details:
        draw_label(details, inset, height + footer * next(positions), inner, footer * .185, False, 'lm')
    if badges:
        gap = inset * .46
        cell = (inner - gap * (len(badges) - 1)) / len(badges)
        y = height + footer * next(positions)
        radius = footer * (.12 if row_count == 3 else .15)
        for index, value in enumerate(badges):
            x = inset + index * (cell + gap)
            draw.rounded_rectangle((x, y - radius, x + cell, y + radius), radius=radius, fill=tint)
            draw_label(value, x + cell / 2, y, cell * .88, footer * .185, False, 'mm', parameter=True)
    return result
