package org.photowatermark.android;

import java.util.Locale;

/** 只负责界面色值，照片渲染和水印设置各自独立。 */
record EditorAppearance(Preset preset, Custom custom) {
    private static final int BLACK = 0xff000000;
    private static final int WHITE = 0xffffffff;
    static final Custom DEFAULT_CUSTOM = new Custom(0xfff5f3f9, 0xff5947ae, 0xff191723);

    record Custom(int background, int accent, int viewfinder) {
        Custom {
            background |= 0xff000000;
            accent |= 0xff000000;
            viewfinder |= 0xff000000;
        }
    }

    enum Preset {
        GRAPHITE("石墨", new Custom(0xff0b0c0e, 0xffffbd69, 0xff0b0c0e)),
        NIGHT("夜蓝", new Custom(0xff101522, 0xffb5c9ff, 0xff0b101a)),
        PINE("松绿", new Custom(0xff14201c, 0xffa4d4ba, 0xff0d1814)),
        CORAL("珊瑚", new Custom(0xff201618, 0xffffa39c, 0xff160f10)),
        IRIS("鸢尾", new Custom(0xff181624, 0xffbba7ff, 0xff100f19)),
        SAND("暖砂", new Custom(0xfff4ece2, 0xff93462d, 0xff25201c)),
        MIST("雾紫", DEFAULT_CUSTOM),
        CUSTOM("自定义", DEFAULT_CUSTOM);

        final String label;
        final Custom colors;

        Preset(String label, Custom colors) {
            this.label = label;
            this.colors = colors;
        }
    }

    static EditorAppearance restore(String key, int background, int accent, int viewfinder) {
        Preset preset = Preset.GRAPHITE;
        for (Preset value : Preset.values()) {
            if (value.name().equals(key)) preset = value;
        }
        return new EditorAppearance(preset, new Custom(background, accent, viewfinder));
    }

    Custom source() {
        return preset == Preset.CUSTOM ? custom : preset.colors;
    }

    Palette palette() { return new Palette(source()); }

    static Integer parseHex(String value) {
        String text = value.trim();
        if (text.startsWith("#")) text = text.substring(1);
        return text.matches("[0-9a-fA-F]{6}") ? 0xff000000 | Integer.parseInt(text, 16) : null;
    }

    static String hex(int color) { return String.format(Locale.ROOT, "#%06X", color & 0xffffff); }

    static final class Palette {
        final int background;
        final int surface;
        final int canvas;
        final int selected;
        final int border;
        final int ink;
        final int muted;
        final int accent;
        final int onAccent;
        final int ripple;
        final int viewfinder;
        final int onViewfinder;
        final boolean dark;

        Palette(Custom colors) {
            background = colors.background();
            int neutral = contrastingInk(background);
            dark = neutral == WHITE;
            int card = mix(background, WHITE, dark ? .045 : .95);
            surface = contrast(neutral, card) >= 4.5 ? card : background;
            int recessed = mix(background, neutral, .038);
            canvas = contrast(neutral, recessed) >= 4.5 ? recessed : background;
            int active = mix(surface, colors.accent(), dark ? .15 : .12);
            selected = contrast(neutral, active) >= 4.5 ? active : surface;
            int preferredInk = dark ? 0xfff4f4f5 : 0xff282439;
            ink = readable(preferredInk, neutral, background, surface, canvas, selected);
            muted = readable(mix(surface, ink, dark ? .72 : .70), neutral, background, surface, canvas, selected);
            border = mix(surface, neutral, dark ? .17 : .13);
            accent = readable(colors.accent(), neutral, background, surface, canvas, selected);
            onAccent = contrastingInk(accent);
            ripple = (accent & 0xffffff) | 0x24000000;
            viewfinder = colors.viewfinder();
            onViewfinder = contrastingInk(viewfinder);
        }

        int readableTone(int color) {
            return readable(color, dark ? WHITE : BLACK, surface, canvas);
        }
    }

    private static int readable(int requested, int neutral, int... backgrounds) {
        for (int step = 0; step < 20; step++) {
            int trial = mix(requested, neutral, step / 20.0);
            boolean clear = true;
            for (int background : backgrounds) {
                if (contrast(trial, background) < 4.5) {
                    clear = false;
                    break;
                }
            }
            if (clear) return trial;
        }
        return neutral;
    }

    private static int contrastingInk(int background) {
        return contrast(WHITE, background) >= contrast(BLACK, background) ? WHITE : BLACK;
    }

    private static int mix(int from, int to, double amount) {
        int result = 0xff000000;
        for (int shift = 0; shift <= 16; shift += 8) {
            int start = (from >>> shift) & 255;
            int end = (to >>> shift) & 255;
            result |= (int) Math.round(start + (end - start) * amount) << shift;
        }
        return result;
    }

    static double contrast(int first, int second) {
        double a = luminance(first);
        double b = luminance(second);
        return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    }

    private static double luminance(int color) {
        return .2126 * linear((color >>> 16) & 255) + .7152 * linear((color >>> 8) & 255)
                + .0722 * linear(color & 255);
    }

    private static double linear(int value) {
        double srgb = value / 255.0;
        return srgb <= .04045 ? srgb / 12.92 : Math.pow((srgb + .055) / 1.055, 2.4);
    }
}
