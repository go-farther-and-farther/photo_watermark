package org.photowatermark.android;

import org.junit.Test;
import java.util.ArrayList;
import java.util.List;
import static org.junit.Assert.*;

public class EditorBatchTest {
    @Test public void appendPreservesOrderSkipsDuplicatesAndStopsAtLimit() {
        List<String> selection = new ArrayList<>(List.of("A", "B"));
        assertTrue(PhotoSelection.append(selection, List.of("B", "C", "C", "D"), 3));
        assertEquals(List.of("A", "B", "C"), selection);
        assertFalse(PhotoSelection.append(selection, List.of("C"), 3));
    }

    @Test public void unchangedSelectionExplainsTheActiveModeAndLimit() {
        assertEquals("所选照片已在当前批次中", PhotoSelection.unchangedMessage(false, false, 50));
        assertEquals("水印最多 50 张", PhotoSelection.unchangedMessage(false, true, 50));
        assertEquals("所选照片已在拼图中", PhotoSelection.unchangedMessage(true, false, 9));
        assertEquals("拼图最多 9 张", PhotoSelection.unchangedMessage(true, true, 9));
    }

    @Test public void emptyAttemptHasNoShareTargetsAndRetryOnlyUsesFailures() {
        ExportBatch<String> first = new ExportBatch<>();
        first.outputs.add("旧成品");
        ExportBatch<String> next = new ExportBatch<>();
        next.fail("B", "B.jpg", "读取失败");
        next.fail("C", "C.jpg", "内存不足");
        assertTrue(next.outputs.isEmpty());
        next.outputs.add("A的成品");
        assertEquals(List.of("B", "C"), next.retryInputs());
        assertEquals("B.jpg（读取失败）\nC.jpg（内存不足）", next.failureDetails());
    }
}
