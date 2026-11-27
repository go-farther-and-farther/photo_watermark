package org.photowatermark.android;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

final class WatermarkRules {
    private static final Pattern COMPANY_END = Pattern.compile(
            "(?i)(?:[ ,]+(?:corporation|corp\\.?|inc\\.?|ltd\\.?|co\\.?|limited))+$");

    private WatermarkRules() {}

    static int[] fitInside(int width, int height, int limit) {
        int longest = Math.max(width, height);
        if (longest <= limit) {
            return new int[]{width, height};
        }
        return new int[]{
                Math.max(1, (int) Math.round((double) width * limit / longest)),
                Math.max(1, (int) Math.round((double) height * limit / longest))
        };
    }

    static String parameters(double focal, double aperture, double seconds, int iso) {
        List<String> parts = new ArrayList<>(4);
        if (positive(focal)) {
            parts.add(decimal(focal, 1) + "mm");
        }
        if (positive(aperture)) {
            parts.add("f/" + decimal(aperture, 1));
        }
        if (positive(seconds)) {
            parts.add(shutterText(seconds));
        }
        if (iso > 0) {
            parts.add("ISO " + iso);
        }
        return String.join("  ", parts);
    }

    static List<String> parameterBadges(String parameters) {
        return parameters.isEmpty() ? List.of() : List.of(parameters.split("  "));
    }

    static int parameterCardColor(int color, int amount) {
        int paper = 0xff000000;
        for (int shift = 0; shift < 24; shift += 8) {
            int channel = color >>> shift & 255;
            paper |= ((255 * (100 - amount) + channel * amount + 50) / 100) << shift;
        }
        return paper;
    }

    static String camera(String make, String model) {
        make = normalizeMake(make);
        if (model.isEmpty()) {
            return make;
        }
        if (make.isEmpty() || model.toUpperCase(Locale.ROOT).startsWith(make.toUpperCase(Locale.ROOT))) {
            return model;
        }
        return make + " " + model;
    }

    static String normalizeMake(String make) {
        return COMPANY_END.matcher(make.trim()).replaceFirst("").trim();
    }

    private static boolean positive(double value) {
        return value > 0 && Double.isFinite(value);
    }

    private static String shutterText(double seconds) {
        if (seconds < .000001) {
            return "<1µs";
        }
        long reciprocal = Math.round(1 / seconds);
        if (reciprocal >= 2 && Math.abs(seconds * reciprocal - 1) <= .02) {
            return "1/" + reciprocal + "s";
        }
        return decimal(seconds, 3) + "s";
    }

    private static String decimal(double value, int scale) {
        return BigDecimal.valueOf(value).setScale(scale, RoundingMode.HALF_UP)
                .stripTrailingZeros().toPlainString();
    }
}
