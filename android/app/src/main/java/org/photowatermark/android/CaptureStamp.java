package org.photowatermark.android;

import java.time.DateTimeException;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.Locale;
import java.util.Map;

/** 时间印只读照片的本地拍摄时间，缺失的日期或时分不推测。 */
final class CaptureStamp {
    private CaptureStamp() {}

    static String read(Map<String, String> tags) {
        for (String key : new String[]{"DateTimeOriginal", "DateTimeDigitized"}) {
            String value = normalize(tags.getOrDefault(key, ""));
            if (!value.isEmpty()) return value;
        }
        return "";
    }

    static String normalize(String input) {
        String value = input.trim().replaceAll("\\s+", " ");
        if (!value.matches("[0-9]{4}[-:/][0-9]{2}[-:/][0-9]{2}( [0-9]{2}:[0-9]{2}(:[0-9]{2})?)?")) return "";
        try {
            LocalDate date = LocalDate.parse(value.substring(0, 10).replace(':', '-').replace('/', '-'));
            if (date.getYear() < 1) return "";
            if (value.length() == 10) return date.toString();
            LocalTime time = LocalTime.parse(value.substring(11));
            return date + " " + time.format(DateTimeFormatter.ofPattern("HH:mm", Locale.ROOT));
        } catch (DateTimeException invalid) {
            return "";
        }
    }

    static String display(String normalized, boolean dateOnly) {
        if (normalized.isEmpty()) return "";
        int end = dateOnly ? 10 : normalized.length();
        return "'" + normalized.substring(2, end).replace('-', ' ');
    }
}
