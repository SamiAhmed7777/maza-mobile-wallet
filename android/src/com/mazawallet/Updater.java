package com.mazawallet;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.widget.Toast;

import com.mazawallet.crypto.UpdateDecision;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;

/**
 * In-app updater: check the published manifest on launch, download a newer
 * release, verify it against the published SHA-256, and hand it to the system
 * installer.
 *
 * <p>Rules this class holds itself to:
 * <ul>
 *   <li>silent on every failure - a network problem must never interrupt a
 *       wallet;</li>
 *   <li>the download is hashed WHILE streaming and the file is deleted on any
 *       mismatch, so an unverified APK is never offered to the installer;</li>
 *   <li>one offer per published versionCode - "Not now" is remembered and the
 *       same build is not dangled again on every launch;</li>
 *   <li>the app never installs silently. Android requires the user to confirm
 *       each package install unless the app is device-owner, and this wallet
 *       is not.</li>
 * </ul>
 *
 * <p>Every task is a NAMED static class: this build's R8 (8.2.2) crashes with a
 * NullPointerException while desugaring an anonymous class nested inside
 * another anonymous class, so the updater carries no such shape at all.
 */
public final class Updater {

    /** Manifest location, derived from the same front door the wallet uses. */
    public static final String MANIFEST_URL = MainActivity.DEFAULT_URL + "/update/version.json";

    private static final String PREF = "updater";
    private static final String KEY_SKIPPED_VC = "skipped_version_code";
    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 20000;
    private static final int MAX_MANIFEST_BYTES = 64 * 1024;
    /** Re-check interval while the wallet stays open (launch always checks). */
    private static final long RECHECK_INTERVAL_MS = 6L * 60L * 60L * 1000L;
    private static final String KEY_LAST_CHECK = "last_check_ms";

    private Updater() {
    }

    /** Read this build's versionCode straight from the package manager. */
    public static int ownVersionCode(Context ctx) {
        try {
            PackageInfo pi = ctx.getPackageManager().getPackageInfo(ctx.getPackageName(), 0);
            return pi.versionCode;
        } catch (Exception e) {
            return 0;
        }
    }

    public static String ownVersionName(Context ctx) {
        try {
            PackageInfo pi = ctx.getPackageManager().getPackageInfo(ctx.getPackageName(), 0);
            return pi.versionName == null ? "?" : pi.versionName;
        } catch (Exception e) {
            return "?";
        }
    }

    /**
     * Check for an update in the background and offer it once. Safe to call
     * from onCreate on every launch; it returns immediately.
     */
    public static void checkOnLaunch(Activity act) {
        new Thread(new CheckTask(act), "update-check").start();
    }

    /**
     * Check only if the last check is older than {@link #RECHECK_INTERVAL_MS}.
     * Called from onResume so a wallet left open for days still notices a
     * release, without asking the server on every resume.
     */
    public static void checkIfDue(Activity act) {
        SharedPreferences prefs = act.getSharedPreferences(PREF, Context.MODE_PRIVATE);
        long now = System.currentTimeMillis();
        long last = prefs.getLong(KEY_LAST_CHECK, 0L);
        if (last > 0 && now - last < RECHECK_INTERVAL_MS) return;
        prefs.edit().putLong(KEY_LAST_CHECK, now).apply();
        new Thread(new CheckTask(act), "update-recheck").start();
    }

    // ---------------------------------------------------------------- tasks

    private static final class CheckTask implements Runnable {
        private final Activity act;

        CheckTask(Activity act) {
            this.act = act;
        }

        @Override
        public void run() {
            Context app = act.getApplicationContext();
            int vc = ownVersionCode(app);
            String vn = ownVersionName(app);
            SharedPreferences prefs = app.getSharedPreferences(PREF, Context.MODE_PRIVATE);

            UpdatePolicy.Manifest m;
            try {
                m = UpdatePolicy.classify(fetch(MANIFEST_URL), vc);
            } catch (Exception e) {
                AppLog.i("updater: check skipped (" + e.getClass().getSimpleName() + ")");
                return;
            }
            if (m.state == UpdatePolicy.STATE_INVALID) {
                AppLog.i("updater: manifest rejected (untrusted)");
                return;
            }
            if (m.state != UpdatePolicy.STATE_UPDATE) {
                return;
            }
            if (prefs.getInt(KEY_SKIPPED_VC, -1) == m.versionCode) {
                AppLog.i("updater: v" + m.versionCode + " already declined");
                return;
            }
            // Fully automatic up to the OS install prompt: fetch and verify in
            // the background, then ask for the single tap Android requires.
            AppLog.i("updater: fetching v" + m.versionCode + " automatically");
            File apk;
            try {
                apk = download(app, m);
            } catch (Exception e) {
                AppLog.i("updater: auto-download failed (" + e.getClass().getSimpleName() + ")");
                return;
            }
            ui(new OfferTask(act, m, vn, prefs, apk));
        }
    }

    private static final class OfferTask implements Runnable {
        private final Activity act;
        private final UpdatePolicy.Manifest m;
        private final String currentName;
        private final SharedPreferences prefs;
        private final File apk;

        OfferTask(Activity act, UpdatePolicy.Manifest m, String currentName,
                  SharedPreferences prefs, File apk) {
            this.act = act;
            this.m = m;
            this.currentName = currentName;
            this.prefs = prefs;
            this.apk = apk;
        }

        @Override
        public void run() {
            if (act.isFinishing()) return;
            AlertDialog.Builder b = new AlertDialog.Builder(act);
            b.setTitle("Update ready to install");
            b.setMessage("Version " + m.versionName + " has been downloaded and verified.\n\n"
                    + "Android needs one tap to install it. Your wallet is unaffected either way.");
            b.setPositiveButton("Install now", new UpdateClickListener(act, apk));
            b.setNegativeButton("Not now", new LaterClickListener(m, prefs));
            b.setCancelable(true);
            // Dismissing is a decline for THIS version: re-offering on every
            // launch would be nagging, which this class promises not to do.
            b.setOnCancelListener(new CancelListener(m, prefs));
            b.show();
        }
    }

    private static final class UpdateClickListener implements DialogInterface.OnClickListener {
        private final Activity act;
        private final File apk;

        UpdateClickListener(Activity act, File apk) {
            this.act = act;
            this.apk = apk;
        }

        @Override
        public void onClick(DialogInterface d, int which) {
            ui(new InstallTask(act, apk));
        }
    }

    private static final class LaterClickListener implements DialogInterface.OnClickListener {
        private final UpdatePolicy.Manifest m;
        private final SharedPreferences prefs;

        LaterClickListener(UpdatePolicy.Manifest m, SharedPreferences prefs) {
            this.m = m;
            this.prefs = prefs;
        }

        @Override
        public void onClick(DialogInterface d, int which) {
            prefs.edit().putInt(KEY_SKIPPED_VC, m.versionCode).apply();
        }
    }

    private static final class CancelListener implements DialogInterface.OnCancelListener {
        private final UpdatePolicy.Manifest m;
        private final SharedPreferences prefs;

        CancelListener(UpdatePolicy.Manifest m, SharedPreferences prefs) {
            this.m = m;
            this.prefs = prefs;
        }

        @Override
        public void onCancel(DialogInterface d) {
            prefs.edit().putInt(KEY_SKIPPED_VC, m.versionCode).apply();
        }
    }

    private static final class InstallTask implements Runnable {
        private final Activity act;
        private final File apk;

        InstallTask(Activity act, File apk) {
            this.act = act;
            this.apk = apk;
        }

        @Override
        public void run() {
            if (act.isFinishing()) return;
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                        && !act.getPackageManager().canRequestPackageInstalls()) {
                    Toast.makeText(act, "Allow installs from MAZA Wallet, then tap Update again.",
                            Toast.LENGTH_LONG).show();
                    Intent s = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + act.getPackageName()));
                    act.startActivity(s);
                    return;
                }
                Uri uri = ApkProvider.uriFor(act, apk);
                Intent i = new Intent(Intent.ACTION_VIEW);
                i.setDataAndType(uri, "application/vnd.android.package-archive");
                i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                act.startActivity(i);
                AppLog.i("updater: installer launched");
            } catch (Exception e) {
                AppLog.i("updater: install launch failed (" + e.getClass().getSimpleName() + ")");
                Toast.makeText(act, "Could not open the installer.", Toast.LENGTH_LONG).show();
            }
        }
    }

    // ------------------------------------------------------------- plumbing

    private static void ui(Runnable r) {
        new Handler(Looper.getMainLooper()).post(r);
    }

    /** Stream the APK to cache, hashing as we go; delete on any mismatch. */
    private static File download(Context ctx, UpdatePolicy.Manifest m) throws Exception {
        File dir = ApkProvider.updateDir(ctx);
        File[] old = dir.listFiles();
        if (old != null) {
            for (int i = 0; i < old.length; i++) {
                //noinspection ResultOfMethodCallIgnored
                old[i].delete();
            }
        }
        File out = new File(dir, "maza-wallet-update.apk");
        MessageDigest md = MessageDigest.getInstance("SHA-256");

        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(m.apkUrl).openConnection();
            c.setConnectTimeout(CONNECT_TIMEOUT_MS);
            c.setReadTimeout(READ_TIMEOUT_MS);
            c.setInstanceFollowRedirects(true);
            c.connect();
            int code = c.getResponseCode();
            if (code != 200) throw new IOException("HTTP " + code);
            InputStream in = c.getInputStream();
            FileOutputStream fos = new FileOutputStream(out);
            try {
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) > 0) {
                    md.update(buf, 0, n);
                    fos.write(buf, 0, n);
                }
                fos.flush();
            } finally {
                try {
                    fos.close();
                } catch (IOException ignored) {
                    // closing a cache file cannot be recovered from here
                }
                try {
                    in.close();
                } catch (IOException ignored) {
                    // closing a response stream cannot be recovered from here
                }
            }
        } finally {
            if (c != null) c.disconnect();
        }

        StringBuilder hex = new StringBuilder(64);
        byte[] digest = md.digest();
        for (int i = 0; i < digest.length; i++) {
            hex.append(String.format("%02x", digest[i]));
        }
        if (!UpdateDecision.digestMatches(m.sha256, hex.toString())) {
            //noinspection ResultOfMethodCallIgnored
            out.delete();
            throw new IOException("sha256 mismatch");
        }
        return out;
    }

    private static String fetch(String url) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        try {
            c.setConnectTimeout(CONNECT_TIMEOUT_MS);
            c.setReadTimeout(READ_TIMEOUT_MS);
            c.setInstanceFollowRedirects(true);
            int code = c.getResponseCode();
            if (code != 200) throw new IOException("HTTP " + code);
            StringBuilder sb = new StringBuilder();
            InputStream in = c.getInputStream();
            try {
                byte[] buf = new byte[4096];
                int n;
                while ((n = in.read(buf)) > 0) {
                    sb.append(new String(buf, 0, n, "UTF-8"));
                    if (sb.length() > MAX_MANIFEST_BYTES) {
                        throw new IOException("manifest too large");
                    }
                }
            } finally {
                try {
                    in.close();
                } catch (IOException ignored) {
                    // closing a response stream cannot be recovered from here
                }
            }
            return sb.toString();
        } finally {
            c.disconnect();
        }
    }
}
