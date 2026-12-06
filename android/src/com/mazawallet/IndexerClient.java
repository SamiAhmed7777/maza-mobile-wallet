package com.mazawallet;

import android.content.SharedPreferences;

import java.io.IOException;
import java.net.URI;
import java.net.URISyntaxException;

/** Read-only HTTP client for the lean chain indexer. */
public final class IndexerClient {
    public static final String KEY_INDEXER_URL = "indexer_url";

    private final String baseUrl;

    public IndexerClient(String baseUrl) {
        this.baseUrl = stripSlash(baseUrl);
    }

    /** Override wins; otherwise use the saved wallet endpoint's origin. */
    public static String configuredBase(SharedPreferences prefs) {
        String override = clean(prefs.getString(KEY_INDEXER_URL, ""));
        if (override.length() != 0) return validHttpBase(override);
        if (!prefs.contains(MainActivity.KEY_URL)) return null;
        String saved = clean(prefs.getString(MainActivity.KEY_URL, ""));
        if (saved.length() == 0) return null;
        try {
            URI uri = new URI(saved);
            String scheme = uri.getScheme();
            String host = uri.getHost();
            if (host == null || !("http".equalsIgnoreCase(scheme)
                    || "https".equalsIgnoreCase(scheme))) return null;
            URI origin = new URI(scheme.toLowerCase(), null, host, uri.getPort(),
                    null, null, null);
            return origin.toASCIIString() + "/indexer";
        } catch (URISyntaxException e) {
            return null;
        }
    }

    private static String validHttpBase(String value) {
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
