package org.photowatermark.android;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.View;

/** 从已经完成调色的预览中抽样。挡住工作区时不在界面线程统计像素。 */
@SuppressLint("ViewConstructor")
final class ToneHistogram extends View {
    private final int[][] counts = new int[3][128];
    private final int[] colors;
    private final Path area = new Path();
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private Bitmap image;
    private int side;
    private int footer;
    private boolean dirty;
    private int peak;

    ToneHistogram(Context context, boolean dark) {
        super(context);
        setContentDescription("预览 RGB 直方图");
        colors = dark ? new int[]{0x9ffa7268, 0x9f60da9a, 0x9f70a0ff}
                : new int[]{0x95db4a42, 0x9536a05b, 0x95416be7};
    }

    void show(Bitmap bitmap, int inset, int bottom) {
        image = bitmap;
        side = inset;
        footer = bottom;
        dirty = true;
        invalidate();
    }

    private void count() {
        dirty = false;
        peak = 1;
        for (int[] channel : counts) java.util.Arrays.fill(channel, 0);
        int width = image.getWidth() - 2 * side;
        int height = image.getHeight() - side - footer;
        if (width <= 0 || height <= 0) return;
        int dx = Math.max(1, width / 180);
        int dy = Math.max(1, height / 130);
        int[] row = new int[width];
        for (int y = side; y < side + height; y += dy) {
            image.getPixels(row, 0, width, side, y, width, 1);
            for (int x = 0; x < width; x += dx) {
                for (int c = 0; c < 3; c++) {
                    int bin = row[x] >> (17 - c * 8) & 127;
                    peak = Math.max(peak, ++counts[c][bin]);
                }
            }
        }
    }

    @Override protected void onDraw(Canvas canvas) {
        if (image == null || image.isRecycled()) return;
        if (dirty) count();
        for (int c = 0; c < 3; c++) {
            area.reset();
            area.moveTo(0, getHeight());
            for (int i = 0; i < 128; i++) {
                float level = (float) Math.sqrt((double) counts[c][i] / peak);
                area.lineTo(i * getWidth() / 127f, getHeight() * (1 - .91f * level));
            }
            area.lineTo(getWidth(), getHeight());
            area.close();
            paint.setColor(colors[c]);
            canvas.drawPath(area, paint);
        }
    }
}
