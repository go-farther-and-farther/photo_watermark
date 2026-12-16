package org.photowatermark.android;

import static org.junit.Assert.*;

import org.junit.Test;

import java.util.List;

public class CameraCatalogTest {
    private static CameraCatalog.Photo photo(int id, String name, long time) {
        return CameraCatalog.photo(id, 0x10001, 7, name, 5000, time);
    }

    @Test public void recognizesPhotoProtocolsButNotStoragePrintingOrStreaming() {
        assertTrue(CameraBrand.photoInterface(6, 1, 1, null));
        assertTrue(CameraBrand.photoInterface(255, 255, 0, "MTP"));
        assertFalse(CameraBrand.photoInterface(255, 255, 0, null));
        assertFalse(CameraBrand.photoInterface(8, 6, 80, "USB Storage"));
        assertFalse(CameraBrand.photoInterface(7, 1, 2, "Canon Printer"));
        assertFalse(CameraBrand.photoInterface(14, 1, 0, "USB Video"));
    }

    @Test public void missingManufacturerFallsBackToCameraVendor() {
        assertEquals("Nikon Z7", CameraBrand.title(0x04b0, null, "Z 7"));
        assertEquals("Sony ILCE-7M4", CameraBrand.title(0x054c, "", "ILCE-7M4"));
        assertEquals("Canon EOS R5", CameraBrand.title(0x04a9, null, "Canon EOS R5"));
        assertEquals("Fujifilm X-T5", CameraBrand.title(0x04cb, null, "X-T5"));
        assertEquals("Panasonic DC-G100", CameraBrand.title(0x04da, null, "DC-G100"));
        assertEquals("USB 相机", CameraBrand.title(0, null, null));
    }

    @Test public void mixedCameraFilesStayInTheirChosenFilter() {
        for (String name : List.of("DSC00001.ArW", "IMG_0001.CR2", "IMG_0002.cr3", "DSCF0001.RAF", "P1000001.RW2")) {
            var raw = photo(1, name, 1);
            assertTrue(CameraCatalog.Filter.RAW.accepts(raw));
            assertFalse(CameraCatalog.Filter.JPEG.accepts(raw));
        }
        assertEquals(FolderPhotos.Kind.HEIF, photo(2, "IMG_0001.HIF", 2).kind());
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

    @Test public void firstScanAndEmptyCardAreDifferentFromAnUnreadCard() {
        var first = new CameraCatalog.Scan(null);
        assertFalse(first.hasPrevious());
        var next = new CameraCatalog.Scan(first.current);
        assertTrue(next.hasPrevious());
        assertTrue(next.add(photo(1, "DSC_0010.NEF", 0), false));
        assertFalse(new CameraCatalog.Scan(next.current).add(photo(12, "DSC_0010.NEF", 0), false));
    }

    @Test public void rereadIgnoresTransientHandlesAndFindsBurstsOlderDatesAndJpegPairs() {
        var first = new CameraCatalog.Scan(null);
        assertFalse(first.add(photo(1, "DSC_9999.NEF", 30), false));
        var next = new CameraCatalog.Scan(first.current);
        assertFalse(next.add(CameraCatalog.photo(88, 0x10001, 800, "DSC_9999.NEF", 5000, 30), false));
        assertTrue(next.add(photo(2, "DSC_9999.JPG", 30), false));
        assertTrue(next.add(photo(3, "DSC_0001.NEF", 30), false));
        assertTrue(next.add(photo(4, "DSC_0002.NEF", 10), false));
        assertTrue(next.add(photo(1, "DSC_9999.NEF", 70), false));
        assertTrue(next.add(CameraCatalog.photo(1, 0x10001, 7, "DSC_9999.NEF", 5001, 30), false));
        assertTrue(next.add(CameraCatalog.photo(1, 0x20001, 7, "DSC_9999.NEF", 5000, 30), false));
    }

    @Test public void storageImportDistinguishesFoldersWithIdenticalFilenames() {
        var first = new CameraCatalog.Scan(null);
        first.add(photo(1, "DSC_1234.JPG", 0), true);
        var next = new CameraCatalog.Scan(first.current);
        assertFalse(next.add(photo(2, "DSC_1234.JPG", 0), true));
        assertTrue(next.add(CameraCatalog.photo(1, 0x10001, 8, "DSC_1234.JPG", 5000, 0), true));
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
