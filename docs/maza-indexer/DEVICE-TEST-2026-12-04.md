# Device test record - public wallet v1.2.3

Tester: Payu (real phone, installed from the Telegram delivery).
Build: v1.2.3 (versionCode 7), sha256 `ea99ab85b56547858ddc2401efbc8c0e69af88e232da4b4d4ccd178a754c7f21`,
message 8998.

| step | expected | result |
|---|---|---|
| install and open | no token field, no Connect screen, wallet UI | **PASS** - screenshot shows My Wallet, Create new wallet, Import seed phrase, SECURITY card, WALLET tab |
| create wallet | 12 words shown once, then wallet view | pending |
| receive QR | QR renders; address matches the app's own address | pending |
| balance read | balance loads from the public indexer (0 for a new wallet) | pending |
| small send | send accepted, appears pending then confirmed in history | pending |
| restart | wallet returns without re-import or token | pending |

Failures observed on the way to this build, all fixed and re-tested:

- v1.2.0 (messages 8849, 8906): closed immediately at launch. Cause: the
  public startup called the bench QR loader and dereferenced views that the
  public build never creates (NPE before any network call - the server
  logged zero requests).
- v1.2.1 / v1.2.2: stopped on the diagnostic screen. Cause: the
  "previous run stopped" check counted the current run, and its report
  repeated on every recreate.
- v1.2.3: opens; the walk above is in progress.

Evidence: screenshots supplied by the tester in the MAZA Skunkworks thread
(messages 8937, 8969 area, 8998 result). This file is updated as each step
is reported.
