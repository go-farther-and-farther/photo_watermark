package org.photowatermark.android;

import java.util.ArrayList;
import java.util.List;

record PhotoWatermarkInfo(String make, String model, String focal, String aperture, String shutter, String iso) {
    static PhotoWatermarkInfo fromReadValues(String make, String model, String parameters) {
        String focal = "", aperture = "", shutter = "", iso = "";
        for (String badge : WatermarkRules.parameterBadges(parameters)) {
            if (badge.endsWith("mm")) {
                focal = badge;
            } else if (badge.startsWith("f/")) {
                aperture = badge;
            } else if (badge.startsWith("ISO ")) {
                iso = badge;
            } else {
                shutter = badge;
            }
        }
        return new PhotoWatermarkInfo(make, model, focal, aperture, shutter, iso);
    }

    static PhotoWatermarkInfo fromFields(String[] fields) {
        String focal = clean(fields[2]);
        String aperture = clean(fields[3]);
        String shutter = clean(fields[4]);
        String iso = clean(fields[5]);
        return new PhotoWatermarkInfo(clean(fields[0]), clean(fields[1]),
                decimal(focal) ? focal + "mm" : focal,
                decimal(aperture) ? "f/" + aperture : aperture,
                decimal(shutter) || shutter.matches("[0-9]+/[0-9]+") ? shutter + "s" : shutter,
                iso.matches("[0-9]+") ? "ISO " + iso : iso);
    }

    String summary(String filename) {
        String title = WatermarkRules.cameraTitle(make, model);
        if (title.isBlank()) return filename;
        return focal.isBlank() ? title : title + "  ·  " + focal.replace("mm", " mm").replace("  mm", " mm");
    }

    String[] fields() {
        return new String[]{make, model, focal, aperture, shutter, iso};
    }

    String parameters() {
        List<String> parts = new ArrayList<>(4);
        for (String value : List.of(focal, aperture, shutter, iso)) {
            if (!value.isEmpty()) parts.add(value);
        }
        return String.join("  ", parts);
    }

    private static String clean(String value) {
        return value.replaceAll("\\s+", " ").trim();
    }

    private static boolean decimal(String value) {
        return value.matches("[0-9]+(\\.[0-9]+)?|\\.[0-9]+");
    }
}
