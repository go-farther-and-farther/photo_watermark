package org.photowatermark.android;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.hardware.usb.UsbInterface;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbManager;
import android.mtp.MtpConstants;
import android.mtp.MtpDevice;
import android.mtp.MtpDeviceInfo;
import android.mtp.MtpObjectInfo;
import android.os.ParcelFileDescriptor;

import java.io.IOException;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Set;

/** 系统 USB 主机的 PTP/MTP 通道，不要求把相机挂载成磁盘。 */
final class UsbCamera implements CameraSource {
    private final UsbManager usb;
    private final UsbDevice device;
    private final MtpDevice mtp;
    private int[] cards;
    private String historyKey;

    UsbCamera(UsbManager usb, UsbDevice device) {
        this.usb = usb;
        this.device = device;
        mtp = new MtpDevice(device);
    }

    static boolean supports(UsbDevice device) {
        for (int i = 0; i < device.getInterfaceCount(); i++) {
            UsbInterface port = device.getInterface(i);
            if (CameraBrand.photoInterface(port.getInterfaceClass(), port.getInterfaceSubclass(),
                    port.getInterfaceProtocol(), port.getName())) return true;
        }
        return false;
    }

    @Override public String open() throws IOException {
        UsbDeviceConnection connection = usb.openDevice(device);
        if (connection == null || !mtp.open(connection)) {
            throw new IOException("无法打开相机，请退出其他传图应用后重新连接");
        }
        MtpDeviceInfo info = mtp.getDeviceInfo();
        if (info == null) throw new IOException("读不到相机信息，请唤醒相机后重试");
        String title = CameraBrand.title(device.getVendorId(), info.getManufacturer(), info.getModel());
        String serial = info.getSerialNumber();
        if (serial == null || serial.isEmpty()) {
            try {
                serial = device.getSerialNumber();
            } catch (SecurityException ignored) {
                // 系统可能限制读取序列号，此时按机型区分。
            }
        }
        historyKey = "usb/" + device.getVendorId() + "/" + device.getProductId() + "/"
                + title + "/" + (serial == null ? "" : serial);
        return title;
    }

    @Override public String historyKey() { return historyKey; }

    @Override public int[] handles() throws IOException {
        int[] slots = mtp.getStorageIds();
        if (slots == null || slots.length == 0) throw new IOException("读不到存储卡，请检查插卡并唤醒相机");
        Arrays.sort(slots);
        if (cards != null && !Arrays.equals(cards, slots)) throw new IOException("存储卡已变化，请重新连接");
        cards = slots;
        Set<Integer> ids = new LinkedHashSet<>();
        boolean readable = false;
        for (int slot : slots) {
            // PTP 以低 16 位为零表示无介质；父句柄 0 表示包括 DCIM 所有子目录。
            if ((slot & 0xffff) == 0) continue;
            int[] handles = mtp.getObjectHandles(slot, 0, 0);
            if (handles == null) throw new IOException("读取照片列表失败，请检查相机是否忙碌");
            readable = true;
            for (int id : handles) ids.add(id);
        }
        if (!readable) throw new IOException("未检测到存储卡，请先插卡");
        int[] result = new int[ids.size()];
        int index = 0;
        for (int id : ids) result[index++] = id;
        return result;
    }

    @Override public CameraCatalog.Photo photo(int handle) throws IOException {
        MtpObjectInfo info = mtp.getObjectInfo(handle);
        if (info == null) throw new IOException("相机忙或照片尚未写完");
        if (info.getFormat() == MtpConstants.FORMAT_ASSOCIATION) return null;
        long time = info.getDateCreated() > 0 ? info.getDateCreated() : info.getDateModified();
        return CameraCatalog.photo(handle, info.getStorageId(), info.getParent(), info.getName(),
                info.getCompressedSizeLong(), time);
    }

    @Override public Bitmap thumbnail(int handle) {
        byte[] data = mtp.getThumbnail(handle);
        if (data == null) return null;
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(data, 0, data.length, options);
        int edge = Math.max(options.outWidth, options.outHeight);
        options.inJustDecodeBounds = false;
        options.inSampleSize = 1;
        while (edge / options.inSampleSize > 640) options.inSampleSize *= 2;
        return BitmapFactory.decodeByteArray(data, 0, data.length, options);
    }

    @Override public boolean copy(int handle, ParcelFileDescriptor destination) {
        // 原片直接写入文件描述符，避免把几十 MB 的 NEF 整张读进 Java 堆。
        return mtp.importFile(handle, destination);
    }

    @Override public void close() { mtp.close(); }
}
