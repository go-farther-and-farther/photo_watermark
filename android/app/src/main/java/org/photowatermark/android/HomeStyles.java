package org.photowatermark.android;

import java.util.ArrayList;
import java.util.List;
import java.util.stream.Collectors;

import org.photowatermark.android.WatermarkRenderer.Style;

/** 主页按勾选顺序排列，参数卡和无边框各自沿用最后选的子样式。 */
final class HomeStyles {
    static final int LIMIT = 4;
    static final List<Style> ALL = List.of(Style.STRIP, Style.BORDER, Style.PARAMETER_CARD, Style.TEXT,
            Style.BLUR, Style.FILM, Style.STAMP, Style.PALETTE, Style.INSTANT,
            Style.SIDEBAR, Style.CALENDAR, Style.CINEMA,
            Style.TICKET, Style.BLUEPRINT, Style.REFLECTION);
    static final List<Style> DEFAULTS = ALL.subList(0, LIMIT);

    private HomeStyles() {}

    static List<Style> restore(String saved) {
        List<Style> result = new ArrayList<>();
        for (String name : saved.split(",")) {
            for (Style option : ALL) {
                if (option.name().equals(name) && !result.contains(option)) result.add(option);
            }
            if (result.size() == LIMIT) break;
        }
        return result.isEmpty() ? DEFAULTS : List.copyOf(result);
    }

    static String save(List<Style> styles) {
        return styles.stream().map(Enum::name).collect(Collectors.joining(","));
    }
}
