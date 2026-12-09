package org.photowatermark.android;

import java.util.List;

import org.junit.Test;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.photowatermark.android.WatermarkRules.fitInside;
import static org.photowatermark.android.WatermarkRules.parameters;

public class WatermarkRulesTest {
    @Test
    public void cardUsesManualModelOnlyWhenMissing() {
        var options = new CardOptions(CardOptions.CAMERA, "Sony A7 V", CardOptions.Theme.DARK);
        assertEquals("Sony A7 V", options.camera(""));
        assertEquals("Nikon Z 9", options.camera("Nikon Z 9"));
        assertTrue(options.has(CardOptions.CAMERA));
        assertFalse(options.has(CardOptions.PARAMETERS));
    }

    @Test
    public void parameterCardOmitsMissingBadgesAndKeepsIsoTogether() {
        assertEquals(List.of("50mm", "ISO 100"), WatermarkRules.parameterBadges(parameters(50, 0, 0, 100)));
        assertEquals(List.of(), WatermarkRules.parameterBadges(""));
    }

    @Test
    public void parameterLineSeparatesOnlyPresentValues() {
        assertEquals("50mm  ·  ISO 100", WatermarkRules.parameterLine(parameters(50, 0, 0, 100)));
        assertEquals("ISO 100", WatermarkRules.parameterLine(parameters(0, 0, 0, 100)));
        assertEquals("", WatermarkRules.parameterLine(""));
    }

    @Test
    public void parameterCardTintUsesSourceColorAndRemainsLight() {
        int warm = WatermarkRules.parameterCardColor(0xffdc501e, 20);
        int cool = WatermarkRules.parameterCardColor(0xff1e50dc, 20);
        assertEquals(248, warm >> 16 & 255);
        assertEquals(210, cool >> 16 & 255);
        assertEquals(248, cool & 255);
    }

    @Test
    public void highResolutionPreviewDecodesAtPreviewSize() {
        assertArrayEquals(new int[]{1440, 960}, fitInside(8256, 5504, 1440));
    }

    @Test
    public void portraitRemainsPortrait() {
        assertArrayEquals(new int[]{960, 1440}, fitInside(5504, 8256, 1440));
    }

    @Test
    public void smallImagesAreNeverUpscaled() {
        assertArrayEquals(new int[]{800, 600}, fitInside(800, 600, 1440));
    }

    @Test
    public void narrowPanoramaKeepsAtLeastOnePixel() {
        assertArrayEquals(new int[]{1440, 1}, fitInside(16000, 2, 1440));
    }

    @Test
    public void missingMetadataIsOmittedAndShutterIsNormalized() {
        assertEquals("120mm  f/5.6  1/125s  ISO 64", parameters(120, 5.6, 0.008, 64));
        assertEquals("1.3s", parameters(0, 0, 1.3, 0));
        assertEquals("", parameters(Double.NaN, -1, 0, 0));
    }

    @Test
    public void cameraModelIsNotPrefixedTwice() {
        assertEquals("Nikon Z 7", WatermarkRules.camera("NIKON", "Nikon Z 7"));
        assertEquals("NIKON Z 7", WatermarkRules.camera("NIKON CORPORATION", "NIKON Z 7"));
        assertEquals("Canon EOS R6", WatermarkRules.camera("Canon Inc.", "Canon EOS R6"));
        assertEquals("Panasonic DC-G9", WatermarkRules.camera("Panasonic", "DC-G9"));
        assertEquals("FUJI", WatermarkRules.camera("FUJI", ""));
    }

    @Test
    public void parameterCardOmitsOnlyTheBrandAlreadyShownByTheWordmark() {
        assertEquals("Z 6", WatermarkRules.cardCameraLabel("NIKON Z 6", "NIKON CORPORATION", "nikon"));
        assertEquals("Z 6", WatermarkRules.cardCameraLabel("Nikon Z 6", "", "nikon"));
        assertEquals("", WatermarkRules.cardCameraLabel("Nikon", "Nikon", "nikon"));
        assertEquals("NIKON Z 6", WatermarkRules.cardCameraLabel("NIKON Z 6", "NIKON", ""));
        assertEquals("Nikonos V", WatermarkRules.cardCameraLabel("Nikonos V", "Nikon", "nikon"));
        assertEquals("Sony A7 V", WatermarkRules.cardCameraLabel("Sony A7 V", "Nikon", "nikon"));
        assertEquals("X-T5", WatermarkRules.cardCameraLabel("FUJIFILM X-T5", "", "fuji"));
    }

    @Test
    public void displayTitleStandardizesBrandWithoutLosingModelIdentifiers() {
        assertEquals("Nikon Z7", WatermarkRules.cameraTitle("NIKON CORPORATION", "NIKON Z 7"));
        assertEquals("Nikon Z7_2", WatermarkRules.cameraTitle("Nikon", "Z 7_2"));
        assertEquals("Nikon Z5 II", WatermarkRules.cameraTitle("NIKON CORPORATION", "NIKON Z5_2"));
        assertEquals("Canon EOS R6 Mark II", WatermarkRules.cameraTitle("Canon Inc.", "EOS R6 Mark II"));
        assertEquals("Sony ILCE-7M4", WatermarkRules.cameraTitle("SONY", "ILCE-7M4"));
        assertEquals("Fujifilm X-T5", WatermarkRules.cameraTitle("FUJI PHOTO FILM", "FUJIFILM X-T5"));
        assertEquals("Panasonic DC-G100", WatermarkRules.cameraTitle("Panasonic", "DC-G100"));
        assertEquals("Leica Q3", WatermarkRules.cameraTitle("LEICA CAMERA AG", "LEICA Q3"));
        assertEquals("Nikonos V", WatermarkRules.cameraTitle("Nikon", "Nikonos V"));
        assertEquals("", WatermarkRules.cameraTitle("", ""));
        assertEquals("NIKON Z 7", WatermarkRules.camera("NIKON CORPORATION", "NIKON Z 7"));
    }

    @Test
    public void shutterKeepsDecimalIfInverseWouldDistortIt() {
        assertEquals("0.8s", parameters(0, 0, 0.8, 0));
        assertEquals("0.4s", parameters(0, 0, 0.4, 0));
        assertEquals("1/30s", parameters(0, 0, 0.0333333, 0));
        assertEquals("1/8000s", parameters(0, 0, 0.000125, 0));
    }

    @Test
    public void shutterTextLimitsDecimalsInTheWatermark() {
        assertEquals("24.4mm  f/1.8  0.114s  ISO 46080",
                parameters(24.4, 1.8, 0.1136263, 46080));
        assertEquals("1.235s", parameters(0, 0, 1.23456, 0));
    }

    @Test
    public void subMicrosecondExposureDoesNotRenderAsZero() {
        assertEquals("<1µs", parameters(0, 0, 0.0000004, 0));
    }
}
