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
        assertEquals(HEIF, FolderPhotos.kind("photo.heic", "image/heic"));
    }

    @Test public void classifiesCommonNonRawFormatsIncludingImageMimeFallback() {
        assertEquals(HEIF, FolderPhotos.kind("IMG_001.heif", null));
        assertEquals(WEBP, FolderPhotos.kind("img.webp", "image/webp"));
        assertEquals(GIF, FolderPhotos.kind("emoji.GIF", null));
        assertEquals(BMP, FolderPhotos.kind("paint.bmp", "image/x-ms-bmp"));
        assertEquals(AVIF, FolderPhotos.kind("modern.avif", "image/avif"));
        assertEquals(TIFF, FolderPhotos.kind("scan.tiff", null));
        assertEquals(JPEG, FolderPhotos.kind("chat.jfif", "application/octet-stream"));
        // mime 是 image/* 但扩展名不认识时兜底显示，避免再漏格式。
        assertEquals(IMAGE, FolderPhotos.kind("weird", "image/x-fancy"));
        assertEquals(OTHER, FolderPhotos.kind("report.pdf", "application/pdf"));
    }

    @Test public void imagesFilterCoversNewFormatsWhileRawFilterStaysExclusive() {
        var raw = new FolderPhotos.Entry("1", "a.NEF", RAW, 1, 30);
        var heif = new FolderPhotos.Entry("2", "b.heic", HEIF, 1, 20);
        var webp = new FolderPhotos.Entry("3", "c.webp", WEBP, 1, 10);
        var fallback = new FolderPhotos.Entry("4", "d", IMAGE, 1, 5);
        var entries = List.of(raw, heif, webp, fallback);
        assertEquals(List.of(heif, webp, fallback),
                FolderPhotos.visible(entries, FolderPhotos.Filter.IMAGES, FolderPhotos.Order.NEWEST));
        assertEquals(List.of(raw),
                FolderPhotos.visible(entries, FolderPhotos.Filter.RAW, FolderPhotos.Order.NEWEST));
        assertEquals(List.of(raw, heif, webp, fallback),
                FolderPhotos.visible(entries, FolderPhotos.Filter.ALL, FolderPhotos.Order.NEWEST));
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
