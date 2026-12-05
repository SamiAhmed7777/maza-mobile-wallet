package com.mazawallet;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.File;
import java.io.FileOutputStream;
import java.io.PrintWriter;
import java.io.StringWriter;

/**
 * Minimal crash reporter: when the app dies, the trace is written to the
 * app's external files dir AND shown on screen, so a tester can send a
 * screenshot instead of describing "it closed".
 *
 * <p>Deliberately plain: no theme resolution, no palette, no helpers that
 * could themselves crash while the process is already dying.
 */
public final class CrashHandler implements Thread.UncaughtExceptionHandler {

    private static final String FILE = "crash.txt";
    private final Context app;
    private final Thread.UncaughtExceptionHandler previous;

    private CrashHandler(Context app, Thread.UncaughtExceptionHandler prev) {
        this.app = app;
        this.previous = prev;
    }

    public static void install(Context ctx) {
        Thread.UncaughtExceptionHandler prev = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler(
                new CrashHandler(ctx.getApplicationContext(), prev));
    }

    private static final String PREFS = "maza_crash";
    private static final String KEY_LAST = "last";

    /** Persist the trace where the NEXT launch can show it. */
    static void save(Context ctx, String trace) {
        try {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                    .edit().putString(KEY_LAST, trace).commit();
        } catch (Exception ignored) {
            // nothing left to try
        }
    }

    /**
     * If a previous run died, show its trace and return true. Called at the
     * very top of the main Activity, BEFORE any wallet code runs, so a
     * repeated crash can never hide the reason again.
     */
    static boolean showSavedCrash(final android.app.Activity act) {
        String trace;
        try {
            trace = act.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                    .getString(KEY_LAST, null);
        } catch (Exception e) {
            return false;
        }
        if (trace == null || trace.isEmpty()) return false;
        return showText(act, "MAZA Wallet " + BuildConfigShim.VERSION + " stopped - send this screen", trace, true);
    }

    /**
     * Plain, theme-free text screen. Used for the crash report and for the
     * startup log when a run died before it could draw.
     */
    static boolean showText(final android.app.Activity act, String heading,
                            String bodyText, final boolean clearAndRetry) {
        LinearLayout col = new LinearLayout(act);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(32, 48, 32, 32);
        col.setBackgroundColor(0xFF141414);
        TextView title = new TextView(act);
        title.setText(heading);
        title.setTextColor(0xFFFFFFFF);
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        col.addView(title);
        TextView body = new TextView(act);
        body.setText(bodyText);
        body.setTextColor(0xFFFFCCCC);
        body.setTextSize(TypedValue.COMPLEX_UNIT_SP, 10);
        body.setTextIsSelectable(true);
        ScrollView scroll = new ScrollView(act);
        scroll.addView(body);
        col.addView(scroll, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        Button again = new Button(act);
        again.setText(clearAndRetry ? "Clear and retry" : "Close");
        again.setOnClickListener(v -> {
            if (clearAndRetry) {
                act.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                        .edit().remove(KEY_LAST).commit();
            }
            act.recreate();
        });
        col.addView(again);
        act.setContentView(col, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        return true;
    }

    @Override
    public void uncaughtException(Thread t, Throwable e) {
        StringWriter sw = new StringWriter();
        PrintWriter pw = new PrintWriter(sw);
        pw.println("thread: " + t.getName());
        pw.println("build: " + BuildMode.PUBLIC + " / " + BuildConfigShim.VERSION);
        e.printStackTrace(pw);
        pw.flush();
        String trace = sw.toString();
        save(app, trace);
        Diag.err("uncaught(" + t.getName() + ")", e);
        try {
            File dir = app.getExternalFilesDir(null);
            if (dir != null) {
                FileOutputStream out = new FileOutputStream(new File(dir, FILE));
                out.write(trace.getBytes("UTF-8"));
                out.close();
            }
        } catch (Exception ignored) {
            // the screen below is the fallback
        }
        try {
            Intent i = new Intent(app, CrashActivity.class);
            i.putExtra(CrashActivity.EXTRA, trace);
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
            app.startActivity(i);
        } catch (Exception ignored) {
            // fall through to the previous handler
        }
        if (previous != null) {
            previous.uncaughtException(t, e);
        }
    }

    /** Shows the trace; the tester screenshots it. */
    public static final class CrashActivity extends Activity {
        static final String EXTRA = "trace";

        @Override
        protected void onCreate(Bundle b) {
            super.onCreate(b);
            String trace = getIntent() == null ? "" : getIntent().getStringExtra(EXTRA);
            LinearLayout col = new LinearLayout(this);
            col.setOrientation(LinearLayout.VERTICAL);
            col.setPadding(32, 48, 32, 32);
            col.setBackgroundColor(0xFF141414);
            TextView title = new TextView(this);
            title.setText("MAZA Wallet stopped - send this screen");
            title.setTextColor(0xFFFFFFFF);
            title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
            col.addView(title);
            TextView body = new TextView(this);
            body.setText(trace == null ? "" : trace);
            body.setTextColor(0xFFFFCCCC);
            body.setTextSize(TypedValue.COMPLEX_UNIT_SP, 10);
            body.setTextIsSelectable(true);
            ScrollView scroll = new ScrollView(this);
            scroll.addView(body);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
            col.addView(scroll, lp);
            Button close = new Button(this);
            close.setText("Close");
            close.setOnClickListener(v -> finish());
            col.addView(close);
            setContentView(col, new ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT));
            setTitle("MAZA Wallet crash");
        }
    }
}
