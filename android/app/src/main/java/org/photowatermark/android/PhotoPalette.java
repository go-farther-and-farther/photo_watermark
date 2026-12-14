package org.photowatermark.android;

import java.util.Arrays;

/** 把照片样本按亮度分成五组，再按颜色距离微调色块。 */
final class PhotoPalette {
    static final int COUNT = 5;
    private PhotoPalette() {}

    static int[] extract(int[] samples) {
        int[] colors = new int[COUNT];
        if (samples.length == 0) return colors;
        Integer[] sorted = new Integer[samples.length];
        for (int i = 0; i < samples.length; i++) sorted[i] = samples[i];
        Arrays.sort(sorted, java.util.Comparator.comparingInt(PhotoPalette::luminance));
        for (int i = 0; i < COUNT; i++) colors[i] = sorted[(2 * i + 1) * sorted.length / (COUNT * 2)];
        for (int step = 0; step < 5; step++) {
            int[] red = new int[COUNT], green = new int[COUNT], blue = new int[COUNT], totals = new int[COUNT];
            for (int pixel : samples) {
                int r = pixel >> 16 & 255, g = pixel >> 8 & 255, b = pixel & 255;
                int best = 0, nearest = Integer.MAX_VALUE;
                for (int i = 0; i < COUNT; i++) {
                    int dr = r - (colors[i] >> 16 & 255);
                    int dg = g - (colors[i] >> 8 & 255);
                    int db = b - (colors[i] & 255);
                    int distance = dr * dr + dg * dg + db * db;
                    if (distance < nearest) {
                        nearest = distance;
                        best = i;
                    }
                }
                red[best] += r;
                green[best] += g;
                blue[best] += b;
                totals[best]++;
            }
            for (int i = 0; i < COUNT; i++) {
                int count = totals[i];
                if (count != 0) colors[i] = 0xff000000 | red[i] / count << 16 | green[i] / count << 8 | blue[i] / count;
            }
        }
        for (int i = 1; i < COUNT; i++) {
            for (int k = i; k > 0 && luminance(colors[k]) < luminance(colors[k - 1]); k--) {
                int temp = colors[k];
                colors[k] = colors[k - 1];
                colors[k - 1] = temp;
            }
        }
        return colors;
    }

    private static int luminance(int color) {
        return 213 * (color >> 16 & 255) + 715 * (color >> 8 & 255) + 72 * (color & 255);
    }
}
