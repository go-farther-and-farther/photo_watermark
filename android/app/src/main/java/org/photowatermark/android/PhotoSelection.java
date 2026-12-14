package org.photowatermark.android;

import java.util.List;

final class PhotoSelection {
    static String unchangedMessage(boolean collage, boolean limited, int limit) {
        if (limited) return (collage ? "拼图" : "水印") + "最多 " + limit + " 张";
        return collage ? "所选照片已在拼图中" : "所选照片已在当前批次中";
    }

    /** 按来源顺序补入新照片。返回是否有新照片因达到上限被略过。 */
    static <T> boolean append(List<T> selected, Iterable<T> incoming, int limit) {
        for (T photo : incoming) {
            if (photo == null || selected.contains(photo)) continue;
            if (selected.size() >= limit) return true;
            selected.add(photo);
        }
        return false;
    }
}
