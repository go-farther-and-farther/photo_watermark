package org.photowatermark.android;

import android.content.ContentResolver;
import android.database.Cursor;
import android.net.Uri;
import android.os.CancellationSignal;
import android.provider.DocumentsContract;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import static android.provider.DocumentsContract.Document.*;

final class FolderPhotoSource {
    private static final String[] COLUMNS = {
            COLUMN_DOCUMENT_ID, COLUMN_DISPLAY_NAME, COLUMN_MIME_TYPE,
            COLUMN_SIZE, COLUMN_LAST_MODIFIED, COLUMN_FLAGS
    };

    private FolderPhotoSource() {}

    static List<FolderPhotos.Entry> children(ContentResolver resolver, Uri tree, String parent,
                                             CancellationSignal signal) throws IOException {
        Uri uri = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parent);
        ArrayList<FolderPhotos.Entry> result = new ArrayList<>();
        try (Cursor cursor = resolver.query(uri, COLUMNS, null, null, null, signal)) {
            if (cursor == null) throw new IOException("文件夹内容不可用");
            int idIndex = cursor.getColumnIndexOrThrow(COLUMN_DOCUMENT_ID);
            int nameIndex = cursor.getColumnIndexOrThrow(COLUMN_DISPLAY_NAME);
            int typeIndex = cursor.getColumnIndexOrThrow(COLUMN_MIME_TYPE);
            int sizeIndex = cursor.getColumnIndex(COLUMN_SIZE);
            int timeIndex = cursor.getColumnIndex(COLUMN_LAST_MODIFIED);
            int flagsIndex = cursor.getColumnIndex(COLUMN_FLAGS);
            while (cursor.moveToNext()) {
                signal.throwIfCanceled();
                String id = cursor.getString(idIndex);
                if (id == null || id.isEmpty() || (value(cursor, flagsIndex) & FLAG_VIRTUAL_DOCUMENT) != 0) continue;
                String name = cursor.getString(nameIndex);
                if (name == null || name.trim().isEmpty()) name = "未命名";
                FolderPhotos.Kind kind = FolderPhotos.kind(name, cursor.getString(typeIndex));
                if (kind != FolderPhotos.Kind.OTHER) {
                    result.add(new FolderPhotos.Entry(id, name, kind,
                            value(cursor, sizeIndex), value(cursor, timeIndex)));
                }
            }
        }
        return result;
    }

    static String name(ContentResolver resolver, Uri tree, String id, CancellationSignal signal) {
        Uri uri = DocumentsContract.buildDocumentUriUsingTree(tree, id);
        try (Cursor cursor = resolver.query(uri, new String[]{COLUMN_DISPLAY_NAME}, null, null, null, signal)) {
            if (cursor != null && cursor.moveToFirst()) {
                int index = cursor.getColumnIndex(COLUMN_DISPLAY_NAME);
                String name = index < 0 ? null : cursor.getString(index);
                if (name != null && !name.trim().isEmpty()) return name;
            }
        } catch (RuntimeException ignored) {
            // 目录名称不可读时仍可显示已经列出来的内容。
        }
        return null;
    }

    private static long value(Cursor cursor, int column) {
        return column >= 0 && !cursor.isNull(column) ? Math.max(0, cursor.getLong(column)) : 0;
    }
}
