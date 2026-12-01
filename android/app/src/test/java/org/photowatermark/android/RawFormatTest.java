package org.photowatermark.android;

import androidx.exifinterface.media.ExifInterface;
import org.junit.Test;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

public class RawFormatTest {
    @Test
    public void halfDevelopmentDoesNotUpscaleAnExport() {
        assertTrue(RawFormat.useHalfSize(3904, 5200, 1081, 1440));
        assertFalse(RawFormat.useHalfSize(3904, 5200, 2900, 3863));
        assertFalse(RawFormat.useHalfSize(3904, 5200, 3904, 5200));
        assertTrue(RawFormat.useHalfSize(7, 5, 4, 3));
    }

    @Test
    public void developTargetKeepsTheRequestUnlessHalfIsForced() {
        int[] untouched = RawFormat.developTarget(3904, 5200, new int[]{2900, 3863}, false);
        assertEquals(2900, untouched[0]);
        assertEquals(3863, untouched[1]);
    }

    @Test
    public void forcedHalfDevelopmentClampsOversizedTargetsIncludingOddSensors() {
        int[] target = RawFormat.developTarget(3904, 5200, new int[]{3904, 5200}, true);
        assertEquals(1952, target[0]);
        assertEquals(2600, target[1]);
        assertTrue(RawFormat.useHalfSize(3904, 5200, target[0], target[1]));

        int[] odd = RawFormat.developTarget(7, 5, new int[]{7, 5}, true);
        assertEquals(4, odd[0]);
        assertEquals(3, odd[1]);
        assertTrue(RawFormat.useHalfSize(7, 5, odd[0], odd[1]));
    }

    @Test
    public void forcedHalfDevelopmentLeavesATargetUnderHalfSizeUnchanged() {
        int[] target = RawFormat.developTarget(3904, 5200, new int[]{1081, 1440}, true);
        assertEquals(1081, target[0]);
        assertEquals(1440, target[1]);
    }

    @Test
    public void nativeDevelopmentIsDistinctFromAnEmbeddedPreview() {
        assertEquals(RawFormat.DecodeKind.DEVELOPED, RawFormat.decodeKind(RawFormat.DEVELOPED_MIME));
        assertEquals(RawFormat.DecodeKind.JPEG_PREVIEW, RawFormat.decodeKind("image/jpeg"));
    }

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
