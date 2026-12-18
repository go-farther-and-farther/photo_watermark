package org.photowatermark.android;

import android.content.res.AssetManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ColorMatrixColorFilter;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PorterDuff;
import android.graphics.PorterDuffColorFilter;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.text.TextPaint;
import android.text.TextUtils;
import android.util.LruCache;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.List;
import java.util.Locale;

final class WatermarkRenderer {
    enum Style {
        STRIP("白底参数条", ExportSizing.Frame.STRIP),
        PARAMETER_CARD("取色参数卡", ExportSizing.Frame.PARAMETER_CARD),
        LEICA_CARD("徕卡参数卡", ExportSizing.Frame.PARAMETER_CARD),
        WORDMARK("品牌字标", ExportSizing.Frame.OVERLAY),
        BLUR("模糊边框", ExportSizing.Frame.BLUR),
        TEXT("半透明文字", ExportSizing.Frame.OVERLAY),
        BORDER("纯色边框", ExportSizing.Frame.BORDER),
        FILM("胶片", ExportSizing.Frame.FILM),
        STAMP("时间印", ExportSizing.Frame.OVERLAY),
        PALETTE("取色条", ExportSizing.Frame.PALETTE),
        INSTANT("拍立得", ExportSizing.Frame.INSTANT),
        SIDEBAR("侧题签", ExportSizing.Frame.SIDEBAR),
        CALENDAR("日历卡", ExportSizing.Frame.CALENDAR),
        CINEMA("银幕", ExportSizing.Frame.CINEMA),
        TICKET("票根", ExportSizing.Frame.TICKET),
        BLUEPRINT("蓝图", ExportSizing.Frame.BLUEPRINT),
        REFLECTION("倒影", ExportSizing.Frame.REFLECTION),
        NONE("无水印", ExportSizing.Frame.OVERLAY),
        ART("艺术字体", ExportSizing.Frame.OVERLAY),
        CUSTOM("自定义文字", ExportSizing.Frame.OVERLAY);

        final String label;
        final ExportSizing.Frame frame;

        Style(String label, ExportSizing.Frame frame) {
            this.label = label;
            this.frame = frame;
        }

        boolean supportsTextOptions() {
            return hasTextFooter() || this == STAMP || this == TEXT || this == ART || this == CUSTOM;
        }

        boolean hasTextFooter() {
            return frame != ExportSizing.Frame.OVERLAY && !isParameterCard();
        }

        String framePosition() {
            return this == SIDEBAR ? "边框右侧" : "边框底部";
        }

        boolean isParameterCard() {
            return this == PARAMETER_CARD || this == LEICA_CARD;
        }

        Style group() {
            return switch (this) {
                case LEICA_CARD -> PARAMETER_CARD;
                case WORDMARK, NONE, ART, CUSTOM -> TEXT;
                default -> this;
            };
        }

        String shortLabel() {
            return switch (this) {
                case STRIP -> "参数条";
                case BORDER -> "留白框";
                case BLUR -> "柔焦框";
                case PARAMETER_CARD -> "参数卡";
                case TEXT -> "无边框";
                default -> label;
            };
        }
    }

    record TextOptions(WatermarkText.Position position, int opacity, boolean darkFrame, int scale,
                       WatermarkText.Content content, WatermarkText.Font font, WatermarkText.Ink ink,
                       CardOptions card, WatermarkText.Point customPoint, boolean onPhotoWithFrame,
                       ExportSizing.FrameSize frameSize, boolean dateOnly) {
        TextOptions(WatermarkText.Position position, int opacity, boolean darkFrame, int scale,
                    WatermarkText.Content content, WatermarkText.Font font, WatermarkText.Ink ink,
                    CardOptions card, WatermarkText.Point customPoint, boolean onPhotoWithFrame) {
            this(position, opacity, darkFrame, scale, content, font, ink, card, customPoint, onPhotoWithFrame, null, false);
        }

        TextOptions(WatermarkText.Position position, int opacity, boolean darkFrame, int scale,
                    WatermarkText.Content content, WatermarkText.Font font, WatermarkText.Ink ink,
                    CardOptions card, WatermarkText.Point customPoint) {
            this(position, opacity, darkFrame, scale, content, font, ink, card, customPoint, false);
        }

        TextOptions(WatermarkText.Position position, int opacity, boolean darkFrame, int scale,
                    WatermarkText.Content content, WatermarkText.Font font, WatermarkText.Ink ink,
                    CardOptions card) {
            this(position, opacity, darkFrame, scale, content, font, ink, card,
                    WatermarkText.Position.BOTTOM_RIGHT.point());
        }

        TextOptions(WatermarkText.Position position, int opacity, boolean darkFrame, int scale,
                    WatermarkText.Content content, WatermarkText.Font font, WatermarkText.Ink ink) {
            this(position, opacity, darkFrame, scale, content, font, ink, CardOptions.DEFAULT);
        }

        TextOptions at(SignaturePlacement.Location location) {
            return new TextOptions(location.position(), opacity, darkFrame, scale, content, font, ink, card,
                    location.pointOrDefault(), location.onPhotoWithFrame(), frameSize, dateOnly);
        }

        TextOptions withFrameSize(ExportSizing.FrameSize size) {
            return new TextOptions(position, opacity, darkFrame, scale, content, font, ink, card,
                    customPoint, onPhotoWithFrame, size, dateOnly);
        }

        ExportSizing.FrameSize frameSizeFor(Style style) {
            return frameSize != null && style.frame != ExportSizing.Frame.OVERLAY ? frameSize : style.frame.size;
        }
    }

    record Preview(Bitmap bitmap, Overlay overlay, Rect photoArea) {}

    private record OverlayLine(String text, TextPaint paint, float left, float right, float top, float bottom,
                               float baseline, boolean digits) {
        static OverlayLine prepare(String text, float y, float width, float size, int color,
                                   Typeface font, int shadow, boolean camera) {
            TextPaint paint = textPaint(color, font, size, Paint.Align.LEFT);
            if (camera) fitCameraWidth(paint, text, width);
            String fitted = TextUtils.ellipsize(text, paint, width, TextUtils.TruncateAt.END).toString();
            setTextShadow(paint, paint.getTextSize(), color, shadow);
            Paint.FontMetrics metrics = paint.getFontMetrics();
            float baseline = y - (metrics.ascent + metrics.descent) / 2;
            Rect ink = new Rect();
            paint.getTextBounds(fitted, 0, fitted.length(), ink);
            return new OverlayLine(fitted, paint, Math.min(0, ink.left), Math.max(paint.measureText(fitted), ink.right),
                    baseline + Math.min(metrics.ascent, ink.top),
                    baseline + Math.max(metrics.descent, ink.bottom), baseline, false);
        }

        void draw(Canvas canvas, float x, float y) {
            if (digits) StampDigits.draw(canvas, text, x, y + top, bottom - top, paint.getColor());
            else canvas.drawText(text, x, y + baseline, paint);
        }
    }

    static final class Overlay {
        private final List<OverlayLine> lines;
        private final int width;
        private final int height;
        private final ExportSizing.Margins margins;
        private final float blockWidth;
        private final float blockHeight;
        private final float left;
        private final float top;
        private final WatermarkText.Travel travel;

        Overlay(List<OverlayLine> lines, int width, int height, ExportSizing.Margins margins, float inset) {
            this.lines = lines;
            this.width = width;
            this.height = height;
            this.margins = margins;
            float leading = 0f;
            float right = 0f;
            float upper = Float.POSITIVE_INFINITY;
            float lower = Float.NEGATIVE_INFINITY;
            for (OverlayLine line : lines) {
                leading = Math.min(leading, line.left());
                right = Math.max(right, line.right());
                upper = Math.min(upper, line.top());
                lower = Math.max(lower, line.bottom());
            }
            top = upper;
            left = leading;
            blockWidth = right - left;
            blockHeight = lower - upper;
            travel = new WatermarkText.Travel(inset,
                    Math.max(0f, width - 2 * inset - blockWidth),
                    Math.max(0f, height - 2 * inset - blockHeight));
        }

        WatermarkText.Travel travel() {
            return travel;
        }

        void photoBounds(RectF out) {
            out.set(margins.left(), margins.top(), margins.left() + width, margins.top() + height);
        }

        void customBounds(RectF out, WatermarkText.Point point) {
            WatermarkText.Point origin = travel.origin(point);
            out.set(origin.x(), origin.y(), origin.x() + blockWidth, origin.y() + blockHeight);
        }

        void draw(Canvas canvas, WatermarkText.Position position, WatermarkText.Point customPoint) {
            boolean free = position == WatermarkText.Position.CUSTOM;
            WatermarkText.Point origin = travel.origin(free ? customPoint : position.point());
            for (OverlayLine line : lines) {
                float indent = free ? -left : (blockWidth - (line.right() - line.left())) * position.x - line.left();
                line.draw(canvas, margins.left() + origin.x() + indent, margins.top() + origin.y() - top);
            }
        }
    }

    private record CardContent(String camera, String signature, String details, String parameters,
                               Bitmap badge, LeicaAssets leica, boolean keepBadgeColor, CardOptions.Theme theme) {
        boolean hasCamera() {
            return badge != null || !camera.isEmpty();
        }

        boolean hasHeading() {
            return hasCamera() || !signature.isEmpty();
        }

        boolean hasDetails() {
            return !details.isEmpty() || !parameters.isEmpty();
        }
    }

    private static final Typeface BOLD = Typeface.create("sans-serif-medium", Typeface.NORMAL);
    private static final Typeface CAMERA_TITLE = Typeface.create(Typeface.DEFAULT, 640, false);
    private static final String[] BRANDS = {
            "nikon", "canon", "sony", "fuji", "hasselblad", "olympus", "pentax", "panasonic",
            "ricoh", "leica", "xiaomi", "huawei", "apple", "dji", "vivo", "oppo"
    };

    private final AssetManager assets;
    private final LruCache<String, Bitmap> wordmarks = new LruCache<>(6);
    private final EnumMap<WatermarkText.Font, Typeface> textFonts = new EnumMap<>(WatermarkText.Font.class);
    private final Paint imagePaint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    private LeicaAssets leicaAssets;

    private record LeicaAssets(Bitmap badge, Typeface parameters) {}

    WatermarkRenderer(AssetManager assets) {
        this.assets = assets;
    }

    // 拖动时只重画文字层，照片的解码和调色结果继续复用。
    Preview renderPreview(PhotoLibrary.Photo photo, Style style, String signature, ColorAdjustments color,
                          TextOptions options) {
        int w = photo.bitmap().getWidth();
        int h = photo.bitmap().getHeight();
        ExportSizing.Margins margins = options.frameSizeFor(style).margins(Math.min(w, h));
        Rect area = new Rect(margins.left(), margins.top(), margins.left() + w, margins.top() + h);
        if (!style.supportsTextOptions() || style.hasTextFooter() && !options.onPhotoWithFrame()) {
            return new Preview(render(photo, style, signature, color, options), null, area);
        }
        Overlay overlay = prepareOverlay(photo.metadata(), signature, w, h, style, options);
        return new Preview(render(photo, style, signature, color, options, false, false), overlay, area);
    }

    // 预览和导出共用绘制规则，坐标、字高和边框随照片尺寸缩放。
    Bitmap render(PhotoLibrary.Photo photo, Style style, String signature, ColorAdjustments color,
                  TextOptions options) {
        return render(photo, style, signature, color, options, false);
    }

    Bitmap render(PhotoLibrary.Photo photo, Style style, String signature, ColorAdjustments color,
                  TextOptions options, boolean canChangeSource) {
        return render(photo, style, signature, color, options, canChangeSource, true);
    }

    private Bitmap render(PhotoLibrary.Photo photo, Style style, String signature, ColorAdjustments color,
                          TextOptions options, boolean canChangeSource, boolean drawTextLayer) {
        Bitmap source = photo.bitmap();
        int w = source.getWidth();
        int h = source.getHeight();
        int shortSide = Math.min(w, h);
        ExportSizing.FrameSize frame = options.frameSizeFor(style);
        ExportSizing.Margins margins = frame.margins(shortSide);
        int side = margins.left();
        int top = margins.top();
        int bottom = margins.bottom();
        CardContent card = style.isParameterCard() ? cardContent(style, photo.metadata(), signature, options.card()) : null;
        if (card != null && !card.hasHeading() && !card.hasDetails()) bottom = 0;
        Bitmap result = Bitmap.createBitmap(w + side + margins.right(), h + top + bottom, Bitmap.Config.ARGB_8888);
        Bitmap toned = source;
        // RAW 已在显影阶段做过曝光、色温、色偏，这里只补滑杆与已显影值的差。
        ColorAdjustments effective = color.over(photo.develop());
        try {
            toned = applyTone(source, effective, canChangeSource);
            Canvas canvas = new Canvas(result);
            boolean darkBorder = style == Style.BORDER && options.darkFrame();
            canvas.drawColor(switch (style) {
                case FILM -> 0xff171512;
                case INSTANT -> 0xfffff6e5;
                case SIDEBAR -> 0xfff5f1e8;
                case CALENDAR -> 0xfffbf8f2;
                case CINEMA -> 0xff101114;
                case TICKET -> 0xfffbf2da;
                case BLUEPRINT -> 0xff123452;
                case REFLECTION -> 0xff0a1018;
                default -> darkBorder ? 0xff191919 : Color.WHITE;
            });
            Paint photoPaint = new Paint(imagePaint);
            applyColor(photoPaint, effective);

            RectF photoBox = new RectF(side, top, side + w, top + h);
            if (style == Style.BLUEPRINT) FrameDecorations.blueprint(canvas, photoBox, shortSide);
            if (style == Style.REFLECTION) FrameDecorations.reflection(canvas, toned, photoPaint, photoBox, bottom);
            if (style == Style.BLUR) {
                float radius = Math.min(side, shortSide * .025f);
                drawBlurredBackground(canvas, toned, photoPaint, photoBox, radius, shortSide);
                canvas.save();
                Path clip = new Path();
                clip.addRoundRect(photoBox, radius, radius, Path.Direction.CW);
                canvas.clipPath(clip);
                canvas.drawColor(Color.WHITE);
            }
            canvas.drawBitmap(toned, null, photoBox, photoPaint);
            if (style == Style.BLUR) {
                canvas.restore();
            }
            switch (style) {
                case STRIP, BORDER, BLUR, FILM, PALETTE, INSTANT, SIDEBAR, CALENDAR, CINEMA,
                        TICKET, BLUEPRINT, REFLECTION -> {
                    if (style == Style.TICKET) FrameDecorations.ticket(canvas, photoBox, shortSide, bottom);
                    if (style == Style.FILM) drawPerforations(canvas, w, h, side, bottom);
                    if (style == Style.PALETTE) drawPalette(canvas, result, side, w, h, bottom);
                    if (style == Style.BORDER) drawMatLine(canvas, photoBox, side, bottom, shortSide, darkBorder);
                    if (!drawTextLayer) break;
                    if (options.onPhotoWithFrame()) {
                        drawOverlay(canvas, photo, signature, w, h, style, options);
                    } else if (style == Style.SIDEBAR) {
                        // 只旋转题签坐标系，保留原片方向和全部像素。
                        canvas.save();
                        canvas.translate(result.getWidth(), top);
                        canvas.rotate(90);
                        drawFrameText(canvas, photo.metadata(), signature, 0, h, 0,
                                margins.right(), shortSide, style, options);
                        canvas.restore();
                    } else {
                        drawFrameText(canvas, photo.metadata(), signature, side, w, h + top,
                                bottom, shortSide, style, options);
                    }
                }
                case PARAMETER_CARD, LEICA_CARD -> {
                    if (bottom > 0) {
                        drawParameterCard(canvas, result, card, w, h, bottom);
                    }
                }
                case WORDMARK -> drawWordmark(canvas, photo.metadata(), signature, w, h, shortSide);
                case TEXT, STAMP, ART, CUSTOM -> {
                    if (drawTextLayer) drawOverlay(canvas, photo, signature, w, h, style, options);
                }
                case NONE -> {}
            }
            return result;
        } catch (RuntimeException | Error failure) {
            result.recycle();
            throw failure;
        } finally {
            if (toned != source) {
                toned.recycle();
            }
        }
    }

    private void drawOverlay(Canvas canvas, PhotoLibrary.Photo photo, String signature,
                             int w, int h, Style style, TextOptions options) {
        Overlay overlay = prepareOverlay(photo.metadata(), signature, w, h, style, options);
        if (overlay != null) overlay.draw(canvas, options.position(), options.customPoint());
    }

    private LeicaAssets leicaAssets() {
        if (leicaAssets == null) {
            Bitmap badge = null;
            try (InputStream stream = assets.open("leica-card/badge.webp")) {
                badge = BitmapFactory.decodeStream(stream);
            } catch (IOException ignored) {
                // 普通安装包用已有字标。
            }
            if (badge == null) {
                badge = loadWordmark("leica");
            }
            Typeface parameters = Typeface.DEFAULT;
            try {
                parameters = Typeface.createFromAsset(assets, "leica-card/parameters.ttf");
            } catch (RuntimeException ignored) {
                // 可选字体缺失时继续使用系统字体。
            }
            leicaAssets = new LeicaAssets(badge, parameters);
        }
        return leicaAssets;
    }

    private static int parameterCardSample(Bitmap result, int width, int height) {
        // 从已调色的底部照片区域采样，颜色和成品一致。
        int red = 0;
        int green = 0;
        int blue = 0;
        for (int row = 0; row < 3; row++) {
            int y = (int) (height * (.76 + row * .09));
            for (int column = 0; column < 5; column++) {
                int color = result.getPixel((int) (width * (.1 + column * .2)), y);
                red += Color.red(color);
                green += Color.green(color);
                blue += Color.blue(color);
            }
        }
        return Color.rgb(red / 15, green / 15, blue / 15);
    }

    private CardContent cardContent(Style style, PhotoLibrary.Metadata metadata, String signature, CardOptions options) {
        LeicaAssets leica = style == Style.LEICA_CARD ? leicaAssets() : null;
        String detected = WatermarkRules.cameraTitle(metadata.make(), metadata.model());
        String camera = options.camera(metadata.model().isEmpty() && !options.manualCamera().isEmpty() ? "" : detected);
        String brandTitle = detected.isEmpty() ? camera : detected;
        String brand = options.has(CardOptions.LOGO) ? matchingWordmark(brandTitle, metadata.make()) : "";
        boolean keepBadgeColor = leica != null && "leica".equals(brand);
        Bitmap badge = keepBadgeColor ? leica.badge() : loadWordmark(brand);
        camera = WatermarkRules.cardCameraLabel(camera, metadata.make(), badge == null ? "" : brand);
        String lens = options.has(CardOptions.LENS) ? metadata.shootingTags().getOrDefault("LensModel", "") : "";
        String date = options.has(CardOptions.DATE) ? metadata.captured() : "";
        date = date.substring(0, Math.min(date.length(), 10)).replace(':', '-');
        String details = lens.isEmpty() ? date : date.isEmpty() ? lens : lens + "  ·  " + date;
        return new CardContent(camera, options.has(CardOptions.SIGNATURE) ? signature : "", details,
                options.has(CardOptions.PARAMETERS) ? WatermarkRules.parameterLine(metadata.parameters()) : "",
                badge, leica, keepBadgeColor, options.theme());
    }

    private void drawParameterCard(Canvas canvas, Bitmap result, CardContent content, int width, int height, int footer) {
        boolean dark = content.theme() == CardOptions.Theme.DARK;
        boolean autoColor = content.leica() == null && content.theme() == CardOptions.Theme.AUTO;
        int sample = autoColor ? parameterCardSample(result, width, height) : 0;
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setColor(dark ? 0xff181a1f : autoColor ? WatermarkRules.parameterCardColor(sample, 8) : 0xfffcfaf9);
        canvas.drawRect(0, height, width, height + footer, paint);

        int shortSide = Math.min(width, height);
        float inset = shortSide * .055f;
        float inner = width - 2 * inset;
        int ink = dark ? 0xfff8f5f1 : 0xff201e25;
        int secondaryInk = dark ? 0xffbebabe : 0xff575451;
        boolean split = content.hasHeading() && content.hasDetails();
        float divider = inset + inner * .405f;
        float gap = shortSide * .03f;
        float headingWidth = split ? divider - gap - inset : inner;
        float detailsWidth = split ? width - inset - divider - gap : inner;
        float center = height + footer * .5f;
        if (split) {
            paint.setColor(dark ? 0xff46474a : 0xffc9c6c3);
            paint.setStrokeWidth(Math.max(1f, shortSide * .0011f));
            canvas.drawLine(divider, height + footer * .30f, divider, height + footer * .70f, paint);
        }
        if (content.hasHeading()) {
            float x = split ? inset : width * .5f;
            Paint.Align align = split ? Paint.Align.LEFT : Paint.Align.CENTER;
            boolean twoLines = content.hasCamera() && !content.signature().isEmpty();
            float titleY = twoLines ? height + footer * .36f : center;
            float size = footer * (content.badge() == null && !twoLines ? .34f : .29f);
            if (content.badge() != null) {
                drawCameraMark(canvas, content.badge(), content.camera(), x, titleY, headingWidth,
                        size, ink, !split, content.keepBadgeColor());
            } else {
                drawCameraHeading(canvas, content.camera(), x, titleY, headingWidth, size, ink, align, CAMERA_TITLE);
            }
            drawText(canvas, content.signature(), x, twoLines ? height + footer * .68f : center,
                    headingWidth, footer * (twoLines ? .19f : .25f),
                    twoLines ? secondaryInk : ink, Typeface.DEFAULT, align);
        }
        if (content.hasDetails()) {
            float x = split ? width - inset : width * .5f;
            Paint.Align align = split ? Paint.Align.RIGHT : Paint.Align.CENTER;
            boolean twoLines = !content.parameters().isEmpty() && !content.details().isEmpty();
            Typeface parameters = content.leica() == null ? Typeface.DEFAULT : content.leica().parameters();
            drawParameterLine(canvas, content.parameters(), x, twoLines ? height + footer * .36f : center,
                    detailsWidth, footer * .225f, ink, parameters, align);
            drawText(canvas, content.details(), x, twoLines ? height + footer * .66f : center,
                    detailsWidth, footer * (twoLines ? .19f : .25f),
                    twoLines ? secondaryInk : ink, Typeface.DEFAULT, align);
        }
    }

    private static void drawPerforations(Canvas canvas, int w, int h, int side, int bottom) {
        float unit = Math.min(w, h);
        float width = w + 2f * side;
        int count = Math.max(1, Math.round(width / (unit * .078f)));
        float pitch = width / count;
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setColor(0xffded6c5);
        for (int i = 0; i < count; i++) {
            float x = (i + .5f) * pitch;
            for (int row = 0; row < 2; row++) {
                float band = row == 0 ? side : Math.min(bottom * .40f, unit * .06f);
                float y = row == 0 ? band * .5f : h + side + bottom - band * .5f;
                float ry = Math.min(Math.min(side, Math.min(bottom * .40f, unit * .06f)) * .28f, pitch * .18f);
                float rx = Math.min(ry * 1.25f, pitch * .28f);
                canvas.drawRoundRect(x - rx, y - ry, x + rx, y + ry, ry * .25f, ry * .25f, paint);
            }
        }
    }

    // 只取已经调色的照片内部，白底、文字和色点不参与采样。
    static int[] samplePalette(Bitmap bitmap, int side, int w, int h) {
        int[] samples = new int[18 * 18];
        for (int i = 0; i < samples.length; i++) {
            samples[i] = bitmap.getPixel(side + (i % 18 * 2 + 1) * w / 36, side + (i / 18 * 2 + 1) * h / 36);
        }
        return PhotoPalette.extract(samples);
    }

    private static void drawPalette(Canvas canvas, Bitmap result, int side, int w, int h, int bottom) {
        int[] colors = samplePalette(result, side, w, h);
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        float radius = Math.min(bottom * .17f, Math.min(w, h) * .025f);
        float start = side + w - Math.min(w, h) * .04f - radius * (1 + 2.55f * (colors.length - 1));
        for (int i = 0; i < colors.length; i++) {
            paint.setColor(colors[i]);
            canvas.drawCircle(start + i * radius * 2.55f, side + h + bottom * .5f, radius, paint);
        }
    }

    private static void drawMatLine(Canvas canvas, RectF photo, int side, int bottom, int unit, boolean dark) {
        float gap = Math.min(unit * .014f, Math.min(side * .5f, bottom * .10f));
        if (gap < 1) return;
        Paint rule = new Paint(Paint.ANTI_ALIAS_FLAG);
        rule.setColor(dark ? 0xff716e67 : 0xffbbb6ab);
        rule.setStyle(Paint.Style.STROKE);
        rule.setStrokeWidth(Math.max(1, unit * .0012f));
        canvas.drawRect(photo.left - gap, photo.top - gap, photo.right + gap, photo.bottom + gap, rule);
    }

    // 日期取自照片详情。缺失时收起日期栏，保留左侧强调线。
    private static float drawCalendar(Canvas canvas, String captured, int x, int y, int unit, int height,
                                      TextOptions options, int ink, boolean hasRows) {
        int accent = options.ink() == WatermarkText.Ink.AUTO ? (ink & 0xff000000) | 0xb43e2e : ink;
        Paint rule = new Paint(Paint.ANTI_ALIAS_FLAG);
        float column = unit * .23f;
        boolean date = !captured.isEmpty() && options.content() != WatermarkText.Content.SIGNATURE
                && options.content() != WatermarkText.Content.HIDDEN;
        if (date) {
            float scale = Math.min(options.scale() / 100f, 1.18f);
            drawParameterLine(canvas, captured.substring(8, 10), x + column / 2, y + height * .37f, column * .86f,
                    height * .52f * scale, accent, CAMERA_TITLE, Paint.Align.CENTER);
            drawParameterLine(canvas, captured.substring(0, 7).replace('-', '.'), x + column / 2,
                    y + height * .77f, column * .86f, height * .17f * scale, ink, Typeface.MONOSPACE, Paint.Align.CENTER);
        }
        float start = date ? column : unit * .025f;
        if (hasRows) {
            rule.setColor(date ? Color.argb(Color.alpha(ink) / 3, 80, 72, 60) : accent);
            canvas.drawRect(x + start, y + height * .19f, x + start + unit * (date ? .0018f : .007f),
                    y + height * .81f, rule);
        }
        return start + unit * .044f;
    }

    private void drawFrameText(Canvas canvas, PhotoLibrary.Metadata metadata, String signature,
                               int left, int w, int h, int bottom, int shortSide, Style style, TextOptions options) {
        WatermarkText.Footer footer = WatermarkText.footer(options.content(), signature,
                WatermarkRules.cameraTitle(metadata.make(), metadata.model()), metadata.parameters());
        boolean light = style != Style.BLUR && style != Style.FILM && style != Style.CINEMA
                && style != Style.BLUEPRINT && style != Style.REFLECTION
                && (style != Style.BORDER || !options.darkFrame());
        int textColor = Math.round(options.opacity() * 2.55f) << 24 | options.ink().colorOn(light);
        Typeface signatureFont = options.font() == WatermarkText.Font.DEFAULT
                ? Typeface.DEFAULT : textTypeface(options.font(), style);
        Typeface cameraFont = options.font() == WatermarkText.Font.DEFAULT ? CAMERA_TITLE : signatureFont;
        Typeface parameterFont = options.font() == WatermarkText.Font.DEFAULT ? Typeface.DEFAULT : signatureFont;
        float scale = options.scale() / 100f;
        if (style == Style.FILM) {
            bottom -= Math.round(Math.min(bottom * .40f, shortSide * .06f));
            if (options.font() == WatermarkText.Font.DEFAULT) {
                cameraFont = parameterFont = signatureFont = Typeface.MONOSPACE;
            }
            if (options.ink() == WatermarkText.Ink.AUTO) textColor = textColor & 0xff000000 | 0xffba61;
        } else if (style != Style.STRIP) {
            if (options.font() == WatermarkText.Font.DEFAULT) {
                if (style == Style.INSTANT) cameraFont = signatureFont = textTypeface(WatermarkText.Font.PLAYFAIR, style);
                if (style == Style.BORDER || style == Style.SIDEBAR) cameraFont = signatureFont = Typeface.SERIF;
            }
            List<WatermarkText.CaptionRow> rows = footer.rows();
            float inset = shortSide * .04f;
            float room = w - shortSide * .12f;
            float centerY = h + bottom * .52f;
            Paint.Align align = Paint.Align.CENTER;
            if (style == Style.PALETTE) {
                align = Paint.Align.LEFT;
                room = w - shortSide * .40f;
            } else if (style == Style.TICKET) {
                align = Paint.Align.LEFT;
                room = w - shortSide * .33f;
            } else if (style == Style.BORDER) {
                centerY = h + bottom * .55f;
            } else if (style == Style.CALENDAR) {
                align = Paint.Align.LEFT;
                inset = drawCalendar(canvas, metadata.captured(), left, h, shortSide, bottom, options,
                        textColor, !rows.isEmpty());
                room = w - inset - shortSide * .03f;
            } else if (style == Style.SIDEBAR && !rows.isEmpty()) {
                align = Paint.Align.LEFT;
                inset = shortSide * .105f;
                room = w - inset - shortSide * .03f;
                Paint seal = new Paint(Paint.ANTI_ALIAS_FLAG);
                seal.setColor((textColor & 0xff000000) | 0xbd432b);
                canvas.drawCircle(left + inset / 2, centerY, Math.min(shortSide * .018f, bottom * .22f), seal);
            } else if (style == Style.CINEMA && !rows.isEmpty()) {
                room = w * .68f;
                Paint line = new Paint();
                line.setColor((textColor & 0xff000000) | 0xc5a160);
                float half = Math.max(.5f, shortSide * .001f);
                canvas.drawRect(left + w * .045f, centerY - half, left + w * .14f, centerY + half, line);
                canvas.drawRect(left + w * .86f, centerY - half, left + w * .955f, centerY + half, line);
            }
            float step = bottom / (rows.size() + (style == Style.BORDER ? 1.0f : .58f));
            float x = left + (align == Paint.Align.LEFT ? inset : w * .5f);
            for (int i = 0; i < rows.size(); i++) {
                WatermarkText.CaptionRow row = rows.get(i);
                float center = centerY + (i - (rows.size() - 1) * .5f) * step;
                switch (row.role()) {
                    case CAMERA -> {
                        if (style == Style.BLUR && options.font() == WatermarkText.Font.DEFAULT
                                && drawBlurWordmark(canvas, metadata, row.text(), x, center, room,
                                Math.min(bottom * .27f * scale, step * .72f), textColor)) break;
                        drawCameraHeading(canvas, row.text(), x, center, room,
                                Math.min(bottom * .43f * scale, step * .93f), textColor, align, cameraFont);
                    }
                    case PARAMETERS -> drawParameterLine(canvas, WatermarkRules.parameterLine(row.text()),
                            x, center, room, Math.min(bottom * .30f * scale, step * .72f),
                            textColor, parameterFont, align);
                    case SIGNATURE -> drawText(canvas, row.text(), x, center, room,
                            Math.min(bottom * .29f * scale, step * .80f), textColor, signatureFont, align);
                }
            }
            return;
        }
        float inset = shortSide * (style == Style.FILM ? .012f : .032f);
        boolean hasMetadata = !footer.camera().isEmpty() || !footer.parameters().isEmpty();
        boolean twoRows = hasMetadata && !footer.signature().isEmpty();
        float row = h + bottom * (twoRows ? .34f : .5f);
        float inner = w - 2 * inset;
        float cameraWidth = footer.parameters().isEmpty() ? inner : inner * .36f;
        float parameterWidth = footer.camera().isEmpty() ? inner : inner * .61f;
        drawCameraHeading(canvas, footer.camera(), left + inset, row, cameraWidth,
                bottom * Math.min(.455f * scale, twoRows ? .44f : .64f),
                textColor, Paint.Align.LEFT, cameraFont);
        drawParameterLine(canvas, WatermarkRules.parameterLine(footer.parameters()), left + w - inset, row, parameterWidth,
                bottom * Math.min(.35f * scale, twoRows ? .36f : .54f),
                textColor, parameterFont, Paint.Align.RIGHT);
        drawText(canvas, footer.signature(), left + inset, h + bottom * (twoRows ? .74f : .50f), w - 2 * inset,
                bottom * Math.min(.26f * scale, twoRows ? .34f : .58f),
                textColor, signatureFont, Paint.Align.LEFT);
    }

    private Overlay prepareOverlay(PhotoLibrary.Metadata metadata, String signature, int w, int h,
                                   Style style, TextOptions options) {
        boolean stamp = style == Style.STAMP;
        String title = stamp ? CaptureStamp.display(metadata.captured(), options.dateOnly())
                : WatermarkRules.cameraTitle(metadata.make(), metadata.model());
        List<WatermarkText.CaptionRow> rows = WatermarkText.photoRows(options.content(), style != Style.CUSTOM,
                signature, title, stamp ? "" : WatermarkRules.parameterLine(metadata.parameters()));
        if (rows.isEmpty()) return null;
        int shortSide = Math.min(w, h);
        float inset = shortSide * .05f;
        boolean cameraTitle = rows.get(0).role() == WatermarkText.Role.CAMERA;
        float fontSize = shortSide * (style == Style.ART ? (cameraTitle ? .054f : .048f)
                : (cameraTitle ? .039f : .036f)) * options.scale() / 100f;
        float width = w - 2 * inset;
        int alpha = Math.round(options.opacity() * 2.55f);
        int color = alpha << 24 | (stamp && options.ink() == WatermarkText.Ink.AUTO ? 0xffa647 : options.ink().rgb);
        int shadow = options.ink() == WatermarkText.Ink.BLACK ? Color.WHITE : Color.BLACK;
        List<OverlayLine> prepared = new ArrayList<>(rows.size());
        float lastSize = 0f;
        float center = 0f;
        for (WatermarkText.CaptionRow row : rows) {
            float size = fontSize * (prepared.isEmpty() ? 1f
                    : row.role() == WatermarkText.Role.SIGNATURE ? .73f : .64f);
            if (size < 1f) continue;
            Typeface face = options.font() != WatermarkText.Font.DEFAULT ? textTypeface(options.font(), style)
                    : switch (row.role()) {
                case CAMERA -> style == Style.ART ? textTypeface(WatermarkText.Font.PLAYFAIR, style) : CAMERA_TITLE;
                case PARAMETERS -> Typeface.DEFAULT;
                case SIGNATURE -> textTypeface(options.font(), style);
            };
            if (lastSize > 0) center += (lastSize + size) * .58f;
            if (stamp && row.role() == WatermarkText.Role.CAMERA && options.font() == WatermarkText.Font.DEFAULT) {
                float length = StampDigits.width(row.text());
                size = Math.min(size, width / length);
                prepared.add(new OverlayLine(row.text(), textPaint(color, face, size, Paint.Align.LEFT),
                        0, length * size, center - size / 2, center + size / 2, 0, true));
            } else {
                prepared.add(OverlayLine.prepare(row.text(), center, width, size, color, face, shadow,
                        row.role() == WatermarkText.Role.CAMERA));
            }
            lastSize = size;
        }
        return prepared.isEmpty() ? null : new Overlay(prepared, w, h,
                options.frameSizeFor(style).margins(shortSide), inset);
    }

    synchronized Typeface textTypeface(WatermarkText.Font font, Style style) {
        if (font == WatermarkText.Font.DEFAULT && style == Style.ART) {
            font = WatermarkText.Font.PLAYFAIR;
        }
        if (font == WatermarkText.Font.SANS) return Typeface.DEFAULT;
        if (font.asset == null) return BOLD;
        Typeface typeface = textFonts.get(font);
        if (typeface == null) {
            try {
                typeface = Typeface.createFromAsset(assets, font.asset);
            } catch (RuntimeException failure) {
                // 字体文件缺失或损坏时退回系统字体，同样缓存，避免每次刷新重复报错。
                typeface = BOLD;
            }
            textFonts.put(font, typeface);
        }
        return typeface;
    }

    private void drawWordmark(Canvas canvas, PhotoLibrary.Metadata metadata, String signature,
                              int w, int h, int shortSide) {
        String brand = wordmarkBrand(metadata.make(), metadata.model());
        Bitmap wordmark = loadWordmark(brand);
        String camera = WatermarkRules.cameraTitle(metadata.make(), metadata.model());
        if (wordmark != null) camera = WatermarkRules.cardCameraLabel(camera, metadata.make(), brand);
        float safe = shortSide * .037f;
        String detail = signature.isEmpty() ? metadata.parameters()
                : metadata.parameters().isEmpty() ? signature : metadata.parameters() + "  ·  " + signature;
        float textSize = shortSide * .042f;
        float detailY = h - safe - textSize * .35f;
        float brandY = detail.isEmpty() ? detailY : detailY - textSize * 1.1f;
        TextPaint paint = textPaint(Color.WHITE, CAMERA_TITLE, textSize, Paint.Align.LEFT);
        float logoH = shortSide * .037f;
        float logoW = wordmark == null ? 0 : Math.min(w * .40f, logoH * wordmark.getWidth() / wordmark.getHeight());
        float gap = logoW > 0 && !camera.isEmpty() ? logoH * .30f : 0;
        float room = Math.max(0f, w - 2 * safe - logoW - gap);
        fitCameraWidth(paint, camera, room);
        String fitted = TextUtils.ellipsize(camera, paint, room, TextUtils.TruncateAt.END).toString();
        float left = (w - logoW - gap - paint.measureText(fitted)) / 2;
        if (wordmark != null) {
            float actualH = logoW * wordmark.getHeight() / wordmark.getWidth();
            RectF box = new RectF(left, brandY - actualH / 2, left + logoW, brandY + actualH / 2);
            Paint logoPaint = new Paint(imagePaint);
            logoPaint.setColorFilter(new PorterDuffColorFilter(0xbb000000, PorterDuff.Mode.SRC_IN));
            canvas.drawBitmap(wordmark, null, new RectF(box.left + logoH * .045f, box.top + logoH * .06f,
                    box.right + logoH * .045f, box.bottom + logoH * .06f), logoPaint);
            logoPaint.setColorFilter(new PorterDuffColorFilter(Color.WHITE, PorterDuff.Mode.SRC_IN));
            canvas.drawBitmap(wordmark, null, box, logoPaint);
        }
        drawText(canvas, fitted, left + logoW + gap, brandY, room, paint);
        drawText(canvas, detail, w * .5f, detailY, w - 2 * safe,
                textSize * .60f, Color.WHITE, Typeface.DEFAULT, Paint.Align.CENTER);
    }

    private boolean drawBlurWordmark(Canvas canvas, PhotoLibrary.Metadata metadata, String title,
                                     float x, float center, float room, float size, int color) {
        if (size < 1 || room < 1) return false;
        String brand = matchingWordmark(title, metadata.make());
        Bitmap wordmark = loadWordmark(brand);
        if (wordmark == null) return false;
        String model = WatermarkRules.cardCameraLabel(title, metadata.make(), brand);
        drawCameraMark(canvas, wordmark, model, x, center, room, size, color, true, false);
        return true;
    }

    private void drawCameraMark(Canvas canvas, Bitmap wordmark, String model, float x, float center,
                                float room, float size, int color, boolean centered, boolean keepBadgeColor) {
        if (size < 1 || room < 1) return;
        float logoWidth = Math.min(room * (model.isEmpty() ? .85f : .45f),
                size * (centered || keepBadgeColor ? .93f : .78f) * wordmark.getWidth() / wordmark.getHeight());
        float logoHeight = logoWidth * wordmark.getHeight() / wordmark.getWidth();
        float gap = model.isEmpty() ? 0f : Math.min(room * .10f, size * (centered ? .48f : .36f));
        float modelRoom = room - logoWidth - gap;
        TextPaint modelPaint = textPaint(color, CAMERA_TITLE, size, Paint.Align.LEFT);
        fitCameraWidth(modelPaint, model, modelRoom);
        String fitted = TextUtils.ellipsize(model, modelPaint, modelRoom, TextUtils.TruncateAt.END).toString();
        if (fitted.isEmpty()) gap = 0;
        float left = centered ? x - (logoWidth + gap + modelPaint.measureText(fitted)) * .5f : x;
        RectF box = new RectF(left, center - logoHeight * .5f, left + logoWidth, center + logoHeight * .5f);
        Paint logoPaint = new Paint(imagePaint);
        if (!keepBadgeColor) {
            logoPaint.setColorFilter(new PorterDuffColorFilter(color | 0xff000000, PorterDuff.Mode.SRC_IN));
        }
        logoPaint.setAlpha(Color.alpha(color));
        canvas.drawBitmap(wordmark, null, box, logoPaint);
        drawText(canvas, fitted, box.right + gap, center, modelRoom, modelPaint);
    }

    private void drawBlurredBackground(Canvas canvas, Bitmap source, Paint photoPaint,
                                       RectF photoBox, float corner, int shortSide) {
        int[] size = WatermarkRules.fitInside(canvas.getWidth(), canvas.getHeight(), 384);
        int w = size[0];
        int h = size[1];
        Bitmap small = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        try {
            Canvas thumb = new Canvas(small);
            thumb.drawColor(Color.WHITE);
            float scale = Math.max((float) w / source.getWidth(), (float) h / source.getHeight());
            float dw = source.getWidth() * scale;
            float dh = source.getHeight() * scale;
            thumb.drawBitmap(source, null, new RectF((w - dw) / 2, (h - dh) / 2,
                    (w + dw) / 2, (h + dh) / 2), photoPaint);
            int[] pixels = new int[w * h];
            int[] scratch = new int[pixels.length];
            small.getPixels(pixels, 0, w, 0, 0, w, h);
            int radius = Math.max(1, Math.round(Math.min(w, h) * .019f));
            for (int pass = 0; pass < 2; pass++) {
                blurLines(pixels, scratch, w, h, 1, w, radius);
                blurLines(scratch, pixels, h, w, w, 1, radius);
            }
            small.setPixels(pixels, 0, w, 0, 0, w, h);
            thumb.drawColor(0x1a000000);
            // 投影也在缩略图上画，导出大图时无需再分配原图尺寸的阴影遮罩。
            float scaleX = (float) w / canvas.getWidth();
            float scaleY = (float) h / canvas.getHeight();
            RectF shadowBox = new RectF(photoBox.left * scaleX, photoBox.top * scaleY,
                    photoBox.right * scaleX, photoBox.bottom * scaleY);
            shadowBox.inset(.5f, .5f);
            if (!shadowBox.isEmpty()) {
                Paint shadow = new Paint(Paint.ANTI_ALIAS_FLAG);
                float edge = shortSide * Math.min(scaleX, scaleY);
                shadow.setColor(Color.BLACK);
                shadow.setShadowLayer(Math.max(.5f, edge * .019f), 0, edge * .009f, 0x68000000);
                thumb.drawRoundRect(shadowBox, corner * scaleX, corner * scaleY, shadow);
            }
            canvas.drawBitmap(small, null, new RectF(0, 0, canvas.getWidth(), canvas.getHeight()), imagePaint);
            if (photoBox.bottom < canvas.getHeight()) {
                Paint shade = new Paint();
                shade.setShader(new LinearGradient(0, photoBox.bottom, 0, canvas.getHeight(),
                        Color.TRANSPARENT, 0x36000000, Shader.TileMode.CLAMP));
                canvas.drawRect(0, photoBox.bottom, canvas.getWidth(), canvas.getHeight(), shade);
            }
        } finally {
            small.recycle();
        }
    }

    // 滑动窗口在缩略图上做两次可分离模糊，缓冲区大小不随原图分辨率增加。
    private static void blurLines(int[] src, int[] dst, int length, int lines,
                                  int step, int pitch, int radius) {
        int count = radius * 2 + 1;
        for (int line = 0; line < lines; line++) {
            int start = line * pitch;
            int red = 0, green = 0, blue = 0;
            for (int offset = -radius; offset <= radius; offset++) {
                int color = src[start + clamp(offset, length) * step];
                red += Color.red(color);
                green += Color.green(color);
                blue += Color.blue(color);
            }
            for (int x = 0; x < length; x++) {
                dst[start + x * step] = Color.rgb(red / count, green / count, blue / count);
                int remove = src[start + clamp(x - radius, length) * step];
                int add = src[start + clamp(x + radius + 1, length) * step];
                red += Color.red(add) - Color.red(remove);
                green += Color.green(add) - Color.green(remove);
                blue += Color.blue(add) - Color.blue(remove);
            }
        }
    }

    private static int clamp(int position, int length) {
        return Math.max(0, Math.min(length - 1, position));
    }

    private static String wordmarkBrand(String make, String model) {
        String brand = (make + " " + model).trim().toLowerCase(Locale.ROOT);
        for (String prefix : BRANDS) {
            if (brand.startsWith(prefix)) {
                return prefix;
            }
        }
        return "";
    }

    private static String matchingWordmark(String title, String make) {
        String brand = wordmarkBrand("", title);
        return WatermarkRules.cardCameraLabel(title, make, brand).equals(title) ? "" : brand;
    }

    private Bitmap loadWordmark(String brand) {
        if (brand.isEmpty()) {
            return null;
        }
        String asset = brand + ".png";
        Bitmap bitmap = wordmarks.get(asset);
        if (bitmap == null) {
            BitmapFactory.Options decoding = new BitmapFactory.Options();
            decoding.inJustDecodeBounds = true;
            try (InputStream stream = assets.open(asset)) {
                BitmapFactory.decodeStream(stream, null, decoding);
            } catch (IOException ignored) {
                return null;
            }
            // 带艺术字标的底栏无需解码整张超大素材，避免批量预览占用过多内存。
            decoding.inJustDecodeBounds = false;
            decoding.inSampleSize = 1;
            long pixels = (long) decoding.outWidth * decoding.outHeight;
            while (pixels > 4_000_000) {
                decoding.inSampleSize *= 2;
                pixels /= 4;
            }
            try (InputStream stream = assets.open(asset)) {
                bitmap = BitmapFactory.decodeStream(stream, null, decoding);
                if (bitmap != null) {
                    wordmarks.put(asset, bitmap);
                }
            } catch (IOException ignored) {
                return null;
            }
        }
        return bitmap;
    }

    static void drawCollageSignature(Canvas canvas, int top, String signature, int color) {
        int height = canvas.getHeight() - top;
        drawText(canvas, signature, canvas.getWidth() * .5f, top + height * .45f,
                canvas.getWidth() * .82f, height * .30f, color, BOLD, Paint.Align.CENTER);
    }

    static void applyColor(Paint paint, ColorAdjustments color) {
        float[] matrix = color.matrix();
        paint.setColorFilter(matrix == null ? null : new ColorMatrixColorFilter(matrix));
    }

    static Bitmap applyTone(Bitmap source, ColorAdjustments color, boolean canChangeSource) {
        int[] curve = color.toneCurve();
        int[][] rgbCurves = color.curves().isNone() ? null : color.curves().luts(curve);
        int vibrance = color.vibrance();
        HslMixer mixer = color.hsl().isNone() ? null : new HslMixer(color.hsl());
        int[][] grade = color.grading().isNone() ? null : color.grading().lut();
        if (curve == null && rgbCurves == null && vibrance == 0 && mixer == null && grade == null) {
            return source;
        }
        Bitmap output = canChangeSource && source.isMutable() ? source : source.copy(Bitmap.Config.ARGB_8888, true);
        try {
            int width = source.getWidth();
            int height = source.getHeight();
            int bandRows = Math.min(height, 32);
            int[] pixels = new int[width * bandRows];
            for (int top = 0; top < height; top += bandRows) {
                int rows = Math.min(bandRows, height - top);
                output.getPixels(pixels, 0, width, 0, top, width, rows);
                for (int i = 0, count = rows * width; i < count; i++) {
                    int pixel = pixels[i];
                    if (rgbCurves != null) {
                        pixel = ToneCurves.apply(pixel, rgbCurves);
                    } else if (curve != null) {
                        pixel = (pixel & 0xff000000) | curve[(pixel >>> 16) & 255] << 16
                                | curve[(pixel >>> 8) & 255] << 8 | curve[pixel & 255];
                    }
                    if (vibrance != 0) {
                        pixel = ColorAdjustments.vibrance(pixel, vibrance);
                    }
                    if (mixer != null) {
                        pixel = mixer.apply(pixel);
                    }
                    pixels[i] = grade == null ? pixel : ColorGrading.apply(pixel, grade[0], grade[1], grade[2]);
                }
                output.setPixels(pixels, 0, width, 0, top, width, rows);
            }
            return output;
        } catch (RuntimeException | Error failure) {
            if (output != null && output != source) {
                output.recycle();
            }
            throw failure;
        }
    }

    private static void drawText(Canvas canvas, String text, float x, float centerY, float width,
                                 float size, int color, Typeface font, Paint.Align align) {
        if (text.isEmpty() || width <= 0 || size < 1) return;
        drawText(canvas, text, x, centerY, width, textPaint(color, font, size, align));
    }

    private static void drawCameraHeading(Canvas canvas, String text, float x, float centerY, float width,
                                          float size, int color, Paint.Align align, Typeface font) {
        if (text.isEmpty() || width <= 0 || size < 1) return;
        TextPaint paint = textPaint(color, font, size, align);
        fitCameraWidth(paint, text, width);
        drawText(canvas, text, x, centerY, width, paint);
    }

    private static void drawParameterLine(Canvas canvas, String text, float x, float centerY, float width,
                                          float size, int color, Typeface font, Paint.Align align) {
        if (text.isEmpty() || width <= 0 || size < 1) return;
        TextPaint paint = textPaint(color, font, size, align);
        float measured = paint.measureText(text);
        if (measured > width) paint.setTextSize(size * width * .997f / measured);
        drawText(canvas, text, x, centerY, width, paint);
    }

    private static void fitCameraWidth(TextPaint paint, String title, float width) {
        float required = paint.measureText(title);
        if (width > 0 && required > width) {
            paint.setTextSize(paint.getTextSize() * Math.max(.74f, width / required));
        }
    }

    private static void drawText(Canvas canvas, String text, float x, float centerY, float width,
                                 TextPaint paint) {
        CharSequence fitted = TextUtils.ellipsize(text, paint, width, TextUtils.TruncateAt.END);
        int color = paint.getColor();
        int shadow = (color & 0xffffff) == 0xffffff ? Color.BLACK : Color.TRANSPARENT;
        setTextShadow(paint, paint.getTextSize(), color, shadow);
        Paint.FontMetrics metrics = paint.getFontMetrics();
        canvas.drawText(fitted.toString(), x, centerY - (metrics.ascent + metrics.descent) / 2, paint);
    }

    private static void setTextShadow(TextPaint paint, float size, int color, int shadow) {
        if (shadow != Color.TRANSPARENT) {
            int shadowColor = (Color.alpha(color) * 4 / 5) << 24 | shadow & 0xffffff;
            paint.setShadowLayer(size * .16f, 0f, size * .06f, shadowColor);
        }
    }

    private static TextPaint textPaint(int color, Typeface font, float size, Paint.Align align) {
        TextPaint paint = new TextPaint(Paint.ANTI_ALIAS_FLAG | Paint.SUBPIXEL_TEXT_FLAG);
        paint.setColor(color);
        paint.setTypeface(font);
        paint.setTextSize(size);
        paint.setTextAlign(align);
        return paint;
    }
}
