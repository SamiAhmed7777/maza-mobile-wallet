#!/usr/bin/env bash
# release.sh — one command per release. Makes "the wallet updates on every
# release" true by construction: the manifest is regenerated from the APK that
# was just built and published to the same public channel the app reads.
#
#   bash tools/release.sh 14 1.3.0 "what changed"
#
# Steps: bump -> build -> suite -> battery -> manifest -> publish -> verify.
# Any failure stops the run; nothing is published from a red tree.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"

VC="${1:-}"; VN="${2:-}"; NOTES="${3:-}"
[ -n "$VC" ] && [ -n "$VN" ] || { echo "usage: release.sh <versionCode> <versionName> [notes]"; exit 2; }

HOST="${RELEASE_HOST:-samihost}"
UPD_DIR=/opt/maza-wallet-bench/update
APK_DIR=/opt/maza-wallet-bench/apk
BASE_URL="${RELEASE_BASE_URL:-https://mazamobile.samitest.space/update}"

echo "== [1/7] bump $VC / $VN =="
python3 - "$VC" "$VN" <<'PY'
import re, sys
vc, vn = sys.argv[1], sys.argv[2]
p = 'android/release.properties'
s = open(p).read()
s = re.sub(r'(?m)^versionCode=.*$', f'versionCode={vc}', s)
s = re.sub(r'(?m)^versionName=.*$', f'versionName={vn}', s)
open(p, 'w').write(s)
print(open(p).read().strip().splitlines()[-2:])
PY

echo "== [2/7] build release =="
bash android/build-apk.sh --release
APK="android/releases/maza-wallet-v$VN.apk"
[ -f "$APK" ] || { echo "FAIL: expected $APK"; exit 1; }

echo "== [3/7] test suite =="
bash run-tests.sh > /tmp/release-suite.log 2>&1 || { echo "FAIL: suite red"; tail -20 /tmp/release-suite.log; exit 1; }
grep -a -E "^Ran [0-9]+ tests|^OK" /tmp/release-suite.log | head -4

echo "== [4/7] battery =="
bash /root/.hermes/skills/maza-mobile-wallet/scripts/beta-gate.sh "$REPO" | tail -2

echo "== [5/7] manifest from the built APK =="
python3 tools/make-update-manifest.py "$APK" --base-url "$BASE_URL" --notes "$NOTES"

SHA=$(sha256sum "$APK" | cut -d' ' -f1)
SIZE=$(stat -c%s "$APK")
printf '%s  %s\n' "$SHA" "$(basename "$APK")" > "$APK.sha256"

echo "== [6/7] publish to $HOST =="
scp -q "$APK" android/releases/version.json "$HOST:$UPD_DIR/"
scp -q "$APK" "$APK.sha256" "$HOST:$APK_DIR/"
ssh "$HOST" "chmod 644 $UPD_DIR/* $APK_DIR/*"
ssh "$HOST" "cd $APK_DIR && sha256sum -c $(basename "$APK").sha256"

echo "== [7/7] verify the public channel =="
# A file replace can serve an empty body for a beat; retry before failing a release.
GOT=""
for i in 1 2 3 4 5; do
  BODY=$(curl -s --max-time 30 "$BASE_URL/version.json" || true)
  if [ -n "$BODY" ]; then
    GOT=$(printf '%s' "$BODY" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["versionCode"], d["sha256"])' 2>/dev/null || true)
    [ -n "$GOT" ] && break
  fi
  echo "  manifest not readable yet (attempt $i) - retrying"
  sleep 2
done
echo "manifest: $GOT"
echo "local   : $VC $SHA"
[ "$GOT" = "$VC $SHA" ] || { echo "FAIL: manifest does not match the built APK"; exit 1; }
CODE=$(curl -s -o /tmp/rel.apk -w '%{http_code}' --max-time 120 "$BASE_URL/$(basename "$APK")")
[ "$CODE" = "200" ] || { echo "FAIL: public APK HTTP $CODE"; exit 1; }
[ "$(sha256sum /tmp/rel.apk | cut -d' ' -f1)" = "$SHA" ] || { echo "FAIL: served bytes differ"; exit 1; }
echo "public APK: 200, sha256 matches"

echo
echo "RELEASE READY: v$VN (versionCode $VC)"
echo "  gated link : https://mazamobile.samitest.space/apk/$(basename "$APK")"
echo "  auto-update: $BASE_URL/version.json"
echo "  next       : grade, then commit with the grade URN"
