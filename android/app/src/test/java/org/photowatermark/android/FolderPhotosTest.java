package org.photowatermark.android;

import org.junit.Test;

import java.util.List;

import static org.junit.Assert.*;
import static org.photowatermark.android.FolderPhotos.Kind.*;
import static org.photowatermark.android.FolderPhotos.Toggle.*;

public class FolderPhotosTest {
    @Test public void classifiesSupportedPhotosAndRecognizesRawWithGenericMime() {
        assertEquals(RAW, FolderPhotos.kind("P1092826.RW2", "application/octet-stream"));
        assertEquals(RAW, FolderPhotos.kind("capture", "image/x-nikon-nef"));
        assertEquals(JPEG, FolderPhotos.kind("p.JpEg", null));
        assertEquals(PNG, FolderPhotos.kind("photo", "image/png"));
        assertEquals(DIRECTORY, FolderPhotos.kind("dir.RW2", "vnd.android.document/directory"));
        assertEquals(OTHER, FolderPhotos.kind("photo.heic", "image/heic"));
    }

    @Test public void rawFilterKeepsFoldersAndSortsPhotosByModificationTime() {
        var newer = new FolderPhotos.Entry("1", "b.RW2", RAW, 10, 80);
        var older = new FolderPhotos.Entry("2", "a.RW2", RAW, 10, 40);
        var folder = new FolderPhotos.Entry("3", "zzz", DIRECTORY, 0, 0);
        var png = new FolderPhotos.Entry("4", "c.PNG", PNG, 10, 60);
        var pdf = new FolderPhotos.Entry("5", "a.PDF", OTHER, 10, 60);
        var entries = List.of(older, png, newer, folder, pdf);
        assertEquals(List.of(folder, newer, older),
                FolderPhotos.visible(entries, FolderPhotos.Filter.RAW, FolderPhotos.Order.NEWEST));
        assertEquals(List.of(folder, png),
                FolderPhotos.visible(entries, FolderPhotos.Filter.IMAGES, FolderPhotos.Order.NAME));
        assertEquals(List.of(folder, older, newer, png),
                FolderPhotos.visible(entries, FolderPhotos.Filter.ALL, FolderPhotos.Order.NAME));
    }

    @Test public void selectionRejectsExistingPhotosAndKeepsPickingOrder() {
        var selection = new FolderPhotos.Selection<>(2, List.of("already"));
        assertEquals(ALREADY_IMPORTED, selection.toggle("already"));
        assertEquals(ADDED, selection.toggle("b"));
        assertEquals(ADDED, selection.toggle("a"));
        assertEquals(LIMIT, selection.toggle("c"));
        assertEquals(List.of("b", "a"), selection.picked());
        assertEquals(REMOVED, selection.toggle("b"));
        assertEquals(ADDED, selection.toggle("c"));
        assertEquals(List.of("a", "c"), selection.picked());
    }

    @Test public void columnCountUsesAvailableWindowWidth() {
        assertEquals(3, FolderPhotos.columns(360));
        assertEquals(3, FolderPhotos.columns(599));
        assertEquals(4, FolderPhotos.columns(600));
        assertEquals(4, FolderPhotos.columns(839));
        assertEquals(5, FolderPhotos.columns(840));
    }
}
