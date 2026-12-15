package org.photowatermark.android;

import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.drawable.Drawable;

final class EditorGlyph extends Drawable {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final EditorTool tool;

    EditorGlyph(EditorTool tool, int color, int size) {
        this.tool = tool;
        paint.setColor(color);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(1.6f);
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setStrokeJoin(Paint.Join.ROUND);
        setBounds(0, 0, size, size);
    }

    @Override public void draw(Canvas canvas) {
        Rect bounds = getBounds();
        int save = canvas.save();
        canvas.translate(bounds.left, bounds.top);
        canvas.scale(bounds.width() / 24f, bounds.height() / 24f);
        switch (tool) {
            case LAYOUT -> {
                canvas.drawRoundRect(3, 3, 21, 21, 3, 3, paint);
                canvas.drawLine(12, 3, 12, 21, paint);
                canvas.drawLine(3, 12, 21, 12, paint);
            }
            case STYLE -> {
                for (int y : new int[]{7, 12, 17}) {
                    canvas.drawLine(2, y, 12, y + 5, paint);
                    canvas.drawLine(12, y + 5, 22, y, paint);
                }
                canvas.drawLine(2, 7, 12, 2, paint);
                canvas.drawLine(12, 2, 22, 7, paint);
            }
            case FRAME -> {
                canvas.drawRoundRect(3, 3, 21, 21, 3, 3, paint);
                canvas.drawRect(7, 7, 17, 14, paint);
                canvas.drawLine(8, 18, 16, 18, paint);
            }
            case BORDER -> {
                canvas.drawRoundRect(3, 3, 21, 21, 3, 3, paint);
                canvas.drawRoundRect(7, 7, 17, 17, 1, 1, paint);
            }
            case BACKGROUND -> {
                canvas.drawRoundRect(3, 3, 21, 21, 3, 3, paint);
                canvas.drawLine(3.5f, 12, 12, 3.5f, paint);
                canvas.drawLine(4.5f, 18, 18, 4.5f, paint);
                canvas.drawLine(12, 20.5f, 20.5f, 12, paint);
            }
            case ASPECT -> {
                canvas.drawRoundRect(3, 6, 21, 18, 2, 2, paint);
                canvas.drawLine(7, 15, 10, 12, paint);
                canvas.drawLine(14, 12, 17, 9, paint);
            }
            case TEXT -> {
                canvas.drawLine(4, 5, 20, 5, paint);
                canvas.drawLine(4, 5, 4, 8, paint);
                canvas.drawLine(20, 5, 20, 8, paint);
                canvas.drawLine(12, 5, 12, 20, paint);
                canvas.drawLine(8, 20, 16, 20, paint);
            }
            case FILTER -> {
                for (int y = 6; y <= 18; y += 6) {
                    float x = y == 12 ? 15.5f : 8.5f;
                    canvas.drawLine(3, y, x - 2.3f, y, paint);
                    canvas.drawLine(x + 2.3f, y, 21, y, paint);
                    canvas.drawCircle(x, y, 2.3f, paint);
                }
            }
            case PRESETS -> {
                canvas.drawLine(5, 3, 19, 3, paint);
                canvas.drawLine(5, 3, 5, 21, paint);
                canvas.drawLine(19, 3, 19, 21, paint);
                canvas.drawLine(5, 21, 12, 16, paint);
                canvas.drawLine(19, 21, 12, 16, paint);
            }
            case EXPORT -> {
                canvas.drawCircle(12, 12, 6.5f, paint);
                canvas.drawCircle(12, 12, 2.5f, paint);
                for (int tick = 0; tick < 8; tick++) {
                    canvas.drawLine(12, 2.5f, 12, 5.5f, paint);
                    canvas.rotate(45, 12, 12);
                }
            }
        }
        canvas.restoreToCount(save);
    }

    static Drawable icon(android.content.Context context, int resource, int color, int size) {
        Drawable icon = context.getDrawable(resource).mutate();
        icon.setTint(color);
        icon.setBounds(0, 0, size, size);
        return icon;
    }

    @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); }
    @Override public void setColorFilter(ColorFilter filter) { paint.setColorFilter(filter); }
    @SuppressWarnings("deprecation")
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
}
