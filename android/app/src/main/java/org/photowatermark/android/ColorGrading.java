package org.photowatermark.android;

record ColorGrading(int shadowHue, int shadowSaturation, int midHue, int midSaturation,
                    int highlightHue, int highlightSaturation, int blend, int balance) {
    static final ColorGrading NONE = new ColorGrading(0, 0, 0, 0, 0, 0, 50, 0);

    ColorGrading {
        shadowHue = Math.floorMod(shadowHue, 360);
        midHue = Math.floorMod(midHue, 360);
        highlightHue = Math.floorMod(highlightHue, 360);
        shadowSaturation = clamp(shadowSaturation, 0, 100);
        midSaturation = clamp(midSaturation, 0, 100);
        highlightSaturation = clamp(highlightSaturation, 0, 100);
        blend = clamp(blend, 0, 100);
        balance = clamp(balance, -100, 100);
    }

    boolean isNone() {
        return shadowSaturation == 0 && midSaturation == 0 && highlightSaturation == 0;
    }

    int[][] lut() {
        double[] shadow = direction(shadowHue, shadowSaturation);
        double[] mid = direction(midHue, midSaturation);
        double[] high = direction(highlightHue, highlightSaturation);
        double b1 = .25 - .10 * (balance / 100.0);
        double b2 = .75 - .20 * (balance / 100.0);
        double transition = .02 + .23 * (blend / 100.0);
        int[][] table = new int[3][256];
        for (int i = 0; i < 256; i++) {
            double v = i / 255.0;
            double s = smooth((v - (b1 - transition)) / (2 * transition));
            double h = smooth((v - (b2 - transition)) / (2 * transition));
            double mask = (1 - smooth((v - .85) / .15)) * smooth(v / .08);
            double ws = 1 - s, wm = s * (1 - h), wh = s * h;
            int red = (int) Math.round(.58 * (shadow[0] * ws + mid[0] * wm + high[0] * wh) * mask);
            int blue = (int) Math.round(.58 * (shadow[1] * ws + mid[1] * wm + high[1] * wh) * mask);
            // 按舍入后的红蓝增量反算绿色，尽量保持亮度。
            table[0][i] = red;
            table[1][i] = -Math.floorDiv(2 * (213 * red + 72 * blue) + 715, 1430);
            table[2][i] = blue;
        }
        return table;
    }

    static int apply(int pixel, int[] red, int[] green, int[] blue) {
        int r = (pixel >>> 16) & 255;
        int g = (pixel >>> 8) & 255;
        int b = pixel & 255;
        int luma = (213 * r + 715 * g + 72 * b + 500) / 1000;
        return (pixel & 0xff000000) | clamp(r + red[luma], 0, 255) << 16
                | clamp(g + green[luma], 0, 255) << 8 | clamp(b + blue[luma], 0, 255);
    }

    private static double[] direction(int hue, int saturation) {
        double sector = hue / 60.0;
        double x = 1 - Math.abs(sector % 2 - 1);
        double[] rgb = switch ((int) sector) {
            case 0 -> new double[]{1, x, 0};
            case 1 -> new double[]{x, 1, 0};
            case 2 -> new double[]{0, 1, x};
            case 3 -> new double[]{0, x, 1};
            case 4 -> new double[]{x, 0, 1};
            default -> new double[]{1, 0, x};
        };
        double luma = .213 * rgb[0] + .715 * rgb[1] + .072 * rgb[2];
        double r = rgb[0] - luma, b = rgb[2] - luma;
        double length = Math.sqrt(r * r + b * b);
        return length < 1e-12 ? new double[2] : new double[]{saturation * r / length, saturation * b / length};
    }

    private static double smooth(double value) {
        double x = Math.max(0, Math.min(1, value));
        return x * x * (3 - 2 * x);
    }

    private static int clamp(int value, int min, int max) {
        return Math.max(min, Math.min(max, value));
    }
}
