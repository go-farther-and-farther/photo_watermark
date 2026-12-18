package org.photowatermark.android;

import org.junit.Test;

import java.util.List;
import java.util.Map;

import org.photowatermark.android.WatermarkRenderer.Style;

import static org.junit.Assert.*;

public class CreativeStylesTest {
    @Test public void homeKeepsTapOrderAndIgnoresInvalidOrDuplicateGroups() {
        assertEquals(List.of(Style.STRIP, Style.BORDER, Style.PARAMETER_CARD, Style.TEXT),
                HomeStyles.restore("obsolete,NONE"));
        var home = List.of(Style.STAMP, Style.FILM, Style.BLUR, Style.INSTANT);
        assertEquals(home, HomeStyles.restore("STAMP,STAMP,unknown,FILM,BLUR,INSTANT,TEXT"));
        assertEquals(home, HomeStyles.restore(HomeStyles.save(home)));
        assertEquals(List.of(Style.PALETTE), HomeStyles.restore("PALETTE"));
        for (Style style : Style.values()) assertTrue(HomeStyles.ALL.contains(style.group()));
        assertEquals(Style.TEXT, Style.NONE.group());
        assertEquals(Style.PARAMETER_CARD, Style.LEICA_CARD.group());
        assertEquals(Style.STAMP, Style.STAMP.group());
    }

    @Test public void independentFrameSizesMatchExportBudget() {
        assertEquals(15, HomeStyles.ALL.size());
        for (var frame : ExportSizing.Frame.values()) {
            if (frame == ExportSizing.Frame.OVERLAY) continue;
            assertEquals(frame.size, WatermarkFrame.defaults(frame).size(frame));
            long budget = ExportSizing.estimateBytes(3000, 2000, frame);
            assertArrayEquals(new int[]{3000, 2000}, ExportSizing.fitPhoto(3000, 2000, frame, budget, 4000));
        }
    }

    @Test public void newFramesCanBePinnedAndKeepTheirOwnDimensions() {
        var styles = List.of(Style.TICKET, Style.BLUEPRINT, Style.REFLECTION);
        assertEquals(styles, HomeStyles.restore(HomeStyles.save(styles)));
        assertEquals(new WatermarkFrame(3, 16), WatermarkFrame.defaults(Style.TICKET.frame));
        assertEquals(new WatermarkFrame(6, 13), WatermarkFrame.defaults(Style.BLUEPRINT.frame));
        assertEquals(new WatermarkFrame(0, 20), WatermarkFrame.defaults(Style.REFLECTION.frame));
        for (var style : styles) {
            assertTrue(style.hasTextFooter());
            assertTrue(style.supportsTextOptions());
        }
    }

    @Test public void stampKeepsCaptureTimeAndDoesNotUseFileModificationDate() {
        String date = CaptureStamp.read(Map.of("DateTimeOriginal", "1998:02:04 06:09:20",
                "DateTimeDigitized", "2012:10:30 00:00:00"));
        assertEquals("1998-02-04 06:09", date);
        assertEquals("'98 02 04 06:09", CaptureStamp.display(date, false));
        assertEquals("'98 02 04", CaptureStamp.display(date, true));
        assertEquals("", CaptureStamp.read(Map.of("DateTime", "2026:01:25 14:01:22")));
        assertEquals("", CaptureStamp.normalize("2023-02-29"));
        assertEquals("", CaptureStamp.normalize("2024-02-29 25:00"));
        assertEquals("2024-02-29", CaptureStamp.read(Map.of("DateTimeOriginal", "0000:00:00 00:00:00",
                "DateTimeDigitized", "2024:02:29")));
        assertEquals("'24 02 29", CaptureStamp.display("2024-02-29", false));
        assertEquals("", CaptureStamp.display("", true));
    }

    @Test public void manualTimestampIsPerPhotoAndLeavesExifUntouched() {
        Map<String, String> tags = Map.of("DateTimeOriginal", "2009:04:07 00:00:10");
        var source = new PhotoLibrary.Photo(null, new PhotoLibrary.Metadata("", "", "", tags),
                0, RawFormat.DecodeKind.NONE, 0, 0, 0, RawDevelop.NONE);
        var edit = PhotoWatermarkInfo.fromFields(new String[]{"", "", "", "", "", "", "2007/01/03 14:20"});
        assertEquals(edit, PhotoWatermarkInfo.fromFields(edit.fields()));
        var display = source.withWatermarkInfo(edit).metadata();
        assertEquals("2007-01-03 14:20", display.captured());
        assertEquals("2009-04-07 00:00", source.metadata().captured());
        assertEquals(tags, display.shootingTags());
    }

    @Test public void paletteUsesOnlySampledColorsAndOrdersThemByLightness() {
        assertArrayEquals(new int[]{0xff000000, 0xff0000ff, 0xffff0000, 0xff00ff00, 0xffffffff},
                PhotoPalette.extract(new int[]{0xffff0000, 0xffffffff, 0xff000000, 0xff00ff00, 0xff0000ff}));
        for (int color : PhotoPalette.extract(new int[]{0xfff3c098})) assertEquals(0xfff3c098, color);
    }

    @Test public void portraitGainsHeightAndControlsStayReachableOnTheTargetScreen() {
        int tall = TonePanelMode.previewHeight(885, 420, 1000, 1500);
        int wide = TonePanelMode.previewHeight(885, 420, 1500, 1000);
        assertEquals(410, tall);
        assertEquals(325, wide);
        assertTrue(885 - tall - 100 >= 375);
        assertTrue(TonePanelMode.previewHeight(330, 850, 800, 1200) < 150);
    }
}
