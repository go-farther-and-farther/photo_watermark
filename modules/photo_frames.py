"""与安卓版共用版式的胶片、取色条和拍立得相框。尺寸相对调色后照片的短边。"""
import re
from dataclasses import dataclass

from PIL import Image, ImageDraw

import signature_fonts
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
}


def load_frame_sizes(config):
    """分别读取各款边距，旧配置和异常数值回退到安卓默认比例。"""
    def ratio(section, key, default):
        try:
            value = config.getfloat(section, key, fallback=default)
            return value if .001 <= value <= .5 else default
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


def render_frame(image, style, exif, signature, *, sizes, get_font, signature_font):
    """给完整照片加框，签名沿用桌面版所选字体及缺字回退。"""
    frame = FRAMES[style]
    width, height = image.size
    short = min(image.size)
    side, bottom = (max(1, int(short * ratio + .5)) for ratio in sizes[style])
    canvas = Image.new('RGB', (width + 2 * side, height + side + bottom), frame.paper)
    draw = ImageDraw.Draw(canvas)
    if style == 'film':
        bottom = _perforations(draw, canvas.width, short, side, bottom, canvas.height)
    elif style == 'palette':
        _dots(canvas, image, side, bottom)

    camera = _camera_title(exif)
    parameters = '  ·  '.join(exposure_values(exif))
    signature = ' '.join((signature or '').split())
    texts = {'camera': camera, 'parameters': parameters, 'signature': signature}

    def fonts(role, pixels):
        base = get_font(pixels, role == 'camera' and style == 'palette')
        if role == 'signature':
            font, fallback = signature_font(base)
            if font:
                return font, fallback
        path = None
        if style == 'film':
            path = 'C:/Windows/Fonts/consola.ttf'
        elif style == 'instant' and role != 'parameters':
            path, _ = signature_fonts.resolve('playfair')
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
        origin = (x - box[0] - align * (box[2] - box[0]), side + height + y - (box[1] + box[3]) / 2)
        signature_fonts.draw_runs(draw, origin, runs, frame.ink)

    if style == 'film':
        inset = short * .012
        inner = width - 2 * inset
        split = bool(signature and (camera or parameters))
        y = bottom * (.34 if split else .50)
        caption('camera', side + inset, y, inner * (.36 if parameters else 1), bottom * .44, 0)
        caption('parameters', side + width - inset, y, inner * (.61 if camera else 1), bottom * .35, 1)
        caption('signature', side + inset, bottom * (.74 if split else .5), inner, bottom * .26, 0)
    else:
        order = ('camera', 'parameters', 'signature') if camera else ('signature', 'parameters')
        rows = [role for role in order if texts[role]]
        step = bottom / (len(rows) + .58)
        sizes_px = {'camera': min(bottom * .43, step * .93), 'parameters': min(bottom * .30, step * .72),
                    'signature': min(bottom * .29, step * .80)}
        for index, role in enumerate(rows):
            y = bottom * .52 + (index - (len(rows) - 1) / 2) * step
            if style == 'palette':
                caption(role, side + short * .04, y, width - short * .40, sizes_px[role], 0)
            else:
                caption(role, side + width / 2, y, width - short * .12, sizes_px[role], .5)

    canvas.paste(image, (side, side))
    return canvas
