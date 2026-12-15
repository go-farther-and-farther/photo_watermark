package org.photowatermark.android;

/** 只用厂商号给出机身设置建议，实际连接仍要检查 USB 接口。 */
enum CameraBrand {
    NIKON(0x04b0, "尼康", "Nikon", "Z7 直接连接，有选项时选 MTP/PTP"),
    SONY(0x054c, "索尼", "Sony", "影像传输（MTP）"),
    CANON(0x04a9, "佳能", "Canon", "照片导入 / 遥控"),
    FUJI(0x04cb, "富士", "Fujifilm", "USB 读卡器，开启 USB 通信"),
    LUMIX(0x04da, "松下", "Panasonic", "PC（存储），从下方选择文件夹");

    final int vendor;
    final String label;
    final String make;
    final String mode;

    CameraBrand(int vendor, String label, String make, String mode) {
        this.vendor = vendor;
        this.label = label;
        this.make = make;
        this.mode = mode;
    }

    static CameraBrand find(int vendor) {
        for (CameraBrand brand : values()) if (brand.vendor == vendor) return brand;
        return null;
    }

    static String title(int vendor, String manufacturer, String model) {
        CameraBrand brand = find(vendor);
        String make = manufacturer == null ? "" : manufacturer.trim();
        if (make.isEmpty() && brand != null) make = brand.make;
        String title = WatermarkRules.cameraTitle(make, model == null ? "" : model);
        return title.isEmpty() ? "USB 相机" : title;
    }

    // 系统 MTP 服务还接受命名为 MTP 的专用接口，不能把所有厂商自定义接口都当成相机。
    static boolean photoInterface(int type, int subclass, int protocol, String name) {
        return (type == 6 && subclass == 1 && protocol == 1)
                || (type == 255 && subclass == 255 && protocol == 0 && "MTP".equals(name));
    }
}
