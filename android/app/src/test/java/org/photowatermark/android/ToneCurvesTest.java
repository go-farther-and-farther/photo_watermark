package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.*;

public class ToneCurvesTest {
    @Test public void neutralCurvesPreserveTheExistingLightLookup() {
        assertTrue(ToneCurves.NONE.isNone());
        int[] light = ColorAdjustments.toneCurve(50, -20, 25);
        int[][] channels = ToneCurves.NONE.luts(light);
        for (int[] channel : channels) assertArrayEquals(light, channel);
    }

    @Test public void appliesLightThenMasterThenIndividualChannels() {
        var master = ToneCurves.Curve.IDENTITY.insert(128, 160);
        var red = ToneCurves.Curve.IDENTITY.insert(160, 192);
        ToneCurves curves = ToneCurves.NONE.with(ToneCurves.Channel.MASTER, master)
                .with(ToneCurves.Channel.RED, red);
        int[] light = ToneCurves.Curve.IDENTITY.lut();
        light[96] = 128;
        int[][] luts = curves.luts(light);
        assertEquals(192, luts[0][96]);
        assertEquals(160, luts[1][96]);
        assertEquals(160, luts[2][96]);
        assertEquals(128, light[96]);
        assertEquals(0x35c0a0a0, ToneCurves.apply(0x35606060, luts));
    }

    @Test public void pointMovesKeepNeighborsOrderedAndEndpointsPresent() {
        var curve = ToneCurves.Curve.IDENTITY.insert(128, 140).insert(50, 35);
        assertEquals(new ToneCurves.Point(50, 35), curve.points().get(1));
        assertSame(curve, curve.insert(50, 90));
        assertSame(curve, curve.remove(0));
        assertSame(curve, curve.remove(curve.points().size() - 1));
        var moved = curve.move(1, 250, 999);
        assertEquals(new ToneCurves.Point(127, 255), moved.points().get(1));
        assertEquals(new ToneCurves.Point(0, 20), moved.move(0, 100, 20).points().get(0));
        assertEquals(curve.points().size() - 1, moved.remove(1).points().size());
    }

    @Test public void interpolatesBetweenAnchorsAndRoundTripsPreferences() {
        var curve = ToneCurves.Curve.IDENTITY.insert(128, 64);
        int[] lut = curve.lut();
        assertEquals(32, lut[64]);
        assertEquals(64, lut[128]);
        assertEquals(255, lut[255]);
        ToneCurves edited = ToneCurves.NONE.with(ToneCurves.Channel.BLUE, curve);
        assertEquals(edited, ToneCurves.fromSaved(edited.save()));
        assertEquals(ToneCurves.NONE, ToneCurves.fromSaved(""));
        assertEquals(ToneCurves.NONE, ToneCurves.fromSaved("错误"));
    }
}
