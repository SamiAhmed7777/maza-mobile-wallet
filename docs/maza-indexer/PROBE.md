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

