package org.photowatermark.android;

import android.content.res.AssetManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ColorMatrixColorFilter;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PorterDuff;
import android.graphics.PorterDuffColorFilter;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.text.TextPaint;
import android.text.TextUtils;
import android.util.LruCache;

import java.io.IOException;
import java.io.InputStream;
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
            return hasTextFooter() || this == TEXT || this == ART || this == CUSTOM;
        }

        boolean hasTextFooter() {
            return this == BLUR || this == BORDER || this == STRIP;
        }

        boolean isParameterCard() {
            return this == PARAMETER_CARD || this == LEICA_CARD;
        }
    }

    record TextOptions(WatermarkText.Position position, int opacity, boolean darkFrame, int scale,
                       WatermarkText.Content content, WatermarkText.Font font, WatermarkText.Ink ink,
                       CardOptions card, WatermarkText.Point customPoint, boolean onPhotoWithFrame) {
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
                    location.pointOrDefault(), location.onPhotoWithFrame());
        }
    }

    record Preview(Bitmap bitmap, Overlay overlay) {}

    private record OverlayLine(String text, TextPaint paint, float left, float right, float top, float bottom,
                               float baseline) {
        static OverlayLine prepare(String text, float y, float width, float size, int color,
                                   Typeface font, int shadow) {
            TextPaint paint = textPaint(color, font, size, Paint.Align.LEFT);
            String fitted = TextUtils.ellipsize(text, paint, width, TextUtils.TruncateAt.END).toString();
            setTextShadow(paint, size, color, shadow);
            Paint.FontMetrics metrics = paint.getFontMetrics();
            float baseline = y - (metrics.ascent + metrics.descent) / 2;
            Rect ink = new Rect();
            paint.getTextBounds(fitted, 0, fitted.length(), ink);
            return new OverlayLine(fitted, paint, Math.min(0, ink.left), Math.max(paint.measureText(fitted), ink.right),
                    baseline + Math.min(metrics.ascent, ink.top),
                    baseline + Math.max(metrics.descent, ink.bottom), baseline);
        }

        void draw(Canvas canvas, float x, float y, Paint.Align align) {
            paint.setTextAlign(align);
            canvas.drawText(text, x, y + baseline, paint);
        }
    }

    static final class Overlay {
        private final List<OverlayLine> lines;
        private final int width;
        private final int height;
        private final int photoOffset;
        private final float fontSize;
        private final float blockWidth;
        private final float blockHeight;
        private final float left;
        private final float top;
        private final WatermarkText.Travel travel;

        Overlay(List<OverlayLine> lines, int width, int height, int photoOffset, float inset, float fontSize) {
            this.lines = lines;
            this.width = width;
            this.height = height;
            this.photoOffset = photoOffset;
            this.fontSize = fontSize;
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
            out.set(photoOffset, photoOffset, photoOffset + width, photoOffset + height);
        }

        void customBounds(RectF out, WatermarkText.Point point) {
            WatermarkText.Point origin = travel.origin(point);
            out.set(origin.x(), origin.y(), origin.x() + blockWidth, origin.y() + blockHeight);
        }

        void draw(Canvas canvas, WatermarkText.Position position, WatermarkText.Point customPoint) {
            if (position == WatermarkText.Position.CUSTOM) {
                WatermarkText.Point origin = travel.origin(customPoint);
                for (OverlayLine line : lines) {
                    line.draw(canvas, photoOffset + origin.x() - left, photoOffset + origin.y() - top, Paint.Align.LEFT);
                }
                return;
            }
            WatermarkText.Anchor anchor = WatermarkText.anchor(width, height, travel.inset(),
                    fontSize, position, lines.size() == 2);
            Paint.Align align = position.x == 0f ? Paint.Align.LEFT
                    : position.x == 1f ? Paint.Align.RIGHT : Paint.Align.CENTER;
            for (OverlayLine line : lines) {
                line.draw(canvas, photoOffset + anchor.x(), photoOffset + anchor.firstLineY(), align);
            }
        }
    }

    private record CardContent(String camera, String signature, String details, List<String> badges,
                               Bitmap badge, LeicaAssets leica, CardOptions.Theme theme) {
        boolean hasHeading() {
            return badge != null || !camera.isEmpty() || !signature.isEmpty();
        }

        int rows() {
            return (hasHeading() ? 1 : 0) + (details.isEmpty() ? 0 : 1) + (badges.isEmpty() ? 0 : 1);
        }
    }

    private static final Typeface BOLD = Typeface.create("sans-serif-medium", Typeface.NORMAL);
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
        if (!style.supportsTextOptions() || style.hasTextFooter() && !options.onPhotoWithFrame()) {
            return new Preview(render(photo, style, signature, color, options), null);
        }
        int w = photo.bitmap().getWidth();
        int h = photo.bitmap().getHeight();
        Overlay overlay = prepareOverlay(photo.metadata(), signature, w, h,
                style.frame.side(Math.min(w, h)), style, options);
        return new Preview(render(photo, style, signature, color, options, false, false), overlay);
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
        int side = style.frame.side(shortSide);
        int bottom = style.frame.bottom(shortSide);
        CardContent card = style.isParameterCard() ? cardContent(style, photo.metadata(), signature, options.card()) : null;
        if (card != null) {
            bottom = card.rows() == 0 ? 0 : Math.max(1, Math.round(shortSide * (card.rows() == 3 ? .19f : .145f)));
        }
        Bitmap result = Bitmap.createBitmap(w + side * 2, h + side + bottom, Bitmap.Config.ARGB_8888);
        Bitmap toned = source;
        // RAW 已在显影阶段做过曝光、色温、色偏，这里只补滑杆与已显影值的差。
        ColorAdjustments effective = color.over(photo.develop());
        try {
            toned = applyTone(source, effective, canChangeSource);
            Canvas canvas = new Canvas(result);
            boolean darkBorder = style == Style.BORDER && options.darkFrame();
            canvas.drawColor(darkBorder ? 0xff10151c : Color.WHITE);
            Paint photoPaint = new Paint(imagePaint);
            applyColor(photoPaint, effective);

            RectF photoBox = new RectF(side, side, side + w, side + h);
            if (style == Style.BLUR) {
                drawBlurredBackground(canvas, toned, photoPaint);
                canvas.save();
                Path clip = new Path();
                clip.addRoundRect(photoBox, shortSide * .022f, shortSide * .022f, Path.Direction.CW);
                canvas.clipPath(clip);
                canvas.drawColor(Color.WHITE);
            }
            canvas.drawBitmap(toned, null, photoBox, photoPaint);
            if (style == Style.BLUR) {
                canvas.restore();
            }
            switch (style) {
                case STRIP, BORDER, BLUR -> {
                    if (!drawTextLayer) break;
                    if (options.onPhotoWithFrame()) {
                        drawOverlay(canvas, photo, signature, w, h, side, style, options);
                    } else {
                        drawFrameText(canvas, photo.metadata(), signature, side, w, h + side,
                                bottom, shortSide, style, options);
                    }
                }
                case PARAMETER_CARD, LEICA_CARD -> {
                    if (bottom > 0) {
                        drawParameterCard(canvas, result, card, w, h, bottom);
                    }
                }
                case WORDMARK -> drawWordmark(canvas, photo.metadata(), signature, w, h, shortSide);
                case TEXT, ART, CUSTOM -> {
                    if (drawTextLayer) drawOverlay(canvas, photo, signature, w, h, side, style, options);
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
                             int w, int h, int side, Style style, TextOptions options) {
        Overlay overlay = prepareOverlay(photo.metadata(), signature, w, h, side, style, options);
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
                badge = findWordmark("LEICA", "");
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
        String brand = options.has(CardOptions.LOGO) && leica == null
                ? wordmarkBrand(metadata.make(), metadata.model()) : "";
        Bitmap badge = leica == null ? loadWordmark(brand) : options.has(CardOptions.LOGO) ? leica.badge() : null;
        String camera = options.camera(metadata.model().isEmpty() && !options.manualCamera().isEmpty()
                ? "" : metadata.camera());
        camera = WatermarkRules.cardCameraLabel(camera, metadata.make(), badge == null ? "" : brand);
        String lens = options.has(CardOptions.LENS) ? metadata.shootingTags().getOrDefault("LensModel", "") : "";
        String date = options.has(CardOptions.DATE) ? metadata.shootingTags().getOrDefault("DateTimeOriginal", "") : "";
        date = date.substring(0, Math.min(date.length(), 10)).replace(':', '-');
        String details = lens.isEmpty() ? date : date.isEmpty() ? lens : lens + "  ·  " + date;
        return new CardContent(camera, options.has(CardOptions.SIGNATURE) ? signature : "", details,
                options.has(CardOptions.PARAMETERS) ? WatermarkRules.parameterBadges(metadata.parameters()) : List.of(),
                badge, leica, options.theme());
    }

    private void drawParameterCard(Canvas canvas, Bitmap result, CardContent content, int width, int height, int footer) {
        boolean dark = content.theme() == CardOptions.Theme.DARK;
        boolean autoColor = content.leica() == null && content.theme() == CardOptions.Theme.AUTO;
        int sample = autoColor ? parameterCardSample(result, width, height) : 0;
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setColor(dark ? 0xff181a1f : autoColor ? WatermarkRules.parameterCardColor(sample, 8) : 0xfffcfaf9);
        canvas.drawRect(0, height, width, height + footer, paint);

        float inset = Math.min(width, height) * .04f;
        float inner = width - 2 * inset;
        int ink = dark ? 0xfff8f5f1 : 0xff201e25;
        String camera = content.camera();
        String signature = content.signature();
        List<String> badges = content.badges();
        int rows = content.rows();
        float[] positions = rows == 3 ? new float[]{.21f, .50f, .78f}
                : rows == 2 ? new float[]{.29f, .71f} : new float[]{.5f};
        int row = 0;
        if (content.hasHeading()) {
            float y = height + footer * positions[row++];
            float start = inset;
            if (content.badge() != null) {
                Bitmap badge = content.badge();
                float edge = footer * (rows == 3 ? .31f : rows == 2 ? .44f : .66f);
                float scale = Math.min(2 * edge / badge.getWidth(), edge / badge.getHeight());
                float badgeWidth = scale * badge.getWidth();
                float halfHeight = scale * badge.getHeight() / 2;
                canvas.drawBitmap(badge, null, new RectF(start, y - halfHeight, start + badgeWidth, y + halfHeight),
                        imagePaint);
                start += badgeWidth + footer * .15f;
            }
            float room = width - inset - start;
            drawText(canvas, camera, start, y, signature.isEmpty() ? room : room * .56f,
                    footer * .23f, ink, BOLD, Paint.Align.LEFT);
            drawText(canvas, signature, width - inset, y, camera.isEmpty() ? room : room * .40f,
                    footer * .20f, ink, Typeface.DEFAULT, Paint.Align.RIGHT);
        }
        if (!content.details().isEmpty()) {
            drawText(canvas, content.details(), inset, height + footer * positions[row++], inner,
                    footer * .185f, ink, Typeface.DEFAULT, Paint.Align.LEFT);
        }
        if (badges.isEmpty()) {
            return;
        }
        paint.setColor(dark ? 0xff31343b : autoColor ? WatermarkRules.parameterCardColor(sample, 20) : 0xfff6e7e6);
        float y = height + footer * positions[row];
        float radius = footer * (rows == 3 ? .12f : .15f);
        float gap = inset * .46f;
        float cell = (inner - gap * (badges.size() - 1)) / badges.size();
        for (int i = 0; i < badges.size(); i++) {
            float x = inset + i * (cell + gap);
            canvas.drawRoundRect(x, y - radius, x + cell, y + radius, radius, radius, paint);
            drawText(canvas, badges.get(i), x + cell / 2, y, cell * .88f, footer * .185f,
                    ink, content.leica() == null ? Typeface.DEFAULT : content.leica().parameters(), Paint.Align.CENTER);
        }
    }

    private void drawFrameText(Canvas canvas, PhotoLibrary.Metadata metadata, String signature,
                               int left, int w, int h, int bottom, int shortSide, Style style, TextOptions options) {
        WatermarkText.Footer footer = WatermarkText.footer(options.content(), signature,
                metadata.camera(), metadata.parameters());
        boolean light = style != Style.BLUR && (style != Style.BORDER || !options.darkFrame());
        int textColor = Math.round(options.opacity() * 2.55f) << 24 | options.ink().colorOn(light);
        Typeface font = textTypeface(options.font(), style);
        Typeface detail = options.font() == WatermarkText.Font.DEFAULT ? Typeface.DEFAULT : font;
        float scale = options.scale() / 100f;
        if (style == Style.BLUR) {
            List<String> rows = footer.rows();
            float step = bottom / (float) (rows.size() + .2f);
            float size = Math.min(bottom * .31f * scale, step * .82f);
            for (int i = 0; i < rows.size(); i++) {
                float center = h + bottom * .5f + (i - (rows.size() - 1) * .5f) * step;
                drawText(canvas, rows.get(i), left + w * .5f, center, w - shortSide * .12f,
                        i == 0 ? size : size * .87f, textColor, i == 0 ? font : detail, Paint.Align.CENTER);
            }
            return;
        }
        float inset = shortSide * .035f;
        boolean hasMetadata = !footer.camera().isEmpty() || !footer.parameters().isEmpty();
        boolean twoRows = hasMetadata && !footer.signature().isEmpty();
        float row = h + bottom * (twoRows ? .34f : .5f);
        float cameraWidth = footer.parameters().isEmpty() ? w - 2 * inset : w * .43f - inset;
        float parameterWidth = footer.camera().isEmpty() ? w - 2 * inset : w * .51f - inset;
        float cap = twoRows ? .42f : .58f;
        drawText(canvas, footer.camera(), left + inset, row, cameraWidth,
                bottom * Math.min(.31f * scale, cap), textColor, font, Paint.Align.LEFT);
        drawText(canvas, footer.parameters(), left + w - inset, row, parameterWidth,
                bottom * Math.min(.27f * scale, cap), textColor, detail, Paint.Align.RIGHT);
        drawText(canvas, footer.signature(), left + inset, h + bottom * (twoRows ? .74f : .50f), w - 2 * inset,
                bottom * Math.min(.23f * scale, twoRows ? .34f : .58f), textColor, detail, Paint.Align.LEFT);
    }

    private Overlay prepareOverlay(PhotoLibrary.Metadata metadata, String signature, int w, int h, int side,
                                   Style style, TextOptions options) {
        WatermarkText.Lines lines = WatermarkText.lines(options.content(), style != Style.CUSTOM,
                signature, metadata.camera(), metadata.parameters());
        int shortSide = Math.min(w, h);
        float inset = shortSide * .04f;
        float fontSize = shortSide * (style == Style.ART ? .048f : .036f) * options.scale() / 100f;
        float width = w - 2 * inset;
        int alpha = Math.round(options.opacity() * 2.55f);
        int color = alpha << 24 | options.ink().rgb;
        int shadow = options.ink() == WatermarkText.Ink.BLACK ? Color.WHITE : Color.BLACK;
        OverlayLine title = lines.title().isEmpty() || fontSize < 1f ? null
                : OverlayLine.prepare(lines.title(), 0f, width, fontSize, color,
                        textTypeface(options.font(), style), shadow);
        OverlayLine detail = lines.detail().isEmpty() || fontSize * .69f < 1f ? null
                : OverlayLine.prepare(lines.detail(), title == null ? 0f : fontSize, width,
                        fontSize * .69f, color, Typeface.DEFAULT, shadow);
        if (title == null && detail == null) return null;
        List<OverlayLine> prepared = title == null ? List.of(detail) : detail == null
                ? List.of(title) : List.of(title, detail);
        return new Overlay(prepared, w, h, side, inset, fontSize);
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
        Bitmap wordmark = findWordmark(metadata.make(), metadata.model());
        String camera = wordmark == null ? metadata.camera() : metadata.model();
        String make = WatermarkRules.normalizeMake(metadata.make());
        if (wordmark != null && !make.isEmpty()
                && camera.toUpperCase(Locale.ROOT).startsWith(make.toUpperCase(Locale.ROOT))) {
            camera = camera.substring(make.length()).trim();
        }
        float safe = shortSide * .037f;
        String detail = signature.isEmpty() ? metadata.parameters()
                : metadata.parameters().isEmpty() ? signature : metadata.parameters() + "  ·  " + signature;
        float textSize = shortSide * .037f;
        float detailY = h - safe - textSize * .35f;
        float brandY = detail.isEmpty() ? detailY : detailY - textSize * 1.1f;
        TextPaint paint = textPaint(Color.WHITE, BOLD, textSize, Paint.Align.LEFT);
        float logoH = shortSide * .037f;
        float logoW = wordmark == null ? 0 : Math.min(w * .40f, logoH * wordmark.getWidth() / wordmark.getHeight());
        float gap = logoW > 0 && !camera.isEmpty() ? logoH * .30f : 0;
        String fitted = TextUtils.ellipsize(camera, paint, Math.max(0, w - 2 * safe - logoW - gap),
                TextUtils.TruncateAt.END).toString();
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
        drawText(canvas, fitted, left + logoW + gap, brandY, w - 2 * safe - logoW - gap,
                textSize, Color.WHITE, BOLD, Paint.Align.LEFT);
        drawText(canvas, detail, w * .5f, detailY, w - 2 * safe,
                textSize * .60f, Color.WHITE, Typeface.DEFAULT, Paint.Align.CENTER);
    }

    private void drawBlurredBackground(Canvas canvas, Bitmap source, Paint photoPaint) {
        int[] size = WatermarkRules.fitInside(canvas.getWidth(), canvas.getHeight(), 192);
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
            int radius = Math.max(1, Math.round(Math.min(w, h) * .032f));
            for (int pass = 0; pass < 2; pass++) {
                blurLines(pixels, scratch, w, h, 1, w, radius);
                blurLines(scratch, pixels, h, w, w, 1, radius);
            }
            small.setPixels(pixels, 0, w, 0, 0, w, h);
            canvas.drawBitmap(small, null, new RectF(0, 0, canvas.getWidth(), canvas.getHeight()), imagePaint);
            canvas.drawColor(0x4b000000);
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

    private Bitmap findWordmark(String make, String model) {
        return loadWordmark(wordmarkBrand(make, model));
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

    private Bitmap loadWordmark(String brand) {
        if (brand.isEmpty()) {
            return null;
        }
        String asset = brand + ".png";
        Bitmap bitmap = wordmarks.get(asset);
        if (bitmap == null) {
            try (InputStream stream = assets.open(asset)) {
                bitmap = BitmapFactory.decodeStream(stream);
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
        drawText(canvas, text, x, centerY, width, size, color, font, align,
                (color & 0xffffff) == 0xffffff ? Color.BLACK : Color.TRANSPARENT);
    }

    private static void drawText(Canvas canvas, String text, float x, float centerY, float width,
                                 float size, int color, Typeface font, Paint.Align align, int shadow) {
        if (text.isEmpty() || width <= 0 || size < 1) {
            return;
        }
        TextPaint paint = textPaint(color, font, size, align);
        CharSequence fitted = TextUtils.ellipsize(text, paint, width, TextUtils.TruncateAt.END);
        setTextShadow(paint, size, color, shadow);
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
