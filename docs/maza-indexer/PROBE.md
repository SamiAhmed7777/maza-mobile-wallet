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

