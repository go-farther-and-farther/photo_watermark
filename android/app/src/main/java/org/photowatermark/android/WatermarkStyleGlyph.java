package org.photowatermark.android;

import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;

final class WatermarkStyleGlyph extends Drawable {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    private final Path clip = new Path();
    private final RectF target = new RectF();
    private final int accent;
    private WatermarkRenderer.Style style;
    private boolean dark;
    private boolean selected;
    private Bitmap tile;
    private int gridInk;
    private int gridPaper;
    private int[] swatches;

    void setSelected(boolean selected) {
        this.selected = selected;
        invalidateSelf();
    }

    void showGrid(int ink, int paper) {
        style = null;
        tile = null;
        selected = false;
        gridInk = ink;
        gridPaper = paper;
        invalidateSelf();
    }

    WatermarkStyleGlyph(int accent, int size) {
        this.accent = accent;
        setBounds(0, 0, size, size);
    }

    void update(WatermarkRenderer.Style style, boolean dark, boolean selected, Bitmap tile) {
        if (this.style == style && this.dark == dark && this.selected == selected && this.tile == tile) return;
        this.style = style;
        this.dark = dark;
        this.selected = selected;
        this.tile = tile;
        swatches = style == WatermarkRenderer.Style.PALETTE && tile != null
                ? WatermarkRenderer.samplePalette(tile, 0, tile.getWidth(), tile.getHeight()) : null;
        invalidateSelf();
    }

    // 所有样式共用一份小图，和可回收的预览解码缓存分开。
    static Bitmap thumbnail(Bitmap source) {
        int edge = Math.min(source.getWidth(), source.getHeight());
        int x = (source.getWidth() - edge) / 2;
        int y = (source.getHeight() - edge) / 2;
        Bitmap tile = Bitmap.createBitmap(192, 192, Bitmap.Config.ARGB_8888);
        new Canvas(tile).drawBitmap(source, new Rect(x, y, x + edge, y + edge),
                new Rect(0, 0, 192, 192), new Paint(Paint.FILTER_BITMAP_FLAG));
        return tile;
    }

    @Override public void draw(Canvas canvas) {
        Rect bounds = getBounds();
        int save = canvas.save();
        canvas.translate(bounds.left, bounds.top);
        canvas.scale(bounds.width() / 72f, bounds.height() / 72f);
        if (selected) {
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(2);
            paint.setColor(accent);
            canvas.drawRoundRect(1, 1, 71, 71, 9, 9, paint);
            paint.setStyle(Paint.Style.FILL);
        }
        canvas.translate(5, 5);
        clip.reset();
        clip.addRoundRect(0, 0, 62, 62, 5, 5, Path.Direction.CW);
        canvas.clipPath(clip);
        if (style == null) {
            canvas.drawColor(gridPaper);
            paint.setColor(gridInk);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(1.6f);
            for (int i = 0; i < 4; i++) {
                int x = 20 + i % 2 * 13, y = 20 + i / 2 * 13;
                canvas.drawRoundRect(x, y, x + 9, y + 9, 1.8f, 1.8f, paint);
            }
            paint.setStyle(Paint.Style.FILL);
            canvas.restoreToCount(save);
            return;
        }
        boolean black = style == WatermarkRenderer.Style.BORDER && dark;
        int ink = black ? 0xffffffff : 0xff262629;
        canvas.drawColor(black ? 0xff323236 : 0xfffafafa);
        switch (style) {
            case STRIP -> {
                photo(canvas, 2, 2, 60, 53);
                mark(canvas, 4, 56, 15, ink);
                mark(canvas, 32, 56, 26, ink);
            }
            case BORDER, INSTANT -> {
                boolean instant = style == WatermarkRenderer.Style.INSTANT;
                if (instant) canvas.drawColor(0xfffff4e0);
                photo(canvas, 4, 4, 58, instant ? 44 : 49);
                if (instant) {
                    paint.setColor(ink);
                    paint.setTextSize(5.5f);
                    paint.setTypeface(Typeface.create(Typeface.SERIF, Typeface.ITALIC));
                    canvas.drawText("Memory", 21, 53, paint);
                    paint.setTypeface(null);
                } else mark(canvas, 23, 52, 16, ink);
                mark(canvas, 17, 56, 28, ink);
            }
            case PALETTE -> {
                photo(canvas, 2, 2, 60, 51);
                mark(canvas, 5, 55, 16, ink);
                for (int i = 0; i < 5; i++) {
                    paint.setColor(swatches == null ? 0xff454545 + i * 0x202020 : swatches[i]);
                    canvas.drawCircle(33 + i * 5.6f, 56, 2.3f, paint);
                }
            }
            case STAMP -> {
                photo(canvas, 0, 0, 62, 62);
                StampDigits.draw(canvas, "'98 08 26", 31, 52, 4.8f, 0xffffa647);
            }
            case FILM -> {
                canvas.drawColor(0xff171512);
                photo(canvas, 4, 6, 58, 52);
                paint.setColor(0xffded6c5);
                for (int x = 2; x < 62; x += 6) {
                    canvas.drawRoundRect(x, 2, x + 3, 4, .4f, .4f, paint);
                    canvas.drawRoundRect(x, 58, x + 3, 60, .4f, .4f, paint);
                }
                mark(canvas, 20, 54, 22, 0xffffba61);
            }
            case BLUR -> {
                photo(canvas, 0, 0, 62, 62);
                canvas.drawColor(0x88000000);
                photo(canvas, 6, 6, 56, 46);
                mark(canvas, 23, 50, 16, -1);
                mark(canvas, 17, 55, 28, -1);
            }
            case PARAMETER_CARD, LEICA_CARD -> {
                if (style == WatermarkRenderer.Style.PARAMETER_CARD) canvas.drawColor(0xffdce4dc);
                photo(canvas, 0, 0, 62, 46);
                mark(canvas, 5, 53, 17, ink);
                paint.setColor(0xffaaaaaa);
                canvas.drawRect(27, 49, 28, 59, paint);
                mark(canvas, 33, 51, 24, ink);
                mark(canvas, 40, 55, 17, ink);
            }
            default -> {
                photo(canvas, 0, 0, 62, 62);
                if (style != WatermarkRenderer.Style.NONE) {
                    int offset = style == WatermarkRenderer.Style.WORDMARK ? 16 : 0;
                    mark(canvas, 36 - offset, 50, 20, -1);
                    mark(canvas, 27 - offset, 55, 29, -1);
                }
            }
        }
        canvas.restoreToCount(save);
    }

    private void photo(Canvas canvas, int l, int t, int r, int b) {
        target.set(l, t, r, b);
        if (tile == null) {
            paint.setColor(0xff66676c);
            canvas.drawRect(target, paint);
            return;
        }
        int crop = Math.round(tile.getHeight() * (1 - target.height() / target.width()) / 2);
        canvas.drawBitmap(tile, new Rect(0, crop, tile.getWidth(), tile.getHeight() - crop), target, paint);
    }

    private void mark(Canvas canvas, int x, int y, int w, int color) {
        paint.setColor(color);
        canvas.drawRoundRect(x, y, x + w, y + 1.8f, .5f, .5f, paint);
    }

    @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); }
    @Override public void setColorFilter(ColorFilter filter) { paint.setColorFilter(filter); }
    @SuppressWarnings("deprecation")
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
}
