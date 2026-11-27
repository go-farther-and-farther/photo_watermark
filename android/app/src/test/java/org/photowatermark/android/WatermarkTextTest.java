package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertEquals;

public class WatermarkTextTest {
    @Test
    public void signatureOnlyDoesNotExposeShootingParametersOrCamera() {
        assertEquals(new WatermarkText.Lines("小林", ""), WatermarkText.lines(
                WatermarkText.Content.SIGNATURE, true, "小林", "Nikon Z9", "ISO 100"));
        assertEquals(new WatermarkText.Lines("", ""), WatermarkText.lines(
                WatermarkText.Content.DEFAULT, false, "", "Nikon Z9", "ISO 100"));
    }

    @Test
    public void cameraAndSettingsCanBeUsedIndependentlyOfTheSignature() {
        assertEquals(new WatermarkText.Lines("Nikon Z9", "ISO 100"), WatermarkText.lines(
                WatermarkText.Content.CAMERA, false, "小林", "Nikon Z9", "ISO 100"));
        assertEquals(new WatermarkText.Lines("小林", "ISO 100"), WatermarkText.lines(
                WatermarkText.Content.SIGNATURE_WITH_EXIF, false, "小林", "Nikon Z9", "ISO 100"));
    }

    @Test
    public void positionsAnchorTheEntireTextBlock() {
        assertEquals(new WatermarkText.Anchor(40f, 60f), WatermarkText.anchor(
                1000, 800, 40f, 40f, WatermarkText.Position.TOP_LEFT, true));
        assertEquals(new WatermarkText.Anchor(500f, 381f), WatermarkText.anchor(
                1000, 800, 40f, 40f, WatermarkText.Position.CENTER, true));
        assertEquals(new WatermarkText.Anchor(960f, 702f), WatermarkText.anchor(
                1000, 800, 40f, 40f, WatermarkText.Position.BOTTOM_RIGHT, true));
    }
}
