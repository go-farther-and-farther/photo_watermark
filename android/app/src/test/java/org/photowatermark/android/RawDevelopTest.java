package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

public class RawDevelopTest {
    @Test
    public void exposureMultiplierMatchesStopsOfOnePercent() {
        assertEquals(1f, new RawDevelop(0, 0, 0, true).exposureMultiplier(), 1e-6f);
        assertEquals(2f, new RawDevelop(100, 0, 0, true).exposureMultiplier(), 1e-3f);
        assertEquals(.25f, new RawDevelop(-200, 0, 0, true).exposureMultiplier(), 1e-3f);
        assertEquals(4f, new RawDevelop(300, 0, 0, true).exposureMultiplier(), 1e-3f);
        assertEquals(.25f, new RawDevelop(-300, 0, 0, true).exposureMultiplier(), 1e-3f);
    }

    @Test
    public void multipliersReturnNullWithoutShiftOrCamera() {
        float[] camera = {2f, 1f, 1.5f, 0f};
        assertNull(RawDevelop.multipliers(camera, 0, 0));
        assertNull(RawDevelop.multipliers(null, 60, 20));
        assertNull(RawDevelop.multipliers(new float[]{2f, 1f}, 60, 20));
    }

    @Test
    public void temperatureScalesRedAndBlueSymmetrically() {
        float[] camera = {2f, 1f, 1.5f, 0f};
        float[] warmer = RawDevelop.multipliers(camera, 100, 0);
        assertEquals(2f * 1.6245f, warmer[0], .001f);
        assertEquals(1.5f / 1.6245f, warmer[2], .001f);
        assertEquals(1f, warmer[1], 1e-6f);
        float[] cooler = RawDevelop.multipliers(camera, -100, 0);
        assertEquals(2f / 1.6245f, cooler[0], .001f);
        assertEquals(1.5f * 1.6245f, cooler[2], .001f);
        assertEquals(1f, cooler[1], 1e-6f);
    }

    @Test
    public void tintScalesGreenOnlyAndFourthChannelFallsBack() {
        float[] camera = {2f, 1f, 1.5f, 0f};
        float[] tinted = RawDevelop.multipliers(camera, 0, 100);
        assertEquals(.7071f, tinted[1], .001f);
        assertEquals(2f, tinted[0], 1e-6f);
        assertEquals(1.5f, tinted[2], 1e-6f);
        assertEquals(tinted[1], tinted[3], 1e-6f);
        float[] fourChannel = RawDevelop.multipliers(new float[]{2f, 1f, 1.5f, 1.3f}, 0, 100);
        assertEquals(1.3f * .7071f, fourChannel[3], .001f);
        float[] threeChannel = RawDevelop.multipliers(new float[]{2f, 1f, 1.5f}, 0, 100);
        assertEquals(threeChannel[1], threeChannel[3], 1e-6f);
    }
}
