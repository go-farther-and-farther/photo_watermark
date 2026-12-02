package org.photowatermark.android;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class DeviceCapabilityTest {
    private static final long GIB = 1L << 30;

    @Test
    public void maxQualityGateNeedsBothRamAndCores() {
        // 10.5 GiB = 11_274_289_152 字节，门槛两侧各取一点。
        assertTrue(new DeviceCapability(11_274_289_152L, 8, "").supportsMax());
        assertFalse(new DeviceCapability(11_274_289_151L, 8, "").supportsMax());
        assertFalse(new DeviceCapability(16 * GIB, 7, "").supportsMax());
        assertTrue(new DeviceCapability(16 * GIB, 8, "").supportsMax());
    }

    @Test
    public void ramLabelSnapsToNearestStandardSize() {
        assertEquals("16 GB", new DeviceCapability((long) (15.9 * GIB), 8, "").ramLabel());
        assertEquals("12 GB", new DeviceCapability((long) (11.3 * GIB), 8, "").ramLabel());
        assertEquals("8 GB", new DeviceCapability((long) (7.3 * GIB), 8, "").ramLabel());
        // 距离相等取大的：3.5 GiB 介于 3 和 4 之间，取 4。
        assertEquals("4 GB", new DeviceCapability(3_758_096_384L, 8, "").ramLabel());
    }

    @Test
    public void summaryListsRamCoresAndOptionalSoc() {
        assertEquals("16 GB 内存 · 8 核", new DeviceCapability(16 * GIB, 8, null).summary());
        assertEquals("16 GB 内存 · 8 核", new DeviceCapability(16 * GIB, 8, "unknown").summary());
        assertEquals("16 GB 内存 · 8 核", new DeviceCapability(16 * GIB, 8, "").summary());
        assertEquals("16 GB 内存 · 8 核 · 天玑9300", new DeviceCapability(16 * GIB, 8, "天玑9300").summary());
    }
}
