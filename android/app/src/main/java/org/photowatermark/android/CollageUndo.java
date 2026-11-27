package org.photowatermark.android;

import java.util.ArrayDeque;
import java.util.List;
import java.util.Map;

final class CollageUndo<T> {
    private static final int LIMIT = 20;
    private final ArrayDeque<State<T>> history = new ArrayDeque<>();

    record State<T>(List<T> photos, Map<T, CollageLayout.Crop> crops, int index) {
        State {
            photos = List.copyOf(photos);
            crops = Map.copyOf(crops);
        }
    }

    void record(State<T> before, State<T> after) {
        if (before.photos().equals(after.photos()) && before.crops().equals(after.crops())) {
            return;
        }
        if (history.size() == LIMIT) {
            history.removeFirst();
        }
        history.addLast(before);
    }

    boolean canUndo() {
        return !history.isEmpty();
    }

    State<T> pop() {
        return history.pollLast();
    }

    void clear() {
        history.clear();
    }
}
