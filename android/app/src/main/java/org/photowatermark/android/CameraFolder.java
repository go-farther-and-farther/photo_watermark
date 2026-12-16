package org.photowatermark.android;

import android.content.ContentResolver;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.CancellationSignal;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsContract;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static android.provider.DocumentsContract.Document.COLUMN_LAST_MODIFIED;
import static android.provider.DocumentsContract.Document.COLUMN_SIZE;

/** 系统挂载的 USB 磁盘。只读用户选定的相机目录，不在磁盘模式轮询拍摄。 */
final class CameraFolder implements CameraSource {
    private final ContentResolver resolver;
    private final Uri tree;
    private final String root;
    private final CancellationSignal signal = new CancellationSignal();
    private final Map<String, Integer> handles = new HashMap<>();
    private final Map<Integer, Item> items = new HashMap<>();

    private record Item(Uri uri, CameraCatalog.Photo photo) {}

    CameraFolder(ContentResolver resolver, Uri tree) {
        this.resolver = resolver;
        this.tree = tree;
        root = DocumentsContract.getTreeDocumentId(tree);
    }

    @Override public boolean isFolder() { return true; }

    @Override public String historyKey() { return "tree/" + tree.getAuthority() + "/" + root; }

    @Override public String open() {
        String name = FolderPhotoSource.name(resolver, tree, root, signal);
        return name == null ? "USB 存储" : "USB 存储 · " + name;
    }

    @Override public int[] handles() throws IOException {
        items.clear();
        try {
            String parent = root;
            List<FolderPhotos.Entry> entries = FolderPhotoSource.children(resolver, tree, parent, signal);
            // 允许授权卡根目录、DCIM 或单个编号文件夹。只展开一层相机子目录。
            for (FolderPhotos.Entry entry : entries) {
                if (entry.kind() == FolderPhotos.Kind.DIRECTORY && entry.name().equalsIgnoreCase("DCIM")) {
                    parent = entry.id();
                    entries = FolderPhotoSource.children(resolver, tree, parent, signal);
                    break;
                }
            }
            ArrayList<Integer> result = new ArrayList<>();
            addPhotos(parent, entries, result);
            for (FolderPhotos.Entry entry : entries) {
                if (entry.kind() == FolderPhotos.Kind.DIRECTORY && !entry.name().startsWith(".")) {
                    addPhotos(entry.id(), FolderPhotoSource.children(resolver, tree, entry.id(), signal), result);
                }
            }
            result.sort((a, b) -> Long.compare(photo(a).time(), photo(b).time()));
            return result.stream().mapToInt(Integer::intValue).toArray();
        } catch (RuntimeException | IOException failure) {
            throw new IOException("无法读取 USB 存储，请重新选择相机的 DCIM 文件夹", failure);
        }
    }

    private void addPhotos(String parent, List<FolderPhotos.Entry> entries, List<Integer> result) {
        for (FolderPhotos.Entry entry : entries) {
            if (entry.kind() == FolderPhotos.Kind.DIRECTORY) continue;
            int handle = handles.computeIfAbsent(entry.id(), ignored -> handles.size() + 1);
            CameraCatalog.Photo photo = CameraCatalog.photo(handle, tree.getAuthority().hashCode(),
                    parent.hashCode(), entry.name(), entry.size(), entry.modified());
            if (photo == null) continue;
            Uri uri = DocumentsContract.buildDocumentUriUsingTree(tree, entry.id());
            if (items.put(handle, new Item(uri, photo)) == null) result.add(handle);
        }
    }

    @Override public CameraCatalog.Photo photo(int handle) { return items.get(handle).photo(); }

    @Override public Bitmap thumbnail(int handle) {
        Item item = items.get(handle);
        return FolderPreviewLoader.read(resolver, item.uri(), item.photo().kind() == FolderPhotos.Kind.RAW,
                signal, 640);
    }

    @Override public boolean copy(int handle, ParcelFileDescriptor destination) throws IOException {
        Item item = items.get(handle);
        try (Cursor row = resolver.query(item.uri(), new String[]{COLUMN_SIZE, COLUMN_LAST_MODIFIED},
                null, null, null, signal)) {
            if (row == null || !row.moveToFirst() || row.getLong(0) != item.photo().size()
                    || row.getLong(1) != item.photo().time()) {
                throw new IOException("文件已变化，请重新读取存储卡");
            }
        }
        try (InputStream stream = resolver.openInputStream(item.uri());
             OutputStream output = new ParcelFileDescriptor.AutoCloseOutputStream(destination.dup())) {
            if (stream == null) throw new IOException("无法打开存储卡原片");
            byte[] buffer = new byte[256 * 1024];
            for (int count; (count = stream.read(buffer)) != -1; ) output.write(buffer, 0, count);
        }
        return true;
    }

    @Override public void close() { signal.cancel(); }
}
