"""与安卓版共用版式的相框。尺寸相对调色后照片的短边。"""
import re
from dataclasses import dataclass

from PIL import Image, ImageDraw

import signature_fonts
from capture_stamp import capture_time
from parameter_card import exposure_values


@dataclass(frozen=True)
class Frame:
    label: str
    description: str
    side: float
    bottom: float
    paper: str
    ink: str


FRAMES = {
    'film': Frame('胶片', '深色齿孔边框，暖色字分列机型和参数', .07, .12, '#171512', '#ffba61'),
    'palette': Frame('取色条', '从调色后的照片提取五种颜色，按明暗排在底栏右侧', .03, .11, '#ffffff', '#101010'),
    'instant': Frame('拍立得', '暖白宽底，斜体机型与签名居中排列', .06, .19, '#fff6e5', '#101010'),
    'sidebar': Frame('侧题签', '右侧竖排机型、参数与签名，朱红圆点起笔', .03, .12, '#f5f1e8', '#101010'),
    'calendar': Frame('日历卡', '拍摄日期与机型分栏，缺少日期时收起日期栏', .03, .18, '#fbf8f2', '#101010'),
    'cinema': Frame('银幕', '上下黑边，金色细线与居中字幕', 0, .11, '#101114', '#ffffff'),
}


def load_frame_sizes(config):
    """分别读取各款边距，旧配置和异常数值回退到安卓默认比例。"""
    def ratio(section, key, default):
        try:
            value = config.getfloat(section, key, fallback=default)
            return value if (0 if default == 0 else .001) <= value <= .5 else default
        except ValueError:
            return default

    return {key: (ratio(frame.label, '边框宽度', frame.side),
                  ratio(frame.label, '底栏高度', frame.bottom))
            for key, frame in FRAMES.items()}


def _luminance(rgb):
    r, g, b = rgb
    return 213 * r + 715 * g + 72 * b


def sample_palette(image):
    """对齐安卓版 PhotoPalette 的 18×18 采样、五轮聚类和整数取整规则。"""
    samples = [image.getpixel((x * image.width // 36, y * image.height // 36))
               for y in range(1, 36, 2) for x in range(1, 36, 2)]
    ordered = sorted(samples, key=_luminance)
    colors = [ordered[i * len(samples) // 10] for i in range(1, 10, 2)]
    for _ in range(5):
        groups = [[] for _ in colors]
        for pixel in samples:
            r, g, b = pixel
            distances = [(r - cr)**2 + (g - cg)**2 + (b - cb)**2 for cr, cg, cb in colors]
            groups[distances.index(min(distances))].append(pixel)
        for i, group in enumerate(groups):
            if group:
                colors[i] = tuple(sum(channel) // len(group) for channel in zip(*group))
    return sorted(colors, key=_luminance)


def _perforations(draw, width, short, side, bottom, height):
    count = max(1, int(width / (short * .078) + .5))
    pitch = width / count
    band = min(bottom * .4, short * .06)
    ry = min(min(side, band) * .28, pitch * .18)
    rx = min(ry * 1.25, pitch * .28)
    for i in range(count):
        x = (i + .5) * pitch
        for y in (side / 2, height - band / 2):
            draw.rounded_rectangle((x - rx, y - ry, x + rx, y + ry), ry * .25, fill='#ded6c5')
    return bottom - band


def _dots(canvas, image, side, bottom):
    short = min(image.size)
    radius = min(bottom * .17, short * .025)
    # 只对一枚圆点的蒙版做抗锯齿，避免复制整张高像素照片。
    d = max(1, round(2 * radius))
    mask = Image.new('L', (4 * d, 4 * d))
    ImageDraw.Draw(mask).ellipse((0, 0, 4 * d - 1, 4 * d - 1), fill=255)
    mask = mask.resize((d, d), Image.Resampling.LANCZOS)
    y = side + image.height + (bottom - d) // 2
    for i, color in enumerate(sample_palette(image)):
        x = round(side + image.width - short * .04 - d - (4 - i) * radius * 2.55)
        canvas.paste(color, (x, y, x + d, y + d), mask)


def _camera_title(exif):
    camera = ' '.join((exif.get('camera') or exif.get('brand') or '').split())
    brand, space, model = camera.partition(' ')
    names = ('Nikon', 'Canon', 'Sony', 'Fujifilm', 'Panasonic', 'Olympus', 'Pentax',
             'Ricoh', 'Leica', 'Hasselblad', 'DJI', 'Apple', 'vivo', 'OPPO', 'HUAWEI', 'Xiaomi')
    brand = next((name for name in names if name.upper() == brand.upper()), brand)
    if brand == 'Nikon':
        model = re.sub(r'^Z\s+(?=\d)', 'Z', model)
    return brand + space + model


def _fit_caption(text, size, room, fonts):
    """按实际墨迹量宽，长文字先缩字号，再省略超出栏宽的部分。"""
    def layout(value):
        runs = signature_fonts.expand_runs(value, font, fallback)
        box = signature_fonts.measure_runs(runs)
        return runs, box, box[2] - box[0]

    font, fallback = fonts(max(1, round(size)))
    runs, box, width = layout(text)
    if width <= room:
        return runs, box
    font, fallback = fonts(max(1, int(size * max(.7, room / width))))
    runs, box, width = layout(text)
    if width <= room:
        return runs, box
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        trial, bounds, width = layout(text[:mid] + '…')
        if width <= room:
            lo, runs, box = mid, trial, bounds
        else:
            hi = mid - 1
    return (runs, box) if lo else ([], (0, 0, 0, 0))


def _calendar(draw, captured, short, height, has_rows, get_font):
    """在底栏左侧绘制日和年月，返回相机文字起点。"""
    column = short * (.23 if captured else .025)
    if captured:
        for text, y, size, ink in ((captured[8:10], .37, .52, '#b43e2e'),
                                  (captured[:7].replace('-', '.'), .77, .17, '#101010')):
            runs, box = _fit_caption(text, size * height, column * .86,
                                     lambda px: (get_font(px, size == .52), None))
            origin = ((column - box[0] - box[2]) / 2, y * height - (box[1] + box[3]) / 2)
            signature_fonts.draw_runs(draw, origin, runs, ink)
    if has_rows:
        draw.line((column, height * .19, column, height * .81), '#c2b9af' if captured else '#b43e2e',
                  width=max(1, round(short * (.0018 if captured else .007))))
    return column + short * .044


def render_frame(image, style, exif, signature, *, sizes, get_font, signature_font):
    """给完整照片加框，签名沿用桌面版所选字体及缺字回退。"""
    frame = FRAMES[style]
    width, height = image.size
    short = min(image.size)
    side, bottom = (max(1, int(short * ratio + .5)) if ratio else 0 for ratio in sizes[style])
    top = bottom if style == 'cinema' else side
    right, foot = (bottom, side) if style == 'sidebar' else (side, bottom)
    canvas = Image.new('RGB', (width + side + right, height + top + foot), frame.paper)
    canvas.info['preview_aperture'] = (side / canvas.width, top / canvas.height,
                                       width / canvas.width, height / canvas.height)
    if style == 'film':
        bottom = max(1, round(_perforations(ImageDraw.Draw(canvas), canvas.width, short, side, bottom, canvas.height)))

    # 只旋转窄题签，照片本体保持原方向、原分辨率。
    span = height if style == 'sidebar' else width
    strip = Image.new('RGB', (span, bottom), frame.paper)
    draw = ImageDraw.Draw(strip)

    camera = _camera_title(exif)
    parameters = '  ·  '.join(exposure_values(exif))
    signature = ' '.join((signature or '').split())
    texts = {'camera': camera, 'parameters': parameters, 'signature': signature}

    def fonts(role, pixels):
        base = get_font(pixels, role == 'camera' and style in ('palette', 'calendar', 'cinema'))
        if role == 'signature':
            font, fallback = signature_font(base)
            if font:
                return font, fallback
        path = None
        if style == 'film':
            path = 'C:/Windows/Fonts/consola.ttf'
        elif style == 'instant' and role != 'parameters':
            path, _ = signature_fonts.resolve('playfair')
        elif style == 'sidebar' and role == 'camera':
            path, _ = signature_fonts.resolve('noto_serif_sc')
        if path:
            try:
                return signature_fonts.load(path, pixels), base
            except signature_fonts.SignatureFontError:
                pass
        return base, None

    def caption(role, x, y, room, size, align):
        text = texts[role]
        if not text or size < 1:
            return
        runs, box = _fit_caption(text, size, room, lambda pixels: fonts(role, pixels))
        origin = (x - box[0] - align * (box[2] - box[0]), y - (box[1] + box[3]) / 2)
        signature_fonts.draw_runs(draw, origin, runs, frame.ink)

    if style == 'film':
        inset = short * .012
        inner = width - 2 * inset
        split = bool(signature and (camera or parameters))
        y = bottom * (.34 if split else .50)
        caption('camera', inset, y, inner * (.36 if parameters else 1), bottom * .44, 0)
        caption('parameters', width - inset, y, inner * (.61 if camera else 1), bottom * .35, 1)
        caption('signature', inset, bottom * (.74 if split else .5), inner, bottom * .26, 0)
    else:
        order = ('camera', 'parameters', 'signature') if camera else ('signature', 'parameters')
        rows = [role for role in order if texts[role]]
        step = bottom / (len(rows) + .58)
        sizes_px = {'camera': min(bottom * .43, step * .93), 'parameters': min(bottom * .30, step * .72),
                    'signature': min(bottom * .29, step * .80)}
        x, room, align = span / 2, span - short * .12, .5
        if style == 'palette':
            x, room, align = short * .04, span - short * .40, 0
        elif style == 'sidebar' and rows:
            x, room, align = short * .105, span - short * .135, 0
            r = min(short * .018, bottom * .22)
            cy = bottom * .52
            draw.ellipse((x / 2 - r, cy - r, x / 2 + r, cy + r), fill='#bd432b')
        elif style == 'calendar':
            x = _calendar(draw, capture_time(exif), short, bottom, bool(rows), get_font)
            room, align = span - x - short * .03, 0
        elif style == 'cinema' and rows:
            room = span * .68
            for start in (.045, .86):
                draw.line((span * start, bottom * .52, span * (start + .095), bottom * .52),
                          '#c5a160', width=max(1, round(short * .002)))
        for index, role in enumerate(rows):
            y = bottom * .52 + (index - (len(rows) - 1) / 2) * step
            caption(role, x, y, room, sizes_px[role], align)

    if style == 'sidebar':
        canvas.paste(strip.transpose(Image.Transpose.ROTATE_270), (side + width, top))
    else:
        canvas.paste(strip, (side, top + height))
    if style == 'palette':
        _dots(canvas, image, side, bottom)
    canvas.paste(image, (side, top))
    return canvas
