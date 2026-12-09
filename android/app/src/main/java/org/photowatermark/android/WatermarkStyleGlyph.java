package org.photowatermark.android;

import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;

final class WatermarkStyleGlyph extends Drawable {
    private static final int PAPER = 0xfffbf7ed;
    private static final int LIGHT_INK = 0xfffff9ee;
    private static final int DARK_INK = 0xff514a56;
    private static final Typeface ART_FONT = Typeface.create("serif", Typeface.ITALIC);
    private WatermarkRenderer.Style style;
    private boolean darkBorder;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path ridge = new Path();

    WatermarkStyleGlyph(WatermarkRenderer.Style style, boolean darkBorder, int width, int height) {
        this.style = style;
        this.darkBorder = darkBorder && style == WatermarkRenderer.Style.BORDER;
        setBounds(0, 0, width, height);
    }

    void setStyle(WatermarkRenderer.Style style, boolean darkBorder) {
        boolean dark = darkBorder && style == WatermarkRenderer.Style.BORDER;
        if (this.style == style && this.darkBorder == dark) return;
        this.style = style;
        this.darkBorder = dark;
        invalidateSelf();
    }

    @Override public void draw(Canvas canvas) {
        Rect bounds = getBounds();
        int save = canvas.save();
        canvas.translate(bounds.left, bounds.top);
        canvas.scale(bounds.width() / 58f, bounds.height() / 43f);
        switch (style) {
            case STRIP -> {
                block(canvas, 1, 1, 57, 42, 4, PAPER);
                photo(canvas, 1, 1, 57, 33);
                mark(canvas, 6, 37, 16, DARK_INK);
                mark(canvas, 36, 37, 14, DARK_INK);
            }
            case PARAMETER_CARD, LEICA_CARD -> {
                boolean leica = style == WatermarkRenderer.Style.LEICA_CARD;
                block(canvas, 1, 1, 57, 42, 4, leica ? 0xfffcfaf9 : 0xffeee8e3);
                photo(canvas, 1, 1, 57, 31);
                mark(canvas, 6, 35, 14, DARK_INK);
                block(canvas, 25, 33, 26, 39.5f, .4f, 0xffc9c6c3);
                mark(canvas, 32, 33.5f, 20, DARK_INK);
                mark(canvas, 41, 37, 11, DARK_INK);
            }
            case BORDER, BLUR -> {
                boolean blur = style == WatermarkRenderer.Style.BLUR;
                block(canvas, 1, 1, 57, 42, 4, blur ? 0xff716e74 : darkBorder ? 0xff242426 : PAPER);
                photo(canvas, 6, 5, 52, 33);
                int ink = blur || darkBorder ? LIGHT_INK : DARK_INK;
                if (blur) {
                    mark(canvas, 21, 35, 16, ink);
                    mark(canvas, 17, 38, 24, ink);
                } else {
                    mark(canvas, 8, 37, 14, ink);
                    mark(canvas, 33, 37, 17, ink);
                }
            }
            case WORDMARK, TEXT, ART, CUSTOM, NONE -> {
                photo(canvas, 1, 1, 57, 42);
                switch (style) {
                    case WORDMARK -> {
                        mark(canvas, 18, 30, 22, LIGHT_INK);
                        mark(canvas, 23, 35, 12, LIGHT_INK);
                    }
                    case TEXT -> {
                        mark(canvas, 37, 30, 13, 0xccfff9ee);
                        mark(canvas, 41, 34, 9, 0xb3fff9ee);
                    }
                    case ART, CUSTOM -> {
                        paint.setColor(LIGHT_INK);
                        paint.setTypeface(style == WatermarkRenderer.Style.ART
                                ? ART_FONT : Typeface.DEFAULT_BOLD);
                        paint.setTextSize(style == WatermarkRenderer.Style.ART ? 13f : 11f);
                        canvas.drawText("Aa", style == WatermarkRenderer.Style.ART ? 23 : 7, 33, paint);
                    }
                    default -> { }
                }
            }
        }
        canvas.restoreToCount(save);
    }

    private void photo(Canvas canvas, float left, float top, float right, float bottom) {
        block(canvas, left, top, right, bottom, 3, 0xffd7bfb7);
        float width = right - left;
        float height = bottom - top;
        paint.setColor(0xfff4d8ac);
        canvas.drawCircle(left + .73f * width, top + .29f * height, .12f * height, paint);
        ridge.reset();
        ridge.moveTo(left + 2, bottom - 3);
        ridge.lineTo(left + width * .31f, top + height * .42f);
        ridge.lineTo(left + width * .52f, top + height * .73f);
        ridge.lineTo(left + width * .75f, top + height * .52f);
        ridge.lineTo(right - 2, bottom - 3);
        ridge.close();
        paint.setColor(0xff726d8b);
        canvas.drawPath(ridge, paint);
    }

    private void mark(Canvas canvas, float left, float top, float width, int color) {
        block(canvas, left, top, left + width, top + 1.7f, 1, color);
    }

    private void block(Canvas canvas, float left, float top, float right, float bottom, float radius, int color) {
        paint.setColor(color);
        canvas.drawRoundRect(left, top, right, bottom, radius, radius, paint);
    }

    @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); }
    @Override public void setColorFilter(ColorFilter filter) { paint.setColorFilter(filter); }
    @SuppressWarnings("deprecation")
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
}
