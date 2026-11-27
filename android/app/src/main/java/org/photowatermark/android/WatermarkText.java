package org.photowatermark.android;

final class WatermarkText {
    enum Position {
        TOP_LEFT("左上", 0f, 0f), TOP_CENTER("上方居中", .5f, 0f), TOP_RIGHT("右上", 1f, 0f),
        CENTER_LEFT("左侧居中", 0f, .5f), CENTER("正中央", .5f, .5f), CENTER_RIGHT("右侧居中", 1f, .5f),
        BOTTOM_LEFT("左下", 0f, 1f), BOTTOM_CENTER("下方居中", .5f, 1f), BOTTOM_RIGHT("右下", 1f, 1f);

        final String label;
        final float x;
        final float y;

        Position(String label, float x, float y) {
            this.label = label;
            this.x = x;
            this.y = y;
        }
    }

    enum Content {
        DEFAULT("随样式"), SIGNATURE("只显示签名"), CAMERA("相机和拍摄参数"),
        SIGNATURE_WITH_EXIF("签名和拍摄参数");

        final String label;

        Content(String label) {
            this.label = label;
        }
    }

    enum Font {
        DEFAULT("随样式", null), SANS("系统无衬线", null),
        PLAYFAIR("Playfair 斜体", "PlayfairDisplay-Italic.ttf"),
        MONTSERRAT("Montserrat 斜体", "Montserrat-Italic.ttf");

        final String label;
        final String asset;

        Font(String label, String asset) {
            this.label = label;
            this.asset = asset;
        }
    }

    enum Ink {
        WHITE("白色", 0xffffff), BLACK("黑色", 0x101010),
        IVORY("象牙白", 0xfff1d6), GOLD("暖金色", 0xf6c76a);

        final String label;
        final int rgb;

        Ink(String label, int rgb) {
            this.label = label;
            this.rgb = rgb;
        }
    }

    record Lines(String title, String detail) {}
    record Anchor(float x, float firstLineY) {}

    private WatermarkText() {}

    static Lines lines(Content content, boolean showCameraByDefault, String signature,
                       String camera, String parameters) {
        Content effective = content == Content.DEFAULT
                ? (showCameraByDefault ? Content.SIGNATURE_WITH_EXIF : Content.SIGNATURE) : content;
        return switch (effective) {
            case CAMERA -> new Lines(camera, parameters);
            case SIGNATURE_WITH_EXIF -> new Lines(signature.isEmpty() ? camera : signature, parameters);
            case SIGNATURE, DEFAULT -> new Lines(signature, "");
        };
    }

    static Anchor anchor(int width, int height, float inset, float font, Position position, boolean twoLines) {
        float blockHeight = font * (twoLines ? 1.95f : 1f);
        return new Anchor(inset + (width - 2 * inset) * position.x,
                inset + Math.max(0, height - 2 * inset - blockHeight) * position.y + font * .5f);
    }
}
