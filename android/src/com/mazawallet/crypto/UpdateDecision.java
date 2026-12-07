package com.mazawallet.crypto;

/**
 * UPDATE-1 pure decision core. No android.* and no org.json, so SelfTest can
 * exercise every branch on the desktop JVM (android.jar stubs org.json, so the
 * extraction layer that feeds this class cannot run there).
 *
 * <p>The extraction layer ({@code com.mazawallet.UpdatePolicy}) must route
 * EVERY decision through these methods; tests/test_update_wiring.py pins that
 * contract by source, because the JSON half is not desktop-testable.
 */
public final class UpdateDecision {

    private UpdateDecision() {
    }

    /** A newer published versionCode is worth offering; equal is not. */
    public static boolean shouldUpdate(int manifestVc, int currentVc) {
        return manifestVc > currentVc;
    }

    /** The APK must be fetched over https; cleartext is refused. */
    public static boolean isHttpsUrl(String url) {
        return url != null && url.startsWith("https://") && url.length() > "https://".length();
    }

    /** A published digest must be exactly 64 hex characters. */
    public static boolean isHex64(String s) {
        if (s == null || s.length() != 64) return false;
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            boolean ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
            if (!ok) return false;
        }
        return true;
    }

    /**
     * Case-insensitive digest comparison. False on ANY malformed input, so a
     * truncated or empty digest can never accidentally match a download.
     */
    public static boolean digestMatches(String expectedHex, String actualHex) {
        if (!isHex64(expectedHex) || !isHex64(actualHex)) return false;
        return expectedHex.equalsIgnoreCase(actualHex);
    }
}
