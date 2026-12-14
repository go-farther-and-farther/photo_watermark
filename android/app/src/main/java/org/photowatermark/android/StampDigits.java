package org.photowatermark.android;

import android.graphics.Canvas;
import android.graphics.Paint;

/** 老式相机的七段日期灯，单位为一位数字的高度。 */
final class StampDigits {
    private static final int[] DIGITS = {0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f};
    private static final float[][] BARS = {
            {.09f, .05f, .47f, .05f}, {.52f, .11f, .52f, .44f}, {.52f, .56f, .52f, .89f},
            {.09f, .95f, .47f, .95f}, {.04f, .56f, .04f, .89f}, {.04f, .11f, .04f, .44f},
            {.09f, .50f, .47f, .50f}
    };

    private StampDigits() {}

    static float width(String text) {
        float width = 0;
        for (int i = 0; i < text.length(); i++) width += advance(text.charAt(i));
        return width - .16f;
    }

    private static float advance(char c) {
        return c == ' ' ? .45f : c == ':' || c == '\'' ? .24f : .72f;
    }

    static void draw(Canvas canvas, String text, float x, float y, float size, int color) {
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setColor(color);
        paint.setStrokeWidth(size * .081f);
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setShadowLayer(size * .14f, 0, 0, (color & 0xff000000) | 0x9c3400);
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c == '\'') {
                canvas.drawLine(x + size * .06f, y + size * .04f, x, y + size * .24f, paint);
            } else if (c == ':') {
                canvas.drawCircle(x + .04f * size, y + size * .28f, size * .055f, paint);
                canvas.drawCircle(x + .04f * size, y + size * .72f, size * .055f, paint);
            } else if (c >= '0' && c <= '9') {
                int mask = DIGITS[c - '0'];
                for (int j = 0; j < BARS.length; j++) {
                    if ((mask & (1 << j)) == 0) continue;
                    float[] bar = BARS[j];
                    canvas.drawLine(x + size * bar[0], y + size * bar[1], x + size * bar[2], y + size * bar[3], paint);
                }
            }
            x += advance(c) * size;
        }
    }
}
