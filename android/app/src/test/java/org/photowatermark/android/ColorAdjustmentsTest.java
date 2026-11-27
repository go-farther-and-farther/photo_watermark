package org.photowatermark.android;

import org.junit.Test;

import java.util.Arrays;
import java.util.HashSet;

import static org.junit.Assert.assertEquals;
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
}
