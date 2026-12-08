package com.mazawallet.crypto;

import java.io.IOException;
import java.math.BigInteger;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Self-custody client for the MazaPay atomic-swap API (POST/GET /swaps).
 *
 * Division of trust, restated: MazaPay builds the escrow and tracks its
 * state; this device holds the keys. The claim and refund transactions are
 * BUILT AND SIGNED HERE (Htlc) from the swap fields the server returns, and
 * only the signed raw transaction ever leaves the device. The server's
 * secret (role=offer) is read AFTER funding, when the escrow exists.
 *
 * Responses are parsed with a minimal flat-JSON string/number field reader
 * (JsonFields below) instead of org.json so the desktop SelfTest drives the
 * full class with no android or org.json dependency.
 */
public final class SwapClient {


    /** The fields of a swap view the device needs (mazapay swaps.public_view). */
    public static final class SwapView {
        public final String id;
        public final String role;
        public final String targetChain;
        public final String status;
        public final String address;
        public final String redeemScript;   // hex
        public final String secretHash;     // hex
        public final String secret;         // hex, present once funded
        public final long locktime;
        public final long satoshis;
        public final String fundingTxid;
        public final long escrowVout;

        SwapView(String id, String role, String targetChain, String status,
                String address, String redeemScript, String secretHash,
                String secret, long locktime, long satoshis,
                String fundingTxid, long escrowVout) {
            this.id = id;
            this.role = role;
            this.targetChain = targetChain;
            this.status = status;
            this.address = address;
            this.redeemScript = redeemScript;
            this.secretHash = secretHash;
            this.secret = secret;
            this.locktime = locktime;
            this.satoshis = satoshis;
            this.fundingTxid = fundingTxid;
            this.escrowVout = escrowVout;
        }

        public boolean isFunded() {
            return fundingTxid != null && !fundingTxid.isEmpty();
        }

        static SwapView parse(String json) {
            JsonFields f = new JsonFields(json);
            String id = f.string("id");
            if (id == null || id.isEmpty()) {
                throw new IllegalArgumentException("swap response has no id");
            }
            return new SwapView(id, f.string("role"), f.string("target_chain"),
                    f.string("status"), f.string("address"),
                    f.string("redeem_script"), f.string("secret_hash"),
                    f.string("secret"), f.longValue("locktime"),
                    f.longValue("satoshis"), f.string("funding_txid"),
                    f.longValue("escrow_vout"));
        }
    }

    /** Transport boundary: one method per API call. Tests stub this. */
    public interface Http {
        String post(String path, String jsonBody) throws IOException;
        String get(String path) throws IOException;
    }

    private final Http http;

    /** Use {@link #create(Http)}; the constructor is private. */
    private SwapClient(Http http) {
        if (http == null) throw new IllegalArgumentException("http required");
        this.http = http;
    }

    public static SwapClient create(Http http) {
        return new SwapClient(http);
    }

    /** Create an offer (we will hold the preimage) or accept (hash given). */
    public SwapView create(String role, String targetChain, String cpPubkeyHex,
            String amount, String secretHashHexOrNull) throws IOException {
        if (!"offer".equals(role) && !"accept".equals(role)) {
            throw new IllegalArgumentException("role must be 'offer' or 'accept'");
        }
        if (secretHashHexOrNull != null && !isHex(secretHashHexOrNull)) {
            throw new IllegalArgumentException("secret_hash must be hex");
        }
        StringBuilder b = new StringBuilder();
        b.append("{\"role\":\"").append(JsonFields.escape(role))
                .append("\",\"target_chain\":\"").append(JsonFields.escape(targetChain))
                .append("\",\"cp_pubkey\":\"").append(JsonFields.escape(cpPubkeyHex))
                .append("\",\"amount\":\"").append(JsonFields.escape(amount)).append("\"");
        if (secretHashHexOrNull != null) {
            b.append(",\"secret_hash\":\"").append(JsonFields.escape(secretHashHexOrNull)).append("\"");
        }
        b.append("}");
        return SwapView.parse(http.post("/swaps", b.toString()));
    }

    /** Ask MazaPay to fund the escrow from its wallet. */
    public SwapView fund(String swapId) throws IOException {
        return SwapView.parse(http.post("/swaps/" + JsonFields.escape(swapId) + "/fund", "{}"));
    }

    /** Advance the swap one reconcile step (claim detection / refund). */
    public SwapView reconcile(String swapId) throws IOException {
        return SwapView.parse(http.post("/swaps/" + JsonFields.escape(swapId) + "/reconcile", "{}"));
    }

    public SwapView get(String swapId) throws IOException {
        return SwapView.parse(http.get("/swaps/" + JsonFields.escape(swapId)));
    }

    /**
     * Build and sign the CLAIM spend of the escrow on this device.
     *
     * Requires the funded swap's redeem script, escrow outpoint and the
     * preimage (ours for role=offer, extracted from the counterparty's claim
     * for role=accept). Only the signed hex leaves this method.
     */
    public Htlc.Spend buildClaim(SwapView swap, BigInteger claimPriv,
            byte[] destScriptPubKey, long feeSat) {
        requireFunded(swap);
        requireSpendable(swap);
        byte[] redeem = Hex.fromHex(swap.redeemScript);
        byte[] secret = Hex.fromHex(requireSecret(swap));
        byte[] txid = Hex.fromHex(swap.fundingTxid);
        return Htlc.claim(txid, (int) swap.escrowVout, swap.satoshis, redeem,
                secret, claimPriv, destScriptPubKey, feeSat);
    }

    /** Build and sign the REFUND spend (valid only after swap.locktime). */
    public Htlc.Spend buildRefund(SwapView swap, BigInteger refundPriv,
            byte[] destScriptPubKey, long feeSat) {
        requireFunded(swap);
        requireSpendable(swap);
        if (swap.locktime <= 0) {
            throw new IllegalArgumentException(
                    "swap locktime must be positive: " + swap.locktime);
        }
        byte[] redeem = Hex.fromHex(swap.redeemScript);
        byte[] txid = Hex.fromHex(swap.fundingTxid);
        return Htlc.refund(txid, (int) swap.escrowVout, swap.satoshis, redeem,
                swap.locktime, refundPriv, destScriptPubKey, feeSat);
    }

    /** Even-length string of hex digits ([0-9a-fA-F]). */
    static boolean isHex(String s) {
        if (s.isEmpty() || (s.length() & 1) != 0) return false;
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')
                    || (c >= 'A' && c <= 'F'))) {
                return false;
            }
        }
        return true;
    }

    /**
     * Canonical retry-table route key for a swaps URL path (SWAP-3-b).
     * The Net table keys on route identity, not the per-resource URL --
     * the same convention IndexerClient uses (key "/api/v0/address" for
     * the URL "/api/v0/address/<addr>"). Shapes: "/swaps" (create; also
     * the GET per-id alias), "/swaps/&lt;id&gt;/fund" -&gt; "/swaps/fund",
     * "/swaps/&lt;id&gt;/reconcile" -&gt; "/swaps/reconcile". Any other
     * shape falls back to "/swaps" so an unknown call resolves to a
     * REGISTERED row's conservative policy instead of silently landing
     * on the unregistered one-attempt default.
     */
    public static String routeKey(String path) {
        if (path == null) return "/swaps";
        String p = path;
        int q = p.indexOf('?');
        if (q >= 0) p = p.substring(0, q);
        if (!p.startsWith("/")) return "/swaps";
        String[] seg = p.substring(1).split("/", -1);
        if (seg.length == 0 || !"swaps".equals(seg[0])) return "/swaps";
        if (seg.length == 1 || seg[1].isEmpty()) return "/swaps";
        if (seg.length == 2) return "/swaps";
        if ("fund".equals(seg[2])) return "/swaps/fund";
        if ("reconcile".equals(seg[2])) return "/swaps/reconcile";
        return "/swaps";
    }

    private static void requireFunded(SwapView swap) {
        if (!swap.isFunded()) {
            throw new IllegalArgumentException("swap is not funded: " + swap.id);
        }
        if (swap.redeemScript == null || swap.redeemScript.isEmpty()) {
            throw new IllegalArgumentException("swap has no redeem script");
        }
    }

    /** A spendable escrow view: positive value and an in-range outpoint. */
    private static void requireSpendable(SwapView swap) {
        if (swap.satoshis <= 0) {
            throw new IllegalArgumentException(
                    "swap satoshis must be positive: " + swap.satoshis);
        }
        if (swap.escrowVout < 0 || swap.escrowVout > Integer.MAX_VALUE) {
            throw new IllegalArgumentException(
                    "escrow_vout out of range: " + swap.escrowVout);
        }
    }

    private static String requireSecret(SwapView swap) {
        if (swap.secret == null || swap.secret.isEmpty()) {
            throw new IllegalArgumentException("preimage not yet revealed for " + swap.id);
        }
        return swap.secret;
    }

    /**
     * Minimal flat-JSON reader for the swap view shape: string and number
     * members of ONE object, no nesting, no arrays in the swap response.
     * Unknown members are ignored. Values are unescaped only for the escapes
     * the API can emit (\\, \", \n); anything else is taken literally,
     * which is safe for hex fields.
     */
    static final class JsonFields {
        private final Map<String, String> members = new LinkedHashMap<>();

        JsonFields(String json) {
            int i = 0;
            int n = json.length();
            while (i < n) {
                char c = json.charAt(i);
                if (c != '"') { i++; continue; }
                int[] key = readString(json, i);
                String keyStr = key[0] >= 0 ? json.substring(key[0], key[1]) : null;
                i = key[1] + 1;
                // skip to ':'
                while (i < n && json.charAt(i) != ':') i++;
                i++; // past ':'
                while (i < n && json.charAt(i) == ' ') i++;
                if (i >= n) break;
                if (json.charAt(i) == '"') {
                    int[] val = readString(json, i);
                    if (keyStr != null && val[0] >= 0) {
                        members.put(keyStr, unescape(json.substring(val[0], val[1])));
                    }
                    i = val[1] + 1;
                } else {
                    int start = i;
                    while (i < n && ",}".indexOf(json.charAt(i)) < 0) i++;
                    if (keyStr != null) {
                        members.put(keyStr, json.substring(start, i).trim());
                    }
                }
            }
        }

        /** Returns {start, end} of the string body, or {-1, end} when absent. */
        private static int[] readString(String s, int openQuote) {
            StringBuilder sb = new StringBuilder();
            int i = openQuote + 1;
            while (i < s.length()) {
                char c = s.charAt(i);
                if (c == '\\') {
                    if (i + 1 >= s.length()) return new int[]{-1, i};
                    char e = s.charAt(i + 1);
                    if (e == 'u') {
                        if (i + 5 >= s.length()) return new int[]{-1, i};
                        sb.append((char) Integer.parseInt(s.substring(i + 2, i + 6), 16));
                        i += 6;
                    } else {
                        sb.append(e == 'n' ? '\n' : e);
                        i += 2;
                    }
                } else if (c == '"') {
                    return new int[]{openQuote + 1, i};
                } else {
                    i++;
                }
            }
            return new int[]{-1, i};
        }

        static String unescape(String body) {
            if (body.indexOf('\\') < 0) return body;
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < body.length(); i++) {
                char c = body.charAt(i);
                if (c == '\\' && i + 1 < body.length()) {
                    char e = body.charAt(i + 1);
                    i++;
                    if (e == 'n') sb.append('\n');
                    else if (e == 'u') {
                        sb.append((char) Integer.parseInt(body.substring(i + 1, i + 5), 16));
                        i += 4;
                    } else sb.append(e);
                } else {
                    sb.append(c);
                }
            }
            return sb.toString();
        }

        static String escape(String s) {
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < s.length(); i++) {
                char c = s.charAt(i);
                if (c == '"' || c == '\\') sb.append('\\').append(c);
                else if (c == '\n') sb.append("\\n");
                else sb.append(c);
            }
            return sb.toString();
        }

        String string(String key) {
            String v = members.get(key);
            return (v == null || v.equals("null")) ? null : v;
        }

        long longValue(String key) {
            String v = members.get(key);
            if (v == null || v.equals("null")) return 0L;
            try {
                return Long.parseLong(v);
            } catch (NumberFormatException e) {
                return 0L;
            }
        }
    }

}
