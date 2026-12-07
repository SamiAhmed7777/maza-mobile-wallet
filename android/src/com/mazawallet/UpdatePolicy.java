package com.mazawallet;

import com.mazawallet.crypto.UpdateDecision;

import org.json.JSONObject;

/**
 * Manifest extraction for the in-app updater. Every DECISION is delegated to
 * {@link UpdateDecision} (pure java.*, desktop-testable in SelfTest); this
 * class only turns JSON into fields, because android.jar stubs org.json on the
 * desktop JVM (the same split the repo uses for InscPolicy/ExplorerParse).
 *
 * Contract (all-or-nothing, matching the repo's display-parse rule):
 *  - a malformed manifest, a missing field, a non-numeric versionCode, a
 *    non-https apk url, or a sha256 that is not 64 hex chars makes the WHOLE
 *    manifest invalid (STATE_INVALID) - never a partial "update available"
 *    built from the fields that happened to parse;
 *  - the decision compares versionCode only (versionName is display);
 *  - an update is offered only when the manifest carries a digest, so the
 *    downloader always has something to verify against.
 */
public final class UpdatePolicy {

    /** No update needed: manifest is valid and not newer than this build. */
    public static final int STATE_CURRENT = 0;
    /** A newer build is published and carries a verifiable digest. */
    public static final int STATE_UPDATE = 1;
    /** Manifest could not be trusted; the app must stay silent (no nagging). */
    public static final int STATE_INVALID = 2;

    public static final class Manifest {
        public final int state;
        public final int versionCode;
        public final String versionName;
        public final String apkUrl;
        public final String sha256;
        public final long size;
        public final String notes;

        Manifest(int state, int versionCode, String versionName, String apkUrl,
                 String sha256, long size, String notes) {
            this.state = state;
            this.versionCode = versionCode;
            this.versionName = versionName;
            this.apkUrl = apkUrl;
            this.sha256 = sha256;
            this.size = size;
            this.notes = notes;
        }

        public static Manifest invalid() {
            return new Manifest(STATE_INVALID, 0, "", "", "", 0L, "");
        }
    }

    private UpdatePolicy() {
    }

    /**
     * Parse and classify a manifest.
     *
     * @param json      raw body from the update endpoint (may be null)
     * @param currentVc this build's versionCode
     */
    public static Manifest classify(String json, int currentVc) {
        if (json == null) return Manifest.invalid();
        JSONObject o;
        try {
            o = new JSONObject(json);
        } catch (Exception e) {
            return Manifest.invalid();
        }
        // Throwing getters only: a coerced default would invent a version.
        int vc;
        String url;
        String sha;
        try {
            vc = o.getInt("versionCode");
            url = o.getString("apkUrl");
            sha = o.getString("sha256");
        } catch (Exception e) {
            return Manifest.invalid();
        }
        if (vc <= 0) return Manifest.invalid();
        if (!UpdateDecision.isHttpsUrl(url)) return Manifest.invalid();
        if (!UpdateDecision.isHex64(sha)) return Manifest.invalid();

        String name = o.optString("versionName", "");
        long size = 0L;
        try {
            size = o.getLong("size");
        } catch (Exception ignored) {
            // size is advisory only; a missing size does not invalidate the
            // manifest because the digest is the authority.
        }
        String notes = o.optString("notes", "");

        int state = UpdateDecision.shouldUpdate(vc, currentVc)
                ? STATE_UPDATE : STATE_CURRENT;
        return new Manifest(state, vc, name, url, sha, size, notes);
    }

    /** Human line for the update dialog; never invents a version. */
    public static String dialogText(Manifest m, String currentName) {
        if (m == null || m.state != STATE_UPDATE) return "";
        String name = m.versionName.isEmpty() ? ("versionCode " + m.versionCode) : m.versionName;
        StringBuilder sb = new StringBuilder();
        sb.append("A newer wallet build is available: ").append(name)
          .append(" (you have ").append(currentName).append(").\n\n");
        if (!m.notes.isEmpty()) sb.append(m.notes).append("\n\n");
        sb.append("The download is verified against its published SHA-256 before install.");
        return sb.toString();
    }
}
