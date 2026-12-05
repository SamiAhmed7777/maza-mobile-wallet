package com.mazawallet;

import android.content.Context;

import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/**
 * Startup/step logger that survives a process death.
 *
 * <p>Every step of app startup appends one timestamped line to
 * {@code files/diag.txt} (external app dir when available, else internal).
 * A run that dies before reaching {@link #ready()} leaves the file ending at
 * the last step it reached, so the next launch can show exactly where it
 * stopped instead of "it just closes".
 *
 * <p>Deliberately allocation-light and exception-swallowing: it must never be
 * the reason the app fails.
 */
public final class Diag {

    private static final String TAG = "MazaDiag";
    private static final String FILE = "diag.txt";
    private static final long MAX_BYTES = 256 * 1024;

    private static Context app;
    private static File file;
    private static final SimpleDateFormat TS =
            new SimpleDateFormat("MM-dd HH:mm:ss.SSS", Locale.US);

    private Diag() {}

    /** Call first, from Application.onCreate. */
    public static void init(Context ctx) {
        app = ctx.getApplicationContext();
        try {
            File dir = app.getExternalFilesDir(null);
            if (dir == null) dir = app.getFilesDir();
            file = new File(dir, FILE);
            if (file.length() > MAX_BYTES) {
                File old = new File(dir, FILE + ".1");
                //noinspection ResultOfMethodCallIgnored
                old.delete();
                //noinspection ResultOfMethodCallIgnored
                file.renameTo(old);
            }
            write("---- run start " + System.currentTimeMillis()
                    + " v" + BuildConfigShim.VERSION
                    + " public=" + BuildMode.PUBLIC + " ----");
        } catch (Throwable ignored) {
            file = null;
        }
    }

    public static void step(String what) {
        write("step: " + what);
    }

    public static void err(String where, Throwable t) {
        StringBuilder sb = new StringBuilder("FAIL at ").append(where).append(": ");
        sb.append(t.getClass().getName()).append(": ").append(t.getMessage()).append('\n');
        for (StackTraceElement e : t.getStackTrace()) {
            sb.append("    at ").append(e).append('\n');
        }
        Throwable c = t.getCause();
        while (c != null) {
            sb.append("  caused by ").append(c.getClass().getName())
                    .append(": ").append(c.getMessage()).append('\n');
            for (StackTraceElement e : c.getStackTrace()) {
                sb.append("    at ").append(e).append('\n');
            }
            c = c.getCause();
        }
        write(sb.toString().trim());
    }

    /** Marks a complete, drawn startup. */
    public static void ready() {
        write("ready");
    }

    /** The log written so far (whole file, best effort). */
    public static String tail(int maxChars) {
        try {
            if (file == null || !file.exists()) return "(no diag log)";
            byte[] all = new byte[(int) Math.min(file.length(), 512 * 1024)];
            java.io.FileInputStream in = new java.io.FileInputStream(file);
            int off = 0;
            while (off < all.length) {
                int n = in.read(all, off, all.length - off);
                if (n < 0) break;
                off += n;
            }
            in.close();
            String s = new String(all, 0, off, "UTF-8");
            return s.length() > maxChars ? s.substring(s.length() - maxChars) : s;
        } catch (Throwable t) {
            return "(diag read failed: " + t + ")";
        }
    }

    /** Start time (epoch ms) of the PREVIOUS run if it started but never
     *  finished, else 0. The current run is excluded by definition. */
    public static long lastRunIncompleteTs() {
        String s = tail(20000);
        if (s.startsWith("(no diag")) return 0;
        String marker = "---- run start ";
        int last = s.lastIndexOf(marker);
        if (last <= 0) return 0;                  // only the current run
        int prev = s.lastIndexOf(marker, last - 1);
        String segment = s.substring(prev + 1, last);
        if (segment.indexOf("step:") < 0) return 0;
        if (segment.indexOf("ready") >= 0 || segment.indexOf("diag-shown") >= 0) return 0;
        // "---- run start <epochMs> v..."
        String after = segment.substring(segment.indexOf(marker) + marker.length()).trim();
        int sp = after.indexOf(' ');
        try {
            return Long.parseLong(sp > 0 ? after.substring(0, sp) : after);
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    /** Marks the reported run as seen, so the screen is shown once. */
    public static void markSeen() {
        write("diag-shown");
    }

    private static void write(String line) {
        AppLog.i(line);
        if (file == null) return;
        try {
            FileWriter w = new FileWriter(file, true);
            w.write(TS.format(new Date()));
            w.write(' ');
            w.write(line);
            w.write('\n');
            w.close();
        } catch (IOException ignored) {
            // never let logging break the app
        }
    }
}
