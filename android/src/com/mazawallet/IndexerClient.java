package com.mazawallet;

import android.content.SharedPreferences;

import java.io.IOException;
import java.net.URI;
import java.net.URISyntaxException;

/** Read-only HTTP client for the lean chain indexer. */
public final class IndexerClient {
    public static final String KEY_INDEXER_URL = "indexer_url";

    /** IDX-12-b/12-c: the indexer's own public front door (mainnet). The
     *  walletbench origin's /indexer route was retired, so the saved
     *  walletbench endpoint is NO LONGER an input to this resolution -
     *  the wallet API and the indexer are separate surfaces. IDX-12-c
     *  (2026-12-06): the bare apex began fronting the Mazacoin Explorer
     *  SPA (HTML on every path), so the API home is the dedicated
     *  subdomain, which serves both root paths and the /indexer/* alias. */
    public static final String DEFAULT_INDEXER_BASE =
            "https://indexer.mazaexplorer.samitest.space";

    private final String baseUrl;

    public IndexerClient(String baseUrl) {
        this.baseUrl = stripSlash(baseUrl);
    }

    /** A non-empty indexer_url override wins; otherwise the default home.
     *  Returns null only for a MALFORMED override (Explorer shows its
     *  no-indexer note) - never because no endpoint is saved. */
    public static String configuredBase(SharedPreferences prefs) {
        String override = clean(prefs.getString(KEY_INDEXER_URL, ""));
        if (override.length() != 0) return validHttpBase(override);
        return DEFAULT_INDEXER_BASE;
    }

    /** Package-visible so SwapActivity's endpoint card validates with the
     *  SAME contract (SWAP-3-b) - one validation, no drift. */
    static String validHttpBase(String value) {
        try {
            URI uri = new URI(value);
            if (uri.getHost() == null || !("http".equalsIgnoreCase(uri.getScheme())
                    || "https".equalsIgnoreCase(uri.getScheme()))) return null;
            return stripSlash(uri.toASCIIString());
        } catch (URISyntaxException e) {
            return null;
        }
    }

    public Api.Resp address(String address) throws IOException {
        return get("/api/v0/address", "/api/v0/address/" + address);
    }

    public Api.Resp transaction(String txid) throws IOException {
        return get("/api/v0/tx", "/api/v0/tx/" + txid);
    }

    public Api.Resp block(String height) throws IOException {
        return get("/api/v0/block", "/api/v0/block/" + height);
    }

    /** SWAP-3-b: chain-height evidence for the swap screen's refund rows
     *  (SwapFlowPolicy fail-closes the refund window without it). The
     *  stats JSON carries "height"; callers read it defensively and treat
     *  any failure as height-unknown (the policy's REFUND_UNKNOWN state). */
    public Api.Resp stats() throws IOException {
        return get("/api/v0/stats", "/api/v0/stats");
    }

    /** IDX-8: the merkle proof that txid is in the block at height. */
    public Api.Resp proof(String height, String txid) throws IOException {
        return get("/api/v0/proof", "/api/v0/proof/" + height + "/" + txid);
    }

    /** INSC-3: inscription rows associated with one address (display-only
     *  read side; the association is the indexer's documented holder
     *  heuristic). The route answers 503 until the one-time backfill is
     *  done - callers treat any failure as "no chips, no rows". */
    public Api.Resp inscriptions(String address) throws IOException {
        return get("/api/v1/address",
                "/api/v1/address/" + address + "/inscriptions");
    }

    /** INSC-3-b: the raw payload bytes of one inscription id (display
     *  read; the server caps the served size, the wallet only taps rows
     *  within InscPolicy.DISPLAY_MAX_BYTES). Resp.body carries the raw
     *  bytes - never call text() on this response. */
    public Api.Resp inscriptionPayload(String id) throws IOException {
        return get("/api/v1/inscriptions",
                "/api/v1/inscriptions/" + id + "/payload");
    }

    private Api.Resp get(String retryPath, String requestPath) throws IOException {
        return Net.withRetry("GET", retryPath,
                () -> Api.http(baseUrl, null, "GET", requestPath, null));
    }

    private static String clean(String value) {
        return value == null ? "" : value.trim();
    }

    private static String stripSlash(String value) {
        String out = clean(value);
        while (out.endsWith("/")) out = out.substring(0, out.length() - 1);
        return out;
    }
}
