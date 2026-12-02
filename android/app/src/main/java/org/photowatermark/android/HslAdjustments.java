package org.photowatermark.android;

record HslAdjustments(Adjustment red, Adjustment orange, Adjustment yellow, Adjustment green,
                      Adjustment aqua, Adjustment blue, Adjustment purple, Adjustment magenta) {
    static final HslAdjustments NONE = new HslAdjustments(new Adjustment[8]);

    record Adjustment(int hue, int saturation, int lightness) {
        static final Adjustment NONE = new Adjustment(0, 0, 0);

        boolean isNone() {
            return hue == 0 && saturation == 0 && lightness == 0;
        }
    }

    HslAdjustments {
        red = orNone(red);
        orange = orNone(orange);
        yellow = orNone(yellow);
        green = orNone(green);
        aqua = orNone(aqua);
        blue = orNone(blue);
        purple = orNone(purple);
        magenta = orNone(magenta);
    }

    HslAdjustments(Adjustment[] bands) {
        this(bands[0], bands[1], bands[2], bands[3], bands[4], bands[5], bands[6], bands[7]);
    }

    Adjustment adjustment(int index) {
        return switch (index) {
            case 0 -> red;
            case 1 -> orange;
            case 2 -> yellow;
            case 3 -> green;
            case 4 -> aqua;
            case 5 -> blue;
            case 6 -> purple;
            case 7 -> magenta;
            default -> throw new IndexOutOfBoundsException("色带索引 " + index);
        };
    }

    boolean isNone() {
        return red.isNone() && orange.isNone() && yellow.isNone() && green.isNone()
                && aqua.isNone() && blue.isNone() && purple.isNone() && magenta.isNone();
    }

    private static Adjustment orNone(Adjustment value) {
        return value == null ? Adjustment.NONE : value;
    }
}
