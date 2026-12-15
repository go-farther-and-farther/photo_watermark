package org.photowatermark.android;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.hardware.usb.UsbConstants;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;

import java.util.Map;
import java.util.function.Consumer;

/** 仅在用户进入有线相机页后检测设备，拒绝授权后等待手动重试。 */
final class CameraConnector {
    private final Context context;
    private final UsbManager usb;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Consumer<String> status;
    private final Consumer<CameraSource> connect;
    private final Runnable detached;
    private final String permission;
    private UsbDevice device;
    private String lastHint;
    private boolean paused;
    private boolean pending;
    private boolean opened;
    private final BroadcastReceiver receiver = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (pending && permission.equals(intent.getAction())) {
                pending = false;
                detect();
            }
        }
    };

    CameraConnector(Context context, Consumer<String> status, Consumer<CameraSource> connect, Runnable detached) {
        this.context = context;
        this.status = status;
        this.connect = connect;
        this.detached = detached;
        usb = context.getSystemService(UsbManager.class);
        permission = context.getPackageName() + ".USB_PERMISSION";
        IntentFilter filter = new IntentFilter(permission);
        if (Build.VERSION.SDK_INT >= 33) {
            context.registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            context.registerReceiver(receiver, filter);
        }
    }

    void retry() {
        if (pending) return;
        device = null;
        lastHint = null;
        opened = false;
        detect();
    }

    void pause(boolean pause) {
        paused = pause;
        main.removeCallbacksAndMessages(null);
        if (!pause) detect();
    }

    private void detect() {
        main.removeCallbacksAndMessages(null);
        if (paused) return;
        if (usb == null) {
            status.accept("系统不支持 USB 主机模式");
            return;
        }
        try {
            Map<String, UsbDevice> attached = usb.getDeviceList();
            if (device != null && !attached.containsValue(device)) {
                device = null;
                pending = opened = false;
                detached.run();
                return;
            }
            if (opened) return;
            boolean fresh = device == null;
            if (fresh) {
                int best = -1;
                String hint = null;
                for (UsbDevice candidate : attached.values()) {
                    CameraBrand brand = CameraBrand.find(candidate.getVendorId());
                    if (!UsbCamera.supports(candidate)) {
                        if (brand != null) {
                            for (int i = 0; i < candidate.getInterfaceCount(); i++) {
                                int type = candidate.getInterface(i).getInterfaceClass();
                                if (type == UsbConstants.USB_CLASS_MASS_STORAGE) {
                                    hint = "检测到" + brand.label + "存储设备，请从 USB 存储导入";
                                } else if (type == UsbConstants.USB_CLASS_VIDEO && hint == null) {
                                    hint = brand.label + "当前为视频模式，请切换到照片传输";
                                }
                            }
                        }
                        continue;
                    }
                    // 系统刚为用户选择的相机授过权时，优先使用这台设备。
                    int score = (usb.hasPermission(candidate) ? 2 : 0) + (brand == null ? 0 : 1);
                    if (score > best) {
                        best = score;
                        device = candidate;
                    }
                }
                if (device == null && !java.util.Objects.equals(hint, lastHint)) {
                    status.accept(hint == null ? "等待连接相机" : hint);
                }
                lastHint = device == null ? hint : null;
            }
            if (device == null) return;
            // 不依赖广播附带的授权结果，始终向系统核对本次连接的设备。
            if (usb.hasPermission(device)) {
                pending = false;
                opened = true;
                connect.accept(new UsbCamera(usb, device));
            } else if (fresh) {
                pending = true;
                status.accept("请允许访问 USB 相机");
                Intent intent = new Intent(permission).setPackage(context.getPackageName());
                usb.requestPermission(device, PendingIntent.getBroadcast(context, device.getDeviceId(),
                        intent, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
            } else if (!pending) {
                status.accept("未获 USB 授权，点「重新检测」再试");
            }
        } catch (RuntimeException failure) {
            pending = false;
            status.accept("检测失败，请检查 OTG 和 USB 授权");
        } finally {
            // 有些系统连接时只分发启动意图。定期核对设备表也能覆盖先开页面后插线。
            if (!paused) main.postDelayed(this::detect, 1200);
        }
    }

    void close() {
        pause(true);
        context.unregisterReceiver(receiver);
    }
}
