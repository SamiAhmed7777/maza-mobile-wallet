# Public wallet - operator handoff (current)

**This file states ONE current status. Fixed defects are listed at the
bottom as history, not as open items.**

## Current release

- **Latest build (this tree)**: v1.2.7 (versionCode 11) -
  `android/releases/maza-wallet-v1.2.7.apk`, 595,129 bytes,
  sha256 `3836b85d39a5c70433157d9a100c7d0f68d6f4b56c8a3ce6df185417bc5518d5`,
  built 2026-12-04 20:15 PST from this working tree (`--release` implies
  `BuildMode.PUBLIC`; release.properties pins versionCode=11 / 1.2.7).
- **Delivered and under device test**: v1.2.3 (versionCode 7) -
  `android/releases/maza-wallet-v1.2.3.apk`, 595,129 bytes,
  sha256 `ea99ab85b56547858ddc2401efbc8c0e69af88e232da4b4d4ccd178a754c7f21`,
  signing mazarelease key, certificate SHA-256
  `59b2f5e0948d5de1628651db93d300d8740185d9fb4c2a5a213789b8fef804b5`,
  delivered to the MAZA Skunkworks thread as message 8998. The acceptance
  walk below runs on THIS build.
- **Intermediate builds v1.2.4-v1.2.6** (19:31-19:59 PST) sit on disk;
  these docs do not record them being delivered or device-tested.
- **Build mode**: `BuildMode.PUBLIC` - no Connect card, no token, WALLET tab
  only, batched indexer reads, public QR, client-signed relay.

## Device status

- **Opens on the tester's phone: YES.** His screenshot shows the My Wallet
  screen (Create new wallet, Import seed phrase), the SECURITY card and the
  WALLET tab. No token field, no Connect screen.
- **Acceptance walk (create -> receive QR -> balance -> small send ->
  history -> restart): IN PROGRESS with the tester, on v1.2.3.** Results are
  recorded in `docs/maza-indexer/DEVICE-TEST-2026-12-04.md` as they arrive.
  Nothing in this file claims those steps have passed.

## Backend (live)

- Indexer API: `https://indexer.mazaexplorer.samitest.space` - it serves
  both `/` and a `/indexer/*` path alias - health, `/api/v1/utxos`,
  `/api/v1/wallet` (batched), `/api/v1/qr/<addr>`, `/api/v1/broadcast`.
  The indexer moved twice on 2026-12-06: first to the bare apex
  `mazaexplorer.samitest.space` (IDX-12-b's original default), then -
  hours later - to this dedicated subdomain after the apex began
  fronting the Mazacoin Explorer SPA (HTML on every path; IDX-12-c).
  The former `mazatest.sami-host.me/indexer` route was RETIRED and
  answers 404.
  App-side decouple (IDX-12-b + the IDX-12-c default repoint, landed
  2026-12-06): the app resolves the indexer origin independently of the
  walletbench endpoint - `IndexerClient.DEFAULT_INDEXER_BASE` (this
  subdomain) or a non-empty
  `indexer_url` override; builds carrying the decouple construct direct
  root paths (`/api/v1/...`) against that origin, and the old
  derivation (saved walletbench origin + `/indexer`, plus its accidental
  double-prefix through Api.http's base+path concatenation) is removed.
  Pref persistence (established rule): an install updated in place keeps
  a saved `indexer_url` override, so a stale override pointing at a
  retired home still 404s - or renders the apex SPA - until it is
  edited or cleared; fresh
  installs get the new default. The walletbench origin itself moved the
  same evening (front-door bullet below); its new home still serves the
  wallet.
- Walletbench front door: `https://mazamobile.samitest.space` - moved here
  2026-12-06 evening when the former `mazatest.sami-host.me` site block was
  removed from the Caddy config (and both guard sources) and the old host's
  DNS retired; the old host no longer answers.
  `/api/price` - public display feed, no credential - stays on this front
  door. Pref persistence (established rule) applies to the WALLET endpoint
  too: an install updated in place keeps its saved endpoint, so existing
  installs still hold the dead `mazatest.sami-host.me` and fail TLS until
  the Connect field is edited (or the app is reinstalled); fresh installs
  get the new default. The APK download route moved with the vhost:
  `https://mazamobile.samitest.space/apk/` (same HTTP Basic credential).
- UTXO index: 13,333,002 rows; the three largest addresses match the node's
  `listunspent` exactly (10,000 MAZA; 81,366 MAZA; 63,633.93 MAZA).
- External route verification: `docs/maza-indexer/LIVE-VERIFY-2026-12-04.txt`.

## How to verify this artifact yourself

    sha256sum android/releases/maza-wallet-v1.2.3.apk
    # ea99ab85b56547858ddc2401efbc8c0e69af88e232da4b4d4ccd178a754c7f21
    /opt/android-sdk/build-tools/34.0.0/aapt2 dump badging \
        android/releases/maza-wallet-v1.2.3.apk | head -1
    # package: name='com.mazawallet' versionCode='7' versionName='1.2.3'
    /opt/android-sdk/build-tools/34.0.0/apksigner verify --print-certs \
        android/releases/maza-wallet-v1.2.3.apk
    bash run-tests.sh          # 1155 tests OK (skipped=4) + 28 v2 API tests OK

The APK itself is not bundled in text artifacts (it is a binary); the three
commands above are the verifiable record of what it is.

## Delivery record (per build)

Judge polish (adoption round 06fffc2): every build's delivery status on one
record, so the release line's history stays auditable. "Delivered" = sent
into the MAZA Skunkworks thread (or the M6 download channel) with evidence;
every other state says so.

| Build | versionCode | Delivery status |
|---|---|---|
| v1.1.0 | 3 | Delivered via the M6 download channel (`/apk/maza-wallet-v1.1.0.apk` + dedicated password DM'd, msg 70023, 2026-11-25). |
| v1.2.0 | 4 | Delivered to the group, message 8849 (2026-12-04); the launch crash was reported against it (messages 8849, 8906). Superseded same day. |
| v1.2.1 / v1.2.2 | 5 / 6 | Never delivered - blocked by their own diagnostic screen (see History 2); superseded in place. |
| v1.2.3 | 7 | Delivered + announced, message 8998 (2026-12-05); under acceptance walk with the tester (steps 2-6 pending, DEVICE-TEST-2026-12-04.md). |
| v1.2.4 / v1.2.5 / v1.2.6 | 8 / 9 / 10 | NOT delivered (no record; intermediate diagnostic builds, 19:31-19:59 PST 2026-12-04). |
| v1.2.7 | 11 | NOT delivered (latest build of the adopted public-wallet tree, 2026-12-04 20:15 PST; the next delivery rides the tester window + Payu's beta-width gate). |

## Operational notes

- The UTXO routes answer `503` until the one-time backfill completes; never
  read that as "no coins".
- The backfill queues for the ingest write lock; safe to run against the
  live service and safe to re-run.
- A deployment with the relay unwired answers `503 relay disabled` on
  broadcast; the current deployment has it wired.

## History - defects found and fixed (closed)

These are closed. They are recorded because each one was caught by device
evidence, not by inspection.

1. **v1.2.0 launch crash (messages 8849, 8906).** The public startup path
   called the bench QR loader, which writes into views the public build
   never creates -> NPE before the first network request (the server logged
   zero calls). Fixed with explicit guards in `loadQr`, `loadQrPath` and
   `paintState`.
2. **v1.2.1 / v1.2.2 blocked by their own diagnostic screen.** The guard
   that reports "previous run stopped" counted the CURRENT run (which has
   not reached `ready` by definition), and its report repeated on every
   recreate. Fixed in v1.2.3: the report examines only the previous run and
   is keyed on that run's start timestamp in prefs, so it appears once and
   the wallet starts.

Instrumentation added while chasing these is now part of the product:
`MazaApp` (application-level crash handler), `Diag` (step log to
`files/diag.txt`), a crash/log screen on the next launch, and
version-visible builds.
