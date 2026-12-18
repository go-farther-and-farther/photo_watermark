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
                photo(canvas, 0, 0, 62, 54);
                mark(canvas, 4, 56, 15, ink);
                mark(canvas, 32, 56, 26, ink);
            }
            case BORDER, INSTANT -> {
                boolean instant = style == WatermarkRenderer.Style.INSTANT;
                if (instant) canvas.drawColor(0xfffff4e0);
                if (!instant) {
                    paint.setColor(black ? 0xff88847a : 0xffbfb9ad);
                    paint.setStyle(Paint.Style.STROKE);
                    paint.setStrokeWidth(.6f);
                    canvas.drawRect(6, 6, 56, 48, paint);
                    paint.setStyle(Paint.Style.FILL);
                }
                if (instant) photo(canvas, 4, 4, 58, 44);
                else photo(canvas, 8, 8, 54, 46);
                if (instant) {
                    paint.setColor(ink);
                    paint.setTextSize(5.5f);
                    paint.setTypeface(Typeface.create(Typeface.SERIF, Typeface.ITALIC));
                    canvas.drawText("Memory", 21, 53, paint);
                    paint.setTypeface(null);
                } else mark(canvas, 23, 52, 16, ink);
                mark(canvas, 17, 56, 28, ink);
            }
            case SIDEBAR -> {
                canvas.drawColor(0xfff5f1e8);
                photo(canvas, 2, 2, 50, 60);
                paint.setColor(0xffbd432b);
                canvas.drawCircle(56, 7, 2, paint);
                paint.setColor(ink);
                canvas.drawRect(57, 12, 58.5f, 26, paint);
                canvas.drawRect(53, 12, 54.5f, 44, paint);
            }
            case CALENDAR -> {
                canvas.drawColor(0xfffbf8f2);
                photo(canvas, 2, 2, 60, 46);
                paint.setColor(0xffb43e2e);
                paint.setTextSize(8);
                canvas.drawText("16", 6, 55, paint);
                mark(canvas, 5, 57, 11, ink);
                paint.setColor(0xffc9bcab);
                canvas.drawRect(20, 49, 21, 59, paint);
                mark(canvas, 25, 51, 15, ink);
                mark(canvas, 25, 55, 29, ink);
            }
            case CINEMA -> {
                canvas.drawColor(0xff101114);
                photo(canvas, 0, 10, 62, 52);
                mark(canvas, 5, 56, 7, 0xffc5a160);
                mark(canvas, 50, 56, 7, 0xffc5a160);
                mark(canvas, 21, 54, 20, -1);
                mark(canvas, 16, 58, 30, -1);
            }
            case TICKET -> {
                canvas.drawColor(0xfffbf2da);
                photo(canvas, 2, 2, 60, 47);
                mark(canvas, 5, 51, 17, ink);
                mark(canvas, 5, 55, 30, ink);
                paint.setColor(0xff9b876b);
                for (int y = 49; y < 61; y += 3) canvas.drawRect(42, y, 43, y + 2, paint);
                paint.setColor(0xffba512e);
                for (int x = 46; x < 58; x += 2) canvas.drawRect(x, 51, x + (x % 4 == 0 ? 1.5f : .7f), 58, paint);
            }
            case BLUEPRINT -> {
                canvas.drawColor(0xff123452);
                paint.setColor(0xff345271);
                for (int i = 0; i < 62; i += 5) {
                    canvas.drawRect(i, 0, i + .6f, 62, paint);
                    canvas.drawRect(0, i, 62, i + .6f, paint);
                }
                photo(canvas, 6, 6, 56, 49);
                paint.setColor(0xff95d6e4);
                for (int x : new int[]{3, 59}) for (int y : new int[]{3, 52}) {
                    canvas.drawRect(x - 2, y - .5f, x + 2, y + .5f, paint);
                    canvas.drawRect(x - .5f, y - 2, x + .5f, y + 2, paint);
                }
                mark(canvas, 23, 52, 16, -1);
                mark(canvas, 17, 56, 28, -1);
            }
            case REFLECTION -> {
                photo(canvas, 0, 0, 62, 46);
                int layer = canvas.save();
                canvas.clipRect(0, 46, 62, 62);
                canvas.scale(1, -1, 0, 46);
                photo(canvas, 0, 0, 62, 46);
                canvas.restoreToCount(layer);
                for (int i = 0; i < 16; i++) {
                    paint.setColor((132 + i * 7) << 24 | 0x0a1018);
                    canvas.drawRect(0, 46 + i, 62, 47 + i, paint);
                }
                mark(canvas, 22, 50, 18, -1);
                mark(canvas, 16, 55, 30, -1);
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
        float scale = Math.max(target.width() / tile.getWidth(), target.height() / tile.getHeight());
        int x = Math.round((tile.getWidth() - target.width() / scale) / 2);
        int y = Math.round((tile.getHeight() - target.height() / scale) / 2);
        canvas.drawBitmap(tile, new Rect(x, y, tile.getWidth() - x, tile.getHeight() - y), target, paint);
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
