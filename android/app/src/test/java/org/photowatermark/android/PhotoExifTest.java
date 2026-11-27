package org.photowatermark.android;

import org.junit.Test;

import java.util.Collections;
import java.util.Map;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class PhotoExifTest {
    @Test
    public void reportsPartialShootingInformationWithoutGuessingTheCamera() {
        assertEquals("有拍摄参数 · 缺少相机型号", PhotoExif.previewNote("", "50mm  f/1.2  1/250s  ISO 100"));
        assertEquals("这张照片未读取到相机和曝光信息", PhotoExif.previewNote("", ""));
        assertEquals("", PhotoExif.previewNote("ILCE-7M5", "ISO 100"));
    }

    @Test
    public void preservesCameraAndExposureWithoutLocationOrDeviceSerial() {
        Map<String, String> input = Map.of(
                "ExposureTime", "1/125", "FNumber", "56/10", "PhotographicSensitivity", "100",
                "FocalLength", "120/1", "LensModel", "50-200mm", "GPSLatitude", "30/1,1/1,0/1",
                "BodySerialNumber", "1234");
        Map<String, String> output = PhotoExif.forOutput(input, 1200, 1600, true);
        for (String key : new String[]{"ExposureTime", "FNumber", "PhotographicSensitivity", "FocalLength", "LensModel"}) {
            assertEquals(input.get(key), output.get(key));
        }
        assertFalse(output.containsKey("GPSLatitude"));
        assertFalse(output.containsKey("BodySerialNumber"));
    }

    @Test
    public void rewritesOrientationAndBothDimensionPairs() {
        Map<String, String> output = PhotoExif.forOutput(Map.of(
                "Orientation", "6", "ImageWidth", "4000", "Model", "Test Camera"), 1800, 2400, true);
        assertEquals("1", output.get("Orientation"));
        assertEquals("1800", output.get("ImageWidth"));
        assertEquals("2400", output.get("ImageLength"));
        assertEquals("1800", output.get("PixelXDimension"));
        assertEquals("2400", output.get("PixelYDimension"));
    }

    @Test
    public void strippedOrExifLessOutputHasNoCopiedTags() {
        assertTrue(PhotoExif.forOutput(Map.of("ExposureTime", "1/100"), 100, 100, false).isEmpty());
        assertTrue(PhotoExif.forOutput(Collections.emptyMap(), 100, 100, true).isEmpty());
    }
}
