package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.*;

public class ColorGradingTest {
    @Test public void matchesReferenceVectors() {
        ColorGrading teal = new ColorGrading(200, 35, 0, 0, 40, 25, 50, 0);
        check(ColorGrading.NONE, 0x0db159, 0x0db159);
        check(teal, 0x000000, 0x000000);
        check(teal, 0xffffff, 0xffffff);
        check(teal, 0x808080, 0x808080);
        check(teal, 0x202020, 0x10232d);
        check(teal, 0xe0e0e0, 0xe5e0d4);
        check(teal, 0x96beeb, 0x98bee6);
        check(new ColorGrading(200, 35, 0, 0, 40, 25, 0, 0), 0x202020, 0x10232d);
        check(new ColorGrading(200, 35, 0, 0, 40, 25, 100, 0), 0x202020, 0x13232b);
        check(new ColorGrading(200, 35, 0, 0, 40, 25, 50, -100), 0x404040, 0x31434c);
        check(new ColorGrading(200, 35, 0, 0, 40, 25, 50, 100), 0x404040, 0x3f4041);
        check(teal, 0xc81e28, 0xc11f2e);
        check(new ColorGrading(250, 100, 30, 100, 50, 100, 50, 0), 0x808080, 0xa37a52);
        check(new ColorGrading(215, 60, 0, 0, 45, 60, 50, 0), 0xffffff, 0xffffff);
        int[][] lut = teal.lut();
        assertArrayEquals(new int[]{-8, 2, 6}, new int[]{lut[0][64], lut[1][64], lut[2][64]});
        assertArrayEquals(new int[]{3, 0, -7}, new int[]{lut[0][192], lut[1][192], lut[2][192]});
    }

    @Test public void normalizesControls() {
        assertEquals(new ColorGrading(0, 100, 359, 0, 1, 0, 100, -100),
                new ColorGrading(360, 110, -1, -10, 721, 0, 110, -110));
        assertTrue(new ColorGrading(120, 0, 90, 0, 0, 0, 100, 100).isNone());
    }

    private static void check(ColorGrading grading, int input, int expected) {
        int[][] lut = grading.lut();
        assertEquals(expected | 0x37000000, ColorGrading.apply(input | 0x37000000, lut[0], lut[1], lut[2]));
    }
}
