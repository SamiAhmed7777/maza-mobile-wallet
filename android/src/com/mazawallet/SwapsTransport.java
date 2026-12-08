package com.mazawallet;

import com.mazawallet.crypto.SwapClient;

import java.io.IOException;

/**
 * SWAP-3-b: the transport boundary between SwapClient's {@link SwapClient.Http}
 * interface and the app's single HTTP choke point (Api.httpRaw) + retry table
 * (Net.withRetry). Top-level class (d8 rule: no nested class capturing an
 * outer instance).
 *
 * No auth token: the MazaPay /swaps surface is self-custody and
 * unauthenticated by design -- the device holds the keys, the server only
 * builds escrows and tracks state. Errors surface as IOException with the
 * HTTP code so the screen can render a visible failure; SwapView.parse
 * never sees a non-2xx body.
 */
final class SwapsTransport implements SwapClient.Http {
    private final String base;

    SwapsTransport(String base) {
        if (base == null || base.isEmpty()) {
            throw new IllegalArgumentException("swaps base URL required");
        }
        this.base = base;
    }

    @Override
    public String post(String path, String jsonBody) throws IOException {
        Api.Resp r = Net.withRetry("POST", SwapClient.routeKey(path), () ->
                Api.httpRaw(base, null, "POST", path, jsonBody));
        return body(r);
    }

    @Override
    public String get(String path) throws IOException {
        Api.Resp r = Net.withRetry("GET", SwapClient.routeKey(path), () ->
                Api.httpRaw(base, null, "GET", path, null));
        return body(r);
    }

    private static String body(Api.Resp r) throws IOException {
        if (r.code < 200 || r.code >= 300) {
            throw new IOException("swaps HTTP " + r.code + ": " + r.errorText());
        }
        return r.text();
    }
}
