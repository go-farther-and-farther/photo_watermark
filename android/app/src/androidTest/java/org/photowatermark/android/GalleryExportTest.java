package org.photowatermark.android;

import android.content.ContentResolver;
import android.content.ContentUris;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.RectF;
import android.net.Uri;
import android.os.CancellationSignal;

import androidx.exifinterface.media.ExifInterface;
import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.Test;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.util.Base64;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

public class GalleryExportTest {
    @Test
    public void supportedWebpUsesTheSharedImportDecoder() throws IOException {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        File source = File.createTempFile("watermark_webp_", ".webp", context.getCacheDir());
        try {
            // 5×3 的合成无损 WebP 色块。
            Files.write(source.toPath(), Base64.getDecoder().decode(
                    "UklGRh4AAABXRUJQVlA4TBEAAAAvBIAAAAdQlCKXov+BiOh/AAA="));
            try (PhotoLibrary.Photo photo = PhotoLibrary.read(context.getContentResolver(),
                    Uri.fromFile(source), 256, RawDevelop.NONE)) {
                assertEquals(5, photo.bitmap().getWidth());
                assertEquals(3, photo.bitmap().getHeight());
            }
        } finally {
            Files.deleteIfExists(source.toPath());
        }
    }

    @Test
    public void mediaStoreAlbumQueryReturnsAppOwnedImage() throws IOException {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        ContentResolver resolver = context.getContentResolver();
        Bitmap bitmap = Bitmap.createBitmap(32, 24, Bitmap.Config.ARGB_8888);
        Uri source = null;
        try {
            source = PhotoLibrary.saveImage(resolver, bitmap, "自动测试_相册查询", ExportOptions.DEFAULT, Map.of());
            long id = ContentUris.parseId(source);
            assertTrue(AlbumMediaSource.photos(resolver, null, new CancellationSignal()).stream()
                    .anyMatch(row -> row.id() == id));
        } finally {
            bitmap.recycle();
            remove(resolver, source);
        }
    }

    @Test
    public void rawOrientationCorrectsPixelsBeforeWatermarkRendering() {
        Bitmap horizontal = Bitmap.createBitmap(80, 48, Bitmap.Config.ARGB_8888);
        horizontal.eraseColor(Color.BLUE);
        new android.graphics.Canvas(horizontal).drawRect(0, 0, 40, 48,
                paint(Color.RED));
        Bitmap upright = PhotoLibrary.orientRawPreview(horizontal, ExifInterface.ORIENTATION_ROTATE_270);
        try {
            assertEquals(48, upright.getWidth());
            assertEquals(80, upright.getHeight());
            assertEquals(Color.BLUE, upright.getPixel(24, 20));
            assertEquals(Color.RED, upright.getPixel(24, 60));
            assertTrue(horizontal.isRecycled());
        } finally {
            upright.recycle();
        }
    }

    private static android.graphics.Paint paint(int color) {
        android.graphics.Paint paint = new android.graphics.Paint();
        paint.setColor(color);
        return paint;
    }

    @Test
    public void leicaCardUsesTheRedBadgeOnlyForLeicaCameras() throws IOException {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        String[] packs = context.getAssets().list("leica-card");
        org.junit.Assume.assumeTrue(packs != null && java.util.Arrays.asList(packs).contains("badge.webp"));
        WatermarkRenderer renderer = new WatermarkRenderer(context.getAssets());
        for (String make : new String[]{"Leica", "Nikon"}) {
            Bitmap input = Bitmap.createBitmap(500, 360, Bitmap.Config.ARGB_8888);
            input.eraseColor(Color.DKGRAY);
            boolean leica = "Leica".equals(make);
            var metadata = new PhotoLibrary.Metadata(leica ? "LEICA CAMERA AG" : "NIKON CORPORATION",
                    leica ? "LEICA Q3" : "NIKON Z 6", "1/250s", Map.of());
            try (PhotoLibrary.Photo photo = new PhotoLibrary.Photo(input, metadata, 500L * 360)) {
                Bitmap result = renderer.render(photo, WatermarkRenderer.Style.LEICA_CARD, "", ColorAdjustments.DEFAULT,
                        new WatermarkRenderer.TextOptions(WatermarkText.Position.BOTTOM_RIGHT, 80, false, 100,
                                WatermarkText.Content.DEFAULT, WatermarkText.Font.DEFAULT, WatermarkText.Ink.WHITE));
                try {
                    assertTrue(result.getHeight() > 360);
                    boolean hasBadgeRed = false;
                    for (int y = 360; y < result.getHeight(); y++) {
                        for (int x = 0; x < 50; x++) {
                            int color = result.getPixel(x, y);
                            hasBadgeRed |= Color.red(color) > 170 && Color.green(color) < 85;
                        }
                    }
                    assertEquals(leica, hasBadgeRed);
                } finally {
                    result.recycle();
                }
            }
        }
    }

    @Test
    public void parameterCardKeepsPhotoPixelsAndCentersAvailableParametersWithoutPills() {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        Bitmap input = Bitmap.createBitmap(400, 600, Bitmap.Config.ARGB_8888);
        int sourceColor = Color.rgb(220, 80, 30);
        input.eraseColor(sourceColor);
        PhotoLibrary.Metadata metadata = new PhotoLibrary.Metadata("", "", "50mm  ISO 100", Map.of());
        try (PhotoLibrary.Photo photo = new PhotoLibrary.Photo(input, metadata, 400L * 600)) {
            Bitmap result = new WatermarkRenderer(context.getAssets()).render(photo,
                    WatermarkRenderer.Style.PARAMETER_CARD, "", ColorAdjustments.DEFAULT,
                    new WatermarkRenderer.TextOptions(WatermarkText.Position.BOTTOM_RIGHT, 80, false, 100,
                            WatermarkText.Content.DEFAULT, WatermarkText.Font.DEFAULT, WatermarkText.Ink.WHITE));
            try {
                assertEquals(400, result.getWidth());
                assertEquals(660, result.getHeight());
                assertEquals(sourceColor, result.getPixel(200, 599));
                int background = WatermarkRules.parameterCardColor(sourceColor, 8);
                int letters = 0;
                for (int y = 620; y < 640; y++) {
                    assertEquals(background, result.getPixel(25, y));
                    assertEquals(background, result.getPixel(375, y));
                    for (int x = 150; x < 250; x++) {
                        if (Color.red(result.getPixel(x, y)) < 150) letters++;
                    }
                }
                assertTrue(letters > 20);
            } finally {
                result.recycle();
            }
        }
    }

    @Test
    public void jpegWithoutCameraModelStillShowsExposureOnWhiteStrip() throws IOException {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        ContentResolver resolver = context.getContentResolver();
        Bitmap input = Bitmap.createBitmap(960, 640, Bitmap.Config.ARGB_8888);
        input.eraseColor(Color.GRAY);
        Uri source = null;
        try {
            source = PhotoLibrary.saveImage(resolver, input, "自动测试_无机型", ExportOptions.DEFAULT, Map.of(
                    "ExposureTime", "1/250", "FNumber", "6/5", "FocalLength", "50/1",
                    "PhotographicSensitivity", "100"));
            try (PhotoLibrary.Photo photo = PhotoLibrary.read(resolver, source, 960, RawDevelop.NONE)) {
                assertEquals("", photo.metadata().camera());
                assertEquals("50mm  f/1.2  1/250s  ISO 100", photo.metadata().parameters());
                Bitmap result = new WatermarkRenderer(context.getAssets()).render(photo,
                        WatermarkRenderer.Style.STRIP, "", ColorAdjustments.DEFAULT,
                        new WatermarkRenderer.TextOptions(WatermarkText.Position.BOTTOM_RIGHT, 80, false, 100,
                                WatermarkText.Content.DEFAULT, WatermarkText.Font.DEFAULT, WatermarkText.Ink.AUTO));
                try {
                    // 自动墨色在白底上为深灰，80% 不透明度和抗锯齿会继续抬高像素值。
                    int letters = 0;
                    int footerStart = input.getHeight() + (result.getWidth() - input.getWidth()) / 2;
                    for (int y = footerStart; y < result.getHeight(); y++) {
                        for (int x = result.getWidth() / 2; x < result.getWidth(); x++) {
                            if (Color.red(result.getPixel(x, y)) < 150) letters++;
                        }
                    }
                    assertTrue("无机型仍应在右侧绘制曝光参数", letters > 20);
                } finally {
                    result.recycle();
                }
            }
        } finally {
            input.recycle();
            remove(resolver, source);
        }
    }

    @Test
    public void jpegWatermarkExportPreservesExposureAndUpdatesDimensions() throws IOException {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        ContentResolver resolver = context.getContentResolver();
        Bitmap input = Bitmap.createBitmap(240, 320, Bitmap.Config.ARGB_8888);
        input.eraseColor(Color.BLUE);
        Map<String, String> originalTags = sampleTags();
        Uri source = null;
        Uri saved = null;
        try {
            source = PhotoLibrary.saveImage(resolver, input, "自动测试_输入", ExportOptions.DEFAULT, originalTags);
            try (PhotoLibrary.Photo photo = PhotoLibrary.readForExport(resolver, source,
                    ExportSizing.Frame.STRIP, 32L * 1024 * 1024, 12000, RawDevelop.NONE)) {
                assertEquals(0.0, photo.pixelReductionPercent(), .001);
                Bitmap result = new WatermarkRenderer(context.getAssets()).render(photo,
                        WatermarkRenderer.Style.STRIP, "自动测试", ColorAdjustments.DEFAULT,
                        new WatermarkRenderer.TextOptions(WatermarkText.Position.BOTTOM_RIGHT, 80, false, 100,
                                WatermarkText.Content.DEFAULT, WatermarkText.Font.DEFAULT, WatermarkText.Ink.WHITE));
                try {
                    saved = PhotoLibrary.saveImage(resolver, result, "自动测试_水印",
                            ExportOptions.DEFAULT, photo.metadata().shootingTags());
                    ExifInterface exif = read(resolver, saved);
                    assertEquals("image/jpeg", resolver.getType(saved));
                    assertExposure(exif);
                    assertEquals(240, exif.getAttributeInt(ExifInterface.TAG_PIXEL_X_DIMENSION, 0));
                    assertEquals(result.getHeight(), exif.getAttributeInt(ExifInterface.TAG_PIXEL_Y_DIMENSION, 0));
                } finally {
                    result.recycle();
                }
            }
            try (PhotoLibrary.Photo smaller = PhotoLibrary.readForExport(resolver, source,
                    ExportSizing.Frame.STRIP, 32L * 1024 * 1024, 160, RawDevelop.NONE)) {
                assertEquals(120, smaller.bitmap().getWidth());
                assertEquals(160, smaller.bitmap().getHeight());
                assertEquals(75.0, smaller.pixelReductionPercent(), .001);
            }
        } finally {
            input.recycle();
            remove(resolver, saved);
            remove(resolver, source);
        }
    }

    @Test
    public void pngWritesExposureAndPrivacySwitchStripsIt() throws IOException {
        ContentResolver resolver = InstrumentationRegistry.getInstrumentation().getTargetContext().getContentResolver();
        Bitmap image = Bitmap.createBitmap(32, 24, Bitmap.Config.ARGB_8888);
        image.eraseColor(Color.GREEN);
        Uri withExif = null;
        Uri withoutExif = null;
        try {
            withExif = PhotoLibrary.saveImage(resolver, image, "自动测试_PNG", pngOptions(true), sampleTags());
            assertEquals("image/png", resolver.getType(withExif));
            assertExposure(read(resolver, withExif));
            withoutExif = PhotoLibrary.saveImage(resolver, image, "自动测试_隐私", pngOptions(false), sampleTags());
            assertNull(read(resolver, withoutExif).getAttribute(ExifInterface.TAG_EXPOSURE_TIME));
        } finally {
            image.recycle();
            remove(resolver, withExif);
            remove(resolver, withoutExif);
        }
    }

    @Test
    public void artAndCustomTextDrawAtTheSelectedPosition() {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        Bitmap input = Bitmap.createBitmap(640, 480, Bitmap.Config.ARGB_8888);
        input.eraseColor(Color.BLACK);
        PhotoLibrary.Metadata metadata = new PhotoLibrary.Metadata("Nikon", "Z9", "ISO 100", Collections.emptyMap());
        WatermarkRenderer renderer = new WatermarkRenderer(context.getAssets());
        try (PhotoLibrary.Photo photo = new PhotoLibrary.Photo(input, metadata, 640L * 480)) {
            for (WatermarkRenderer.Style style : new WatermarkRenderer.Style[]{
                    WatermarkRenderer.Style.ART, WatermarkRenderer.Style.CUSTOM}) {
                Bitmap result = renderer.render(photo, style, "Studio", ColorAdjustments.DEFAULT,
                        new WatermarkRenderer.TextOptions(WatermarkText.Position.TOP_LEFT, 100, false, 130,
                                WatermarkText.Content.SIGNATURE, WatermarkText.Font.DEFAULT, WatermarkText.Ink.GOLD));
                try {
                    assertEquals(640, result.getWidth());
                    assertEquals(480, result.getHeight());
                    int visibleLetters = 0;
                    for (int y = 0; y < 100; y++) {
                        for (int x = 0; x < 170; x++) {
                            if ((result.getPixel(x, y) & 0xffffff) == WatermarkText.Ink.GOLD.rgb) {
                                visibleLetters++;
                            }
                        }
                    }
                    assertTrue(visibleLetters > 5);
                    assertEquals(Color.BLACK, result.getPixel(320, 240));
                } finally {
                    result.recycle();
                }
            }
        }
    }

    @Test
    public void blurFrameKeepsCameraAndParametersAndCanHideOrMoveTheText() {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        WatermarkRenderer renderer = new WatermarkRenderer(context.getAssets());
        int width = 640;
        int height = 480;
        Bitmap source = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        source.eraseColor(Color.BLACK);
        var metadata = new PhotoLibrary.Metadata("Nikon", "Z 8", "30mm f/4 ISO 400", Map.of());
        var style = WatermarkRenderer.Style.BLUR;
        var center = new WatermarkText.Point(.5f, .5f);
        var footer = new WatermarkRenderer.TextOptions(WatermarkText.Position.CUSTOM,
                100, false, 100, WatermarkText.Content.DEFAULT, WatermarkText.Font.DEFAULT,
                WatermarkText.Ink.GOLD, CardOptions.DEFAULT, center);
        var hidden = new WatermarkRenderer.TextOptions(WatermarkText.Position.CUSTOM,
                100, false, 100, WatermarkText.Content.HIDDEN, WatermarkText.Font.DEFAULT, WatermarkText.Ink.GOLD);
        var inside = footer.at(new SignaturePlacement.Location(WatermarkText.Position.CUSTOM, center, true));
        try (PhotoLibrary.Photo photo = new PhotoLibrary.Photo(source, metadata, (long) width * height)) {
            Bitmap labeled = renderer.render(photo, style, "", ColorAdjustments.DEFAULT, footer);
            Bitmap plain = renderer.render(photo, style, "", ColorAdjustments.DEFAULT, hidden);
            Bitmap exported = renderer.render(photo, style, "", ColorAdjustments.DEFAULT, inside);
            var preview = renderer.renderPreview(photo, style, "", ColorAdjustments.DEFAULT, inside);
            try {
                int side = style.frame.side(height);
                int footerTop = side + height;
                int middle = (footerTop + labeled.getHeight()) / 2;
                assertTrue(hasInk(labeled, footerTop, middle));
                assertTrue(hasInk(labeled, middle, labeled.getHeight()));
                assertFalse(hasInk(plain, footerTop, plain.getHeight()));
                assertTrue(plain.sameAs(preview.bitmap()));
                assertNotNull(preview.overlay());
                RectF photoBounds = new RectF();
                preview.overlay().photoBounds(photoBounds);
                assertEquals(new RectF(side, side, side + width, side + height), photoBounds);
                preview.overlay().draw(new Canvas(preview.bitmap()), inside.position(), center);
                assertTrue(preview.bitmap().sameAs(exported));
                assertTrue(hasInk(exported, side, footerTop));
                assertFalse(hasInk(exported, footerTop, exported.getHeight()));
            } finally {
                labeled.recycle();
                plain.recycle();
                exported.recycle();
                preview.bitmap().recycle();
            }
        }
    }

    @Test
    public void customWatermarkFrameHasSameGeometryInPreviewAndExport() {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        WatermarkRenderer renderer = new WatermarkRenderer(context.getAssets());
        Bitmap source = Bitmap.createBitmap(600, 400, Bitmap.Config.ARGB_8888);
        source.eraseColor(Color.BLUE);
        var metadata = new PhotoLibrary.Metadata("Nikon", "Z 8", "30mm", Map.of());
        var options = new WatermarkRenderer.TextOptions(WatermarkText.Position.CENTER,
                100, false, 100, WatermarkText.Content.DEFAULT, WatermarkText.Font.DEFAULT, WatermarkText.Ink.AUTO)
                .withFrameSize(new WatermarkFrame(8, 12).size(ExportSizing.Frame.STRIP));
        try (PhotoLibrary.Photo photo = new PhotoLibrary.Photo(source, metadata, 240_000)) {
            var preview = renderer.renderPreview(photo, WatermarkRenderer.Style.STRIP, "", ColorAdjustments.DEFAULT, options);
            Bitmap result = renderer.render(photo, WatermarkRenderer.Style.STRIP, "", ColorAdjustments.DEFAULT, options);
            Bitmap original = renderer.render(photo, WatermarkRenderer.Style.NONE, "", ColorAdjustments.DEFAULT, options);
            try {
                assertEquals(664, result.getWidth());
                assertEquals(480, result.getHeight());
                assertTrue(preview.bitmap().sameAs(result));
                assertTrue(original.sameAs(source));
            } finally {
                preview.bitmap().recycle();
                result.recycle();
                original.recycle();
            }
        }
    }

    private static boolean hasInk(Bitmap bitmap, int top, int bottom) {
        for (int y = top; y < bottom; y++) {
            for (int x = 0; x < bitmap.getWidth(); x++) {
                if ((bitmap.getPixel(x, y) & 0xffffff) == WatermarkText.Ink.GOLD.rgb) return true;
            }
        }
        return false;
    }

    @Test
    public void chineseSignaturePreviewMatchesExportForLandscapeAndPortrait() {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        WatermarkRenderer renderer = new WatermarkRenderer(context.getAssets());
        WatermarkText.Point point = new WatermarkText.Point(.32f, .72f);
        for (int[] size : new int[][]{{640, 480}, {960, 1280}}) {
            Bitmap input = Bitmap.createBitmap(size[0], size[1], Bitmap.Config.ARGB_8888);
            input.eraseColor(Color.BLACK);
            PhotoLibrary.Metadata metadata = new PhotoLibrary.Metadata("", "", "", Collections.emptyMap());
            try (PhotoLibrary.Photo photo = new PhotoLibrary.Photo(input, metadata, (long) size[0] * size[1])) {
                Bitmap previous = null;
                try {
                    for (WatermarkText.Font font : new WatermarkText.Font[]{
                            WatermarkText.Font.LXGW_WEN_KAI, WatermarkText.Font.NOTO_SERIF_SC}) {
                        WatermarkRenderer.TextOptions options = new WatermarkRenderer.TextOptions(
                                WatermarkText.Position.CUSTOM, 100, false, 130,
                                WatermarkText.Content.SIGNATURE, font, WatermarkText.Ink.WHITE,
                                CardOptions.DEFAULT, point);
                        WatermarkRenderer.Preview preview = renderer.renderPreview(photo, WatermarkRenderer.Style.ART,
                                "风景如画", ColorAdjustments.DEFAULT, options);
                        Bitmap output = renderer.render(photo, WatermarkRenderer.Style.ART,
                                "风景如画", ColorAdjustments.DEFAULT, options);
                        try {
                            assertNotNull(preview.overlay());
                            RectF bounds = new RectF();
                            preview.overlay().customBounds(bounds, point);
                            assertTrue(bounds.left > .2f * size[0] && bounds.right < .6f * size[0]);
                            assertTrue(bounds.top > .55f * size[1] && bounds.bottom < .85f * size[1]);
                            assertFalse(preview.bitmap().sameAs(output));
                            preview.overlay().draw(new Canvas(preview.bitmap()), options.position(), point);
                            assertTrue(preview.bitmap().sameAs(output));
                            if (previous != null) assertFalse(previous.sameAs(output));
                        } catch (AssertionError | RuntimeException failure) {
                            output.recycle();
                            throw failure;
                        } finally {
                            preview.bitmap().recycle();
                        }
                        if (previous != null) previous.recycle();
                        previous = output;
                    }
                } finally {
                    if (previous != null) previous.recycle();
                }
            }
        }
    }

    @Test
    public void cameraAndExposureUseTheChosenWatermarkFont() {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        WatermarkRenderer renderer = new WatermarkRenderer(context.getAssets());
        Bitmap input = Bitmap.createBitmap(640, 480, Bitmap.Config.ARGB_8888);
        input.eraseColor(Color.BLACK);
        PhotoLibrary.Metadata metadata = new PhotoLibrary.Metadata("NIKON CORPORATION", "NIKON Z 7",
                "50mm  f/4  1/125s  ISO 100", Collections.emptyMap());
        try (PhotoLibrary.Photo photo = new PhotoLibrary.Photo(input, metadata, 640L * 480)) {
            for (WatermarkRenderer.Style style : new WatermarkRenderer.Style[]{WatermarkRenderer.Style.STRIP,
                    WatermarkRenderer.Style.BLUR, WatermarkRenderer.Style.ART}) {
                var first = new WatermarkRenderer.TextOptions(WatermarkText.Position.BOTTOM_RIGHT,
                        100, false, 100, WatermarkText.Content.CAMERA, WatermarkText.Font.LXGW_WEN_KAI,
                        WatermarkText.Ink.AUTO);
                var second = new WatermarkRenderer.TextOptions(WatermarkText.Position.BOTTOM_RIGHT,
                        100, false, 100, WatermarkText.Content.CAMERA, WatermarkText.Font.NOTO_SERIF_SC,
                        WatermarkText.Ink.AUTO);
                Bitmap a = renderer.render(photo, style, "风景如画", ColorAdjustments.DEFAULT, first);
                Bitmap b = renderer.render(photo, style, "风景如画", ColorAdjustments.DEFAULT, second);
                try {
                    // 统一字体设置同时控制机型与曝光参数，只显示相机信息时换字体仍应生效。
                    assertFalse(style.label, a.sameAs(b));
                    Bitmap repeat = renderer.render(photo, style, "另一份签名", ColorAdjustments.DEFAULT, first);
                    try {
                        assertTrue(style.label, a.sameAs(repeat));
                    } finally {
                        repeat.recycle();
                    }
                } finally {
                    a.recycle();
                    b.recycle();
                }
            }
        }
    }

    private static Map<String, String> sampleTags() {
        Map<String, String> tags = new HashMap<>();
        tags.put("Model", "Synthetic Camera");
        tags.put("ExposureTime", "1/125");
        tags.put("FNumber", "56/10");
        tags.put("PhotographicSensitivity", "100");
        tags.put("FocalLength", "50/1");
        tags.put("GPSLatitude", "30/1,1/1,0/1");
        tags.put("Orientation", "6");
        return tags;
    }

    private static void assertExposure(ExifInterface exif) {
        assertEquals(1d / 125, exif.getAttributeDouble(ExifInterface.TAG_EXPOSURE_TIME, 0), .00001);
        assertEquals(5.6, exif.getAttributeDouble(ExifInterface.TAG_F_NUMBER, 0), .0001);
        assertEquals(100, exif.getAttributeInt(ExifInterface.TAG_PHOTOGRAPHIC_SENSITIVITY, 0));
        assertEquals(50, exif.getAttributeDouble(ExifInterface.TAG_FOCAL_LENGTH, 0), .001);
        assertEquals(1, exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, 0));
        assertNull(exif.getAttribute(ExifInterface.TAG_GPS_LATITUDE));
    }

    private static ExportOptions pngOptions(boolean keepExif) {
        return new ExportOptions(ExportOptions.Performance.AUTO, ExportOptions.Resolution.NATIVE,
                ExportOptions.Format.PNG, 93, keepExif);
    }

    private static ExifInterface read(ContentResolver resolver, Uri uri) throws IOException {
        try (InputStream stream = resolver.openInputStream(uri)) {
            assertNotNull(stream);
            return new ExifInterface(stream);
        }
    }

    private static void remove(ContentResolver resolver, Uri uri) {
        if (uri != null) {
            resolver.delete(uri, null, null);
        }
    }
}
