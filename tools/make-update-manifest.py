#!/usr/bin/env python3
"""Generate the in-app update manifest (version.json) for a built release APK.

The manifest is the app's only source of truth for "is there a newer build".
Fields are read from the APK itself (aapt2) and its bytes (sha256) — never
typed by hand, so a release cannot ship a manifest that disagrees with the
artifact.

Usage:
  python3 tools/make-update-manifest.py <apk> [--base-url URL] [--notes TEXT] [--out PATH]

Default base-url is the public update path (no auth), which is a SEPARATE
route from the password-gated /apk/ download link.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

DEFAULT_BASE = "https://mazamobile.samitest.space/update"


def badging(apk):
    for bt in ("/opt/android-sdk/build-tools/34.0.0", "/opt/android-sdk/build-tools/35.0.0"):
        exe = os.path.join(bt, "aapt2")
        if not os.path.exists(exe):
            continue
        out = subprocess.run([exe, "dump", "badging", apk], capture_output=True, text=True)
        if out.returncode != 0:
            continue
        m = re.search(r"versionCode='(\d+)' versionName='([^']*)'", out.stdout)
        if not m:
            raise SystemExit("could not read versionCode/versionName from badging")
        return int(m.group(1)), m.group(2)
    raise SystemExit("aapt2 not found (looked in build-tools 34.0.0 and 35.0.0)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("apk")
    ap.add_argument("--base-url", default=DEFAULT_BASE)
    ap.add_argument("--notes", default="")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if not os.path.isfile(args.apk):
        raise SystemExit(f"apk not found: {args.apk}")

    vc, vn = badging(args.apk)
    size = os.path.getsize(args.apk)
    h = hashlib.sha256()
    with open(args.apk, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    sha = h.hexdigest()
    name = os.path.basename(args.apk)
    url = args.base_url.rstrip("/") + "/" + name

    manifest = {
        "versionCode": vc,
        "versionName": vn,
        "apkUrl": url,
        "sha256": sha,
        "size": size,
        "notes": args.notes,
        "apk": name,
    }
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.apk)), "version.json")
    tmp = out + ".tmp"
    with open(tmp, "w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    os.replace(tmp, out)
    print(json.dumps(manifest, indent=2))
    print(f"written: {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
