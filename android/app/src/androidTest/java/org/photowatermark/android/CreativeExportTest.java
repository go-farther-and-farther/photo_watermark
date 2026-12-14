package org.photowatermark.android;

import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;

import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;

import java.util.List;
import java.util.Map;

import static org.junit.Assert.*;

public class CreativeExportTest {
    private final WatermarkRenderer renderer = new WatermarkRenderer(
            InstrumentationRegistry.getInstrumentation().getTargetContext().getAssets());
    private final WatermarkRenderer.TextOptions options = new WatermarkRenderer.TextOptions(
            WatermarkText.Position.BOTTOM_RIGHT, 90, false, 100,
            WatermarkText.Content.DEFAULT, WatermarkText.Font.DEFAULT, WatermarkText.Ink.AUTO);

    @Test public void dateLedOverlayMatchesExportAtCustomPositionAndRespectsMissingMetadata() {
        Bitmap input = Bitmap.createBitmap(720, 480, Bitmap.Config.ARGB_8888);
        input.eraseColor(0xff25262a);
        var style = WatermarkRenderer.Style.STAMP;
        var text = options.at(new SignaturePlacement.Location(WatermarkText.Position.CUSTOM,
                new WatermarkText.Point(.28f, .82f), false));
        try (var photo = new PhotoLibrary.Photo(input, new PhotoLibrary.Metadata("", "", "", Map.of(
                "DateTimeOriginal", "2002:02:22 21:25:00")), 720 * 480)) {
            var preview = renderer.renderPreview(photo, style, "", ColorAdjustments.DEFAULT, text);
            assertNotNull(preview.overlay());
            preview.overlay().draw(new Canvas(preview.bitmap()), text.position(), text.customPoint());
            Bitmap exported = renderer.render(photo, style, "", ColorAdjustments.DEFAULT, text);
            assertFalse(input.sameAs(exported));
            assertTrue(preview.bitmap().sameAs(exported));
            exported.recycle();
            preview.bitmap().recycle();
            var missing = renderer.renderPreview(photo.withWatermarkInfo(PhotoWatermarkInfo.fromReadValues("", "", "")),
                    style, "", ColorAdjustments.DEFAULT, text);
            assertNull(missing.overlay());
            assertTrue(input.sameAs(missing.bitmap()));
            missing.bitmap().recycle();
        }
    }

    @Test public void newFramesLeaveThePhotoIntactAndRenderTheExpectedMargins() {
        Bitmap input = Bitmap.createBitmap(600, 800, Bitmap.Config.ARGB_8888);
        input.eraseColor(Color.BLUE);
        try (var photo = new PhotoLibrary.Photo(input, new PhotoLibrary.Metadata("Nikon", "Z7",
                "50mm  f/4  ISO 100", Map.of()), 600 * 800)) {
            for (var style : List.of(WatermarkRenderer.Style.INSTANT, WatermarkRenderer.Style.PALETTE,
                    WatermarkRenderer.Style.FILM)) {
                var frame = style.frame;
                int side = frame.side(600);
                Bitmap image = renderer.render(photo, style, "署名", ColorAdjustments.DEFAULT, options);
                assertEquals(600 + side * 2, image.getWidth());
                assertEquals(800 + side + frame.bottom(600), image.getHeight());
                assertEquals(Color.BLUE, image.getPixel(side, side));
                assertEquals(Color.BLUE, image.getPixel(side + 599, side + 799));
                if (style == WatermarkRenderer.Style.FILM) {
                    assertEquals(0xff171512, image.getPixel(0, 0));
                    assertEquals(0xffded6c5, image.getPixel(23, side / 2));
                } else if (style == WatermarkRenderer.Style.INSTANT) {
                    assertEquals(0xfffff6e5, image.getPixel(0, 0));
                } else {
                    assertEquals(Color.BLUE, image.getPixel(side + 565, 800 + side + frame.bottom(600) / 2));
                }
                image.recycle();
            }
        }
    }
}
