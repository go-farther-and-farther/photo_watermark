package org.photowatermark.android;

import org.junit.Test;

import java.util.List;

import static org.junit.Assert.assertEquals;

public class WatermarkTextTest {
    @Test
    public void defaultFrameCaptionKeepsCameraParametersAndSignature() {
        var footer = WatermarkText.footer(WatermarkText.Content.DEFAULT,
                "风景如画", "Nikon Z 8", "30mm f/4 ISO 400");
        assertEquals(List.of("Nikon Z 8", "30mm f/4 ISO 400", "风景如画"), rowTexts(footer.rows()));
    }

    @Test
    public void frameCaptionSkipsMissingMetadataAndCanBeHidden() {
        assertEquals(List.of("ISO 400"), rowTexts(WatermarkText.footer(WatermarkText.Content.CAMERA,
                "风景如画", "", "ISO 400").rows()));
        assertEquals(List.of("风景如画"), rowTexts(WatermarkText.footer(WatermarkText.Content.SIGNATURE,
                "风景如画", "Nikon Z 8", "ISO 400").rows()));
        assertEquals(List.of(), WatermarkText.footer(WatermarkText.Content.HIDDEN,
                "风景如画", "Nikon Z 8", "ISO 400").rows());
    }

    @Test
    public void automaticInkRemainsReadableOnDarkAndLightFrames() {
        assertEquals(WatermarkText.Ink.BLACK.rgb, WatermarkText.Ink.AUTO.colorOn(true));
        assertEquals(WatermarkText.Ink.WHITE.rgb, WatermarkText.Ink.AUTO.colorOn(false));
        assertEquals(WatermarkText.Ink.GOLD.rgb, WatermarkText.Ink.GOLD.colorOn(true));
    }
    @Test
    public void customPositionKeepsTheSameRelativePlacementAtAnyResolution() {
        WatermarkText.Point point = new WatermarkText.Point(.25f, .75f);
        assertEquals(new WatermarkText.Point(180f, 430f),
                new WatermarkText.Travel(30f, 600f, 1600f / 3).origin(point));
        assertEquals(new WatermarkText.Point(360f, 860f),
                new WatermarkText.Travel(60f, 1200f, 3200f / 3).origin(point));
        assertEquals(new WatermarkText.Point(130f, 630f),
                new WatermarkText.Travel(30f, 400f, 800f).origin(point));
    }

    @Test
    public void draggingClampsAtThePhotoEdgesAndPreservesCoordinatesWithoutRoom() {
        WatermarkText.Point start = new WatermarkText.Point(.5f, .5f);
        WatermarkText.Travel travel = new WatermarkText.Travel(10f, 200f, 400f);
        assertEquals(new WatermarkText.Point(.75f, .25f), travel.move(start, 50f, -100f));
        assertEquals(new WatermarkText.Point(0f, 1f), travel.move(start, -900f, 900f));
        assertEquals(start, new WatermarkText.Travel(10f, 0f, 0f).move(start, 50f, -50f));
        assertEquals(new WatermarkText.Point(1f, 1f),
                WatermarkText.Position.BOTTOM_RIGHT.point());
        assertEquals(WatermarkText.Position.BOTTOM_RIGHT.point(),
                WatermarkText.bounded(new WatermarkText.Point(Float.NaN, Float.POSITIVE_INFINITY)));
    }

    @Test
    public void signatureOnlyDoesNotExposeShootingParametersOrCamera() {
        assertEquals(List.of(new WatermarkText.CaptionRow(WatermarkText.Role.SIGNATURE, "小林")), WatermarkText.photoRows(
                WatermarkText.Content.SIGNATURE, true, "小林", "Nikon Z9", "ISO 100"));
        assertEquals(List.of(), WatermarkText.photoRows(
                WatermarkText.Content.DEFAULT, false, "", "Nikon Z9", "ISO 100"));
    }

    @Test
    public void cameraAndSettingsCanBeUsedIndependentlyOfTheSignature() {
        assertEquals(List.of("Nikon Z9", "ISO 100"), rowTexts(WatermarkText.photoRows(
                WatermarkText.Content.CAMERA, false, "小林", "Nikon Z9", "ISO 100")));
        assertEquals(List.of("小林", "ISO 100"), rowTexts(WatermarkText.photoRows(
                WatermarkText.Content.SIGNATURE_WITH_EXIF, false, "小林", "Nikon Z9", "ISO 100")));
    }

    @Test
    public void photoCaptionKeepsTheCameraFirstWhenSignatureIsPresent() {
        assertEquals(List.of(new WatermarkText.CaptionRow(WatermarkText.Role.CAMERA, "Nikon Z7"),
                        new WatermarkText.CaptionRow(WatermarkText.Role.PARAMETERS, "ISO 100"),
                        new WatermarkText.CaptionRow(WatermarkText.Role.SIGNATURE, "小林")),
                WatermarkText.photoRows(WatermarkText.Content.DEFAULT, true, "小林", "Nikon Z7", "ISO 100"));
    }

    private static List<String> rowTexts(List<WatermarkText.CaptionRow> rows) {
        return rows.stream().map(WatermarkText.CaptionRow::text).toList();
    }
}
