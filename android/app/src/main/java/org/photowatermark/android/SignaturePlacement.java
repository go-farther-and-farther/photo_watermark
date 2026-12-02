package org.photowatermark.android;

import java.util.HashMap;
import java.util.Map;
import java.util.Objects;

final class SignaturePlacement<K> {
    record Location(WatermarkText.Position position, WatermarkText.Point point, boolean onPhotoWithFrame) {
        Location(WatermarkText.Position position, WatermarkText.Point point) {
            this(position, point, false);
        }

        Location {
            if (point != null) point = WatermarkText.bounded(point);
        }

        Location at(WatermarkText.Position next) {
            return new Location(next, point == null && next == WatermarkText.Position.CUSTOM
                    ? position.point() : point, onPhotoWithFrame);
        }

        Location onPhoto() {
            return new Location(position, point, true);
        }

        Location inFooter() {
            return new Location(position, point, false);
        }

        WatermarkText.Point pointOrDefault() {
            return point == null ? WatermarkText.Position.BOTTOM_RIGHT.point() : point;
        }
    }

    record Change<K>(K photo, Location before, Location after) {}

    record Snapshot<K>(Location shared, Map<K, Location> overrides) {
        Location forPhoto(K photo) {
            return overrides.getOrDefault(photo, shared);
        }
    }

    private Location shared = new Location(WatermarkText.Position.BOTTOM_RIGHT, null);
    private final Map<K, Location> overrides = new HashMap<>();

    Location shared() {
        return shared;
    }

    Location forPhoto(K photo) {
        return overrides.getOrDefault(photo, shared);
    }

    boolean isLocal(K photo) {
        return overrides.containsKey(photo);
    }

    void onlyPhoto(K photo) {
        overrides.putIfAbsent(Objects.requireNonNull(photo), shared);
    }

    void followBatch(K photo) {
        overrides.remove(photo);
    }

    void clearOverrides() {
        overrides.clear();
    }

    Change<K> set(K photo, Location location) {
        K target = isLocal(photo) ? photo : null;
        Location previous = forPhoto(target);
        if (target == null) shared = location;
        else overrides.put(target, location);
        return new Change<>(target, previous, location);
    }

    boolean undo(Change<K> change) {
        K photo = change.photo();
        if (photo != null && !isLocal(photo)) return false;
        if (!forPhoto(photo).equals(change.after())) return false;
        set(photo, change.before());
        return true;
    }

    Snapshot<K> snapshot() {
        return new Snapshot<>(shared, Map.copyOf(overrides));
    }
}
