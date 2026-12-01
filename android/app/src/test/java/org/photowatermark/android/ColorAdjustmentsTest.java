package org.photowatermark.android;

import org.junit.Test;

import java.util.Arrays;
import java.util.HashSet;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

public class ColorAdjustmentsTest {
    @Test
    public void orangeSaturationLeavesGreenAndGreyUnchanged() {
        HslAdjustments mix = new HslAdjustments(0, -80, 0, 0, 0, 0, 0, 0, 0);
        assertTrue(mix.apply(0xffdb7625) != 0xffdb7625);
        assertEquals(0xff35c941, mix.apply(0xff35c941));
        assertEquals(0xff808080, mix.apply(0xff808080));
    }

    @Test
    public void lightControlsTargetDifferentTonalRanges() {
        assertNull(ColorAdjustments.DEFAULT.toneCurve());
        int[] highlights = ColorAdjustments.toneCurve(0, -70, 0);
        int[] shadows = ColorAdjustments.toneCurve(0, 0, 70);
        int[] exposure = ColorAdjustments.toneCurve(100, 0, 0);
        assertEquals(40, highlights[40]);
        assertTrue(highlights[200] < 200);
        assertEquals(220, shadows[220]);
        assertTrue(shadows[50] > 50);
        assertTrue(exposure[100] > 130);
    }

    @Test
    public void manualTemperatureAndTintShiftNeutralChannels() {
        float[] manual = new ColorAdjustments(ColorAdjustments.Preset.ORIGINAL,
                70, 0, 0, 0, 0, 0, 0, 60, 40).matrix();
        assertTrue(manual[0] > 1f);
        assertTrue(manual[6] < 1f);
        assertTrue(manual[12] < manual[0]);
    }

    @Test
    public void originalAndZeroStrengthSkipColorFilter() {
        assertNull(ColorAdjustments.DEFAULT.matrix());
        assertNull(new ColorAdjustments(ColorAdjustments.Preset.WARM, 0, 0).matrix());
    }

    @Test
    public void temperatureUsesSelectedStrength() {
        float[] warm = new ColorAdjustments(ColorAdjustments.Preset.WARM, 50, 0).matrix();
        assertEquals(1.05f, warm[0], .001f);
        assertEquals(.92f, warm[12], .001f);
        float[] cool = new ColorAdjustments(ColorAdjustments.Preset.COOL, 100, 0).matrix();
        assertEquals(.88f, cool[0], .001f);
        assertEquals(1.13f, cool[12], .001f);
    }

    @Test
    public void blackAndWhiteUsesSameLuminanceForEveryChannelAndPreservesAlpha() {
        float[] mono = new ColorAdjustments(ColorAdjustments.Preset.MONO, 100, 0).matrix();
        for (int channel = 0; channel < 3; channel++) {
            assertEquals(.213f, mono[channel * 5], .001f);
            assertEquals(.715f, mono[channel * 5 + 1], .001f);
            assertEquals(.072f, mono[channel * 5 + 2], .001f);
        }
        assertEquals(1f, mono[18], 0f);
    }

    @Test
    public void brightnessWorksWithOriginalColor() {
        float[] bright = new ColorAdjustments(ColorAdjustments.Preset.ORIGINAL, 70, 50).matrix();
        assertEquals(1f, bright[0], 0f);
        assertEquals(21f, bright[4], .001f);
        assertEquals(21f, bright[9], .001f);
        assertEquals(21f, bright[14], .001f);
        assertEquals(0f, bright[19], 0f);
    }

    @Test
    public void newPresetsHaveDistinctLooksAndRespectZeroStrength() {
        HashSet<String> looks = new HashSet<>();
        for (ColorAdjustments.Preset preset : new ColorAdjustments.Preset[]{
                ColorAdjustments.Preset.PORTRAIT, ColorAdjustments.Preset.VINTAGE,
                ColorAdjustments.Preset.CINEMA, ColorAdjustments.Preset.DRAMATIC_MONO,
                ColorAdjustments.Preset.MUTED}) {
            assertNull(new ColorAdjustments(preset, 0, 0).matrix());
            float[] matrix = new ColorAdjustments(preset, 100, 0).matrix();
            assertTrue(looks.add(Arrays.toString(matrix)));
            assertEquals(1f, matrix[18], 0f);
        }
    }

    @Test
    public void contrastPreservesNeutralMidpointAndSaturationCanRemoveColor() {
        float[] color = new ColorAdjustments(ColorAdjustments.Preset.ORIGINAL,
                70, 0, 80, -100).matrix();
        for (int channel = 0; channel < 3; channel++) {
            int offset = channel * 5;
            float midpoint = 128 * (color[offset] + color[offset + 1] + color[offset + 2]) + color[offset + 4];
            assertEquals(128, midpoint, .001f);
            assertEquals(color[0], color[offset], .001f);
        }
    }

    @Test
    public void overSubtractsDevelopedExposureTemperatureAndTint() {
        ColorAdjustments color = new ColorAdjustments(ColorAdjustments.Preset.ORIGINAL,
                70, 0, 0, 0, 100, 20, 0, 60, -40);
        ColorAdjustments reduced = color.over(new RawDevelop(40, 60, 40, true));
        assertEquals(60, reduced.exposure());
        assertEquals(0, reduced.temperature());
        assertEquals(-80, reduced.tint());
        assertEquals(20, reduced.highlights());
        ColorAdjustments unchanged = color.over(RawDevelop.NONE);
        assertEquals(color.exposure(), unchanged.exposure());
        assertEquals(color.temperature(), unchanged.temperature());
        assertEquals(color.tint(), unchanged.tint());
    }

    @Test
    public void toneCurveNeedsOneActiveSliderAmongFive() {
        assertNull(ColorAdjustments.toneCurve(0, 0, 0, 0, 0));
        assertNotNull(ColorAdjustments.toneCurve(0, 0, 0, 0, 1));
        assertNotNull(ColorAdjustments.toneCurve(0, 0, 0, 1, 0));
    }

    @Test
    public void whitesBoostHighlightsWithoutClippingAndNegativeLowersThem() {
        int[] raised = ColorAdjustments.toneCurve(0, 0, 0, 100, 0);
        assertEquals(255, raised[255]);
        assertTrue(raised[128] > 128);
        assertTrue(monotonic(raised));
        int[] lowered = ColorAdjustments.toneCurve(0, 0, 0, -100, 0);
        assertTrue(lowered[255] < 255);
        assertTrue(monotonic(lowered));
    }

    @Test
    public void blacksLiftOrSinkOnlyTheShadowEnd() {
        int[] lifted = ColorAdjustments.toneCurve(0, 0, 0, 0, 100);
        assertTrue(lifted[0] > 0);
        assertTrue(monotonic(lifted));
        int[] sunk = ColorAdjustments.toneCurve(0, 0, 0, 0, -100);
        assertEquals(0, sunk[0]);
        assertTrue(sunk[32] < 32);
        assertTrue(monotonic(sunk));
    }

    private static boolean monotonic(int[] curve) {
        for (int i = 1; i < curve.length; i++) {
            if (curve[i - 1] > curve[i]) {
                return false;
            }
        }
        return true;
    }

    @Test
    public void vibranceKeepsGreyAndZeroAmountUntouched() {
        assertEquals(0xff808080, ColorAdjustments.vibrance(0xff808080, 100));
        assertEquals(0xff808080, ColorAdjustments.vibrance(0xff808080, -100));
        assertEquals(0xffdb7625, ColorAdjustments.vibrance(0xffdb7625, 0));
    }

    @Test
    public void vibranceAddsMoreToMutedColorsThanSaturatedOnes() {
        int mutedBefore = chroma(0xffe0dcd8);
        int mutedAfter = chroma(ColorAdjustments.vibrance(0xffe0dcd8, 100));
        int richBefore = chroma(0xffc04040);
        int richAfter = chroma(ColorAdjustments.vibrance(0xffc04040, 100));
        assertTrue(mutedAfter > mutedBefore);
        assertTrue(richAfter > richBefore);
        assertTrue((double) mutedAfter / mutedBefore > (double) richAfter / richBefore);
    }

    @Test
    public void vibranceNegativeCollapsesToLumaAndAlphaSurvives() {
        int collapsed = ColorAdjustments.vibrance(0x308040c0, -100);
        assertEquals(0x30, (collapsed >>> 24) & 255);
        int red = (collapsed >>> 16) & 255;
        int green = (collapsed >>> 8) & 255;
        int blue = collapsed & 255;
        assertEquals(red, green);
        assertEquals(green, blue);
    }

    private static int chroma(int pixel) {
        int red = (pixel >>> 16) & 255;
        int green = (pixel >>> 8) & 255;
        int blue = pixel & 255;
        return Math.max(red, Math.max(green, blue)) - Math.min(red, Math.min(green, blue));
    }
}
