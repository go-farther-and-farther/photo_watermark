package org.photowatermark.android;

record CardOptions(int fields, String manualCamera, Theme theme) {
    static final int CAMERA = 1;
    static final int LENS = 2;
    static final int PARAMETERS = 4;
    static final int DATE = 8;
    static final int SIGNATURE = 16;
    static final int LOGO = 32;
    static final CardOptions DEFAULT = new CardOptions(CAMERA | PARAMETERS | SIGNATURE | LOGO, "", Theme.AUTO);

    enum Theme {
        AUTO("随样式"), LIGHT("浅色"), DARK("深色");
        final String label;

        Theme(String label) {
            this.label = label;
        }
    }

    boolean has(int field) {
        return (fields & field) != 0;
    }

    String camera(String detected) {
        return !has(CAMERA) ? "" : detected.isEmpty() ? manualCamera : detected;
    }
}
