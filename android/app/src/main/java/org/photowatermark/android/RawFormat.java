package org.photowatermark.android;

import androidx.exifinterface.media.ExifInterface;

import java.util.Locale;
import java.util.Set;

final class RawFormat {
    static final String DEVELOPED_MIME = "image/x-photo-watermark-developed";
    private static final Set<String> EXTENSIONS = Set.of(
            "dng", "nef", "nrw", "arw", "cr2", "cr3", "raf", "orf", "rw2", "pef", "srw");
    private static final Set<String> MIME_TYPES = Set.of(
            "image/x-adobe-dng", "image/x-dcraw", "image/x-raw", "image/x-nikon-nef",
            "image/x-nikon-nrw", "image/x-sony-arw", "image/x-canon-cr2", "image/x-canon-cr3",
            "image/x-fuji-raf", "image/x-olympus-orf", "image/x-panasonic-rw2",
            "image/x-pentax-pef", "image/x-samsung-srw", "image/dng");

    private RawFormat() {}

    enum DecodeKind {
        NONE(""), DEVELOPED("RAW · 传感器显影"), DNG("RAW · DNG 显影（系统）"),
        JPEG_PREVIEW("RAW · 内嵌 JPEG 预览"),
        SYSTEM("RAW · 系统解码，像素来源未确认");

        final String label;

        DecodeKind(String label) {
            this.label = label;
        }
    }

    static DecodeKind decodeKind(String decodedMime) {
        if (DEVELOPED_MIME.equals(decodedMime)) {
            return DecodeKind.DEVELOPED;
        }
        if ("image/x-adobe-dng".equals(decodedMime)) {
            return DecodeKind.DNG;
        }
        return "image/jpeg".equals(decodedMime) ? DecodeKind.JPEG_PREVIEW : DecodeKind.SYSTEM;
    }

    static boolean useHalfSize(int width, int height, int targetWidth, int targetHeight) {
        return targetWidth <= (width + 1) / 2 && targetHeight <= (height + 1) / 2;
    }

    /** 强制半尺寸显影时，把目标限制在传感器长边的一半以内，避免拿半尺寸输出再放大。 */
    static int[] developTarget(int sourceWidth, int sourceHeight, int[] target, boolean forceHalf) {
        if (!forceHalf) {
            return target;
        }
        return WatermarkRules.fitInside(target[0], target[1], (Math.max(sourceWidth, sourceHeight) + 1) / 2);
    }

    static boolean needsPreviewAxisSwap(String mime, int orientation, int rawWidth, int rawHeight,
                                        int decodedWidth, int decodedHeight) {
        // 方向要求交换横纵轴，且系统返回的轴向与未转正的 RAW 一致，才补做变换。
        return "image/jpeg".equals(mime)
                && orientation >= ExifInterface.ORIENTATION_TRANSPOSE
                && orientation <= ExifInterface.ORIENTATION_ROTATE_270
                && rawWidth > 0 && rawHeight > 0 && rawWidth != rawHeight
                && Integer.compare(rawWidth, rawHeight) == Integer.compare(decodedWidth, decodedHeight);
    }

    static boolean matches(String filename, String mime) {
        int dot = filename.lastIndexOf('.');
        return (dot >= 0 && EXTENSIONS.contains(filename.substring(dot + 1).toLowerCase(Locale.ROOT)))
                || (mime != null && MIME_TYPES.contains(mime.toLowerCase(Locale.ROOT)));
    }
}
