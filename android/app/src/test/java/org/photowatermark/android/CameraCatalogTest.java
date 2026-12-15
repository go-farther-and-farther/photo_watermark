package org.photowatermark.android;

import static org.junit.Assert.*;

import org.junit.Test;

import java.util.List;

public class CameraCatalogTest {
    private static CameraCatalog.Photo photo(int id, String name, long time) {
        return CameraCatalog.photo(id, 0x10001, 7, name, 5000, time);
    }

    @Test public void rawAndJpegAreSeparateEvenWhenTheyShareANameAndTime() {
        var jpeg = photo(1, "DSC_1234.JPG", 30);
        var raw = photo(2, "DSC_1234.nEf", 30);
        var tif = photo(3, "DSC_1235.TIF", 40);
        var files = List.of(jpeg, raw, tif);
        assertEquals(List.of(raw), CameraCatalog.visible(files, CameraCatalog.Filter.RAW));
        assertEquals(List.of(jpeg), CameraCatalog.visible(files, CameraCatalog.Filter.JPEG));
        assertEquals(List.of(tif, raw, jpeg), CameraCatalog.visible(files, CameraCatalog.Filter.ALL));
        assertEquals("nef", raw.extension());
    }

    @Test public void sortsByCaptureTimeAcrossNumberRollover() {
        var old = photo(-2, "DSC_9999.NEF", 100);
        var newest = photo(1, "DSC_0001.NEF", 200);
        var unknown = photo(3, "DSC_0002.NEF", 0);
        assertEquals(List.of(newest, old, unknown),
                CameraCatalog.visible(List.of(old, unknown, newest), CameraCatalog.Filter.ALL));
    }

    @Test public void ignoresVideosSidecarsAndPaths() {
        for (String name : List.of("DCIM", "clip.MOV", "DSC_0001.XMP", ".cache.JPG", "../x.JPG",
                "sub\\test.NEF", "a\nb.JPG", "a".repeat(201) + ".jpg")) assertNull(photo(1, name, 0));
        assertNull(photo(1, null, 0));
    }

    @Test public void watchSkipsOldFilesAndRetriesOnlyUnfinishedHandles() {
        var watch = new CameraCatalog.Watch(CameraCatalog.Filter.ALL, new int[]{8, 4, -100});
        int[] burst = {-100, 8, 5, 4, 11, 9};
        assertEquals(List.of(5, 11, 9), watch.pending(burst));
        watch.done(5);
        watch.done(9);
        assertEquals(List.of(11), watch.pending(burst));
        watch.done(11);
        assertTrue(watch.pending(new int[]{8, 9, 4, 11, 5}).isEmpty());
        assertEquals(List.of(3), watch.pending(new int[]{5, 4, -100, 3}));
    }
}
