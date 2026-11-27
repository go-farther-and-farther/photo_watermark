package org.photowatermark.android;

record ColorAdjustments(Preset preset, int strength, int brightness, int contrast, int saturation,
                        int exposure, int highlights, int shadows, int temperature, int tint, HslAdjustments hsl) {
    enum Preset {
        ORIGINAL("原色", 1f, 1f, 1f, 1f, 1f),
        WARM("暖色", 1.10f, 1.015f, .84f, 1f, 1f),
        COOL("冷色", .88f, 1.015f, 1.13f, 1f, 1f),
        MONO("黑白", 1f, 1f, 1f, 0f, 1f),
        SOFT("柔和", 1.018f, 1f, .98f, .78f, .82f),
        VIVID("鲜艳", 1f, 1f, 1f, 1.30f, 1.10f),
        PORTRAIT("人像柔调", 1.045f, 1.015f, .98f, .90f, .91f),
        VINTAGE("复古暖调", 1.09f, 1.025f, .84f, .62f, .87f),
        CINEMA("电影冷调", .93f, 1.025f, 1.08f, .82f, 1.17f),
        DRAMATIC_MONO("高反差黑白", 1f, 1f, 1f, 0f, 1.32f),
        MUTED("低饱和", 1f, 1f, 1f, .47f, .96f);

        final String label;
        final float red;
        final float green;
        final float blue;
        final float saturation;
        final float contrast;

        Preset(String label, float red, float green, float blue, float saturation, float contrast) {
            this.label = label;
            this.red = red;
            this.green = green;
            this.blue = blue;
            this.saturation = saturation;
            this.contrast = contrast;
        }
    }

    static final ColorAdjustments DEFAULT = new ColorAdjustments(Preset.ORIGINAL, 70, 0);

    ColorAdjustments(Preset preset, int strength, int brightness) {
        this(preset, strength, brightness, 0, 0);
    }

    ColorAdjustments(Preset preset, int strength, int brightness, int contrast, int saturation) {
        this(preset, strength, brightness, contrast, saturation, 0, 0, 0, 0, 0);
    }

    ColorAdjustments(Preset preset, int strength, int brightness, int contrast, int saturation,
                     int exposure, int highlights, int shadows, int temperature, int tint) {
        this(preset, strength, brightness, contrast, saturation, exposure, highlights, shadows,
                temperature, tint, HslAdjustments.NONE);
    }

    // Android 使用 4×5 RGBA 矩阵。相片和背景绘制时应用，文字与字标保持原色。
    float[] matrix() {
        float weight = Math.max(0, Math.min(strength, 100)) / 100f;
        float light = bounded(brightness) * .42f;
        if (light == 0 && contrast == 0 && saturation == 0 && temperature == 0 && tint == 0
                && (weight == 0 || preset == Preset.ORIGINAL)) {
            return null;
        }
        float sat = mix(preset.saturation, weight) * (1 + bounded(saturation) / 100f);
        float slope = mix(preset.contrast, weight) * (1 + bounded(contrast) * .006f);
        float offset = light + 128 * (1 - slope);
        float warmth = bounded(temperature) * .0024f;
        float magenta = bounded(tint) * .0016f;
        float[] gain = {mix(preset.red, weight) * (1 + warmth + magenta / 2),
                mix(preset.green, weight) * (1 - magenta),
                mix(preset.blue, weight) * (1 - warmth + magenta / 2)};
        float[] luminance = {.213f, .715f, .072f};
        float[] matrix = new float[20];
        for (int out = 0; out < 3; out++) {
            for (int in = 0; in < 3; in++) {
                float channel = (1 - sat) * luminance[in] + (in == out ? sat : 0);
                matrix[out * 5 + in] = channel * slope * gain[out];
            }
            matrix[out * 5 + 4] = offset;
        }
        matrix[18] = 1;
        return matrix;
    }

    int[] toneCurve() {
        return toneCurve(exposure, highlights, shadows);
    }

    static int[] toneCurve(int exposure, int highlights, int shadows) {
        if (exposure == 0 && highlights == 0 && shadows == 0) {
            return null;
        }
        double multiplier = Math.pow(2, Math.max(-200, Math.min(exposure, 200)) / 100.0);
        double highlightAmount = bounded(highlights) * .002;
        double shadowAmount = bounded(shadows) * .002;
        int[] curve = new int[256];
        for (int i = 0; i < curve.length; i++) {
            double srgb = i / 255.0;
            double linear = srgb <= .04045 ? srgb / 12.92 : Math.pow((srgb + .055) / 1.055, 2.4);
            linear *= multiplier;
            double value = linear <= .0031308 ? linear * 12.92 : 1.055 * Math.pow(linear, 1 / 2.4) - .055;
            double upper = Math.max(0, Math.min(1, (value - .5) * 2));
            double lower = Math.max(0, 1 - value * 2);
            value += highlightAmount * upper * upper
                    + shadowAmount * 4 * Math.max(0, value) * lower * lower;
            curve[i] = (int) Math.round(255 * Math.max(0, Math.min(1, value)));
        }
        return curve;
    }

    private static int bounded(int value) {
        return Math.max(-100, Math.min(value, 100));
    }

    private static float mix(float gain, float weight) {
        return 1 + (gain - 1) * weight;
    }
}
