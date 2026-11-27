package org.photowatermark.android;

import android.content.ContentResolver;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Rect;
import android.net.Uri;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CancellationException;
import java.util.function.BooleanSupplier;

final class CollageRenderer {
    private CollageRenderer() {}

    record Edit(CollageLayout layout, String signature, boolean fill, ColorAdjustments color,
                CollageLayout.Paper paper, Map<Uri, CollageLayout.Crop> crops) {}

    private record DecodeSize(int edge, int fillWidth, int fillHeight) {}

    record DecodedTile(Bitmap bitmap, DecodeSize size) {}

    static Bitmap render(ContentResolver resolver, List<Uri> photos, Edit edit,
                         Map<Uri, DecodedTile> previewTiles, BooleanSupplier cancelled) throws IOException {
        CollageLayout layout = edit.layout();
        Bitmap result = Bitmap.createBitmap(layout.width(), layout.height(), Bitmap.Config.ARGB_8888);
        boolean complete = false;
        try {
            Canvas canvas = new Canvas(result);
            canvas.drawColor(edit.paper().surface);
            Paint background = new Paint();
            background.setColor(edit.paper().tile);
            Paint imagePaint = new Paint(Paint.FILTER_BITMAP_FLAG);
            WatermarkRenderer.applyColor(imagePaint, edit.color());
            int[] curve = edit.color().toneCurve();
            int maxEdge = Math.max(layout.width(), layout.height());
            for (int i = 0; i < photos.size(); i++) {
                checkCancellation(cancelled);
                CollageLayout.Box tile = layout.tile(i);
                Uri uri = photos.get(i);
                CollageLayout.Crop crop = edit.crops().getOrDefault(uri, CollageLayout.Crop.DEFAULT);
                boolean fill = edit.fill() || edit.crops().containsKey(uri);
                float zoom = previewTiles == null ? crop.zoom() : 1;
                int fillWidth = fill ? Math.min(maxEdge, Math.round(tile.width() * zoom)) : 0;
                int fillHeight = fill ? Math.min(maxEdge, Math.round(tile.height() * zoom)) : 0;
                int limit = fill ? Math.min(maxEdge, Math.max(fillWidth, fillHeight) * 2)
                        : Math.max(tile.width(), tile.height());
                Bitmap photo = readTile(resolver, uri, new DecodeSize(limit, fillWidth, fillHeight), previewTiles, i);
                Bitmap toned = photo;
                try {
                    checkCancellation(cancelled);
                    toned = WatermarkRenderer.applyTone(photo, curve, edit.color().hsl(), previewTiles == null);
                    canvas.drawRect(tile.left(), tile.top(), tile.right(), tile.bottom(), background);
                    if (fill) {
                        canvas.drawBitmap(toned, rect(crop.source(photo.getWidth(), photo.getHeight(), tile)),
                                rect(tile), imagePaint);
                    } else {
                        CollageLayout.Box picture = layout.photoBounds(i, photo.getWidth(), photo.getHeight());
                        canvas.drawBitmap(toned, null, rect(picture), imagePaint);
                    }
                } finally {
                    if (toned != photo) {
                        toned.recycle();
                    }
                    if (previewTiles == null) {
                        photo.recycle();
                    }
                }
            }
            WatermarkRenderer.drawCollageSignature(canvas, layout.signatureTop(), edit.signature(), edit.paper().text);
            complete = true;
            return result;
        } finally {
            if (!complete) {
                result.recycle();
            }
        }
    }

    private static Bitmap readTile(ContentResolver resolver, Uri uri, DecodeSize size,
                                   Map<Uri, DecodedTile> previewTiles, int index) throws IOException {
        DecodedTile cached = previewTiles == null ? null : previewTiles.get(uri);
        if (cached != null) {
            if (cached.size().equals(size)) {
                return cached.bitmap();
            }
            previewTiles.remove(uri);
            cached.bitmap().recycle();
        }
        Bitmap bitmap;
        try {
            bitmap = PhotoLibrary.readBitmap(resolver, uri, size.edge(), size.fillWidth(), size.fillHeight());
        } catch (PhotoLibrary.UnreadableRawException error) {
            throw new IOException("第 " + (index + 1) + " 格 · " + error.getMessage(), error);
        } catch (IOException | IllegalArgumentException | SecurityException error) {
            throw new IOException("第 " + (index + 1) + " 格无法读取，请重新选图", error);
        }
        if (previewTiles != null) {
            previewTiles.put(uri, new DecodedTile(bitmap, size));
        }
        return bitmap;
    }

    private static Rect rect(CollageLayout.Box box) {
        return new Rect(box.left(), box.top(), box.right(), box.bottom());
    }

    private static void checkCancellation(BooleanSupplier cancelled) {
        if (cancelled.getAsBoolean()) {
            throw new CancellationException();
        }
    }
}
