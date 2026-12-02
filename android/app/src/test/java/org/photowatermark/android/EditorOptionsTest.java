package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

public class EditorOptionsTest {
    private static final long MIB = 1_048_576;

    @Test
    public void performanceModesScaleBudgetButStillRespectFreeSystemMemory() {
        long saver = budget(ExportOptions.Performance.SAVER, 4096);
        long auto = budget(ExportOptions.Performance.AUTO, 4096);
        long high = budget(ExportOptions.Performance.QUALITY, 4096);
        assertTrue(saver < auto && auto < high);
        assertEquals(48 * MIB, budget(ExportOptions.Performance.QUALITY, 352));
        assertTrue(ExportSizing.estimateBytes(8256, 5504, ExportSizing.Frame.BLUR) <= high);
    }

    @Test
    public void explicitResolutionStillBoundsHighQualityMode() {
        ExportOptions options = new ExportOptions(ExportOptions.Performance.QUALITY,
                ExportOptions.Resolution.SMALL, ExportOptions.Format.PNG, 93, true);
        assertEquals(2048, options.photoEdge());
        assertEquals(2048, options.collageEdge(512 * MIB));
        assertEquals("image/png", options.format().mime);
        assertEquals(".png", options.format().extension);
    }

    @Test
    public void highestQualityRealBudgetMatchesHighQualityAndFirstPassIsUnlimited() {
        // 回退预算就是按 MAX 参数（和高画质同参数）算出的真实预算。
        assertEquals(budget(ExportOptions.Performance.QUALITY, 4096),
                budget(ExportOptions.Performance.MAX, 4096));
        ExportOptions max = new ExportOptions(ExportOptions.Performance.MAX,
                ExportOptions.Resolution.NATIVE, ExportOptions.Format.JPEG, 93, true);
        assertEquals(Long.MAX_VALUE, max.firstPassBudget(512 * MIB));
        ExportOptions quality = new ExportOptions(ExportOptions.Performance.QUALITY,
                ExportOptions.Resolution.NATIVE, ExportOptions.Format.JPEG, 93, true);
        assertEquals(512 * MIB, quality.firstPassBudget(512 * MIB));
    }

    @Test
    public void autoEnableOnlyUpgradesQualifiedAutoDevicesBeforeFirstJudgement() {
        DeviceCapability strong = new DeviceCapability(16L << 30, 8, "");
        DeviceCapability weak = new DeviceCapability(8L << 30, 8, "");
        assertEquals(ExportOptions.Performance.MAX,
                ExportOptions.autoEnabled(ExportOptions.Performance.AUTO, false, strong));
        assertEquals(ExportOptions.Performance.AUTO,
                ExportOptions.autoEnabled(ExportOptions.Performance.AUTO, false, weak));
        assertEquals(ExportOptions.Performance.SAVER,
                ExportOptions.autoEnabled(ExportOptions.Performance.SAVER, false, strong));
        // 判定过一次就尊重存档，不再自动升级；已选最高画质的原样保留。
        assertEquals(ExportOptions.Performance.AUTO,
                ExportOptions.autoEnabled(ExportOptions.Performance.AUTO, true, strong));
        assertEquals(ExportOptions.Performance.MAX,
                ExportOptions.autoEnabled(ExportOptions.Performance.MAX, true, strong));
    }

    @Test
    public void fixedAspectCanvasFitsEveryTemplateAndSelectedTileIsFound() {
        for (CollageLayout.Aspect aspect : CollageLayout.Aspect.values()) {
            for (CollageLayout.Template template : CollageLayout.Template.values()) {
                CollageLayout layout = new CollageLayout(1600, 9, template, aspect,
                        CollageLayout.Spacing.WIDE, true);
                assertTrue(layout.width() <= 1600 && layout.height() <= 1600);
                if (aspect != CollageLayout.Aspect.AUTO) {
                    assertEquals((double) aspect.width / aspect.height,
                            (double) layout.width() / layout.height(), .002);
                }
                for (int index = 0; index < 9; index++) {
                    CollageLayout.Box tile = layout.tile(index);
                    assertTrue(tile.width() > 0 && tile.height() > 0);
                    assertTrue(tile.left() >= 0 && tile.right() <= layout.width());
                    assertTrue(tile.top() >= 0 && tile.bottom() <= layout.signatureTop());
                    assertEquals(index, layout.tileAt(tile.left() + .5f, tile.top() + .5f));
                }
                assertEquals(-1, layout.tileAt(0, layout.height() - 1));
            }
        }
    }

    @Test
    public void tightSpacingHasNoGapBetweenAdjacentTiles() {
        CollageLayout layout = new CollageLayout(1000, 3, CollageLayout.Template.ROW,
                CollageLayout.Aspect.AUTO, CollageLayout.Spacing.TIGHT, false);
        assertEquals(layout.tile(0).right(), layout.tile(1).left());
        assertEquals(layout.tile(1).right(), layout.tile(2).left());
    }

    private static long budget(ExportOptions.Performance mode, long availableMib) {
        return ExportSizing.budgetBytes(256, availableMib * MIB, 256 * MIB, mode);
    }
}
