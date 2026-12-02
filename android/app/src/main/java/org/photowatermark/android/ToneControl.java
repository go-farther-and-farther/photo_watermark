package org.photowatermark.android;

enum ToneControl {
    EXPOSURE("exposure", "曝光", -200, 200, 0),
    CONTRAST("contrast", "对比度"),
    HIGHLIGHTS("highlights", "高光"),
    SHADOWS("shadows", "阴影"),
    WHITES("whites", "白色色阶"),
    BLACKS("blacks", "黑色色阶"),
    BRIGHTNESS("brightness", "亮度"),
    TEMPERATURE("temperature", "色温"),
    TINT("tint", "色偏"),
    VIBRANCE("vibrance", "自然饱和度"),
    SATURATION("saturation", "饱和度"),
    RED_HUE("red_hue", "色相"),
    RED_SAT("red_sat", "饱和度"),
    RED_LIGHT("red_light", "明度"),
    ORANGE_HUE("orange_hue", "色相"),
    ORANGE_SAT("orange_sat", "饱和度"),
    ORANGE_LIGHT("orange_light", "明度"),
    YELLOW_HUE("yellow_hue", "色相"),
    YELLOW_SAT("yellow_sat", "饱和度"),
    YELLOW_LIGHT("yellow_light", "明度"),
    GREEN_HUE("green_hue", "色相"),
    GREEN_SAT("green_sat", "饱和度"),
    GREEN_LIGHT("green_light", "明度"),
    AQUA_HUE("aqua_hue", "色相"),
    AQUA_SAT("aqua_sat", "饱和度"),
    AQUA_LIGHT("aqua_light", "明度"),
    BLUE_HUE("blue_hue", "色相"),
    BLUE_SAT("blue_sat", "饱和度"),
    BLUE_LIGHT("blue_light", "明度"),
    PURPLE_HUE("purple_hue", "色相"),
    PURPLE_SAT("purple_sat", "饱和度"),
    PURPLE_LIGHT("purple_light", "明度"),
    MAGENTA_HUE("magenta_hue", "色相"),
    MAGENTA_SAT("magenta_sat", "饱和度"),
    MAGENTA_LIGHT("magenta_light", "明度"),
    GRADE_SHADOW_HUE("grade_shadow_hue", "色相", 0, 360, 0),
    GRADE_SHADOW_SAT("grade_shadow_sat", "饱和度", 0, 100, 0),
    GRADE_MID_HUE("grade_mid_hue", "色相", 0, 360, 0),
    GRADE_MID_SAT("grade_mid_sat", "饱和度", 0, 100, 0),
    GRADE_HIGH_HUE("grade_high_hue", "色相", 0, 360, 0),
    GRADE_HIGH_SAT("grade_high_sat", "饱和度", 0, 100, 0),
    GRADE_BLEND("grade_blend", "混合", 0, 100, 50),
    GRADE_BALANCE("grade_balance", "平衡");

    enum Group {
        PRESET("预设"), LIGHT("光线", EXPOSURE, CONTRAST, HIGHLIGHTS, SHADOWS, WHITES, BLACKS, BRIGHTNESS),
        COLOR("颜色", TEMPERATURE, TINT, VIBRANCE, SATURATION),
        CURVE("曲线");

        final String label;
        private final ToneControl[] controls;

        Group(String label, ToneControl... controls) {
            this.label = label;
            this.controls = controls;
        }

        ToneControl[] controls() { return controls.clone(); }
    }

    enum Band {
        RED("红", 0xffe55752, RED_HUE, RED_SAT, RED_LIGHT),
        ORANGE("橙", 0xfff29654, ORANGE_HUE, ORANGE_SAT, ORANGE_LIGHT),
        YELLOW("黄", 0xffe8c143, YELLOW_HUE, YELLOW_SAT, YELLOW_LIGHT),
        GREEN("绿", 0xff78af53, GREEN_HUE, GREEN_SAT, GREEN_LIGHT),
        AQUA("浅绿", 0xff4dbba4, AQUA_HUE, AQUA_SAT, AQUA_LIGHT),
        BLUE("蓝", 0xff528cda, BLUE_HUE, BLUE_SAT, BLUE_LIGHT),
        PURPLE("紫", 0xff9f71da, PURPLE_HUE, PURPLE_SAT, PURPLE_LIGHT),
        MAGENTA("洋红", 0xffd962a2, MAGENTA_HUE, MAGENTA_SAT, MAGENTA_LIGHT);

        final String label;
        final int color;
        private final ToneControl[] controls;

        Band(String label, int color, ToneControl... controls) {
            this.label = label;
            this.color = color;
            this.controls = controls;
        }

        ToneControl[] controls() { return controls.clone(); }
    }

    enum Grade {
        SHADOW("阴影", GRADE_SHADOW_HUE, GRADE_SHADOW_SAT),
        MID("中间调", GRADE_MID_HUE, GRADE_MID_SAT),
        HIGH("高光", GRADE_HIGH_HUE, GRADE_HIGH_SAT);

        final String label;
        final ToneControl hue;
        final ToneControl saturation;

        Grade(String label, ToneControl hue, ToneControl saturation) {
            this.label = label;
            this.hue = hue;
            this.saturation = saturation;
        }
    }

    final String key;
    final String label;
    final int min;
    final int max;
    final int defaultValue;

    ToneControl(String key, String label) {
        this(key, label, -100, 100, 0);
    }

    ToneControl(String key, String label, int min, int max, int defaultValue) {
        this.key = key;
        this.label = label;
        this.min = min;
        this.max = max;
        this.defaultValue = defaultValue;
    }

    boolean affectsDevelop() {
        return this == EXPOSURE || this == TEMPERATURE || this == TINT;
    }
}
