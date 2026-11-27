package org.photowatermark.android;

import java.util.Locale;
import java.util.Set;

final class RawFormat {
    private static final Set<String> EXTENSIONS = Set.of(
            "dng", "nef", "nrw", "arw", "cr2", "cr3", "raf", "orf", "rw2", "pef", "srw");
    private static final Set<String> MIME_TYPES = Set.of(
            "image/x-adobe-dng", "image/x-dcraw", "image/x-raw", "image/x-nikon-nef",
            "image/x-nikon-nrw", "image/x-sony-arw", "image/x-canon-cr2", "image/x-canon-cr3",
            "image/x-fuji-raf", "image/x-olympus-orf", "image/x-panasonic-rw2",
            "image/x-pentax-pef", "image/x-samsung-srw", "image/dng");

    private RawFormat() {}

    static boolean matches(String filename, String mime) {
        int dot = filename.lastIndexOf('.');
        return (dot >= 0 && EXTENSIONS.contains(filename.substring(dot + 1).toLowerCase(Locale.ROOT)))
                || (mime != null && MIME_TYPES.contains(mime.toLowerCase(Locale.ROOT)));
    }
}
