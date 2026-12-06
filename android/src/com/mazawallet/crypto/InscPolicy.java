package com.mazawallet.crypto;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * INSC-3: display policy for the inscription read-side in the chain
 * explorer (Sami ask 2026-12-04; display ONLY - no transaction
 * construction, no input selection, no broadcast-path change).
 *
 * Pure decision core, desktop-SelfTested (no android imports, no JSON):
 * the org.json extraction lives in ExplorerParse (wiring-pinned, the
 * android.jar desktop JVM stubs org.json so it cannot run here), and the
 * rendering lives in ExplorerActivity. The indexer associates an
 * inscription with an address by the reader's documented holder
 * heuristic (first output address of the tx), NOT an ownership claim -
 * the chips and inline rows this policy labels inherit exactly that
 * documented association.
 */
public final class InscPolicy {
    private InscPolicy() {}

    /** Longest content type shown before clipping (display only). */
    public static final int CONTENT_TYPE_CLIP = 40;

    /** One stored inscription row, reduced to the fields the explorer
     *  shows. Defensive: null/blank text becomes "", a negative size
     *  clamps to 0, so hostile rows can never break the label math. */
    public static final class Row {
        public final long id;
        public final String txid;
        public final long height;
        public final String contentType;
        public final long sizeBytes;

        public Row(long id, String txid, long height, String contentType,
                long sizeBytes) {
            this.id = id;
            this.txid = txid == null ? "" : txid;
            this.height = height;
            this.contentType = contentType == null ? "" : contentType;
            this.sizeBytes = Math.max(0, sizeBytes);
        }
    }

    /** Rows per txid, for the address-history chips. Never null; rows
     *  that are null or carry a blank txid are skipped. */
    public static Map<String, Integer> countsByTxid(List<Row> rows) {
        Map<String, Integer> out = new HashMap<String, Integer>();
        if (rows == null) return out;
        for (Row row : rows) {
            if (row == null || row.txid.length() == 0) continue;
            Integer prev = out.get(row.txid);
            out.put(row.txid, prev == null ? 1 : prev + 1);
        }
        return out;
    }

    /** Rows of ONE txid, in the served order (newest first). Never null. */
    public static List<Row> forTxid(List<Row> rows, String txid) {
        List<Row> out = new ArrayList<Row>();
        if (rows == null || txid == null) return out;
        for (Row row : rows) {
            if (row != null && txid.equals(row.txid)) out.add(row);
        }
        return out;
    }

    /** Chip label: null when there is nothing to show, "INSC" for one
     *  inscription, "INSC xN" for several on the same transaction. */
    public static String chipLabel(int count) {
        if (count <= 0) return null;
        if (count == 1) return "INSC";
        return "INSC x" + count;
    }

    /** One display line for a tx-view inscription row: id, clipped
     *  content type, size, confirming height. Empty for a null row. */
    public static String displayLine(Row row) {
        if (row == null) return "";
        return "#" + row.id + "  " + clip(row.contentType, CONTENT_TYPE_CLIP)
                + "  " + row.sizeBytes + " bytes  (block " + row.height + ")";
    }

    private static String clip(String value, int max) {
        if (value.length() <= max) return value;
        return value.substring(0, max) + "...";
    }
}
