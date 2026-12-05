package com.mazawallet;

/**
 * Build-time mode switch.
 *
 * <p>PUBLIC builds are the product: the wallet talks to public
 * infrastructure (the lean indexer for reads and relay, the price route for
 * display) and there is NO bench token anywhere - no token field, no
 * Authorization header, no bench balance tab, no custodial send. BENCH builds
 * (the default in the source tree) keep the original test harness for the
 * device lanes.
 *
 * <p>build-apk.sh --public generates a copy of this file with PUBLIC = true
 * into the build directory and compiles THAT instead of this one; the
 * checked-in value here is the bench default so a plain build behaves
 * exactly as before.
 */
public final class BuildMode {
    public static final boolean PUBLIC = false;

    private BuildMode() {}
}
