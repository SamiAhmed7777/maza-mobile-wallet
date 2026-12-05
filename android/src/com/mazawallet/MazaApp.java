package com.mazawallet;

import android.app.Application;

/**
 * Installs the crash reporter before any Activity exists, so a failure
 * inside an Activity's own construction or super.onCreate() is still
 * recorded. Nothing else belongs here.
 */
public class MazaApp extends Application {
    @Override
    public void onCreate() {
        super.onCreate();
        Diag.init(this);
        Diag.step("application onCreate");
        CrashHandler.install(this);
    }
}
