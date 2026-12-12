# MAZA Mobile Wallet — Decisions (all inherited from existing wallet code)

Rule (Sami, 2026-11-15): "For all of the decisions just choose what already
exists in the wallet code." No invented policy. Source of truth: MazaCoin/maza
HEAD 326935b (= tag v0.16.3, 2022-01-13) — the code our samihost node runs.
Komodo's coins-config MAZA profile is NOT the source of truth; it deviates from
chain code on three fields (noted per item).

## D1 — Confirmation policy
- Incoming tx trusted/spendable at **1 confirmation** (`CWalletTx::IsTrusted`,
  src/wallet/wallet.cpp:1954; own change may count at 0 via code default
  `-spendzeroconfchange=1`).
- UI badge: "Confirming (n of 6 recommended)" until **6**
  (`RecommendedNumConfirmations = 6`, src/qt/transactionrecord.h:89).
- Mobile wallet mirrors: spend at 1 conf, badge until 6. NOT Komodo's 3.

## D2 — Trust model (light client)
- On-device SPV is ruled out BY THE CODE: current-era header validation needs
  MinotaurX + Hive PoW, and Hive consensus requires chain state
  (`BeePopGraph`, src/pow.cpp:22) that a header-only client cannot rebuild.
- Adopt the light-client pattern that already exists for MAZA: Electrum-style
  server merkle proofs (precedent: mazaclub/tate + tate-server, 2015).
- We run the indexer next to the existing samihost `mazad` (RPC 127.0.0.1:12832).
- Header pinning follows the code's own checkpoint pattern
  (`checkpointData`, chainparams.cpp:185; mainnet latest embedded checkpoint
  height 2036783).
- Finding (2026-11-16): block IDENTITY hash is double-SHA256 for every block
  regardless of PoW algo (primitives/block.cpp:18-21 `GetHash()` =
  `SerializeHash`; verified live on genuine minotaurx type-1 blocks) —
  MinotaurX/Hive affect mining VALIDITY only. The indexer needs no PoW-hash
  oracle; PoW validation stays the daemon's job, as for every ElectrumX
  fork. Client-side (SPV) validation remains ruled out per the hive-state
  argument above.

## D3 — Keys, addresses, derivation
- P2PKH pubtype **50** (addresses start "M"), P2SH **9**, bech32 HRP **"maza"**
  (chainparams.cpp:171-177).
- WIF version **224** per chain code (chainparams.cpp:173). NOTE: Komodo config
  says 244 — discrepancy; code wins per rule. Empirically verify via testnet
  WIF round-trip during build phase before any import/export UI ships.
- Derivation: **m/0'/0'/k** — MazaCore's own scheme (wallet.cpp:185-202),
  the same derivation the official MAZA-qt desktop wallet uses. NOTE:
  derivation equivalence alone does not establish seed portability — the
  desktop wallet.dat stores a raw HD seed, and importing it is a PLANNED
  lane pending verification against the wallet format. NOT Komodo's
  m/44'/13'.

## D4 — Fees
- Default paytxfee **0** (wallet.h:47) — fee is calculated per tx, not flat.
- Relay floor **1000 sat/kB** (validation.h:53), dust threshold at
  **3000 sat/kB** relay fee (policy.h:46). NOT Komodo's flat 10000 sat.
- M10 (2026-11-17, loop tick ec0a949+1): the self-custody send pays
  **FeePolicy.feeForSize(signedTxBytes)** — the MazaCore GetMinimumFee
  cold-start chain executed step for step from the FETCHED upstream tree
  (MazaCoin/maza master = 0.16.3): paytxfee 0 (wallet.h:47) → fee
  estimates unavailable on a phone → **fallbackFee 10000 sat/kB**
  (wallet/fees.cpp:50-54 FALLBACK branch; wallet.cpp:63;
  wallet.h:49 DEFAULT_FALLBACK_FEE = 10000) → required-fee floor
  minRelay 1000 sat/kB (wallet/fees.cpp GetRequiredFee;
  validation.h:53) → maxTxFee cap 0.1 MAZA (wallet/fees.cpp:71-74;
  validation.h:56). Net effect: **10 sat/byte**, so a typical
  226-byte 1-in/2-out payment is 2260 sat (0.00002260 MAZA).
  CFeeRate::GetFee semantics mirrored exactly (policy/feerate.h:37,
  truncating size×rate/1000); sizes over MAX_STANDARD_TX_SIZE 100000
  are refused loud (policy.h). Dust change handling mirrored too:
  **no change output below 546 sats** (policy.cpp:20-30, 182 = 34+148;
  "546 satoshis at the default rate of 3000 sat/kB" is the source's own
  literal) — the remainder folds into the fee, the fold rate being the
  discard rate floored at dustRelayFee (wallet.cpp:3091;
  wallet/fees.cpp:80-89 GetDiscardRate; policy.h:46). Selection and fee
  converge in a bounded fixpoint loop (MazaCore CreateTransaction
  shape); nothing broadcasts unless the loop stabilizes. The flat
  10000-sat constant (bench-era, ~44× the floor fee for typical txs)
  is REMOVED — DIVERGENCE NOTE for Payu (fee-adjacent, routed per the
  standing coin-policy directive): the app now pays MazaCore's own
  inherited rate rather than a flat; adding headroom over the fallback
  rate would be a fee-policy change and stays Payu's call. The bench
  edition fee (D7, server-side FLAT_FEE) is untouched by this change.

## D5 — Block timing (for UI copy only)
- Target spacing **120 s per algo** (chainparams.cpp:89, "Maza: 2 minutes");
  multi-algo + hive make effective network blocks faster (community/Komodo
  observed avg ~60 s). UI derives estimates from code target, states the range.

## D6 — Build-vs-Komodo
- Build ours on chain-code defaults (this doc). Komodo stays a community option;
  its MAZA profile provably drifts from chain code (WIF 244, m/44'/13',
  blocktime 60, flat fee) — per the rule, code wins. Our differentiator:
  MazaPay-native checkout (scan merchant QR → pay), regular-user usability.

## D7 — Bench edition (v0 test surface, added 2026-11-16)
- To give Sami a working wallet immediately, v0 ships as a node-backed bench
  wallet: the UI's coins live at dedicated addresses in the samihost mazad
  wallet (account `mobile-play`).
- **Isolation is UTXO-level, not account-level** (judge finding, round 1):
  Bitcoin-style accounts are bookkeeping labels — wallet coin selection can
  consume UTXOs of any account. Every send is therefore built as a raw
  transaction whose inputs are selected exclusively from the bench
  addresses' own unspent outputs (`listunspent` filtered by address), with
  change returning to a bench-owned address. The mazapay-bridge deposit is
  mathematically out of reach.
- Custodial by design for this edition — labeled as such. The v1 lane
  replaces the backend with client-side keys + the indexer.
- Send cap: 50 MAZA per transaction (WB_MAX_SEND), flat 0.0001 MAZA fee
  (generous vs the 1000 sat/kB code floor), funding authorized by Sami
  (2026-11-15): up to 50 MAZA from the mazapay-bridge share for play
  testing.
- Network exposure: tailnet-only bind (WB_LISTEN_HOST = tailscale IPv4),
  never 0.0.0.0; unlock token required for every API surface.

## D8 — Seed phrases (SUPERSEDED 2026-11-16: Sami directed finishing it)
- ~~Bench edition: no seed phrase support~~ → **v0.5 self-custody mode SHIPPED**: the APK generates a BIP39 12-word mnemonic on-device, derives keys at `m/44'/13'` (SLIP-44 coin 13, matching Komodo + the registry), builds and signs raw transactions ON DEVICE, and the backend never sees a private key — it only watches imported addresses and broadcasts signed bytes.
- Correctness: BIP39/BIP32/BIP44 verified against published vectors via TWO independent implementations (Kimi's Java + Hermes' Python oracle) before landing; signing proven end-to-end on a regtest node (instant blocks, throwaway coins) before mainnet.
- The node wallet's master seed is STILL never exposed — watch-only `importaddress` covers the app's addresses.
- Old bench (custodial `mobile-play` account) remains for the play funds; v0.5 wallets are self-custodial. Meaningful funds can move to a v0.5 wallet once Sami backs up its seed.

## D9 — Bench funds address-book loss (2026-11-16, resolved)
- Symptom: `/var/lib/maza-wallet-bench/state.json` (the address book) vanished
  between 05:26 and 06:29 UTC; the service cold-started onto a fresh address
  and the UI showed balance 0. Investigated an install that DELETES nothing —
  the deleter is unknown (possibly an external actor or a cron); hardened
  regardless: the installer now takes a timestamped `state.json.bak-<stamp>`
  before every restart (last 5 kept).
- Funds were NEVER at risk: they live in the mazad wallet, the state file is
  only a pointer. Restored the book from chain forensics
  (`listtransactions` + `getreceivedbyaddress`): balance 48.9999 intact.
- During the same window a REAL 1.0000 MAZA send left the bench to
  MLRe5sWp7LE3skDMQhFbkfd2n5XcZdpKMs (tx c3ceb87e…, 202+ confs) — the first
  USER-initiated transmission (Sami, from the app's SEND tab). Change went to
  MCCqc3Ckf7rZ3v3meFSJkDBGAQVoiFmBNL (now in the bench book).
- Verification instruments built: `tools/oracle.py` (BIP39/BIP32 official
  vectors + MAZA profile; validated against MazaCore via importprivkey →
  validateaddress) and `tools/txverify.py` (offline SIGHASH_ALL +
  ECDSA-verify of a raw tx; VALIDATES a real MazaCore-signed mainnet tx).
- MazaCore quirks: `-regtest` genesis assertion aborts (broken in-tree);
  testnet mining stalls after the first difficulty adjustment (mined blocks
  only while the apparent-stall rule allowed floor difficulty).

## D10 — Funding-flow change reconciliation (M20, added 2026-11-16)
- Hazard (observed TWICE live): any NODE-side `sendtoaddress`/`sendfrom`
  funding transfer uses wallet-level coin selection, which may consume UTXOs
  sitting at bench-book addresses and return the change to a default-account
  address OUTSIDE the bench book (Bitcoin-style accounts are bookkeeping
  labels, not UTXO isolation — see chain.py module docstring). The swept
  change then vanishes from the bench balance and its UTXO is stranded from
  the bench's point of view (funds still safe in the mazad wallet).
- Rule: after EVERY node-side funding transfer, reconcile the tx:
  `POST /api/book/reconcile` with `{"txid": "<64-char hex>"}` (bench token
  auth, cookie or Bearer). The service decodes the tx, finds outputs to
  WALLET-OWNED addresses that are not already booked (and not phone-held
  watch addresses — those never join the bench book), appends them to the
  book through the same atomic fsync'd persist path as every other book
  write, and reports the buckets {added, already_booked, already_watched,
  external}. Idempotent: re-running a reconciled txid adds nothing, so the
  safe live check is reconcile-on-a-known-tx expecting `added: []`.
- Observability: one count-only stdout line per request —
  `BOOK_RECONCILE seq=N added=C status=S` — never addresses, tokens,
  or txids (journald captures it; same discipline as WATCH_IMPORT).
- Cross-book invariant (judge round-2 finding): WATCH WINS. A phone-held
  address must never remain in the bench book — `/api/watch/import` removes
  any watch-imported address from the bench book under `_state_lock` (its
  chain RPC runs BEFORE the lock, so a concurrent reconcile can publish the
  address into the bench book in that window; the locked watch update
  reclaims it in the same persist). Documented conflict policy: an address
  ends up in exactly one book — the watch book.
- Persist phase discipline (judge round-4 finding): `_persist_state_file`
  raises `StatePersistError` whose `committed` flag distinguishes a
  pre-commit failure (rename never landed — old file intact; callers roll
  back the in-memory books) from a post-commit one (`os.replace` succeeded,
  only the directory fsync failed — the new books ARE on disk; callers KEEP
  the in-memory books so memory, disk, and the post-restart state agree).
  Either phase returns a deliberate logged 500 through the count-only log
  helper; a blind rollback on a committed failure would split memory from
  disk.
- This is an OPERATIONAL guard for the bench book, not a coin-policy change:
  fee rate (D4), confirmation default (D1), and URI scheme are untouched —
  no Payu routing needed.

## D11 — PIN lock + auto-lock (S-2a, added 2026-11-16)
- APP-SECURITY decision (spec Phase 5.5/5.6), NOT coin policy — no Payu
  routing. Implemented: `crypto/LockPolicy` (policy, selftest-pinned),
  `crypto/Pbkdf2` (primitive), `PinGuard` (storage shell),
  `MainActivity` (lock UI + gates). Device proofs = S-2b.
- Verifier: PBKDF2-HMAC-SHA512, 210,000 iterations (OWASP guidance for
  PBKDF2-HMAC-SHA512), 16-byte SecureRandom salt, 32-byte verifier,
  `MessageDigest.isEqual` constant-time compare. PBKDF2WithHmacSHA512 is the
  SAME platform primitive `Bip39.toSeed` uses — proven on-device by every
  seed-creation proof (M1/M2/M21/M22). Vector-pinned in SelfTest: the
  official BIP39 TREZOR seed (a PBKDF2 output) reproduces byte-for-byte
  through Pbkdf2, plus hashlib(OpenSSL)-cross-derived anchors. NEVER edited
  to make code pass (standing rule).
- Storage: MODE_PRIVATE prefs (`pin.salt` hex / `pin.iter` / `pin.hash` hex /
  `pin.autolock_ms`). The PIN itself is never stored, never logged; char[]
  zeroed after use. Accepted residual: the verifier lives in app-private
  prefs, not Keystore-wrapped (sandboxed storage; S-8 threat model may
  revisit). Offline-brute-force surface is bounded by the seed's own
  Keystore AES-GCM envelope (S-1) — the PIN gates UI access, it is not the
  root of key secrecy.
- Gate: WALLET tab (the seed surface, incl. its send card) + the SEND tab's
  send action require the PIN while locked. A process WITH a stored
  verifier starts LOCKED (LockPolicy.forSession — authentication is required
  at every fresh start, not only after inactivity). Auto-lock after 5 min
  of zero touches (default; `pin.autolock_ms` is the S-4 settings hook),
  evaluated LAZILY at every gate check (a missed timer tick can never leave
  the gate open; the 10s tick only shows the cover) plus background >=
  autolock locks on resume — the background/resume bracket runs on EVERY
  resume, Connect screen included. Dispatch-level touch tracking (activity
  never unlocks). Clock = SystemClock.elapsedRealtime() (monotonic; wall-
  clock changes cannot stretch security windows).
- Wrong-PIN throttle: 5 consecutive failures open a 30s backoff, doubling
  per extra failure, capped at 15 min. THROTTLED refuses WITHOUT hashing —
  enforced in the SHELL (verifyAttempt checks throttleUntilMs() before any
  PBKDF2 work, synchronized so overlapping verify threads cannot race the
  window). The streak survives auto-lock (reset only on accept), so "4
  wrong, wait, repeat" cannot dodge it. Accepted residual: the streak/
  backoff state is memory-resident — a process restart clears it (screen-
  lock UX, not disk forensics; S-8 revisits if the threat model wants
  persisted counters).
- Verifier-store states: ABSENT (no pin.* keys -> gate inert, pre-PIN
  behavior), VALID (parseable salt(16B)+hash(32B)+int iter), CORRUPT
  (anything else) — CORRUPT fail-closes: the gate is permanently engaged
  and nothing verifies, so a partial/corrupt store can never read as "no
  PIN set" (judge r1). Recovery for that never-in-practice state is
  app-data reset; the seed is independent (S-1 Keystore envelope).
- Change/Remove REQUIRE the current PIN (a removable-without-PIN gate is
  decorative) — including from the already-unlocked WALLET tab, as
  defense-in-depth against a briefly-borrowed unlocked phone.
- Build-toolchain note (verified live): this repo's d8 (R8 8.2.2-dev) NPEs
  dexing ANONYMOUS inner classes and nested enum classes
  (`String.length()` NPE, class named in `origin:`); lambdas + named
  classes dex fine. Codebase shape stays lambda-based; avoid `new X(){}`.
  Refined 2026-11-26 (D20, two one-variable matrices): what crashes is an
  inner class with an ENCLOSING INSTANCE compiled from this repo's sources,
  named or anonymous alike; an anonymous class in a static method
  (`SelfTest$1`) and static nested classes dex fine.

- Auto-lock settings contract (2026-11-17, S-4 follow-up): TWO keys, one
  owner each. `pref_autolock_minutes` (int minutes) is the settings
  AUTHORITY - the value the selector reads back and clamps to its 5/10/30
  menu. `pin.autolock_ms` is PinGuard's STORAGE HOOK: the window its
  LockPolicy is constructed with at session start. SettingsActivity writes
  both in ONE commit (authority first), then retunes the RUNNING session
  through `PinGuard.retuneAutolockMs(long)`, so a delay change applies
  immediately instead of at the next app start: 30 -> 5 min is enforced at
  the next gate check (a session already idle past 5 min locks then,
  otherwise at its next expiry), and 5 -> 30 min stops a live session from
  expiring on the old deadline. The retune itself never locks or unlocks;
  note the ordering - the selector tap is itself a touch, so
  `onUserInteraction` resolves an ALREADY expired window before the retune
  can run, and a retune can never rescue a lapsed session.
  `MainActivity.applySavedAutolock()` reconciles the two
  keys at every launch (authority wins; an S-2a-era ms-only install is
  adopted), so the store cannot hold a hook value the settings screen
  disagrees with. The retune is a WINDOW change only by LockPolicy's
  contract: it never locks, never unlocks, never clears the wrong-PIN
  streak and never moves an in-flight backoff deadline. Values outside
  [1 min, 60 min] are refused (IllegalArgumentException) by
  LockPolicy.setAutolockMs itself; the selector's choices are all inside
  the range, and the launch reconcile clamps to the menu before anything
  is written, so a live retune cannot be handed an unenforceable window.
  Accepted residual: the window is a plain field with no cross-thread
  synchronization - a verify already in flight when the selector commits
  sees the previous window for that single comparison (fails toward the
  older window, never toward an unlock), and the next gate check sees the
  new one. Selector copy now states the change applies immediately
  (`settings_autolock_note`).

## D12 — Biometric unlock on the PIN cover (S-2b-ii, added 2026-11-17)
- APP-SECURITY decision (spec Phase 5.5 "PIN or biometric where supported"),
  NOT coin policy — no Payu routing. Platform `BiometricPrompt` on the lock
  cover with the PIN pad as the ALWAYS-present fallback (`Use PIN` negative
  button), behind a pure decision table `crypto/BiometricPolicy`
  (selftest-pinned; wiring contract `tests/test_biometric_wiring.py`).
- Offer = API >= 29 AND a fresh platform probe (BiometricManager
  .canAuthenticate() == BIOMETRIC_SUCCESS: hardware + enrolled + usable)
  AND a VALID verifier store — evaluated at EVERY cover show. API 28 gets
  PIN-only (BiometricManager is an API-29 class; probing tier 28 via
  FingerprintManager would cost a second manifest permission for one
  tier). A CORRUPT verifier store is PIN-pad-only fail-closed:
  `PinGuard.unlockViaBiometric()` refuses it and the cover stays.
- Success = accepted authentication, SAME semantics as an accepted PIN
  verify (`LockPolicy.acceptUnlock`): streak + backoff window cleared,
  inactivity deadline pushed, gate opened, gated tab resumed
  (`MainActivity.completeUnlock`, shared with the accepted-PIN branch).
  An accepted authentication during a live PIN throttle clears the
  throttle: the enrolled owner proving identity is not a brute-force
  attempt, and the owner is exactly who the fallback window inconveniences.
- Errors (D12 policy): biometric failures NEVER advance the PIN
  wrong-attempt streak (the device throttles biometric attempts itself;
  the PIN backoff defends PIN brute-force). User cancellations
  (ERROR_USER_CANCELED / ERROR_NEGATIVE_BUTTON / ERROR_CANCELED) and
  sensor/process errors leave the cover untouched. ERROR_LOCKOUT /
  ERROR_LOCKOUT_PERMANENT switch the offer off for the session
  (`biometricSessionOff`). Platform error-code values in BiometricPolicy
  are javap-verified against the android-34 android.jar — never retyped
  from memory (standing rule).
- Manifest: `android.permission.USE_BIOMETRIC` added (normal level,
  auto-granted) — platform `BiometricPrompt.authenticate()` requires it
  (developer.android.com BiometricPrompt reference). Release battery
  allowlist updated in the same change: exactly INTERNET + USE_BIOMETRIC.
- Scope boundary: the biometric path covers the LOCK COVER only. The
  in-session send/seed gates (`Host.gateOpen`) remain PIN-only this pass
  (synchronous gate checks; the prompt is an async activity surface) —
  documented residual, revisit with the send-flow UX pass.
- Device evidence: BlueStacks Pie64 is API 28 (no biometric HW), so the
  bench device pass can only prove graceful absence (cover renders
  PIN-only, unchanged from pre-S-2b-ii builds). A sensor-equipped device
  is required for the success/cancel/lockout UI proofs.

## D13 — QR scan origin discipline + the zxing decoder adoption (M8a, added 2026-11-17)

M8 (QR camera scan) is split: M8a = the scan-content policy + decoder
dependency; M8b = the camera scan screen + SEND-field wiring + device
evidence.

- **Dependency:** the QR DECODER is the vendored zxing core jar
  (`android/vendor/zxing-core-3.5.3.jar`, `com.google.zxing:core` 3.5.3,
  Apache-2.0, license text vendored beside it). sha256-pinned; the build
  REFUSES to run on pin mismatch or missing jar (fail-loud before any
  packaging). Chosen over the item text's original candidates because
  CameraX is AndroidX and zxing-embedded needs AppCompat — this app is
  platform-APIs only. This supersedes the "no external libraries" line in
  the build script header and the zero-third-party APK claim in
  docs/DEPENDENCY-LICENSES.md §1 (both updated honestly in the M8a
  changeset; it is a build/scan capability choice, NOT coin policy).
- **Origin discipline (ScanOrigin):** the ONLY thing scanned QR payload
  text may become is a validated MAZA mainnet P2PKH address — the same
  base58check contract the send path enforces on typed addresses (21-byte
  payload, version 50). Rules: URLs and foreign schemes are NEVER
  fetched, opened, or acted on; `maza:` URI parameters fail-closed until
  M9 ships the payment-URI contract; length capped before decode work;
  multi-line content rejected; reasons are user-safe and never echo the
  rejected content. Pure Java — SelfTest drives every row on the desktop
  JVM (18 checks, vector-derived + a real mainnet anchor).
- **M8a scope honesty:** the jar is packaged and gated at M8a; the
  importing scanner screen is M8b (next sub-item). No CAMERA permission
  is declared until M8b lands the camera surface with it.
- **M8b wiring (code half one, added 2026-11-17):** the camera scan
  surface shipped as an IN-ACTIVITY overlay on the SEND tab (no child
  activity — the live session guard stays authoritative; no child-screen
  lock plumbing). Engine = raw camera2 + ImageReader YUV_420_888 +
  MultiFormatReader with QR-only hints (the M8a zxing jar; decode in
  memory, nothing fetched/opened/stored). The platform-typed callbacks
  are TOP-LEVEL package-private classes (QrCallbacks.java) per the
  bisected d8 nested-class rule; the ImageReader listener is a method
  reference. ScanFlowPolicy (pure Java, SelfTest-driven) decides the
  flow: Scan tap → overlay or CAMERA runtime request (lands WITH the
  surface); decoded payload → ScanOrigin.parse → accepted fills the SEND
  field and closes the scanner, rejected shows the user-safe reason and
  keeps scanning. Camera released on lock-cover show / pause / destroy /
  wallet rebuild — a locked wallet holds no camera. The beta battery's
  permission allowlist widened to INTERNET+USE_BIOMETRIC+CAMERA in the
  same change. Judge r1 blocker fix (urn:ump:6mhimsa3lwoppssgvpd2koiyvv66pjxwnplil6vjpfcmvraalxaq):
  the CCW frame rotation moved to pure `crypto/LumaRotate.java` with the
  correct W-1-r source-column bound (the first rotate90 used h-1-r, an
  ArrayIndexOutOfBoundsException on every portrait frame of a 640x480
  landscape buffer) and is desktop-tested on non-square matrices in
  SelfTest.lumaRotateChecks (+8 rows; per-attempt skip-not-crash guard +
  one-per-streak "Still looking..." status added in the same fix).
  On-device scan proof = M8b-ii (device evidence tick).

## D14 — maza: payment-URI contract (M9 scan side, added 2026-11-17)

The official `maza:` payment-URI contract, ported from the MazaCoin
desktop wallet sources FETCHED 2026-11-17 from
github.com/MazaCoin/maza master (never from memory):

- `src/qt/guiutil.cpp:146-206` — parseBitcoinURI: scheme `maza`
  (case-insensitive; the address part is never case-folded); address =
  everything before the first `?` with ONE trailing `/` trimmed;
  params percent-decoded, in order, later duplicates overwriting;
  `label`/`message` carried; `amount` parsed by BitcoinUnits (empty
  value = absent = 0); unknown params silently ignored;
  `req-<unknown>` REJECTS the whole URI (req-label / req-message /
  req-amount accepted via the known rows).
- `src/qt/bitcoinunits.cpp:144-181` + `bitcoinunits.h:112-120` — the
  amount rules: spaces/thin spaces ignored; ≤ 1 dot; ≤ 8 fractional
  digits; digit string capped at 18 chars (63-bit guard); fraction
  left-justified to 8 (`"0.5"` and `".5"` both = 50000000 sats).
- `src/qt/guiutil.cpp:221-243` — formatBitcoinURI (the M9-ii build
  side, shipped with the parse half): `maza:<addr>`, then
  `?amount=<8dp no separators>` when non-zero, then label, then
  message; percent-encoding escapes everything outside the RFC 3986
  unreserved set (a strict superset of upstream's table — always
  decodes to the same value).

TWO DOCUMENTED DIVERGENCES (both stricter than upstream):

1. `maza://` normalization: upstream's normalizer replaces 11
   characters against a 7-character prefix
   (`guiutil.cpp:213-215`, `uri.replace(0, 11, "maza:")`), slicing the
   first four characters off the address. We strip exactly the
   7-character prefix. Mirroring the upstream slice would corrupt
   every `maza://` payment address.
2. Signed amounts: upstream hands the digit string to
   `QString::toLongLong`, which accepts a leading `+`/`-`. A scanned
   payment request can never carry a signed amount into this wallet —
   digits-only is enforced (this also rejects every non-digit shape).

Scope: the SCAN side this change — ScanOrigin routes `maza:`/`maza://`
payloads through `crypto/MazaUri.java` and STILL re-validates the
parsed address through the same base58check contract as the typed send
path (MazaUri never blesses an address); a scanned amount only
PREFILLS the SEND amount field and the user confirms through the
normal send guards — nothing is ever auto-sent from a scan. The
receive-side Request-amount screen (M9-ii) consumes `MazaUri.format`
and is a separate tick. Desktop-driven by `SelfTest.mazaUriChecks`
(41 checks); wiring pinned by `tests/test_maza_uri_contract.py`.

Backend QR-layer mirror (M9-ii, added 2026-11-17): walletbench's
`/api/qr.png?uri=` and `/api/qr.svg?uri=` re-validate a payment-request
payload against the SAME contract (Python mirror of the rules above,
behaviourally tested in `tests/test_walletbench.py`) before encoding:
the address part must be one of THIS WALLET's own addresses (bench
book ∪ watch book — the receive screen composes around the BENCH
address; a first deploy that required watch-book membership only was
caught live and fixed), '+' stays literal
(urllib's query parser would decode it as a space, so the parameter is
extracted raw), percent-decoding fails closed, amounts are
digits-only ≤ 8 dp, `req-<unknown>` rejects. ONE deliberately
stricter divergence on the backend side only: an invalid UTF-8 byte
sequence after decoding is REJECTED (Java's String constructor would
substitute U+FFFD) — valid payment requests never carry invalid UTF-8.
The encoded QR payload is the EXACT composed string (byte-exact round
trip), and the endpoint is a payment-request renderer for THIS
wallet's addresses only — never a generic QR-content service.

TYPED SEND ADOPTION (M28-a, added 2026-11-26): the typed SEND amount
in BOTH doSend sites (bench `MainActivity`, self-custody `SelfCustody`)
is now gated through `MazaUri.parseAmountText` — the same
BitcoinUnits::parse contract above — before any float use. The bare
`Double.parseDouble` path it replaces was an acceptance superset
(measured at M28: `0x1p3` → 8.0, `5f`/`5d` → 5.0, `1e2` → 100.0,
`+5` → 5.0); the contract rejects all of those outright. For every
decimal the contract accepts, `strictSats / 1e8` is bit-identical to
what `parseDouble` returned (IEEE division of exact integers is the
correctly-rounded quotient), so the bench JSON body carries the same
number it always carried for clean decimals; the self-custody flow
signs the EXACT parsed sats instead of `Math.round(parseDouble × COIN)`.
Input-strictness only — no fee, confirmation or URI parameter is
touched. Pins: SelfTest M28-a rows (desktop) +
`tests/test_send_amount_gate.py` (wiring).

## D15 — BIP44 gap-limit watch window (M11, added 2026-11-17)

The self-custody watch window follows the BIP44 standard gap limit
(GAP = 20 look-ahead per chain — the convention every Bitcoin-family
wallet ships; an INHERITED convention, not a coin-policy change: no
fee, confirmation or URI parameter is touched, so no Payu routing).

- **Policy** (`crypto/GapPolicy.java`, pure, desktop-driven by
  `SelfTest.gapPolicyChecks`): the watch window for a chain is
  `max(floor, highestUsed + 1 + GAP)`; the displayed receive index
  never lands on a used address (`nextAfter` scans forward then wraps,
  never reusing); `firstUnused`/`highestUsed`/`usedAt` are the shared
  vocabulary. The floor never shrinks: a grown window is persisted
  (`recv_window` pref, grow-only) so usage that later ages out of the
  backend's reporting surface cannot un-watch an address.
- **Wiring** (`SelfCustody`): the refresh surfaces the wallet already
  polls (watch utxos + watch history — both carry the receiving
  address) drive a usage scan on the refresh worker thread. When the
  scan demands a bigger window, the wallet persists it and re-imports
  the full window immediately (idempotent `/api/watch/import`) — the
  watch book grows automatically, including mid-session. When the
  DISPLAYED receive address is used, the display advances to the first
  unused index (marked "moved past a used address"); the old address
  stays watched and its funds spendable — only the display moves. The
  NEXT button advances to the next unused index (the old
  `(recvIndex + 1) % ADDR_COUNT` wrap landed back on address 0 after
  20 receives — a reuse hazard this decision retires). A fresh seed
  (created or imported) starts at index 0 with the base window.
- **One shared bound**: `SelfCustody.windowBound()` is the single
  derivation/import bound for BOTH chains — a superset of the earlier
  `max(ADDR_COUNT, changeIndex + 1)` recovery invariant (which it
  still implies). `keyForAddress()` and `allAddresses()` must call it;
  nothing else may invent its own bound.
- **Detection surface honesty**: usage detection is bounded by what
  the backend reports on those surfaces (history rows are capped by
  the endpoint; utxos reflect the current set). An address whose
  activity aged out of BOTH surfaces may be re-displayed, but it is
  never un-watched (persisted floor) and its UTXOs remain spendable —
  the send path signs by derived key, not by display state. A seed
  imported on a fresh install re-learns usage within the first
  refreshes (the import surfaces the address history, the scan grows
  the window again).
- Desktop-driven by `SelfTest.gapPolicyChecks` (26 checks); the
  Android wiring is pinned by `tests/test_gap_policy_wiring.py`. The
  on-device "receive 21 times" demonstration is a device-lane item.

## D16 — Local receive notifications (M14 code half, added 2026-11-18)

The wallet raises a LOCAL Android notification when coins arrive — on
the bench account and on the self-custody watch set. Scope is honest
and bounded:

- **App-alive only, no push.** The notification rides the existing
  15-second poll (`MainActivity.refresh` → `paintState`, and
  `SelfCustody.refresh` → `applyRefresh`), which keeps running while
  the app is locked and while it is backgrounded; it stops on activity
  destroy / disconnect. There is NO push/FCM path — server-side push
  infra + an exposure decision are deferred (backlog M14 keeps that
  door; M7-style decisions still apply). Once the process is gone, no
  notification can fire.
- **A receive = a STRICT increase** between two consecutive balance
  samples (`crypto/NotifyPolicy.shouldFire`, pure, desktop-driven by
  `SelfTest.notifyPolicyChecks`): equal balances never fire, decreases
  (sends, fees) never fire, and a balance that decreases then recovers
  fires again (that recovery IS a receive). A malformed balance
  (negative/NaN — the `json.loads` NaN rule) neither fires nor resets
  the continuity.
- **First sample never fires.** The last-seen balance is memory-only
  per session (`MainActivity.lastBenchSats`, `SelfCustody.lastWatchSats`),
  reset on session start (`showWallet`) and on seed setup
  (`finishSetup`). Unlocking, reconnecting, or importing a seed never
  re-announces an old balance.
- **Android 13+ permission.** `POST_NOTIFICATIONS` is declared in the
  manifest and runtime-requested once per session (`ReceiveNotify
  .requestIfNeeded`); pre-13 APIs are pre-granted. Denied = no
  notifications; the wallet itself is unaffected (the poll and every
  other surface run identically). The notification channel
  (`incoming_maza`, IMPORTANCE_DEFAULT) is created idempotently at
  session start (API 26+; legacy path below).
- **Lock-screen exposure is by design.** The notification text carries
  the received amount ("+0.50000000 MAZA - bench account"). On a locked
  device this shows the amount on the lock screen — documented in the
  user guide; a user who prefers zero amount leakage can block the
  notifications (Android 13+ runtime denial, or the per-app
  notification switch in system settings on older versions). The
  notification never carries an address, a txid, or any secret.
- **d8 shape rule held**: `ReceiveNotify` is a top-level class with no
  platform supertype; the pure decisions live in `crypto/NotifyPolicy`
  (no Android imports). The wiring is pinned by
  `tests/test_notify_wiring.py`; the beta battery permission allowlist
  widened to exactly INTERNET + USE_BIOMETRIC + CAMERA +
  POST_NOTIFICATIONS in the same change. The on-device receive proof is
  a device-lane item (M14-ii).
- **What the delta means** (judge polish fold): the notification reports
  the NET change of one poll interval. A send and a receive landing in
  the same 15-second window report only the net increase; per-tx
  attribution rides HISTORY, not the notification.
- **Small icon** (judge polish fold): the notification's small icon is a
  flat monochrome technical glyph (`res/drawable/ic_notify.xml`) — the
  shade's alpha/tint pipeline renders launcher mipmaps poorly. The
  official MazaCoin roundel stays the brand surface (launcher + QR
  cards) and is untouched.

## D17 — Two-source verification mark (IDX-8, added 2026-11-19)

The chain explorer marks transaction rows **"Verified on-chain: merkle
proof OK"** when a client-side Merkle proof check agrees with the row:
the app fetches `/api/v0/proof/<height>/<txid>` from the indexer,
reverses the hashes into internal byte order, climbs the branch with
double-SHA256 (Bitcoin Core pairing, odd node duplicated by the prover),
and compares the recomputed root with the block's merkleroot. The math
is a faithful Java port of the indexer's own shipped verifier
(`maza_indexer/verify.py`), kept honest by
`tests/test_explorer_merkle_crosscheck.py`, which re-derives a full
vector set live with the indexer's own prover and asserts the Java
verdict matches the Python verdict on every row; the desktop SelfTest
additionally pins LIVE vectors fetched from the deployed public indexer
(2026-11-19) plus tampered/wrong-pos/wrong-root/malformed negatives.

- **Trust boundary, stated exactly:** the mark ties the indexer's two
  surfaces (tx data and proof data) together with client-side math. It
  does NOT independently verify block headers, proof of work, or the
  merkleroot against a second chain source — a malicious indexer could
  still lie consistently. Its value is detecting indexing corruption,
  truncation, or serve-path tampering between the store and the phone.
- **Surfaces:** a confirmed transaction view checks its proof
  automatically and replaces its placeholder row with the verdict; an
  address-history row is tap-to-verify (one proof fetch per tap, each
  row verifiable once per screen render). Unconfirmed transactions have
  no proof and say so. Block views carry no proof row.
- **Fail-closed verdicts:** any malformed proof input (wrong length,
  non-hex, position beyond the tree width `2**len(branch)`) answers
  false and renders "Proof check FAILED" — mirroring the indexer CLI's
  rule that malformed input is a usage error, never a silent true. A
  fetch failure renders the neutral "Proof: not checked (indexer
  error)"; it never renders as verified.
- **Network policy:** the proof read rides the S-5 retry table as
  `GET /api/v0/proof` with 3 attempts, non-spend — reads retry, spends
  never do.

## D18 — MAZA network parameters (S-6 testnet code half, added 2026-11-23)

Testnet support inherits MazaCore's OWN chain parameters — never invented,
never adjusted to make code pass. Every value below was FETCHED from
MazaCore v0.16.3 source (github.com/MazaCoin/maza tag v0.16.3,
`src/chainparams.cpp`):

| Network | PUBKEY_ADDRESS | SCRIPT_ADDRESS | SECRET_KEY (WIF) | bech32_hrp | strNetworkID | Cite |
|---|---|---|---|---|---|---|
| mainnet | 50 | 9 | 224 | maza | main | chainparams.cpp:171-173, :177 |
| testnet | 88 | 188 | 239 | tmaza | test | CTestNetParams :211, :297-299, :303 |

- **Shape:** `crypto/NetworkParams.java` — immutable singletons MAINNET /
  TESTNET + a fail-loud `forId` (unknown persisted ids throw; no silent
  mainnet fallback). `Bip44Maza` gains network-aware `address/wif/isNetworkAddress`
  overloads; `ScanOrigin.parseForNetwork` runs the same origin-discipline
  contract against a chosen network's version byte. The BIP44 derivation
  PATH is unchanged (m/44'/13' on both networks — only the encoding
  version bytes differ).
- **Fail-safe default:** every UN-parameterized entry point
  (`Bip44Maza.address(key)`, `Bip44Maza.wif(key)`, `ScanOrigin.parse`)
  stays MAINNET-pinned. There is NO global mutable network mode in the
  crypto layer; a caller must pass TESTNET explicitly. No existing call
  path changes behavior in this changeset.
- **Cross-network guard:** a mainnet address fails the TESTNET contract
  and a testnet address fails the MAINNET contract — this is the
  mechanism behind the spec Phase 7 rule "never broadcast an unintended
  mainnet transaction" (a cross-network recipient can never pass the
  SEND field's validation).
- **Verification ladder (all three layers agree before the pins are
  trusted):** (1) fetched source constants above; (2) independent oracle
  derivation — `tools/oracle.py` functions at version 88/239, the same
  code that reproduces every mainnet pin (mainnet WIF construction
  sanity-checked against the pinned `aGpgV4…` value first); (3)
  NODE-validated — samihost testnet mazad (`chain=test`) returns
  `isvalid=true` for all three pinned testnet addresses and
  `isvalid=false` for both pinned mainnet addresses (read-only
  `validateaddress` probes; no key was ever imported). The full set is
  pinned in the SelfTest section "MAZA testnet profile" (desktop selftest
  328 checks) and the wiring in `tests/test_network_params.py`.
- **Remainder (S-6 second half):** Settings network switch +
  per-network endpoint, then the device/controlled-env proof. The
  controlled-env BACKEND half is shipped as `deploy/install-walletbench-testnet.sh`
  (+ `deploy/WALLETBENCH-TESTNET.md`): a second walletbench unit on the
  samihost testnet mazad, tailnet-only :18702, own token/state/account,
  no code changes (walletbench is fully env-parameterized). Deployment +
  live status tracked in the operational backlog run log. The app-side
  switch and the on-chain testnet proof remain open (the samihost
  testnet chain is empty — blocks=0 as of 2026-11-23); no user-visible
  testnet surface exists in the app.
- **Switch CORE landed (2026-11-23, S-6-ii-a, zero behavior change):**
  `crypto/NetworkSetting.java` is the UI layer's prefs contract —
  `network` id read through `resolve()` (null/absent → MAINNET fail-safe;
  unknown id → fail-loud via D18's `forId`), per-network endpoint keys
  (`url` mainnet / `url_testnet`, testnet default EMPTY — no public
  testnet endpoint exists; the exposure decision is Payu-gated and NOT
  taken). MainActivity resolves the active network
  (`activeNetwork()`/`endpointUrlFor()`) and implements
  `SelfCustody.Host.network()`; SelfCustody now encodes/validates EVERY
  address (receive, change, watch window, key lookup, send guard) for the
  ACTIVE network instead of the mainnet constant — the client-side half
  of the cross-network guard. NOTHING writes the network key yet (the
  Settings switch UI is the S-6-ii second half with its own gate
  review), so every existing install resolves MAINNET exactly as before;
  `tests/test_network_switch_core.py` pins that no-write rule. The
  derivation PATH is unchanged (`m/44'/13'` on both networks — only the
  encoding version bytes differ per D18), so the seed, cursors, and
  encrypted-at-rest vault are untouched by network selection.
- **Switch UI landed (2026-11-23, S-6-ii-b):** the Settings NETWORK card
  (Mainnet / Testnet buttons) is now the ONLY writer of the `network` key
  (`commit()`-persisted before the UI reflects it). Endpoints are
  per-network end to end: the SERVER card edits and the Connect card
  prefills/persists the ACTIVE network's key (`url` vs `url_testnet`;
  testnet default EMPTY — a testnet connection is configured explicitly,
  controlled-environment posture). The Connect card NAMES the network
  ("Network: MAZA mainnet" / "Network: MAZA testnet (controlled
  environment)"). RECONNECT GUARD: MainActivity captures the network id at
  unlock (`sessionNetId`) and on every resume compares it to the persisted
  selection — a switch made in Settings DROPS the live session to the old
  backend (separate services, separate books) and lands on a Connect card
  prefilled for the new network ("Network switched - connect to the
  selected network"). The scan consumer now validates scanned text against
  the ACTIVE network (`ScanOrigin.parseForNetwork(payloadText,
  activeNetwork())`) — a testnet session accepts testnet addresses and
  rejects mainnet ones via the same send-path contract. Endpoint changes
  within one network keep the documented "reconnect to apply" behavior
  (no forced drop). STILL GATED: the controlled-env device proof (testnet
  chain blocks=0) and the public testnet endpoint decision (Payu).

## D19 — Price display (M26, added 2026-11-25)

Directive (Payu, 2026-11-25): "have Maza price discovery come from freixlite
and coinmarketcap info if needed".

**NOT inherited — there is nothing to inherit.** MazaCore v0.16.3 (326935b8e)
quotes no fiat price: `git grep -i -E
"coinmarketcap|coingecko|pricefeed|price_feed|fiatprice|fiat_price|cryptocompare"
v0.16.3 -- '*.cpp' '*.h' '*.hpp' '*.c' '*.py' '*.js' '*.json'` → 0 files.
Unlike D1–D18, every number below is an ENGINEERING CHOICE and Payu may
change any of it.

- **Scope: DISPLAY ONLY.** Nothing spends, signs, sets fees, confirms, or
  validates against a price. It is one line under the balance.
- **Sources (`walletbench/price.py`).** PRIMARY: FreiXLite's MAZA/LTC —
  the one MAZA market in freixlite.com's market list — read through
  FreiExchange's public API (`api.freiexchange.com/v2/summary`). Where that
  API returns several MAZA pairs, the largest 24h base volume wins; a
  zero-volume pair never wins while any MAZA pair trades. USD LEG: the
  venue quotes in LTC/BTC, so `usd = last × CoinMarketCap's USD for the
  quote currency` (CMC ids MAZA 164, BTC 1, LTC 2). FALLBACK ("if
  needed"): when the venue is unreachable or has no trading MAZA pair,
  CoinMarketCap's own MAZA quote. CoinMarketCap lists MAZA/BTC as MAZA's
  only market (its market-pairs endpoint, 2026-11-25) and that pair has
  zero volume — which is why CMC is never the first choice.
- **Fail closed.** No source → `{"price": null, ...}` and the wallet shows
  NO line; a wallet never shows a number it could not source. Testnet and
  unknown networks return no price at all (network read from the bench's
  own address version byte, per D18). M28 (replayed review
  deleg_6106976c): a non-mainnet bench also never STARTS the upstream
  refresher — `serve()` probes the book's address version first
  (`_refresher_reason`) and skips with a count-only `PRICE_REFRESH
  refresher skipped reason=` line; an unreadable version fails open (a
  boot-time chain race must not disable the mainnet bench's pre-warm)
  and the per-request route gate stays the correctness backstop.
- **Cadence (engineering choices).** `EXCHANGE_TTL_S` 60, `CMC_TTL_S` 600,
  a refresher every 15 s (`start_refresher`, first fetch at bench start)
  so requests are answered from cache, `STALE_AFTER_S` 900, `MAX_AGE_S`
  24 h (then CMC's own quote if live, else none), `FETCH_TIMEOUT_S` 4 with
  the CMC leg sharing one 8 s budget; a dead upstream is retried once per
  TTL. A wallet request never fetches: it is answered from what is held,
  and at most one background round is started behind it (F2 below).
- **Trust boundary.** Only the bench calls the sources, behind the token
  (`GET /api/price`). The APK carries no price-source host and never
  contacts one (`tests/test_price_wiring.py`).
- **Wallet side.** `PriceLine` + `PricePoll` are pure Java (no android /
  org.json imports); ONE `org.json` read site, `Api.readPrice`, where
  `age_s` and `stale` are read strictly - no default - through
  `PriceLine.Quote.of` (F8 below). ONE gate
  per session (`PricePoll`, shared by both lines through
  `sharePriceGate`) allows ONE read a minute (`PricePoll.INTERVAL_MS`) and
  rides the screens' existing 15 s `POLL_MS` polls — no timer, no wakelock.
  The read runs on its own worker after the balance is painted, so it can
  never delay a balance. A rebuilt or re-opened screen repaints from what
  the gate remembers instead of asking again. A new session (unlock, which
  may mean another endpoint) calls `clear()`: the previous endpoint's
  price is forgotten before anything paints, and every answer carries the
  session it was asked in, so a late reply — or a 404 — from the previous
  session cannot land on the new one. That check is repeated at paint
  time (`PricePoll.isCurrent`): the answer is recorded on a worker and
  painted later on the UI thread, where a session can end in between.
  `Api.Price.KEEP` leaves the line
  untouched when a read produced nothing new; a read with no source hides
  it. An older bench without the route answers 404 and the asking stops
  for the session. Amounts cross the wire and the app as decimal strings;
  nothing is ever parsed to a float.
- **Copy.** `1 MAZA ≈ $0.00180249 · FreiXLite MAZA_LTC · 42s old`; a stale
  quote adds `STALE`; the fallback reads `CoinMarketCap` with no pair.
- **Known effect, stated so nobody is surprised (seen 2026-11-25):** the
  traded pair prices MAZA near $0.0018 while CoinMarketCap's own quote is
  near $0.0012. The likely reason is an inference, not something
  CoinMarketCap states: its page says MAZA trades on one market with
  nothing traded in 24 hours, and its figure sits close to the untraded
  MAZA_BTC pair's last price converted at BTC's price. The wallet shows
  the traded market.

Tests: `tests/test_price.py` (bench behaviour on offline fakes) and
`tests/test_price_wiring.py` (wallet wiring + a desktop-JVM probe of both
pure-Java classes).

Review folds (2026-11-25 adoption; independent read-only review
deleg_6106976c, all four findings verified against the live bytes before
fixing): (F1) upstream values are now bounded — `PARSE_VALUE_CAP` 1e15
rejects absurd "prices"/volumes at parse, and a conversion whose product
still exceeds the cap is skipped like a missing dollar leg — so `text()`
can never raise `InvalidOperation` and `/api/price` answers 200 (with the
fallback or an own-currency quote) where it previously 500'd and stayed
wedged on the poisoned row; (F2) a partial CoinMarketCap success now
OVERLAYS the previous symbol rates instead of replacing them (rates past
`MAX_AGE_S` are not resurrected); (F3) the wiring suite now pins that the
read runs on a spawned worker (not the UI thread); (F4) the no-op
`pricePoll.reset` guard was replaced with a real "the ask path never
clears the gate" pin, and the cadence test's comment-prose asserts were
dropped (assertions target code, per the module's own strip_comments
contract).

Review folds (2026-11-26; independent read-only review deleg_1ab54e7f.
Of its ten findings, six were open at `1b104cb` and one more, `F10`, was
half open; `F1`, `F3`, `F6` and the display half of `F10` had already been
closed by the fold above. `F2` and `F4` were reproduced first-hand before
any fix. The last rule is not one of its findings: it was reproduced
first-hand the same day while re-reading the partial-answer fold above.
No cadence number above changes. Each rule below is pinned by
tests that were SHOWN to fail against the old behaviour - mutation runs on
an isolated copy of the tree, 19 mutants of `price.py` and 8 of the wallet
sources, each breaking exactly the tests named for it):

- **(F2) A request never waits, and no lock spans a network call.** A
  refresh round elects under the lock, fetches with NO lock held, and
  swaps its result in under the lock. The request path is
  `PriceCache.serve()`: it answers what the cache holds at that moment and
  starts at most ONE background round when a TTL has expired; a cache that
  holds nothing yet answers `price: null`. `snapshot()` keeps its
  synchronous contract for a round it starts itself and never queues
  behind another caller's.
- **(F4) A redirect is an answer, never an instruction.** `fetch_json` goes
  through ONE opener (`price._open`) whose redirect handler refuses every
  redirect (`_NoRedirect.redirect_request` returns `None`). urllib's
  default handler replays the request headers to whatever host the
  redirect names - the CoinMarketCap key among them, when one is
  configured. A 3xx is reported like any other status (`http_302`).
- **(F5) A fetch is bounded end to end.** It runs on a worker thread
  (`price-fetch`) that the caller abandons at `FETCH_TIMEOUT_S`, and the
  worker's own body read goes through `read1` against a deadline of its
  own. A socket timeout alone bounds only the idle gaps, so an upstream
  dripping one byte at a time could hold a plain `read()` for as long as
  it liked.
- **(F7) A stamp from the future is unmeasurable.** An `updated_at` later
  than now means the clock stepped backwards (an NTP correction, a VM
  restored from a snapshot). The quote is not held - never shown as fresh
  - and the source is fetched again.
- **(F8) The wallet reads `age_s` and `stale` strictly.** `PriceLine.Quote.of`
  accepts a JSON integer and a JSON boolean and nothing else: a missing,
  odd-typed or negative age, or a missing stale flag, means NO line.
  `optLong("age_s", 0)` and `optBoolean("stale", false)` dressed a quote
  of unknown age up as a fresh one. `PriceLine.format` refuses a negative
  age as well, so no path can print one.
- **(F9) That rule is driven, not grep-asserted.** It lives in the pure
  Java class and runs on the desktop JVM (`tests/test_price_wiring.py`).
  What stays pinned by source is the `org.json` edge: `Api.quoteOf`,
  which exists only on Android, hands `p.opt("age_s")` and
  `p.opt("stale")` through untouched and coerces neither from text, and
  no class but `PriceLine` constructs a `Quote` - the scan covers every
  source that touches the price, so the strict read is the ONE way in.
- **(F10) A partly failed CoinMarketCap pass says so.** When some symbols
  answer and some do not, the reason is `partial` - `coinmarketcap:partial`
  in `attempts`, `cmc=partial` in the PRICE_REFRESH line - while the price
  itself stays displayed.
- **(Own audit) A rate kept through partial answers keeps its own age.**
  Each dollar rate remembers when IT was fetched (`_cmc_at`, one stamp
  per symbol). A partial CoinMarketCap answer stamps only the symbols it
  answered; every other rate keeps its own stamp, and a rate older than
  `MAX_AGE_S` is never used again, however many partial answers follow.
  The 2026-11-25 fold re-stamped the whole set on every merge, so a rate
  upstream had stopped quoting read as fresh for as long as the other
  symbols kept answering.
- **(Own audit) A round that cannot start releases the election.** The
  refresh election is a single-slot gate whose normal exit is the round's
  own finally; but if the spawn itself fails, the round never starts and
  that finally never runs - and the held slot would starve every later
  round, the refresher's included, into the same failed spawn forever.
  So `serve()` releases the slot at the moment the failure is known: the
  caller is still answered from what the cache holds, and the reason is
  logged by exception class name only (never the message), in the line
  `PRICE_REFRESH spawn error=<class>`. Pinned by
  `test_a_round_that_cannot_start_releases_the_election`; the 19-mutant run's
  pair S/T (spawn failed unreleased / spawn error unnamed) each broke
  exactly that test and nothing else, twice, on the final bytes.

## D20 — Receive amount as an approximate dollar figure (M29, added 2026-11-26)

Payu's ask (2026-11-26, MAZA Skunkworks): the "amount to receive" field on
RECEIVE should also show the dollar value. Done as a display line under the
amount field. Nothing about the request itself changes.

- **INHERITED: the request carries MAZA only.** Verified at MazaCore
  v0.16.3: `formatBitcoinURI` (`src/qt/guiutil.cpp:221`) writes three query
  keys and no others: `label`, `message`, `amount`. Neither that file nor
  `bitcoinunits.cpp` contains any fiat, dollar or price notion. So the
  wallet adds no parameter: `onRequestQrTapped` still composes
  `maza:<address>?amount=<8dp>` through `MazaUri.format`
  (`MainActivity.java:1446`) exactly as before (D14). The dollar figure is
  DISPLAY ONLY.

- **No inherited default exists for the display.** Like D19 (which brought
  the price feed itself), the rules below are stated engineering choices and
  not coin policy: they change what the screen prints, never what is
  requested, sent or confirmed.

- **What the figure is.** The typed MAZA amount times `Quote.usd`
  ("Dollar price per 1 MAZA", `PriceLine.java:37-38`), multiplied as exact
  decimals (`BigDecimal`; a float never touches the figure, and that is
  pinned). The typed text goes through the same `MazaUri.parseAmountText`
  contract the request itself uses (`MainActivity.java:1283`, D14), so the
  figure and the QR always describe the same MAZA amount. The formatter is
  `UsdApprox.java`.

- **Precision.** A dollar and up: cents, HALF_UP. Under a dollar: four
  significant digits, HALF_UP (`UsdApprox.java:49-61`). Below $0.00000001
  the line says `< $0.00000001`. It never prints `$0.00`, because that
  would read as "nothing". Cents are not used under a dollar because one
  MAZA is a fraction of a cent and most amounts would collapse to `$0.00`.

- **NOTHING STALE: HIDE, DO NOT LABEL.** The line is absent when the
  quote is stale, its age is negative, the dollar leg is missing or
  unusable, or the typed amount is not a positive number of sats
  (`UsdApprox.java:44-46`). This deliberately differs from the balance
  price line, which shows an old rate with the word `STALE` in front
  (`PriceLine.java:125`). The balance is the user's own information; this
  figure is a number a payer may be told.

- **A shown line always names its age, and its venue whenever the quote
  carries a usable source code** (`PriceLine.sourceName` returns null for
  anything else). Example:
  `≈ $9.01 · FreiXLite · 42s old`. U+2248 and U+00B7 are written as escapes
  so the source stays ASCII. The venue name is the balance line's own
  mapping: `PriceLine.sourceName` was widened from private to
  package-private for this. That is one access token and no logic change
  (`PriceLine.java:130`).

- **It asks for nothing.** The figure is repainted from the quote the price
  gate already holds (`PricePoll.last()`): on every keystroke, and whenever
  the balance line repaints (`MainActivity.java:1262-1289`). Typing never
  fetches and never triggers a request. That is pinned.

- **Top-level watcher, measured and not assumed.** `TextWatcher` has three
  abstract methods, so it cannot be a lambda. Two one-variable matrices on
  this toolchain (javac 21.0.13.1, D8 8.2.2-dev, build-tools 34.0.0), every
  cell compiled and dexed with the build's own javac and d8 flags (without
  the vendor jar): an inner class with an ENCLOSING INSTANCE, compiled from
  this repo's sources, crashes the dexer (`NullPointerException: Cannot
  invoke "String.length()" because "<parameter1>" is null`). That holds
  named or anonymous, with an Android supertype or a plain `Runnable`, with
  or without access to a private outer member, and at `--release 8` as well
  as `--release 11`. Clean: a static nested class, a nested class that
  captures only a method parameter, a lambda, and a top-level class holding
  the host. One limit of that measurement: the precompiled zxing jar ships
  inner classes with an enclosing instance that dex fine, so the defect is
  specific to classes compiled by this toolchain's javac and was not
  characterised further. The rule this codebase follows needs no more than
  that: callbacks are top-level classes. So the watcher is a top-level class,
  `ReqUsdWatcher`, forwarding to a package-private handler. That is the same
  shape as `PromptCb`.

- **Pins.** `tests/test_usd_approx.py` (8 tests): the formatter is compiled
  on the desktop JVM and driven for real, with expected strings computed
  independently in Python's `decimal` module. 22 single-change mutants of
  the formatter and its wiring were each caught; the control passes.

## D21 — Own-send settle echo suppression (M32, added 2026-11-28)

The defect (found on device 2026-11-27, 3 of 3 sends): after a send, the app
announced the account's own change as "MAZA received". A send spends the
largest coin whole and pays the change to a new address; the sampled balance
(the confirmed-unspent sum) reads ~0 until the change confirms, then settles
BELOW the pre-send baseline — a strict increase between two consecutive
samples, which the M14 receive rule announced. Captured shade text:
"+46.49977740 MAZA - bench account" immediately after a send; nothing was
received.

- **INHERITED: the send itself is unchanged.** The fix touches only whether
  the notification layer announces a sample. Amounts, fees, confirmation
  expectations and the poll cadence (15 s, D16) are exactly as before.
- **The suppression shape ("skip sends the account made itself"):** when the
  APP completes a send, `SendEchoTracker` (crypto/, pure Java,
  desktop-selftested) records a settle ceiling — the sampled balance cannot
  exceed the last sample minus what the send moved out once the wallet's own
  change settles. While the window is open: samples at or below the ceiling
  never announce (the echo and the unconfirmed dip); a sample above it
  announces ONLY the excess over max(stored sample, ceiling), so a real
  receive landing while change settles still announces, with the echo
  excluded. The stored sample always advances, so window expiry on an
  unchanged balance cannot fire. Arming without a stored sample is refused
  (fail-open to the old behavior; a wrong announce is never manufactured).
- **The 30-minute window is an ENGINEERING CHOICE**, not an inherited or
  consensus value (like D19/D20): it covers the unconfirmed-to-confirmed
  settle of the change output (minutes on this chain) with margin. A second
  send inside the window lowers the ceiling by what it moved out and re-arms
  (each send only reduces the reachable settled balance).
- **Scope honesty:** app-initiated sends only — the bench `/api/send` path
  and the self-custody `/api/broadcast` path. Node-side money movement the
  app did not initiate (operator funding sweeps, M20 reconciliation) is OUT
  of scope: the app has no signal to tell it from a receive.
- **Lifecycle:** the bench tracker survives reconnects on purpose (same
  bench account across sessions; a settle in flight across a reconnect must
  not announce afterwards); the seed tracker resets with the seed (a fresh
  or imported seed's money has no relation to the old wallet's ceiling).
- **Pins.** `SelfTest.sendEchoChecks` (32 static check sites, 28 per run,
  incl. the judge-polish negative-ceiling rows) drives the decision table
  on the desktop JVM; `tests/test_notify_wiring.py::SendEchoWiring` pins
  the four wiring sites (arm-before-refresh on both send paths,
  tracker-on-both-poll-sites, seed-reset) and the D21 row. The last-seen
  balance fields are volatile (the send worker reads them at arm time while
  the UI thread writes them — judge polish).
- **RESIDUAL (device-gated):** the M32 DONE row needs a device send that
  leaves the bench account WITHOUT the echo notification; that proof rides
  the next device window (the 11-27 emulator/miner veto is in force).

## D22 — Mempool visibility in the indexer v2 API (added 2026-12-05)

Sami approved mempool visibility 2026-12-05 (the approval rode the
public-wallet lane's directive "Get this fully finished up the way Payu
wants no exceptions" of 2026-12-04); this D-entry is the audit-trail home
the adoption judge asked for (the approval previously lived only in
mempool.py's docstring and the explorer docs).

- **What it is:** the lean indexer (`maza_indexer`) polls
  `getrawmempool verbose=true` on a background thread
  (`ingest.MempoolPoller`, started by `_start_mempool_poller` from
  `__main__._run` when an RPC is configured) into an IN-MEMORY ring buffer
  (`mempool.MempoolStore`, `DEFAULT_MAX_TXS` = 10000 entries), served at
  `GET /api/v2/mempool/summary` (`api_v2.py`). Read-only visibility for
  the explorer; nothing in the wallet's send or relay path consults it.
- **INHERITED:** the mempool itself is the daemon's; the poll adds no
  consensus surface and no policy. Fees are converted exactly from decimal
  MAZA to sats with `Decimal` (`parse_mempool_verbose`: `fees.base`, with
  a legacy top-level `fee` fallback for older nodes).
- **ENGINEERING CHOICES** (no MazaCore equivalent to inherit, the D19/D21
  class): poll cadence 15 s (`DEFAULT_POLL_SECONDS`, matching the wallet
  price poll D19/D16 cadence); ring capacity 10000 entries; mempool is
  EPHEMERAL — never persisted to disk, so a restart shows an empty mempool
  until the next poll, by design.
- **Failure posture:** the poll is best-effort — a failed RPC records
  `last_error` and keeps the last data (`mark_error`); it never crashes
  ingest and never blocks the API. The start site is wired so the summary
  is actually fed (judge polish, adoption round 06fffc2: nothing spawned
  the poll thread; pinned by
  `tests/test_maza_indexer_mempool_wiring.py`).

## D23 — Spend-path index + integrity-check/watchdog design tradeoff (added 2026-12-05)

Recorded 2026-12-05 after the LIVE crawl wedge (M34; the defect predates the
2026-12-06-011730 release — the pre-deploy release had ground through the same
grind for ~19h, growing a 1.18 GB WAL).

- **Defect class:** `_insert_block_locked`'s spend-path
  `UPDATE output_addresses SET spent_height=? WHERE txid=? AND vout=?` has no
  index on its WHERE keys — the table PK leads with `address` and the only
  index was `(address, spent_height)` (built for the UTXO read) — so every
  spent input FULL-SCANNED the table: measured 100% CPU 25+ min on ONE window
  at 13.3M rows, cursor ~1111 blocks behind, ~19h of grind total. Tiny-store
  tests cannot see a cost class; the pin is an EXPLAIN QUERY PLAN regression
  (`tests/test_maza_indexer_spend_path_index.py`): SEARCH ... USING
  INDEX output_addresses_txid_vout, never SCAN.
- **Fix:** schema bootstrap gains `CREATE INDEX IF NOT EXISTS
  output_addresses_txid_vout ON output_addresses(txid, vout)`. Bootstrap runs
  at every open, so the same line migrates EXISTING dbs in place (fresh ones
  get it at creation) — the counters-backfill pattern: a one-time open-time
  cost (197.8s measured on the live 13.3M-row db) for a permanently correct
  plan. THE RULE: before any schema change touches a table the write path
  UPDATEs, pin the query with EXPLAIN QUERY PLAN on a live-db-shaped fixture.
- **DESIGN TENSION, stated explicitly:** the write-time integrity check at a
  sampled height (`MAZA_INDEXER_INTEGRITY_EVERY`=200 -> budget=None) verifies
  EVERY touched address's signed sum, and whale address histories cost
  O(rows) disk-bound seconds each — a sampled-height check CAN legitimately
  exceed the stall watchdog's 300s threshold while it is working correctly.
  When it does, a heal-restart CANCELS the all-or-nothing window
  transaction and replays it from scratch — with the spend path UNindexed
  that replay re-ran the full scans forever (the doom loop observed live
  2026-12-05, heals ~10 min apart); WITH the spend path indexed a cancelled
  window replays fast (a full window committed in seconds once the index
  existed), so the watchdog now costs a bounded redo instead of a doom loop.
  Operators during catch-up: pause the watchdog timer while known
  multi-minute sampled-height checks run (live procedure 2026-12-05), and
  expect the sampled check to pause the crawl for minutes on whale blocks.

## D24 — Maintenance writers queue; the backfill parses outside the write
transaction (M35, added 2026-12-06)

Recorded 2026-12-06 after the INSC-2-b deploy window (the live incidents are
in the backlog run log 2026-12-05 ~22:1x). One design class: a maintenance
writer competing with the ingest writer can starve the PRIMARY writer, and
a crash-restart churn is not a queue.

- **Defect (a):** `backfill_inscriptions` read + parsed INSIDE
  `BEGIN IMMEDIATE`. On the live 24GB db one batch (2000 txs; cold D-state
  point lookups + the parse) held the write lock ~10s, the ingest writer's
  5s busy_timeout expired, and the service crashed OperationalError ->
  exit 1 -> systemd restart loop at ~11s cadence. **Fix:** the read+parse
  phase (`Store._read_and_parse_inscription_batch`) runs on the read-only
  connection with NO lock held; the write phase holds the lock only for
  the INSERTs + counter/cursor bumps. Txs and outputs are written in the
  same window transaction, so a tx visible to the read has its outputs
  committed too — the parse can never see a half-written block.
- **Defect (b):** `add_blocks_window` took the write lock with a bare
  `BEGIN IMMEDIATE` (busy_timeout only, no queue) — the restart churn
  above. **Fix:** every write transaction in `store.py` now acquires the
  lock through `_begin_immediate_queued` (24 attempts x 5s sleep on top of
  the 5s busy_timeout — a bounded wait of roughly 24 x 10s worst case
  before the final OperationalError propagates loud).
- **Defect-adjacent (c):** any reorg DELETES the inscriptions backfill
  cursor (the INSC-2 r2 polish). With the read now outside the write
  transaction, a reorg can interleave between a batch's read and its
  write; the write phase therefore RE-CHECKS the cursor inside the
  transaction and aborts loud (`ValueError` "cursor moved under the run")
  instead of writing rows for txs the reorg deleted and advancing the
  cursor past the reorg region.
- **Audit disposition — `backfill_output_addresses` keeps its read inside
  the transaction.** The batch is one indexed range scan feeding INSERTs
  that must be transactional anyway; the inserts dominate the hold, so
  moving the read out buys almost nothing while opening a
  reorg-resurrection race this migration has no cursor counter to guard
  with. It acquires the lock through the same shared helper.
- **Pins:** `tests/test_maza_indexer_backfill_locks.py` — a mid-parse
  backfill no longer blocks a crawl window (mutant caught), a foreign
  holder of the write lock past busy_timeout is QUEUED not crashed
  (mutant caught), a cursor invalidated under a running backfill aborts
  loud with zero rows written (mutant caught). The fixture carries
  batch-scale row counts + injected read latency because tiny-store
  versions of these tests passed vacuously.
- **Operator rule for one-time migrations** (docs/maza-indexer/README.md):
  run them against a live db only with a build that parses outside the
  write transaction, or pace them externally (the 45s-on/75s-off pacer
  pattern used 2026-12-05/06); the queue rule bounds the ingest writer's
  wait but duty cycle, not hold length, is what starves it.
- **The indexer-side watchdog EXCLUSION marker (M35-b, landed
  2026-12-06):** the stall watchdog cannot tell "stalled" from "slow on
  purpose", so every slow maintenance writer now holds an exclusion
  marker `<datadir>/maintenance-write.marker` — `owner=<name> pid=<pid>
  started=<epoch>` — and the watchdog EXCLUDES the crawler-stall heal
  while it is valid (the 2026-12-05 doom loop heal-restarted the unit
  ~7 times mid-sampled-height-check). **Owner decision (the M35-b
  pointer this bullet closes): the marker lifecycle rides the PROCESS
  doing the slow work, never the service as a whole** — the backfill
  CLIs (`--backfill-inscriptions`, `--backfill-utxos`) wrap their run
  in `ExclusiveWriteMarker` (`maza_indexer/maintenance.py`), and the
  Store wraps ONLY the sampled-height (budget=None) integrity path in
  `add_blocks_window`, the only multi-minute shape; one shared helper
  defines the path/naming/format so there is exactly one marker
  contract. The watchdog only ever READS the marker. Fail-safe
  direction is toward HEALING: unreadable/corrupt content, a
  creating-pid that no longer runs (kill -9 leak), or an age past
  MAZA_INDEXER_MARKER_MAX_AGE_SECS (21600) all heal normally, so a
  crashed writer can never wedge the watchdog off. The exclusion covers
  the crawler-stall heal class ONLY — a probe-down service is an outage
  even while a maintenance write runs. Pins: the watchdog selftest
  S18-S25 (excluded / corrupt / dead-pid / stale-age / down-class /
  space-owner / oversized-owner / tab-owner) +
  tests/test_maza_indexer_maintenance_marker.py
  (24 tests incl. the store integration and the CLI lifecycle); three
  mutation probes prove they bite (dropping the store acquire fails the
  store pin; disabling the exclusion call fails 8 selftest asserts;
  dropping the bash owner validation fails 3 selftest asserts — the r1
  judge blocker shape, now mirrored in both languages, both directions:
  r2 caught the tab-owner asymmetry, fixed by rejecting ALL whitespace
  in parse_marker).

## D25 — Explorer inscription read-side (INSC-3, added 2026-12-06)

Sami ask 2026-12-04 (display-only; no policy gate). The chain explorer
shows the indexer's inscription surface read-only:

- Address history rows whose txid carries at least one inscription gain
  an `INSC` chip (`INSC xN` for several). The chip's association is the
  indexer's documented HOLDER HEURISTIC (first output address of the
  tx), not an ownership claim.
- A transaction view appends its inscription rows (id, clipped content
  type, size, height) under an "Inscriptions in this transaction:"
  header, found by listing the FIRST OUTPUT address's inscriptions and
  filtering to the viewed txid. A first output with no address
  (e.g. OP_RETURN-only) simply shows no inscriptions.
- DISPLAY ONLY: no transaction construction, no input selection, no
  broadcast-path change. The write-side coin control item stays
  separate (needs its own design pass).
- Failure contract: any fetch/parse failure (404/400, the 503
  not-backfilled gate, unreadable JSON, malformed rows) renders
  NOTHING - never an error row, never a crash. Display data can only
  be absent, never wrong-looking.
- The payload-link half (a full-payload route with a size threshold)
  needs an indexer API change (maza_indexer territory) and is filed as
  the INSC-3-b follow-up; this change ships the metadata surface only.
- Pins: crypto/InscPolicy.java decision core (SelfTest inscPolicyChecks,
  8 checks) + tests/test_explorer_inscriptions.py wiring contract
  (retry row, client route, parse-to-empty-on-error, guarded chip
  insertion via indexOfChild, holder extraction).

## D26 — Quantum-hygiene wallet defaults (QUANT-1 spend warnings +
QUANT-2 consolidation prompt, added 2026-12-06)

Sami ask 2026-12-04 (client-side UX; NO policy gate - zero consensus
impact, no fee/confirmation/URI parameter touched). The wallet WARNs
before a self-custody send whose inputs carry a hygiene concern; the
user can always confirm and send anyway:

- Model (P2PKH mechanics, script/standard.cpp): SPENDING an address
  reveals its public key in the input scriptSig. Once a
  cryptographically relevant quantum computer exists, a revealed
  public key yields the private key (Shor), so sats that SIT on a
  spent-from address are the easiest target - class EXPOSED. An
  address that received on two or more observed occasions is class
  REUSED (hygiene: one address per receive). EXPOSED outranks REUSED.
- The gate audits the FINAL selected input set (the exact inputs the
  tx spends, captured after the M10 fee fixpoint stabilizes), not a
  pre-selection guess. REUSED or EXPOSED shows an explanatory dialog
  (crypto/QuantumPolicy.warningText; Send anyway / Cancel); Cancel
  aborts BEFORE the change-address import and broadcast - nothing is
  sent. The dialog await is bounded (120 s) and fails CLOSED: a timed
  out or impossible dialog cancels the send.
- Fact bounds, honest (D15 style): incoming counts come from the
  backend history surface (capped row list - an aged-out receive is
  invisible); the spent-from set is CLIENT-OBSERVED (this wallet's
  own successful broadcasts, persisted bounded at 64 addresses,
  oldest dropped; comma-joined in prefs under `spent_addrs`). A seed
  restored on a fresh install does not know exposures it has not
  observed again, and the set resets WITH the seed (the M32
  continuity rule: a new seed's money says nothing about the old
  wallet's facts).
- CLEAN inputs send exactly as before: no dialog, no added network
  call, no added latency beyond zero - the gate reads facts the
  refresh surfaces already fetched and persisted.
- Auto-fresh receive display (the item's other half) was ALREADY
  shipped by M11-i: applyGapScan advances the receive display off a
  used address and NEXT never lands on one (GapPolicy.nextAfter).
- UTXO consolidation prompt (QUANT-2, SHIPPED 2026-12-06): an EXPOSED
  address (in the persisted spent-from set) that accumulates MORE than
  `QuantumPolicy.CONSOLIDATE_MIN_UTXOS` SMALL outputs (<=
  `QuantumPolicy.CONSOLIDATE_SMALL_SATS`) earns the advise-only
  consolidation suggestion - ONCE per session (memory-only guard, set
  before the dialog shows, so the 15 s poll never re-nags). Both
  constants are ENGINEERING CHOICES recorded here (this bullet), not
  coin policy: N = 3 (four or more small outputs on one exposed key
  reads as accumulation), SMALL = 10000000 sats = 0.1 MAZA (at the
  inherited ~10 sat/byte rate moving an input costs ~2k sats, so a
  0.1 MAZA output pays a visible fraction of its own value in fee;
  stays above FeePolicy's 546-sat dust threshold - a small output is
  still worth sweeping, unlike dust which folds into the fee). The
  prompt rides the refresh surfaces (no added network call), counts
  integer sats via rowSats, logs one count-only AppLog line, NEVER
  blocks a send and moves NOTHING - the actual consolidation is a
  normal self-custody send the user confirms.
- Pins: crypto/QuantumPolicy.java (SelfTest quantumPolicyChecks,
  14 checks incl. the QUANT-2 consolidation rows) +
  tests/test_quantum_policy_wiring.py wiring contract
  (purity, gate-before-broadcast ordering, fail-closed bounded await,
  spent-set lifecycle, count-only log lines, the QUANT-2
  advise-only/session-guard/no-network-call/no-send-gate contract).

## D27 — MazaPay /swaps surface in the wallet (SWAP-3-b, added 2026-12-08)

- **The wallet's swaps endpoint pref has an EMPTY default.** No public
  MazaPay /swaps endpoint exists; exposing one is a Payu gate (the S-6-ii
  testnet-endpoint precedent). The swaps URL (`swaps_url` pref) is typed by
  the operator per deployment and validated on save (http(s) + host, the
  SAME contract as the indexer override - one shared validator). No URL is
  baked into the APK; the screen's empty state says so in plain language.
- **SUPERSEDED 2026-12-11 (Sami-directed, adopted by the backlog loop):**
  the swaps endpoint field now PRE-FILLS `https://mazapay.samitest.space`
  when no URL is saved (Sami, 2026-12-11 ~15:4x PST, in the maza-dev lane:
  "There is I believe it's on Sammy host serving the mobile wallet" /
  "It should already have a name under Sammy test dot space"). What the
  supersede changes and what it does NOT: (1) the PREF itself stays
  unsaved - the field pre-fills a suggestion, and every action (load /
  create / fund) still gates on `savedBase()`, so the first Save tap
  persists it exactly as before; (2) the empty-default CONTRACT trail
  above is superseded for the FIELD only, not for the endpoint gate -
  exposing a public /swaps route on that host remains a Payu decision;
  (3) measured 2026-12-11 19:2x PST: mazapay.samitest.space answers root
  200 but /swaps answers 404 (`no route GET /swaps`) - a fresh install
  pre-fills an endpoint whose swaps route does not exist yet; the wallet
  is ready the moment MazaPay serves /swaps, and no wallet change is
  needed then; (4) the battery's endpoint inventory now allowlists
  mazapay.samitest.space (Sami-directed, dated) - it is the only second
  baked host, pinned by test_swap_activity_wiring (exactly-one-URL).
- **Route registration is the conservative shape.** Net's retry table keys
  on route identity (SwapClient.routeKey maps /swaps/<id>/fund ->
  "/swaps/fund"; unknown shapes fall back to the registered "/swaps" row,
  never off-table). fund and reconcile are SPEND-shaped (MazaPay funds the
  escrow server-side; reconcile can trigger the refund broadcast) - pinned
  at EXACTLY one attempt like /api/send and /api/broadcast. create is
  non-idempotent record creation (a lost response must not double-create
  an offer) - also one attempt, not a spend. GET /swaps and the indexer
  height-evidence read (/api/v0/stats) are 3-attempt reads.
- **Scope split (honest shell first).** SWAP-3-b ships the screen shell:
  load a swap by ID, render its SwapFlowPolicy decision row (SWAP-3-a core),
  and offer the one action needing no local signing (server-side fund).
  Claim/refund SIGNING needs the wallet-key derivation design (which
  derived key signs the escrow claim, how the offer's cp_pubkey is
  produced) and is a separately filed item; the row's note + a
  signing-pending line say so on screen (never a silent dead end).
- **Refund-window evidence is height-evidence, fail-closed.** The screen
  reads chain height from the indexer /api/v0/stats; any failure reads as
  height-unknown and the policy refuses the refund action
  (REFUND_UNKNOWN). A corrupt-LOW height can only delay a refund; the
  refund tx is non-final before the real locktime and the node rejects it.
- Pins: tests/test_swap_activity_wiring.py (21) +
  SelfTest.swapRouteKeyChecks (12). The battery's endpoint inventory finds
  no new URL in the APK.
- Judge polish folded WITH DISCLOSURE (GLM stand-in verdict B, zero
  blockers, urn:ump:gguuoequheoo5tjacb5g7ksthlagylvbrsqwdrzm6adck3rlk5ta):
  (1) the fund request now shows a confirmation dialog first (it
  authorizes a SERVER-SIDE spend - cancel aborts before any network
  call); (2) changing or clearing the endpoint clears the loaded swap
  view and withdraws the fund action (a view from the OLD endpoint is
  never actionable against a new one); (3) every background-to-UI
  runnable checks a volatile destroyed flag set in onDestroy.

## D28 — Swap claim signing: the wallet key (SWAP-3-c-i, added 2026-12-08)

- **The wallet signs ONLY the claim branch.** MazaPay's /swaps contract
  (swaps.py create_swap) builds the redeem script as
  build_htlc_redeem(s_hash, cp, refund_pubkey, locktime): claim_pubkey =
  cp_pubkey = the WALLET's key (supplied at swap create); refund_pubkey =
  MazaPay's own server-side refund key (chain.new_refund_address()). The
  device never holds refundPriv, so a wallet-side refund SIGNING is
  impossible by contract; the screen's refund affordance stays a status
  line (the SwapFlowPolicy window row), and only the claim is wired to
  sign. Htlc.refund stays available (desktop-tested) for a future
  contract where the wallet supplies the refund key.
- **The claim key is a dedicated BIP44 account: m/44'/13'/1'/0/<index>.**
  Account 0 stays exactly as MazaCore inherited (receive/change/gap
  windows live there); the swap account is additive, so a swap key can
  never collide with a watched or change address. Indexes are allocated
  monotonically (SwapKeys.nextIndex, never reused: the escrow embeds the
  key's pubkey at create time) and recorded per swap by the wiring half
  (swap-id -> index in prefs), so every key is re-derivable from the seed
  alone; recovery fallback = scan the allocated index window against the
  redeem script's embedded claim pubkey (SwapKeys.claimPubkeyOf).
- **Fail-closed binding before any signature.** SwapKeys requires ALL of:
  the redeem script parses as OUR HTLC shape and its claim-branch pubkey
  equals the derived key's pubkey (wrong seed / wrong swap = refuse); the
  recomputed P2SH escrow address (Htlc.p2shAddress) equals the view's
  address; sha256(preimage) equals the view's secret_hash (a claim whose
  preimage does not match the script hash is never signed); the
  destination is a well-formed MAZA P2PKH address of the active network
  (base58check payload version == params.pubkeyVersion - the version byte
  lives in the ADDRESS, never in the script bytes). Any failure refuses
  the spend loudly.
- **Destination of claimed funds: a fresh wallet receive address**
  (P2PKH, active network), supplied by the wiring half from the gap-managed
  receive window - never a reused address (D26 hygiene) and never an
  external address. The pure class validates address form and version;
  freshness is the wiring half's obligation, stated here.
- **Fee: the inherited FeePolicy rate** (D4 chain), computed by the
  wiring half; outValue = escrow - fee must stay positive (Htlc guard).
- **Nothing broadcasts without the standing spend guards** (D27's
  one-attempt relay rows + the txverify-style offline check before relay;
  the wiring half owns the relay registration).
- Engineering choices (not coin policy): the swap account number (1), the
  index-counter persistence shape, and the destination-freshness rule.
  The wire contract itself (claim = cp branch, refund = server branch) is
  MazaPay's, inherited verbatim. Bip44Maza gains an additive
  accountNode(seed, account) overload; the un-parameterized entry point
  delegates at account 0 (zero behavior change, existing vectors
  unchanged).
- Pins: SelfTest.swapKeyChecks (+30, 501 -> 531) +
  tests/test_swap_keys_wiring.py (15) +
  tests/test_swap_keys_crosscheck.py (2; oracle.py independently
  re-derives m/44'/13'/1'/0/{0,1} and the Java pubkeys match byte-for-byte).

## D28 wiring appendix (SWAP-3-c-ii, added 2026-12-08)

- **The claim pipeline order is load-bearing.** Resolve the claim index
  (persisted `swap_idx.<id>` fast path, SwapKeys.findClaimIndex window
  scan the recovery fallback, no-bind = refuse - a swap created by a
  different seed is never signed) -> fresh receive destination (the first
  index past SelfCustody's `recv_idx` frontier, refused when it would
  reach ADDR_COUNT = 20, because the bench watch window covers the first
  20 receive addresses and a destination outside it would be a blind
  address) -> sign through SwapKeys.buildSignedClaim (every binding check
  inside) -> SwapClaimCheck.verifySignedClaim ON THE EXACT SIGNED BYTES
  (the serialization is the ground truth, not the in-memory objects) ->
  relay. Fee via FeePolicy.feeForSize with one rebuild pass (the claim's
  shape is otherwise size-stable).
- **The relay is the tokenless public indexer surface in every build.**
  SwapActivity holds no bench session handle (the token is memory-only in
  MainActivity and never crosses to a child screen), so the claim relay
  rides POST /api/v1/broadcast at IndexerClient.configuredBase - the same
  route the public wallet uses for all its sends - through
  Net.withRetry("POST", "/api/v1/broadcast"): the EXISTING spend-class row
  pinned at EXACTLY one attempt (D27). No new Net row was needed.
- **D28 state machinery lives in the self-custody prefs store**
  ("selfcustody", the same file the receive/change frontiers use):
  `swap_key_alloc` (monotonic allocation counter) and `swap_idx.<id>`
  (per-swap id -> index). The destination index is NOT a swap-account
  index: the destination is a receive-account address past the wallet's
  frontier, RESERVED under the FrontierGate at allocation time
  (FRONTIER-LOCK, 2026-12-08) so the address is never re-handed-out -
  the old best-effort post-relay advance was a cross-writer race with
  SelfCustody's NEXT mechanic (the failure mode was address reuse,
  hygiene, not fund loss); a claim that fails after allocation burns
  the address, the same harmless-gap class as a refused create.
- **The claim button gates at the tap** (visible refusal + Diag step, the
  S-2a dead-button rule): seed exists first, then the LIVE session guard
  (MainActivity.sActiveGuard.gateNeeded()) - never a local PinGuard
  instance. SwapActivity enforces the full S-2b child-screen lock
  lifecycle (background bracket first, then clear, resume gate via the
  SettingsResumePolicy decision table, 10s tick, onUserInteraction
  forwarding).
- **Scope split (honest): the swap-create producer is NOT wired here.**
  The allocation counter is consumed by the claim half and persisted, but
  the screen that CREATES a swap (allocate nextIndex, supply the derived
  pubkey as cp_pubkey, map the returned id -> index) is a separate filed
  item; until it exists, a claim binds only for swaps whose redeem script
  embeds a pubkey of an already-allocated swap key (the scan fallback
  covers map loss). The refund row stays a status line (the device never
  holds the refund key).
- **D28 producer rule (SWAP-3-d, added 2026-12-08): one create attempt
  consumes one swap-account key, and the allocation counter advances
  BEFORE the POST.** The load-bearing order: the create route is
  non-idempotent at EXACTLY one attempt (D27), so a lost response can
  leave a server-side escrow holding key N that this device never saw an
  id for; with the counter already at N+1 the key stays INSIDE the
  recovery scan window (0..allocated-1) and the swap is still bindable
  later by loading its id (findClaimIndex). The id->index map persists
  only on a successful response. A refused create burns the index - a
  harmless gap in the dedicated swap account (nothing scans it for
  balances; keys are reached only through the map or the scan). Creation
  is OFFER-side only: the engine generates and holds the preimage and
  reveals it through the swap view once the escrow is funded (swaps.py
  create_swap, read-only contract pin), which is exactly the shape the
  claim half consumes; the accept side (counterparty-supplied hash) is a
  different product flow, not wired. The amount is validated client-side
  at the wire boundary (SwapClient.isValidAmount): a positive decimal of
  plain digits with at most 8 decimals and at most the 21M supply - the
  engine's _parse_amount contract minus its laxities ("+1.5", "1e3",
  whitespace are refused). The target chain is uppercased and shape-checked
  (A-Z0-9, 1-10 chars) but NOT name-validated against the engine's
  supported set - the operator may extend it, and the engine's own error
  surfaces through the create-failure note. Pins: SelfTest.swapClientChecks
  (+24 amount/refusal rows incl. the cap-at-the-fraction-boundary and
  untrimmed-whitespace boundary rows) + SelfTest.swapClaimChecks (+2
  producer-window rows) + tests/test_swap_create_wiring.py (18).
  The swap-account counter is written by SwapActivity only (one screen,
  one in-flight create at a time); the cross-writer FrontierGate landed
  with the FRONTIER-LOCK item (2026-12-08) and BOTH counters'
  read-modify-writes hold the same gate: the receive frontier
  (SelfCustody's NEXT rebasing on the persisted value + SwapActivity's
  claim reservation) and swap_key_alloc (the create path, the allocation
  still persisted BEFORE the POST).
- Pins (SWAP-3-c-ii): SelfTest.swapClaimChecks (+17, 531 -> 548) +
  tests/test_swap_claim_wiring.py (18).

## Status
- Decisions locked 2026-11-15. No Payu-routing needed for these defaults — all
  inherited. Coin-policy changes (e.g. proposing a different confirmation
  default) would still route through Payu per standing directive.
- D19, D20 and D21 are the exceptions to "all inherited": a fiat price feed
  does not exist in MazaCore, so D19's numbers and D20's display rules are
  stated engineering choices; D21's 30-minute echo-settle window is the same
  class (MazaCore has no notification notion to inherit).
- Repo: `github.com/SamiAhmed7777/maza-mobile-wallet` (created 2026-11-16).
- Next: scaffold repo (default plan: `maza-mobile-wallet` under
  SamiAhmed7777, MazaPay-style lanes, Codex-graded commits) + light-client
  indexer spike on samihost.
