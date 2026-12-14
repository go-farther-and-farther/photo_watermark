package org.photowatermark.android;

import org.junit.Test;

import java.util.List;
import java.util.Map;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;

public class PhotoWatermarkInfoTest {
    @Test
    public void readValuesKeepMissingFieldsAndRenderedUnits() {
        String parameters = WatermarkRules.parameters(100, 0, 1.0 / 125, 100);
        PhotoWatermarkInfo read = PhotoWatermarkInfo.fromReadValues("NIKON", "NIKON Z6_3", parameters);

        assertArrayEquals(new String[]{"NIKON", "NIKON Z6_3", "100mm", "", "1/125s", "ISO 100", ""},
                read.fields());
        assertEquals(read, PhotoWatermarkInfo.fromFields(read.fields()));
        assertEquals(parameters, read.parameters());
    }

    @Test
    public void compactSummaryUsesCameraAndFocalLengthOrFallsBackToFilename() {
        assertEquals("Nikon Z7  ·  120 mm", PhotoWatermarkInfo.fromReadValues(
                "NIKON", "NIKON Z 7", "120mm").summary("a.jpg"));
        assertEquals("Nikon Z7", PhotoWatermarkInfo.fromReadValues("", "NIKON Z 7", "").summary("a.jpg"));
        assertEquals("a.jpg", PhotoWatermarkInfo.fromReadValues("", "", "").summary("a.jpg"));
    }

    @Test
    public void editedFieldsCanBeFilledOrClearedIndependently() {
        PhotoWatermarkInfo edited = PhotoWatermarkInfo.fromFields(
                new String[]{" Nikon ", "Z6 III", "", "2.8", "1/250", "400"});

        assertEquals("Nikon Z6 III", WatermarkRules.cameraTitle(edited.make(), edited.model()));
        assertEquals(List.of("f/2.8", "1/250s", "ISO 400"), WatermarkRules.parameterBadges(edited.parameters()));
        assertEquals(edited, PhotoWatermarkInfo.fromFields(edited.fields()));
    }

    @Test
    public void writtenUnitsAndMicrosecondTextArePreserved() {
        PhotoWatermarkInfo edited = PhotoWatermarkInfo.fromFields(
                new String[]{"", "", "50mm", "f/4", "<1µs", "ISO  200"});

        assertEquals("50mm  f/4  <1µs  ISO 200", edited.parameters());
        assertEquals("", PhotoWatermarkInfo.fromReadValues("", "", "").parameters());
    }

    @Test
    public void watermarkEditsKeepSourceMetadataAndDecodeDetails() {
        Map<String, String> tags = Map.of("Model", "NIKON Z6_3", "PhotographicSensitivity", "100");
        PhotoLibrary.Metadata metadata = new PhotoLibrary.Metadata("NIKON", "NIKON Z6_3", "ISO 100", tags);
        PhotoLibrary.Photo original = new PhotoLibrary.Photo(null, metadata, 1200, RawFormat.DecodeKind.NONE,
                40, 30, 8, RawDevelop.NONE);
        PhotoWatermarkInfo info = PhotoWatermarkInfo.fromFields(new String[]{"Nikon", "Z6 III", "", "", "", "400"});

        PhotoLibrary.Photo edited = original.withWatermarkInfo(info);

        assertEquals("Nikon Z6 III", edited.metadata().camera());
        assertEquals("ISO 400", edited.metadata().parameters());
        assertEquals(tags, edited.metadata().shootingTags());
        assertEquals("ISO 100", original.metadata().parameters());
        assertEquals(8, edited.decodeMs());
    }
}
