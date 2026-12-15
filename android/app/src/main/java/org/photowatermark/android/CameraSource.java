package org.photowatermark.android;

import android.graphics.Bitmap;
import android.os.ParcelFileDescriptor;

import java.io.IOException;

/** 仅允许读取相机，所有调用在同一条工作线程上串行执行。 */
interface CameraSource extends AutoCloseable {
    String open() throws IOException;
    int[] handles() throws IOException;
    CameraCatalog.Photo photo(int handle) throws IOException;
    Bitmap thumbnail(int handle);
    default boolean isFolder() { return false; }
    boolean copy(int handle, ParcelFileDescriptor destination) throws IOException;
    @Override void close();
}
