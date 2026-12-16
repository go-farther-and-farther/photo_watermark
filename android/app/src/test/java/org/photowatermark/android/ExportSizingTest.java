package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

public class ExportSizingTest {
    private static final long MIB = 1_048_576;

    @Test
    public void ordinaryTwelveMegapixelJpegKeepsOriginalSize() {
        long budget = budget(128, 2048, 256);
        assertArrayEquals(new int[]{4000, 3000},
                fit(4000, 3000, ExportSizing.Frame.STRIP, budget));
        assertArrayEquals(new int[]{3000, 4000},
                fit(3000, 4000, ExportSizing.Frame.OVERLAY, budget));
    }

    @Test
    public void largerMemoryBudgetAllowsFortyFiveMegapixelImageWithBorder() {
        long budget = budget(512, 4096, 256);
        assertArrayEquals(new int[]{8256, 5504},
                fit(8256, 5504, ExportSizing.Frame.BLUR, budget));
    }

    @Test
    public void constrainedLargePhotoKeepsAspectAndUsesAvailablePixels() {
        long budget = budget(256, 2048, 256);
        int[] fit = fit(8256, 5504, ExportSizing.Frame.BLUR, budget);
        assertTrue(fit[0] > 3200 && fit[0] < 8256);
        assertEquals(1.5, (double) fit[0] / fit[1], .001);
        assertTrue(ExportSizing.estimateBytes(fit[0], fit[1], ExportSizing.Frame.BLUR) <= budget);
        int[] larger = WatermarkRules.fitInside(8256, 5504, fit[0] + 1);
        assertTrue(ExportSizing.estimateBytes(larger[0], larger[1], ExportSizing.Frame.BLUR) > budget);
    }

    @Test
    public void customFrameUsesPhotoShortSideAndFitsWithinExportBudget() {
        ExportSizing.FrameSize frame = new WatermarkFrame(12, 26).size(ExportSizing.Frame.BORDER);
        long budget = ExportSizing.estimateBytes(4000, 3000, ExportSizing.Frame.BORDER);

        assertEquals(360, frame.side(3000));
        assertEquals(780, frame.bottom(3000));
        int[] fit = ExportSizing.fitPhoto(4000, 3000, frame, budget, 12000);
        assertTrue(fit[0] < 4000);
        assertTrue(ExportSizing.estimateBytes(fit[0], fit[1], frame) <= budget);
        int[] next = WatermarkRules.fitInside(4000, 3000, fit[0] + 1);
        assertTrue(ExportSizing.estimateBytes(next[0], next[1], frame) > budget);
    }

    @Test
    public void newFrameDefaultsAndBoundsKeepPercentageControlsConsistent() {
        ExportSizing.FrameSize strip = WatermarkFrame.defaults(ExportSizing.Frame.STRIP).size(ExportSizing.Frame.STRIP);
        assertEquals(0, strip.side(1000));
        assertEquals(70, strip.bottom(1000));

        var blur = ExportSizing.Frame.BLUR;
        assertEquals(blur.size, WatermarkFrame.defaults(blur).size(blur));
        assertEquals(80, blur.side(1000));
        assertEquals(150, blur.bottom(1000));

        ExportSizing.FrameSize card = new WatermarkFrame(30, -8).size(ExportSizing.Frame.PARAMETER_CARD);
        assertEquals(0, card.side(1000));
        assertEquals(40, card.bottom(1000));
    }

    @Test public void onlyLegacyDefaultPairsMoveToTheNewFrameSizes() {
        var strip = ExportSizing.Frame.STRIP;
        var border = ExportSizing.Frame.BORDER;
        assertEquals(new WatermarkFrame(0, 7), new WatermarkFrame(3, 7).upgrade(strip));
        assertEquals(new WatermarkFrame(8, 16), new WatermarkFrame(4, 10).upgrade(border));
        assertEquals(new WatermarkFrame(3, 8), new WatermarkFrame(3, 8).upgrade(strip));
        assertEquals(new WatermarkFrame(4, 11), new WatermarkFrame(4, 11).upgrade(border));
        assertEquals(new WatermarkFrame(4, 10), new WatermarkFrame(4, 10).upgrade(ExportSizing.Frame.BLUR));
    }

    @Test public void asymmetricFramesAllocateTheActualWidthAndHeight() {
        var sidebar = ExportSizing.Frame.SIDEBAR;
        var cinema = ExportSizing.Frame.CINEMA;
        assertEquals(new ExportSizing.Margins(30, 30, 120, 30), sidebar.size.margins(1000));
        assertEquals(new ExportSizing.Margins(0, 110, 0, 110), cinema.size.margins(1000));
        long base = 8 * MIB + 1500L * 1000 * 9 / 2;
        assertEquals(base + 1150L * 1560 * 4, ExportSizing.estimateBytes(1000, 1500, sidebar));
        assertEquals(base + 1500L * 1220 * 4, ExportSizing.estimateBytes(1500, 1000, cinema));
    }

    @Test
    public void systemHeadroomCanOverrideAppMemoryClass() {
        assertEquals(48 * MIB, budget(512, 400, 256));
        assertEquals(ExportSizing.MIN_BUDGET, budget(512, 200, 256));
    }

    @Test
    public void collageEdgeScalesWithBudgetAndStaysWithinCanvasLimit() {
        int medium = collageEdge(224 * MIB);
        assertTrue(medium > 3200 && medium < 6400);
        assertTrue(ExportSizing.estimateBytes(medium, medium, ExportSizing.Frame.OVERLAY) <= 224 * MIB);
        assertTrue(collageEdge(48 * MIB) < medium);
        assertEquals(6400, collageEdge(448 * MIB));
    }

    @Test
    public void unusuallyLongPanoramaDoesNotExceedDecoderGuard() {
        assertArrayEquals(new int[]{12000, 240},
                fit(20000, 400, ExportSizing.Frame.STRIP, 224 * MIB));
    }

    @Test
    public void highestQualityFirstPassIgnoresBudgetButKeepsEdgeLimit() {
        ExportOptions max = new ExportOptions(ExportOptions.Performance.MAX,
                ExportOptions.Resolution.NATIVE, ExportOptions.Format.JPEG, 93, true);
        assertEquals(Long.MAX_VALUE, max.firstPassBudget(12 * MIB));
        // 真实预算装不下 8256×5504，但首试不限预算时仍按边长上限原尺寸出图。
        assertArrayEquals(new int[]{8256, 5504}, ExportSizing.fitPhoto(8256, 5504,
                ExportSizing.Frame.BLUR, max.firstPassBudget(12 * MIB), max.photoEdge()));
        // 不限预算也不能越过解码护栏。
        assertArrayEquals(new int[]{12000, 240},
                ExportSizing.fitPhoto(20000, 400, ExportSizing.Frame.STRIP, Long.MAX_VALUE, max.photoEdge()));
    }

    @Test
    public void highestQualityCollageStartsAtCanvasLimitAndFallsBackToBudget() {
        ExportOptions max = new ExportOptions(ExportOptions.Performance.MAX,
                ExportOptions.Resolution.NATIVE, ExportOptions.Format.JPEG, 93, true);
        // 首试只受画布上限约束，小预算也不缩边长。
        assertEquals(8192, max.collageEdge(48 * MIB));
        int fallback = max.collageFallbackEdge(48 * MIB);
        assertTrue(fallback < 8192);
        assertTrue(ExportSizing.estimateBytes(fallback, fallback, ExportSizing.Frame.OVERLAY) <= 48 * MIB);
        // 非最高画质首试即按预算反推，两条路一致，无从回退。
        assertEquals(ExportOptions.DEFAULT.collageEdge(48 * MIB),
                ExportOptions.DEFAULT.collageFallbackEdge(48 * MIB));
    }

    @Test
    public void halvingBothDimensionsRemovesThreeQuartersOfThePixels() {
        assertEquals(75.0, ExportSizing.pixelReductionPercent(8256L * 5504, 4128L * 2752), .001);
    }

    @Test
    public void keepingThePixelCountReportsNoReduction() {
        assertEquals(0.0, ExportSizing.pixelReductionPercent(5504L * 8256, 8256L * 5504), .001);
    }

    @Test
    public void pixelReductionSupportsCountsAboveTheIntegerLimit() {
        assertEquals(50.0, ExportSizing.pixelReductionPercent(3_000_000_000L, 1_500_000_000L), .001);
    }

    private static long budget(int app, long available, long threshold) {
        return ExportSizing.budgetBytes(app, available * MIB, threshold * MIB, ExportOptions.Performance.AUTO);
    }

    private static int[] fit(int width, int height, ExportSizing.Frame frame, long budget) {
        return ExportSizing.fitPhoto(width, height, frame, budget, ExportOptions.DEFAULT.photoEdge());
    }

    private static int collageEdge(long budget) {
        return ExportOptions.DEFAULT.collageEdge(budget);
    }
}
