# PROBE.md - what was actually measured against the live MAZA node

This is the evidence behind the central claim of the lean indexer: it can
build its index from an ordinary `mazad` daemon, **without** a txindex.

**Date: 2026-11-18.**
**Measured by the wallet project against the live samihost node, read-only.**
(The probe only asked the node for blocks; it changed nothing on the node.)

## Transcript (verbatim)

```
CHAIN blocks=1199955 headers=2373295 ibd=True chain=main
PROBE height=1000 verbosity2_txs=1
TX0 keys=hash,hex,locktime,size,txid,version,vin,vout,vsize
TX0 has_full_hex=True has_txid=True has_vout=True
```

## What this proves

The probe asked the live daemon for block 1000 with `getblock` at
**verbosity 2** - the form that returns the full transaction objects, not
just their hashes. The daemon answered with every field a transaction needs
(`hex`, `txid`, `vin`, `vout`, `size`, `locktime`, `version`) even though
that node is **not** running a txindex (`ibd=True` and no `txindex` in the
requested index set). The `TX0` rows confirm the transaction payload is
complete rather than a stub.

So: **a lean indexer can ingest the chain from a normal daemon.** It reads
whole blocks, in order, and extracts the transactions itself. That is
precisely the step the previous ElectrumX path could not take - ElectrumX
demands `txindex=1` from the daemon, and building that index on this chain
deadlocked the node. This indexer never asks for a txindex, so the deadlock
has nothing to bite on.

## What this does NOT prove

- **It does not prove PoW validation.** The indexer does no proof-of-work
  checking of its own. It trusts the daemon's chain: the daemon validated
  every block, and the indexer re-checks block *links* (the prevhash chain)
  as it walks, but it does not re-hash and re-check the PoW itself.
- **It does not prove an ingest rate.** No blocks-per-second figure has been
  measured on a real sync, so none is claimed anywhere in this repository.
  The sync-speed expectations in the operator guide are deliberately vague.
- **It does not prove the full chain has been ingested.** The transcript is
  a spot check at one height on one node at one moment in time. It says the
  *data is available*; it does not say the index is complete.
- **It does not prove anything about the address index.** The address index
  is built by the indexer while it walks; its size on disk has not been
  measured yet.

The honest summary: the *mechanism* is proven (a normal daemon exposes
whole blocks with full transactions, txindex off). The *scale numbers* are
not - see the disk and sync sections of
[README.md](README.md), which say so explicitly.

## Inscription surface probe (offline fixture, 2026-12-05)

**What was actually measured:** the v1 inscription routes and their
readiness gate, over real HTTP against a loopback instance of this indexer
fed by the repo's own 12-block fixture chain (`tests/test_maza_indexer_core
.ingest_chain`; the genesis coinbase carries a REAL OP_RETURN output). No
live node, no network. The route probe script is the same shape the unit
suite drives (`tests/test_maza_indexer_inscriptions_api.py`, 12 tests).

### Transcript (verbatim)

```
PROBE inscriptions id=1 addr_prefix=MRqvNmNU2Fr6...
CMD GET /api/v1/inscriptions/1
HTTP 200 {"id": 1, "txid": "1be9556798d52e2f808563ab5e5f3dd52ebafb638b96cf22fc07fef940639abf", "height": 0, "idx": 0, "source": "op_return", "vout": 1, "vin": null, "source_index": 1, "content_type": "text/plain; charset=utf-8", "content_hash": "40366c406204a57a50ae49e1ffb33ed082e2666f3220f88369f97f4e85482b89", "size_bytes": 10, "address": "MRqvNmNU2Fr6i7zcrEyBV99NFRbuFJVnT2"}
CMD GET /api/v1/inscriptions/424242 (unknown id)
HTTP 404 {"error": "inscription not indexed"}
CMD GET /api/v1/address/MRqvNmNU2Fr6i7zcrEyBV99NFRbuFJVnT2/inscriptions
HTTP 200 address=MRqvNmNU2Fr6i7zcrEyBV99NFRbuFJVnT2 truncated=False rows=1 first_txid=1be9556798d52e2f808563ab5e5f3dd52ebafb638b96cf22fc07fef940639abf
CMD GET /api/v1/address/notanaddress/inscriptions
HTTP 400 {"error": "invalid address"}
LEGACY-SHAPE (marker absent, txs present -> reopen)
CMD GET /api/v1/inscriptions/1 (marker absent)
HTTP 503 {"error": "inscriptions not backfilled"}
CMD GET /api/v1/address/MRqvNmNU2Fr6i7zcrEyBV99NFRbuFJVnT2/inscriptions (marker absent)
HTTP 503 {"error": "inscriptions not backfilled"}
CMD --backfill-inscriptions (batch=1, in-process)
inserted=0 ready=True
HTTP 200 {"id": 1, "txid": "1be9556798d52e2f808563ab5e5f3dd52ebafb638b96cf22fc07fef940639abf", "height": 0, "idx": 0, "source": "op_return", "vout": 1, "vin": null, "source_index": 1, "content_type": "text/plain; charset=utf-8", "content_hash": "40366c406204a57a50ae49e1ffb33ed082e2666f3220f88369f97f4e85482b89", "size_bytes": 10, "address": "MRqvNmNU2Fr6i7zcrEyBV99NFRbuFJVnT2"}
```

### What this proves

- The route contract is live code, not prose: 200 = the full stored row;
  404 JSON for an unknown id; 400 JSON for a malformed address; the
  per-address listing is newest-first with the truncated flag.
- The readiness gate is fail-closed: with the marker absent and txs
  present (the legacy-database shape), BOTH routes answer 503
  `inscriptions not backfilled` even for a row that exists - a partial
  surface never reads as complete.
- `--backfill-inscriptions` sets the marker and unlocks the surface. The
  `inserted=0` line is the IDEMPOTENCE proof, not a failure: those rows
  already existed (written by ingest), the pass deduplicated against the
  UNIQUE key, inserted nothing new, and still marked the surface ready.

### What this does NOT prove

- **It does not prove a live-node readback.** No real mainnet inscription
  was served here; the fixture chain is synthetic. The live readback (a
  real inscription row served from the deployed indexer after the
  service-user backfill) is the deploy half of this item and gets its own
  transcript.
- **It does not prove anything about live backfill duration or ingest
  rate** on the production database. Those are measured at deploy time,
  never projected (the operator rule for the live 24 GB database).
- **It does not touch the write-side or size policy gates** - the reader
  is read-only; creation, size limits, and mempool policy are separate
  governance decisions.

## Inscription surface LIVE readback (deployed indexer, 2026-12-06)

Closes the does-NOT-prove item above: the rows below come from the
DEPLOYED production indexer (samihost, release 20261206-054403, the
tree carrying commit deccca6) through the PUBLIC front door
(`https://mazatest.sami-host.me/indexer/...`), after the service-user
backfill of the historical chain completed.

Front-door note (added 2026-12-06, after the reads below): later the
same day the indexer's public front door MOVED to
`https://mazaexplorer.samitest.space` (serves both `/` and the
`/indexer/*` alias) and the `mazatest.sami-host.me/indexer` route was
RETIRED (answers 404). The URL above is capture-time provenance and is
kept verbatim; live probes today go to the new origin. Readback for
this note: `curl https://mazaexplorer.samitest.space/indexer/health`
-> 200, `curl https://mazaexplorer.samitest.space/health` -> 200,
`curl https://mazatest.sami-host.me/indexer/health` -> 404 JSON.

Front-door note 2 (IDX-12-c, added 2026-12-06 evening): the front door
moved AGAIN hours later. The bare apex `mazaexplorer.samitest.space`
now fronts the Mazacoin Explorer SPA (HTML on EVERY path, including
`/health`), and the indexer API home is the dedicated subdomain
`https://indexer.mazaexplorer.samitest.space` (samihost Caddy; serves
both root paths and the `/indexer/*` alias; the site block sits in the
Caddyfile, protected-blocks.txt AND the .pre-guard guard source).
Live probes go to the subdomain. Readback for this note:
`curl https://indexer.mazaexplorer.samitest.space/health` -> 200,
`curl https://indexer.mazaexplorer.samitest.space/indexer/health`
-> 200, `curl https://mazaexplorer.samitest.space/health` -> 200
HTML (the SPA catch-all, not JSON).

### Backfill completion (verbatim, samihost)

Supervisor journal:

```
2026-12-06T09:41:21Z SUPERVISOR: readiness marker set - backfill complete
```

Final backfill log lines (`/var/lib/maza-indexer/backfill-inscriptions.log`):

```
inscriptions backfill: 6337 rows, through txs.rowid 6500000
inscriptions backfill complete: 6337 rows inserted
```

Authoritative totals (read-only `counters` query; the `inscriptions`
value equals a direct `COUNT(*)` on the table, measured in the same
session):

```
inscriptions                 = 2856988
inscriptions_backfill_cursor = 6500048
inscriptions_ready           = 1
```

Height census of the same table (read-only): deepest row height 25035
(2014-era chain), newest at the then-tip 4509654, 2,733,995 rows below
height 4,400,000.

Reading the two insert figures together: the backfill CLI is resumable
(pacer-started processes count only the rows they inserted themselves;
rows earlier sessions wrote are skipped by the INSERT OR IGNORE key),
so the final log line's "6337 rows" is the LAST process's own count,
not the historical total. The 2,856,988 total grew across the
overnight pacer sessions (measured in the operator run log: 551 after
the first windows, 1,080,517 and 1,852,899 mid-run, 2,856,988 at
completion). Live ingest contributes only the small tail - rows for
blocks arriving after the deploy - which is why the address listing
below carries ids above every backfill-era id.

### Public readback transcript (verbatim)

```
CMD GET /indexer/api/v1/inscriptions/5
HTTP 200 {"id": 5, "txid": "d9d7a4efa68225b5290c8e95a92f57e8abb39137d819d78b9cd6cdc7db338d1e", "height": 25035, "idx": 0, "source": "op_return", "vout": 6, "vin": null, "source_index": 6, "content_type": "application/octet-stream", "content_hash": "16248e8a19987e411f48ab3c1fe5a2560f22704342bc1f7c148c2d4103d4b076", "size_bytes": 40, "address": "M8wtHKNRNFozYPLo4XwdfV4tP5T21CcoTJ"}
CMD GET /indexer/api/v1/inscriptions/1
HTTP 200 {"id": 1, "txid": "40a2de3deaa80b2a7c4c7f7bc89dc3bd0b13d73b7aa5444a84472903f98c74a3", "height": 4509400, "idx": 0, "source": "op_return", "vout": 0, "vin": null, "source_index": 0, "content_type": "application/octet-stream", "content_hash": "fb9b0dc7cf18044157cedecdf65b2d9f34de75abafd032e67ce48a13a1d017de", "size_bytes": 137, "address": "MKKPSpVBGhtxXxHWFNrwXrKokUvtaDHFuu"}
CMD GET /indexer/api/v1/address/MKKPSpVBGhtxXxHWFNrwXrKokUvtaDHFuu/inscriptions
HTTP 200 rows=140 truncated=false newest-first; first row:
{"id": 2857249, "txid": "8af7bb809e3ba5c52c87d0ad669c80bd93c3090d330c5469cd25783262f563d4", "height": 4509656, "idx": 0, "source": "op_return", "vout": 2, "vin": null, "source_index": 2, "content_type": "application/octet-stream", "content_hash": "9fe06805d3aef83a01b98c3c09ec50cf6c2333fa05c004f0365eee3eb9318a44", "size_bytes": 36, "address": "MKKPSpVBGhtxXxHWFNrwXrKokUvtaDHFuu"}
CMD GET /indexer/api/v1/inscriptions/999999999 (unknown id)
HTTP 404 {"error": "inscription not indexed"}
```

Gateway access log, status-only - the readiness-gate transition is
directly observed: the same route shapes answered 503 before the
marker existed and 200 after it was set. TIMEZONES: the gateway
journal lines are host-local CET (UTC+1); the supervisor line is UTC.
So the 503s at 10:28:50 CET = 09:28:50Z land BEFORE the 09:41:21Z
marker, and the 200s at 11:03 CET = 10:03Z match the UTC-stamped
/health readings below:

```
Dec 06 10:28:50 CET API "GET /api/v1/inscriptions/1 HTTP/1.1" 503 -
Dec 06 10:28:50 CET API "GET /api/v1/address/MPHoBsbsNUduo7fsvMCREpDSMWpyeUxq2H/inscriptions HTTP/1.1" 503 -
Dec 06 11:03:00 CET API "GET /api/v1/inscriptions/5 HTTP/1.1" 200 -
Dec 06 11:03:01 CET API "GET /api/v1/inscriptions/1 HTTP/1.1" 200 -
Dec 06 11:03:02 CET API "GET /api/v1/address/MKKPSpVBGhtxXxHWFNrwXrKokUvtaDHFuu/inscriptions HTTP/1.1" 200 -
Dec 06 11:03:02 CET API "GET /api/v1/inscriptions/999999999 HTTP/1.1" 404 -
```

### Ingest after the backfill (measured, verbatim /health bodies)

```
10:03:03 UTC {"ok": true, "height": 4509656, "chain": "main", "txs_indexed": 6500091, "crawler_progress_age_s": 2.506}
10:04:30 UTC {"ok": true, "height": 4509657, "chain": "main", "txs_indexed": 6500092, "crawler_progress_age_s": 29.499}
```

The crawler follows the tip in real time (age in seconds, no catch-up
backlog). The address listing above already contains rows at height
4509656 carrying ids 2857248/2857249 - ABOVE the id range the backfill
produced - so the live ingest path attaches new inscriptions on its own
after the one-time backfill, which is the designed split.

### What this proves

- The full historical inscription surface is LIVE on the public
  deployment: 2,856,988 rows spanning height 25035 to the tip, served
  through the public front door with the same contract the offline
  section pinned (full row / JSON 404 / newest-first listing with the
  truncated flag).
- The readiness gate behaved fail-closed on the production database for
  its whole life: 503 until the marker, 200 after - the transition is
  in the gateway log above.

### What this does NOT prove

- Nothing about creation or writing of inscriptions - the reader is
  read-only and the write-side stays behind the Payu/Owlhooter policy
  gates.
- Nothing about envelope-body content: Phase 1 stores bodies raw and
  does not decode ordinal structures, and no claim is made about which
  on-chain payloads are "valid" ordinals - the table records payloads
  found on-chain.
- No ingest-RATE claim for the historical scan window beyond what the
  run log measured during it (the pacer's on/off windows make a single
  rate figure meaningless); the post-backfill measurement above is a
  tip-following statement, not a throughput record.

### Payload route LIVE readback (deployed indexer, 2026-12-06, release 20261206-174452)

The payload route shipped code-only in commit 3218964 (INSC-3-b, grade B
urn:ump:mwfqor6apd5uibu5vh2kuxrojk7rizf356cghgeru73vo7ahb33q). This
subsection closes the deploy follow-up named in that row: the installer
staged cutover carried the commit to production and the route was read
back through the public front door. Every line below is verbatim from
the deploy-session captures.

Installer (staged cutover, env preserved, health gate first try):

```
[maza-indexer 20261206-174452] systemd-analyze verify: clean (exit 0) for /etc/systemd/system/maza-indexer.service
[maza-indexer 20261206-174452] service restarted (unit maza-indexer.service, shorthand: systemctl status maza-indexer)
[maza-indexer 20261206-174452] health gate: polling http://127.0.0.1:18711/health (30 tries x 1s)
[maza-indexer 20261206-174452] health OK: GET http://127.0.0.1:18711/health -> 200
[maza-indexer 20261206-174452] /health body: {"ok": true, "height": 4510106, "chain": "main", "txs_indexed": 6501026, "crawler_progress_age_s": 0.732}
```

Deployed-tree byte identity against repo HEAD (3218964), sha256:

```
786360f4ceddf66015b48d38aeb1f4199c3dd33f2e886a95b4bd61a2ae9052d6  api.py
0a29eb3962a7724e61d67c52a83112da0dc57c76e17a5d632bbef461208cd4a7  inscriptions.py
```

(both identical to the repo files; store.py
07047421685c28c6f420f5a6156db8d094c3b85e82e04aee963c4faee94c87a4 was
already byte-identical before this deploy - the commit does not touch
it).

Payload readbacks through the public front door, each fetched with
`curl -s -m 15 -o TMP -w "%{http_code} %{content_type} %{size_download}"`
and hashed client-side with sha256sum (TIMEZONES: the access-log lines
below are host-local CET; the release stamp above is UTC):

```
GET /indexer/api/v1/inscriptions/5/payload
  -> 200 application/octet-stream 40
  sha256 of served bytes: 16248e8a19987e411f48ab3c1fe5a2560f22704342bc1f7c148c2d4103d4b076
  == the row's content_hash (height 25035, backfill-era row): hash check PASSES
  first 32 bytes (xxd -l 32): f976 b9be c111 9f39 23db 374c 8109 ae02
                              ef0a de12 2a5d 778d e939 b5e5 f965 d93e
GET /indexer/api/v1/inscriptions/2857606/payload
  -> 200 application/octet-stream 36
  sha256 of served bytes: 874cafa4b521fbcafbacd94ca0ab62546d8b4b2e14988d3243bf09a6137995d3
  == the row's content_hash (height 4509996, attached by the LIVE ingest path
  after the backfill - id range above the backfill's): hash check PASSES
  (the row's metadata, verbatim from the address listing used to select
  the id - the same row shape the metadata route serves, cf. id 5 above:
  {"id": 2857606, "txid": "b206353e6ca7f9910fb9b2ac7a71ffd72a472dcfa455fc10360bfc6a47f6f063", "height": 4509996, "idx": 0, "source": "op_return", "vout": 2, "vin": null, "source_index": 2, "content_type": "application/octet-stream", "content_hash": "874cafa4b521fbcafbacd94ca0ab62546d8b4b2e14988d3243bf09a6137995d3", "size_bytes": 36, "address": "MKKPSpVBGhtxXxHWFNrwXrKokUvtaDHFuu"})
GET /indexer/api/v1/inscriptions/999999999/payload
  -> HTTP 404 {"error": "inscription not indexed"}
```

The two 200 rows exercise BOTH serving eras: a backfill-era row
(height 25035) and a live-ingest-era row (height 4509996) - the
re-parse-from-stored-tx-hex path serves both. The 404 shape is the
JSON envelope, not HTML.

Count-only access lines (the request line IS logged, the payload
bytes NEVER are) - `journalctl -u maza-indexer --since "-15 min"`:

```
Dec 06 18:45:25 CET maza-indexer-launcher[355187]: API "GET /api/v1/inscriptions/5/payload HTTP/1.1" 200 -
Dec 06 18:45:26 CET maza-indexer-launcher[355187]: API "GET /api/v1/inscriptions/999999999/payload HTTP/1.1" 404 -
```

Service health in the readback window, all measured verbatim:
zero traceback/error lines since the cutover (`journalctl --since
"17:44" | grep -aci "traceback\|error"` = 0), unit NRestarts=0
ExecMainStatus=0, watchdog timer active, walletbench front door
unaffected (root 200, /api/state 401), public /indexer/health 200.
Ingest during the readbacks: two /health reads 20s apart returned
height 4510106 with crawler_progress_age_s 30.009 then 20.080 - the
age RESET across the gap (a new poll mark landed), which is the
crawler actively polling at the tip; the height is steady because no
new block arrived inside the 20-second window (tip rest, not a stall).

What this proves:

- The payload route is LIVE on the public deployment at release
  20261206-174452, serving raw bytes re-parsed from stored tx hex with
  the server-side hash-verify-before-serve contract, and the served
  bytes match the row's content_hash on BOTH serving eras (verified
  client-side, not just by the route's own check).
- The error contract behaves as documented through the front door:
  unknown id 404 JSON envelope.
- The access log stays count-only for the payload route in production
  (no payload bytes in the journal).

What this does NOT prove:

- Nothing about creation or writing of inscriptions (unchanged from
  the section above).
- No claim about the 413 cap boundary on production: the cap tests
  are pinned offline (TestPayloadCapBoundary, commit 3218964); no
  >=65536-byte inscription was found on-chain to probe live and none
  was manufactured (the chain is read-only for this product).
- No wallet-side tap evidence: the APK carrying the tap-to-load path
  is not yet delivered to a device (no directive; it rides the next
  build), so the wallet half remains code-verified only.

