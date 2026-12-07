package com.mazawallet;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;

/**
 * Minimal file provider for the in-app updater.
 *
 * <p>The project builds against {@code android.jar} alone (no AndroidX), so
 * {@code androidx.core.content.FileProvider} is unavailable and a
 * {@code file://} URI handed to the package installer throws
 * FileUriExposedException on API 24+. This provider exposes exactly one
 * directory - the updater's cache subdirectory - and nothing else.
 *
 * <p>{@code exported="false"} plus {@code grantUriPermissions="true"}: the
 * installer receives a one-shot read grant on the specific URI, and no other
 * app can enumerate or read the directory.
 */
public final class ApkProvider extends ContentProvider {

    public static final String AUTHORITY = "com.mazawallet.apk";
    private static final String DIR = "update";

    /** content:// URI for a file inside the updater cache dir. */
    public static Uri uriFor(Context ctx, File file) {
        return new Uri.Builder()
                .scheme("content")
                .authority(AUTHORITY)
                .appendPath(DIR)
                .appendPath(file.getName())
                .build();
    }

    /** The only directory this provider will ever resolve into. */
    public static File updateDir(Context ctx) {
        File d = new File(ctx.getCacheDir(), DIR);
        if (!d.exists()) {
            //noinspection ResultOfMethodCallIgnored
            d.mkdirs();
        }
        return d;
    }

    private File resolve(Uri uri) throws FileNotFoundException {
        if (uri == null || !AUTHORITY.equals(uri.getAuthority())) {
            throw new FileNotFoundException("bad authority: " + uri);
        }
        java.util.List<String> seg = uri.getPathSegments();
        if (seg.size() != 2 || !DIR.equals(seg.get(0))) {
            throw new FileNotFoundException("bad path: " + uri);
        }
        String name = seg.get(1);
        // No traversal: the name must be a plain file name.
        if (name.isEmpty() || name.contains("/") || name.contains("..")) {
            throw new FileNotFoundException("bad name: " + name);
        }
        File f = new File(updateDir(getContext()), name);
        if (!f.isFile()) throw new FileNotFoundException("missing: " + f);
        return f;
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (mode != null && mode.contains("w")) {
            throw new FileNotFoundException("read-only provider");
        }
        return ParcelFileDescriptor.open(resolve(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection,
                        String[] selectionArgs, String sortOrder) {
        try {
            File f = resolve(uri);
            String[] cols = projection != null ? projection
                    : new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
            MatrixCursor c = new MatrixCursor(cols, 1);
            Object[] row = new Object[cols.length];
            for (int i = 0; i < cols.length; i++) {
                if (OpenableColumns.DISPLAY_NAME.equals(cols[i])) row[i] = f.getName();
                else if (OpenableColumns.SIZE.equals(cols[i])) row[i] = f.length();
                else row[i] = null;
            }
            c.addRow(row);
            return c;
        } catch (FileNotFoundException e) {
            return null;
        }
    }

    @Override
    public String getType(Uri uri) {
        return "application/vnd.android.package-archive";
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException("read-only provider");
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("read-only provider");
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("read-only provider");
    }
}
