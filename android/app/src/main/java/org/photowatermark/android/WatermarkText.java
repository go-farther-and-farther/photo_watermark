package org.photowatermark.android;

import java.util.ArrayList;
import java.util.List;

final class WatermarkText {
    enum Position {
        TOP_LEFT("左上", 0f, 0f), TOP_CENTER("上方居中", .5f, 0f), TOP_RIGHT("右上", 1f, 0f),
        CENTER_LEFT("左侧居中", 0f, .5f), CENTER("正中央", .5f, .5f), CENTER_RIGHT("右侧居中", 1f, .5f),
        BOTTOM_LEFT("左下", 0f, 1f), BOTTOM_CENTER("下方居中", .5f, 1f), BOTTOM_RIGHT("右下", 1f, 1f),
        CUSTOM("自定义", 1f, 1f);

        final String label;
        final float x;
        final float y;

        Position(String label, float x, float y) {
            this.label = label;
            this.x = x;
            this.y = y;
        }

        Point point() {
            return new Point(x, y);
        }
    }

    enum Content {
        DEFAULT("随样式"), SIGNATURE("只显示签名"), CAMERA("相机和拍摄参数"),
        SIGNATURE_WITH_EXIF("签名和拍摄参数"), HIDDEN("不显示文字");

        final String label;

        Content(String label) {
            this.label = label;
        }
    }

    enum Font {
        DEFAULT("随样式", null), SANS("系统无衬线", null),
        PLAYFAIR("Playfair 斜体", "PlayfairDisplay-Italic.ttf"),
        MONTSERRAT("Montserrat 斜体", "Montserrat-Italic.ttf"),
        MA_SHAN_ZHENG("马善政楷书", "signature-fonts/MaShanZheng-Regular.ttf"),
        LONG_CANG("龙藏手写", "signature-fonts/LongCang-Regular.ttf");

        final String label;
        final String asset;

        Font(String label, String asset) {
            this.label = label;
            this.asset = asset;
        }
    }

    enum Ink {
        AUTO("随样式", 0xffffff), WHITE("白色", 0xffffff), BLACK("黑色", 0x101010),
        IVORY("象牙白", 0xfff1d6), GOLD("暖金色", 0xf6c76a);

        final String label;
        final int rgb;

        Ink(String label, int rgb) {
            this.label = label;
            this.rgb = rgb;
        }

        int colorOn(boolean lightFrame) {
            return this == AUTO && lightFrame ? BLACK.rgb : rgb;
        }
    }

    record Lines(String title, String detail) {}
    record Footer(String camera, String parameters, String signature) {
        List<String> rows() {
            List<String> rows = new ArrayList<>(3);
            if (!camera.isEmpty()) rows.add(camera);
            if (!parameters.isEmpty()) rows.add(parameters);
            if (!signature.isEmpty()) rows.add(signature);
            return rows;
        }
    }
    record Anchor(float x, float firstLineY) {}
    record Point(float x, float y) {}

    // 相对坐标以扣除安全边距和文字尺寸后的可移动范围为基准。
    record Travel(float inset, float width, float height) {
        Point origin(Point point) {
            Point p = bounded(point);
            return new Point(inset + width * p.x(), inset + height * p.y());
        }

        Point move(Point start, float dx, float dy) {
            return bounded(new Point(width > 0 ? start.x() + dx / width : start.x(),
                    height > 0 ? start.y() + dy / height : start.y()));
        }
    }

    private WatermarkText() {}

    static Point bounded(Point point) {
        return new Point(unit(point.x()), unit(point.y()));
    }

    static boolean nearGuide(float center, float guide, float tolerance) {
        return Math.abs(center - guide) <= tolerance;
    }

    private static float unit(float value) {
        return Float.isFinite(value) ? Math.max(0f, Math.min(1f, value)) : 1f;
    }

    static Lines lines(Content content, boolean showCameraByDefault, String signature,
                       String camera, String parameters) {
        Content effective = content == Content.DEFAULT
                ? (showCameraByDefault ? Content.SIGNATURE_WITH_EXIF : Content.SIGNATURE) : content;
        return switch (effective) {
            case CAMERA -> new Lines(camera, parameters);
            case SIGNATURE_WITH_EXIF -> new Lines(signature.isEmpty() ? camera : signature, parameters);
            case SIGNATURE, DEFAULT -> new Lines(signature, "");
            case HIDDEN -> new Lines("", "");
        };
    }

    static Footer footer(Content content, String signature, String camera, String parameters) {
        return switch (content) {
            case DEFAULT -> new Footer(camera, parameters, signature);
            case CAMERA -> new Footer(camera, parameters, "");
            case SIGNATURE -> new Footer("", "", signature);
            case SIGNATURE_WITH_EXIF -> signature.isEmpty()
                    ? new Footer(camera, parameters, "") : new Footer("", parameters, signature);
            case HIDDEN -> new Footer("", "", "");
        };
    }

    static Anchor anchor(int width, int height, float inset, float font, Position position, boolean twoLines) {
        float blockHeight = font * (twoLines ? 1.95f : 1f);
        return new Anchor(inset + (width - 2 * inset) * position.x,
                inset + Math.max(0, height - 2 * inset - blockHeight) * position.y + font * .5f);
    }
}
