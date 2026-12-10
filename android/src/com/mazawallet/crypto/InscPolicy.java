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

    /** INSC-3-b: the stated DISPLAY threshold. A tx-view inscription row
     *  is tappable only when its payload size is known-positive and
     *  within this bound; the server independently caps what it serves
     *  (PAYLOAD_MAX_BYTES = 65536), so a row within the display bound is
     *  always servable.  512 bytes renders as at most ~512 text chars or
     *  1024 hex chars - a full selectable TextView, never a truncating
     *  fetch. */
    public static final int DISPLAY_MAX_BYTES = 512;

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

    /** Chip label: null when there is nothing to show, "MAZAView" for one
     *  inscription, "MAZAView xN" for several on the same transaction.
     *  (Sami named the inscription viewer MAZAView, 2026-12-10.) */
    public static String chipLabel(int count) {
        if (count <= 0) return null;
        if (count == 1) return "MAZAView";
        return "MAZAView x" + count;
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

    /** INSC-3-b: a tx-view inscription row is tappable only when its
     *  payload size is known-positive and within the stated display
     *  threshold. Unknown size (0 from a hostile row, the Row clamp)
     *  is never tappable. */
    public static boolean displayable(long sizeBytes) {
        return sizeBytes > 0 && sizeBytes <= DISPLAY_MAX_BYTES;
    }

    /** INSC-3-b: rendering decision for a fetched payload. Printable
     *  text (printable ASCII plus tab/LF/CR) when EVERY byte qualifies;
     *  lowercase hex otherwise. Null or empty renders empty. Never
     *  throws: any byte sequence yields a string. */
    public static String renderPayload(byte[] bytes) {
        if (bytes == null || bytes.length == 0) return "";
        boolean printable = true;
        for (byte b : bytes) {
            int v = b & 0xFF;
            if (!((v >= 0x20 && v <= 0x7E) || v == 0x09 || v == 0x0A
                    || v == 0x0D)) {
                printable = false;
                break;
            }
        }
        if (printable) {
            return new String(bytes, java.nio.charset.StandardCharsets.US_ASCII);
        }
        StringBuilder sb = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            int v = b & 0xFF;
            sb.append(HEX[v >>> 4]).append(HEX[v & 0x0F]);
        }
        return sb.toString();
    }

    private static final char[] HEX = "0123456789abcdef".toCharArray();
}
