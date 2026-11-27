package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

public class RawFormatTest {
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
