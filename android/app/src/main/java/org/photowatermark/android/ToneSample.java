package org.photowatermark.android;

import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.drawable.Drawable;

/** 十二个预设共享同一张小图。满强度示意直接使用成片调色矩阵。 */
final class ToneSample extends Drawable {
    private final Paint image = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    private final Paint border = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Rect crop = new Rect();
    private final RectF target = new RectF();
    private final Path clip = new Path();
    private final float unit;
    private Bitmap tile;
    private boolean selected;

    ToneSample(ColorAdjustments.Preset preset, int accent, float density) {
        unit = density;
        border.setColor(accent);
        border.setStyle(Paint.Style.STROKE);
        border.setStrokeWidth(2 * unit);
        WatermarkRenderer.applyColor(image, new ColorAdjustments(preset, 100, 0));
    }

    void show(Bitmap sample, boolean active) {
        if (tile == sample && selected == active) return;
        tile = sample;
        selected = active;
        invalidateSelf();
    }

    @Override public void draw(Canvas canvas) {
        Rect bounds = getBounds();
        target.set(bounds);
        target.inset(unit, unit);
        if (selected) canvas.drawRoundRect(target, 8 * unit, 8 * unit, border);
        target.inset(2.5f * unit, 2.5f * unit);
        clip.reset();
        clip.addRoundRect(target, 5 * unit, 5 * unit, Path.Direction.CW);
        int save = canvas.save();
        canvas.clipPath(clip);
        if (tile != null) {
            float scale = Math.max(target.width() / tile.getWidth(), target.height() / tile.getHeight());
            int dx = Math.round((tile.getWidth() - target.width() / scale) / 2);
            int dy = Math.round((tile.getHeight() - target.height() / scale) / 2);
            crop.set(dx, dy, tile.getWidth() - dx, tile.getHeight() - dy);
            canvas.drawBitmap(tile, crop, target, image);
        } else {
            canvas.drawColor(0x507b8088);
        }
        canvas.restoreToCount(save);
    }

    @Override public void setAlpha(int alpha) { image.setAlpha(alpha); }
    @Override public void setColorFilter(ColorFilter filter) { image.setColorFilter(filter); }
    @SuppressWarnings("deprecation")
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
}
