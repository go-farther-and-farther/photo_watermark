package org.photowatermark.android;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.Function;

final class PhotoExif {
    private static final String[] SHOOTING_TAGS = {
            "Make", "Model", "LensMake", "LensModel", "ExposureTime", "FNumber",
            "PhotographicSensitivity", "ExposureBiasValue", "ExposureProgram", "ExposureMode",
            "ShutterSpeedValue", "ApertureValue", "MaxApertureValue", "FocalLength",
            "FocalLengthIn35mmFilm", "MeteringMode", "WhiteBalance", "Flash",
            "DateTime", "DateTimeOriginal", "DateTimeDigitized",
            "OffsetTime", "OffsetTimeOriginal", "OffsetTimeDigitized",
            "SubSecTime", "SubSecTimeOriginal", "SubSecTimeDigitized"
    };

    private PhotoExif() {}

    static String previewNote(String model, String parameters) {
        if (parameters.isEmpty()) {
            return model.isEmpty() ? "这张照片未读取到相机和曝光信息" : "这张照片未读取到曝光信息";
        }
        return model.isEmpty() ? "有拍摄参数 · 缺少相机型号" : "";
    }

    static Map<String, String> collect(Function<String, String> readTag) {
        Map<String, String> result = new LinkedHashMap<>();
        for (String tag : SHOOTING_TAGS) {
            String value = readTag.apply(tag);
            if (value != null && !value.trim().isEmpty()) {
                result.put(tag, value);
            }
        }
        return result;
    }

    static Map<String, String> forOutput(Map<String, String> source, int width, int height, boolean keepExif) {
        if (!keepExif) {
            return Collections.emptyMap();
        }
        Map<String, String> result = collect(source::get);
        if (result.isEmpty()) {
            return result;
        }
        // 导出像素已经转正，旧的方向和大小不能继续写入成品。
        result.put("Orientation", "1");
        result.put("ImageWidth", Integer.toString(width));
        result.put("ImageLength", Integer.toString(height));
        result.put("PixelXDimension", Integer.toString(width));
        result.put("PixelYDimension", Integer.toString(height));
        return result;
    }
}
