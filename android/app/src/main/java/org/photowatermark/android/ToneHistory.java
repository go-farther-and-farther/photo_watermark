package org.photowatermark.android;

import java.util.ArrayList;

final class ToneHistory {
    private static final int MAX_STEPS = 50;
    private final ToneState state;
    private final ArrayList<ToneState.Snapshot> entries = new ArrayList<>();
    private int index;
    private boolean tracking;

    ToneHistory(ToneState state) {
        this.state = state;
        entries.add(state.snapshot());
    }

    boolean canUndo() { return index > 0; }
    boolean canRedo() { return index + 1 < entries.size(); }

    void begin() {
        tracking = true;
    }

    void finish() {
        tracking = false;
        record();
    }

    void record() {
        if (tracking) return;
        ToneState.Snapshot snapshot = state.snapshot();
        if (snapshot.equals(entries.get(index))) return;
        entries.subList(index + 1, entries.size()).clear();
        entries.add(snapshot);
        if (entries.size() > MAX_STEPS + 1) entries.remove(0);
        index = entries.size() - 1;
    }

    boolean undo() {
        finish();
        if (!canUndo()) return false;
        state.restore(entries.get(--index));
        return true;
    }

    boolean redo() {
        finish();
        if (!canRedo()) return false;
        state.restore(entries.get(++index));
        return true;
    }
}
