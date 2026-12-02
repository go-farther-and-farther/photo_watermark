package org.photowatermark.android;

import org.junit.Test;

import java.util.Arrays;
import java.util.Random;

import static org.junit.Assert.assertEquals;

public class HslMixerTest {
    @Test public void matchesReferenceVectors() {
        HslAdjustments.Adjustment[] typical = new HslAdjustments.Adjustment[8];
        typical[1] = new HslAdjustments.Adjustment(-15, -10, 10);
        typical[3] = new HslAdjustments.Adjustment(-25, -15, 0);
        typical[4] = new HslAdjustments.Adjustment(10, 0, 0);
        typical[5] = new HslAdjustments.Adjustment(0, 20, 0);
        HslMixer mixer = new HslMixer(new HslAdjustments(typical));
        check(new HslMixer(HslAdjustments.NONE), 0xe6b496, 0xe6b496);
        check(mixer, 0x808080, 0x808080);
        check(mixer, 0xe6b496, 0xefbea7);
        check(band(1, 0, 0, 30), 0xfad2b4, 0xffeee1);
        check(mixer, 0x45b82e, 0x57ae33);
        check(mixer, 0x87b4e6, 0x80b6f2);
        check(band(5, 0, -100, 0), 0x87b4e6, 0xacacac);
        check(band(5, 0, 0, -40), 0x87b4e6, 0x5b88ba);
        check(band(0, 100, 0, 0), 0xd73c32, 0xac5c00);
        check(band(0, 100, 0, 0), 0xd76742, 0xc77429);
        check(band(4, 0, 100, 0), 0x3cc8b4, 0x00e4c3);
        check(band(2, 0, 0, -100), 0xe6d25a, 0x877400);
        HslAdjustments.Adjustment[] all = new HslAdjustments.Adjustment[8];
        Arrays.fill(all, new HslAdjustments.Adjustment(100, 100, 100));
        check(new HslMixer(new HslAdjustments(all)), 0xe6b496, 0xfff3bc);
        check(band(7, -100, 0, 0), 0xd742a5, 0xba47da);
    }

    @Test public void neutralSettingsAndGreyStayBitExact() {
        HslMixer neutral = new HslMixer(HslAdjustments.NONE);
        Random random = new Random(1);
        for (int i = 0; i < 10_000; i++) {
            int pixel = random.nextInt();
            assertEquals(pixel, neutral.apply(pixel));
        }
        HslMixer active = band(0, 100, -100, 100);
        for (int grey = 0; grey < 256; grey++) {
            int pixel = 0x73000000 | grey * 0x010101;
            assertEquals(pixel, active.apply(pixel));
        }
    }

    private static HslMixer band(int index, int hue, int saturation, int lightness) {
        HslAdjustments.Adjustment[] bands = new HslAdjustments.Adjustment[8];
        bands[index] = new HslAdjustments.Adjustment(hue, saturation, lightness);
        return new HslMixer(new HslAdjustments(bands));
    }

    private static void check(HslMixer mixer, int input, int expected) {
        assertEquals(expected | 0x73000000, mixer.apply(input | 0x73000000));
    }
}
