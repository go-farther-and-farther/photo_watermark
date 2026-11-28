package org.photowatermark.android;

import androidx.exifinterface.media.ExifInterface;
import org.junit.Test;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

public class RawFormatTest {
    @Test
    public void rawJpegPreviewNeedsQuarterTurnWhenItStillMatchesTheRawAxes() {
        assertTrue(RawFormat.needsPreviewAxisSwap("image/jpeg", ExifInterface.ORIENTATION_ROTATE_90,
                6048, 4024, 6048, 4024));
        assertTrue(RawFormat.needsPreviewAxisSwap("image/jpeg", ExifInterface.ORIENTATION_ROTATE_270,
                160, 120, 6048, 4024));
        assertTrue(RawFormat.needsPreviewAxisSwap("image/jpeg", ExifInterface.ORIENTATION_TRANSPOSE,
                6048, 4024, 1920, 1440));
    }

    @Test
    public void alreadyUprightAndAmbiguousPreviewsKeepTheSystemOrientation() {
        assertFalse(RawFormat.needsPreviewAxisSwap("image/jpeg", ExifInterface.ORIENTATION_ROTATE_90,
                6048, 4024, 4024, 6048));
        assertFalse(RawFormat.needsPreviewAxisSwap("image/jpeg", ExifInterface.ORIENTATION_NORMAL,
                6048, 4024, 6048, 4024));
        assertFalse(RawFormat.needsPreviewAxisSwap("image/x-adobe-dng", ExifInterface.ORIENTATION_ROTATE_90,
                6048, 4024, 6048, 4024));
        assertFalse(RawFormat.needsPreviewAxisSwap("image/jpeg", ExifInterface.ORIENTATION_ROTATE_180,
                6048, 4024, 6048, 4024));
        assertFalse(RawFormat.needsPreviewAxisSwap("image/jpeg", ExifInterface.ORIENTATION_ROTATE_90,
                0, 0, 6048, 4024));
        assertFalse(RawFormat.needsPreviewAxisSwap("image/jpeg", ExifInterface.ORIENTATION_ROTATE_90,
                6048, 4024, 1024, 1024));
    }

    @Test
    public void decodedMimeDistinguishesDngDevelopmentAndJpegPreview() {
        assertEquals(RawFormat.DecodeKind.DNG, RawFormat.decodeKind("image/x-adobe-dng"));
        assertEquals(RawFormat.DecodeKind.JPEG_PREVIEW, RawFormat.decodeKind("image/jpeg"));
        assertEquals(RawFormat.DecodeKind.SYSTEM, RawFormat.decodeKind(null));
    }

    @Test
    public void rawCanBeIdentifiedByDocumentNameOrMime() {
        assertTrue(RawFormat.matches("DSC_0950.NEF", "application/octet-stream"));
        assertTrue(RawFormat.matches("手机原片", "image/x-adobe-dng"));
        assertTrue(RawFormat.matches("IMG_0001.CR3", null));
        assertFalse(RawFormat.matches("IMG_0001.nef.jpg", "image/jpeg"));
        assertFalse(RawFormat.matches("项目.pdf", "application/pdf"));
    }
}
