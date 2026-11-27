package org.photowatermark.android;

record HslAdjustments(int orangeHue, int orangeSat, int orangeLight,
                      int greenHue, int greenSat, int greenLight,
                      int blueHue, int blueSat, int blueLight) {
    static final HslAdjustments NONE = new HslAdjustments(0, 0, 0, 0, 0, 0, 0, 0, 0);

    // HSL 配色使用平滑色相窗口，并保护低饱和区域。
    int apply(int pixel) {
        float r = ((pixel >>> 16) & 255) / 255f;
        float g = ((pixel >>> 8) & 255) / 255f;
        float b = (pixel & 255) / 255f;
        float max = Math.max(r, Math.max(g, b));
        float min = Math.min(r, Math.min(g, b));
        float chroma = max - min;
        if (chroma == 0) {
            return pixel;
        }
        float light = (max + min) / 2;
        float sat = chroma / (1 - Math.abs(2 * light - 1));
        float hue = (max == r ? (g - b) / chroma
                : max == g ? 2 + (b - r) / chroma : 4 + (r - g) / chroma) * 60;
        float protection = smooth(sat / .16f);
        float orange = (orangeHue | orangeSat | orangeLight) == 0 ? 0 : weight(hue, 24, 48) * protection;
        float green = (greenHue | greenSat | greenLight) == 0 ? 0 : weight(hue, 115, 55) * protection;
        float blue = (blueHue | blueSat | blueLight) == 0 ? 0 : weight(hue, 218, 62) * protection;
        if (orange + green + blue == 0) {
            return pixel;
        }
        hue += .38f * (orangeHue * orange + greenHue * green + blueHue * blue);
        sat = clamp(sat * (1 + (orangeSat * orange + greenSat * green + blueSat * blue) / 100));
        light = clamp(light + .0028f * (orangeLight * orange + greenLight * green + blueLight * blue));
        float amplitude = (1 - Math.abs(2 * light - 1)) * sat;
        float floor = light - amplitude / 2;
        return (pixel & 0xff000000) | channel(hue, 0, amplitude, floor) << 16
                | channel(hue, 8, amplitude, floor) << 8 | channel(hue, 4, amplitude, floor);
    }

    private static int channel(float hue, int offset, float amplitude, float floor) {
        float k = (offset + hue / 30 + 12) % 12;
        float signal = 1 - clamp((Math.min(k - 3, 9 - k) + 1) / 2);
        return Math.round(255 * clamp(floor + amplitude * signal));
    }

    private static float weight(float hue, float center, float width) {
        float distance = Math.abs((hue - center + 540) % 360 - 180);
        return smooth(1 - distance / width);
    }

    private static float smooth(float value) {
        float t = clamp(value);
        return t * t * (3 - 2 * t);
    }

    private static float clamp(float value) {
        return Math.max(0, Math.min(1, value));
    }
}
