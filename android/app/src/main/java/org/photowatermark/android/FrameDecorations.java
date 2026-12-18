package org.photowatermark.android;

import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;

/** 独立于文字层的相框装饰。所有坐标以画面短边和实际边距为准。 */
final class FrameDecorations {
    private FrameDecorations() {}

    static void ticket(Canvas canvas, RectF photo, float unit, float bottom) {
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        float divider = photo.right - .25f * unit;
        paint.setColor(0xff9b876b);
        paint.setStrokeWidth(Math.max(1f, .0015f * unit));
        for (int i = 0; i < 9; i++) {
            float y = photo.bottom + bottom * (.06f + i * .105f);
            canvas.drawLine(divider, y, divider, y + bottom * .055f, paint);
        }
        // 固定的装饰条纹，不编码照片或设备信息。
        paint.setColor(0xffba512e);
        float step = unit * .008f;
        for (int i = 0; i < 20; i++) {
            float x = divider + .045f * unit + step * i;
            float width = step * (i % 3 == 0 ? .9f : i % 5 == 1 ? .35f : .55f);
            canvas.drawRect(x, photo.bottom + bottom * .28f, x + width, photo.bottom + bottom * .72f, paint);
        }
    }

    static void blueprint(Canvas canvas, RectF photo, float unit) {
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setColor(0xff345271);
        paint.setStrokeWidth(Math.max(1f, unit * .0011f));
        float pitch = Math.max(4f, unit * .045f);
        int save = canvas.save();
        canvas.clipOutRect(photo);
        for (float x = 0; x < canvas.getWidth(); x += pitch) {
            canvas.drawLine(x, 0, x, canvas.getHeight(), paint);
        }
        for (float y = 0; y < canvas.getHeight(); y += pitch) {
            canvas.drawLine(0, y, canvas.getWidth(), y, paint);
        }
        float gap = photo.left / 2;
        if (gap >= 2) {
            float r = Math.min(unit * .016f, gap * .65f);
            paint.setColor(0xff95d6e4);
            paint.setStrokeWidth(Math.max(1f, unit * .002f));
            for (float x : new float[]{gap, photo.right + gap}) {
                for (float y : new float[]{gap, photo.bottom + gap}) {
                    canvas.drawLine(x - r, y, x + r, y, paint);
                    canvas.drawLine(x, y - r, x, y + r, paint);
                }
            }
        }
        canvas.restoreToCount(save);
    }

    static void reflection(Canvas canvas, Bitmap source, Paint photoPaint, RectF photo, float bottom) {
        // 复用同一张调色图和画笔，裁出下缘的镜像，不为原尺寸导出另分配位图。
        int save = canvas.save();
        canvas.clipRect(photo.left, photo.bottom, photo.right, photo.bottom + bottom);
        canvas.scale(1, -1, 0, photo.bottom);
        canvas.drawBitmap(source, null, photo, photoPaint);
        canvas.restoreToCount(save);
        Paint fade = new Paint();
        fade.setShader(new LinearGradient(0, photo.bottom, 0, photo.bottom + bottom,
                0x850a1018, 0xf50a1018, Shader.TileMode.CLAMP));
        canvas.drawRect(photo.left, photo.bottom, photo.right, photo.bottom + bottom, fade);
    }
}
