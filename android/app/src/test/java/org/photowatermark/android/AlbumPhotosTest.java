package org.photowatermark.android;

import org.junit.Test;

import java.util.List;

import static org.junit.Assert.*;
import static org.photowatermark.android.FolderPhotos.Kind.HEIF;
import static org.photowatermark.android.FolderPhotos.Kind.JPEG;
import static org.photowatermark.android.FolderPhotos.Kind.RAW;

public class AlbumPhotosTest {
    private static AlbumPhotos.Row row(long id, String name, String mime, long taken, long modified,
                                       String bucketId, String bucketName) {
        return new AlbumPhotos.Row(id, name, mime, 1024, taken, modified, bucketId, bucketName);
    }

    @Test public void groupsRowsIntoAllPhotosFirstThenBucketsInRecencyOrder() {
        var rows = List.of(
                row(1, "a.jpg", "image/jpeg", 200_000, 20, "10", "Camera"),
                row(2, "b.heic", "image/heic", 150_000, 15, "20", "Screenshots"),
                row(3, "c.jpg", "image/jpeg", 100_000, 10, "10", "Camera"),
                row(4, "d.dng", "image/x-adobe-dng", 0, 5, "30", "Nikon"));
        var albums = AlbumPhotos.albums(rows);
        assertEquals(4, albums.size());
        var all = albums.get(0);
        assertEquals(AlbumPhotos.ALL_BUCKET, all.bucketId());
        assertEquals("全部照片", all.name());
        assertEquals(4, all.count());
        assertEquals(1, all.coverId());
        // 相册按各自的最新照片排序。
        assertEquals("10", albums.get(1).bucketId());
        assertEquals("Camera", albums.get(1).name());
        assertEquals(2, albums.get(1).count());
        assertEquals(1, albums.get(1).coverId());       // 封面取桶内最新一张
        assertEquals("20", albums.get(2).bucketId());
        assertEquals(4, albums.get(3).coverId());
    }

    @Test public void unorderedMediaRowsUseCaptureOrModificationTimeForAlbumCovers() {
        var older = row(2, "old.jpg", "image/jpeg", 130_000, 300, "10", "Camera");
        var fallback = row(5, "new.webp", "image/webp", 0, 155, "10", "Camera");
        var screenshot = row(9, "screen.png", "image/png", 140_000, 700, "20", "Screenshots");
        var outsideAlbum = row(11, "outside.jpg", "image/jpeg", 160_000, 0, "", "");
        var albums = AlbumPhotos.albums(List.of(older, screenshot, fallback, outsideAlbum));
        assertEquals(3, albums.size());
        assertEquals(11, albums.get(0).coverId());
        assertEquals(4, albums.get(0).count());
        assertEquals("10", albums.get(1).bucketId());
        assertEquals(5, albums.get(1).coverId());
        assertEquals(2, albums.get(1).count());
        assertEquals("20", albums.get(2).bucketId());
    }

    @Test public void fallsBackToModifiedTimeAndPlaceholderAlbumName() {
        var row = row(9, "e.jpg", "image/jpeg", 0, 60, "40", null);
        assertEquals(60000, AlbumPhotos.photoTime(row));    // 拍摄时间缺失回落修改时间（秒→毫秒）
        assertEquals("未命名相册", AlbumPhotos.albumName(row));
        var albums = AlbumPhotos.albums(List.of(row));
        assertEquals("未命名相册", albums.get(1).name());
    }

    @Test public void entriesCarryKindSizeAndNormalizedTime() {
        var heic = row(7, "f.heic", "image/heic", 120, 12, "50", "微信");
        var entry = AlbumPhotos.entry(heic);
        assertEquals("7", entry.id());
        assertEquals(HEIF, entry.kind());
        assertEquals(1024, entry.size());
        assertEquals(120, entry.modified());                // 有拍摄时间时直接用
    }

    @Test public void photosFilterMatchesFolderPageRules() {
        var rows = List.of(
                row(1, "a.jpg", "image/jpeg", 200, 20, "10", "Camera"),
                row(2, "b.dng", "image/x-adobe-dng", 150, 15, "10", "Camera"),
                row(3, "c.png", "image/png", 100, 10, "10", "Camera"));
        var images = AlbumPhotos.photos(rows, FolderPhotos.Filter.IMAGES);
        assertEquals(2, images.size());
        assertEquals(JPEG, images.get(0).kind());
        var all = AlbumPhotos.photos(rows, FolderPhotos.Filter.ALL);
        assertEquals(3, all.size());
        assertEquals(JPEG, all.get(0).kind());              // 时间降序
        assertEquals(RAW, all.get(1).kind());
    }
}
