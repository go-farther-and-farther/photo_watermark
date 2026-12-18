package org.photowatermark.android;

import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.RectF;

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

    @Test public void newBatchKeepsEveryPixelInsideTheWhiteBorderInPreviewAndExport() {
        Bitmap input = Bitmap.createBitmap(256, 384, Bitmap.Config.ARGB_8888);
        int[] colors = new int[input.getWidth() * input.getHeight()];
        for (int i = 0; i < colors.length; i++) colors[i] = Color.rgb(i % 256, i / 384, (i * 89) % 256);
        input.setPixels(colors, 0, 256, 0, 0, 256, 384);
        ToneState tone = new ToneState();
        ToneHistory history = new ToneHistory(tone);
        tone.set(ToneControl.TEMPERATURE, -33);
        tone.set(ToneControl.TINT, -23);
        tone.set(ToneControl.VIBRANCE, -50);
        history.record();
        var style = WatermarkRenderer.Style.BORDER;
        int side = style.frame.side(256);
        try (var photo = new PhotoLibrary.Photo(input, new PhotoLibrary.Metadata("", "", "", Map.of()),
                colors.length)) {
            Bitmap tinted = renderer.render(photo, style, "", tone.color(), options);
            int[] pixels = new int[colors.length];
            tinted.getPixels(pixels, 0, 256, side, side, 256, 384);
            assertFalse(java.util.Arrays.equals(colors, pixels));
            tinted.recycle();
            history.startBatch();
            for (Bitmap result : List.of(renderer.renderPreview(photo, style, "", tone.color(), options).bitmap(),
                    renderer.render(photo, style, "", tone.color(), options, true))) {
                result.getPixels(pixels, 0, 256, side, side, 256, 384);
                assertArrayEquals(colors, pixels);
                result.recycle();
            }
        }
    }

    @Test public void newLayoutsMatchExportAndKeepInsideTextWithinTheActualPhoto() {
        for (int w : new int[]{540, 1080}) {
            int h = 720;
            Bitmap input = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
            input.eraseColor(Color.BLUE);
            var metadata = new PhotoLibrary.Metadata("Nikon", "Z 7", "47mm  f/4  1/200s  ISO 400",
                    Map.of("DateTimeOriginal", "2026:12:16 14:13:00"));
            try (var photo = new PhotoLibrary.Photo(input, metadata, w * h)) {
                for (var style : List.of(WatermarkRenderer.Style.STRIP, WatermarkRenderer.Style.BORDER,
                        WatermarkRenderer.Style.SIDEBAR, WatermarkRenderer.Style.CALENDAR, WatermarkRenderer.Style.CINEMA,
                        WatermarkRenderer.Style.TICKET, WatermarkRenderer.Style.BLUEPRINT, WatermarkRenderer.Style.REFLECTION)) {
                    var margins = style.frame.size.margins(Math.min(w, h));
                    int left = margins.left(), top = margins.top();
                    Bitmap result = renderer.render(photo, style, "署名", ColorAdjustments.DEFAULT, options);
                    assertEquals(w + left + margins.right(), result.getWidth());
                    assertEquals(h + top + margins.bottom(), result.getHeight());
                    assertEquals(Color.BLUE, result.getPixel(left, top));
                    assertEquals(Color.BLUE, result.getPixel(left + w - 1, top + h - 1));
                    var preview = renderer.renderPreview(photo, style, "署名", ColorAdjustments.DEFAULT, options);
                    assertEquals(new android.graphics.Rect(left, top, left + w, top + h), preview.photoArea());
                    assertTrue(result.sameAs(preview.bitmap()));
                    preview.bitmap().recycle();
                    var inside = options.at(new SignaturePlacement.Location(WatermarkText.Position.BOTTOM_CENTER, null, true));
                    preview = renderer.renderPreview(photo, style, "署名", ColorAdjustments.DEFAULT, inside);
                    assertFalse("边框上的文字应可见 " + style, result.sameAs(preview.bitmap()));
                    RectF bounds = new RectF();
                    preview.overlay().photoBounds(bounds);
                    assertEquals(new RectF(left, top, w + left, h + top), bounds);
                    preview.overlay().draw(new Canvas(preview.bitmap()), inside.position(), inside.customPoint());
                    Bitmap exported = renderer.render(photo, style, "署名", ColorAdjustments.DEFAULT, inside);
                    assertTrue(preview.bitmap().sameAs(exported));
                    preview.bitmap().recycle();
                    result.recycle();
                    exported.recycle();
                }
            }
        }
    }

    @Test public void calendarRespectsHiddenTextAndDoesNotInventMissingDates() {
        Bitmap input = Bitmap.createBitmap(600, 400, Bitmap.Config.ARGB_8888);
        input.eraseColor(Color.BLUE);
        var style = WatermarkRenderer.Style.CALENDAR;
        try (var photo = new PhotoLibrary.Photo(input, new PhotoLibrary.Metadata("", "", "",
                Map.of("DateTimeOriginal", "2026:12:16 10:00:00")), 240000)) {
            var hidden = new WatermarkRenderer.TextOptions(WatermarkText.Position.CENTER, 100, false, 100,
                    WatermarkText.Content.HIDDEN, WatermarkText.Font.DEFAULT, WatermarkText.Ink.AUTO);
            Bitmap plain = renderer.render(photo, style, "", ColorAdjustments.DEFAULT, hidden);
            Bitmap dated = renderer.render(photo, style, "", ColorAdjustments.DEFAULT, options);
            assertFalse(plain.sameAs(dated));
            Bitmap missing = renderer.render(photo.withWatermarkInfo(PhotoWatermarkInfo.fromReadValues("", "", "")),
                    style, "", ColorAdjustments.DEFAULT, options);
            assertTrue(plain.sameAs(missing));
            missing.recycle();
            dated.recycle();
            plain.recycle();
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
