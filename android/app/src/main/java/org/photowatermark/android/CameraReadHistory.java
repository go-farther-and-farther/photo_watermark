package org.photowatermark.android;

import android.util.AtomicFile;
import android.util.Log;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;

/** 每个来源只保留最近一次完整读卡的指纹，原片、文件名和机身序列号均不写入记录。 */
final class CameraReadHistory {
    private final AtomicFile file;

    static File path(File root, String source) {
        UUID id = UUID.nameUUIDFromBytes(source.getBytes(StandardCharsets.UTF_8));
        return new File(root, "camera-scan-v1-" + id);
    }

    CameraReadHistory(File root, String source) {
        file = new AtomicFile(path(root, source));
    }

    CameraCatalog.Scan begin() {
        try (DataInputStream in = new DataInputStream(new BufferedInputStream(file.openRead()))) {
            int count = in.readInt();
            if (count < 0 || 4L + 16L * count != file.getBaseFile().length()) {
                throw new IOException("读卡记录不完整");
            }
            Set<UUID> keys = new HashSet<>();
            for (int i = 0; i < count; i++) keys.add(new UUID(in.readLong(), in.readLong()));
            return new CameraCatalog.Scan(keys);
        } catch (FileNotFoundException first) {
            return new CameraCatalog.Scan(null);
        } catch (IOException failure) {
            Log.w("CameraReadHistory", "读卡记录不可用，显示全部照片", failure);
            return new CameraCatalog.Scan(null);
        }
    }

    boolean save(CameraCatalog.Scan scan) {
        FileOutputStream stream = null;
        try {
            stream = file.startWrite();
            DataOutputStream out = new DataOutputStream(new BufferedOutputStream(stream));
            out.writeInt(scan.current.size());
            for (UUID key : scan.current) {
                out.writeLong(key.getMostSignificantBits());
                out.writeLong(key.getLeastSignificantBits());
            }
            out.flush();
            file.finishWrite(stream);
            return true;
        } catch (IOException failure) {
            file.failWrite(stream);
            Log.w("CameraReadHistory", "未更新读卡记录", failure);
            return false;
        }
    }
}
