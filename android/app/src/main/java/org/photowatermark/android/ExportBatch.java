package org.photowatermark.android;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** 一次保存操作的成品和失败原因，顺序与本次输入一致。 */
final class ExportBatch<T> {
    final ArrayList<T> outputs = new ArrayList<>();
    private final Map<T, String> failures = new LinkedHashMap<>();

    void fail(T input, String name, String reason) {
        failures.put(input, name + "（" + reason + "）");
    }

    List<T> retryInputs() {
        return new ArrayList<>(failures.keySet());
    }

    boolean hasFailures() {
        return !failures.isEmpty();
    }

    String failureDetails() {
        return String.join("\n", failures.values());
    }
}
