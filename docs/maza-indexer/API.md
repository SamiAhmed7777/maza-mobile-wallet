# API.md - the MAZA lean indexer HTTP contract

This is the contract, verbatim, as it is written in the plan and in every
lane brief. **Do not edit the block below** - it is the shared, frozen
agreement between the indexer and the wallets that will query it. Money is
always in **sats**, as an integer. There are no floats for money anywhere
in this API (`difficulty` is the one float, and it is not money).

## The contract (verbatim)

```
GET /health                -> {"ok":true,"height":<int>,"chain":"main","txs_indexed":<int>,"crawler_progress_age_s":<float>|null}
GET /api/v0/address/<addr> -> {"address":<str>,"balance_sats":<int>,"tx_count":<int>,"truncated":true|false,"txs":[{"txid":<str>,"height":<int>,"time":<int>,"value_sats":<int>,"direction":"in"|"out"}]}
# address history: newest first, cap 100 entries, truncated=true when more exist; time = block time of the confirmed block
GET /api/v0/tx/<txid>      -> {"txid":<str>,"height":<int>,"confirmations":<int>,"blockhash":<str>|null,"size":<int>,"hex":<str>,"vin":[{"txid":<str>|null,"vout":<int>|null,"addresses":[<str>],"value_sats":<int>|null,"coinbase":true|false}],"vout":[{"n":<int>,"addresses":[<str>],"value_sats":<int>,"script_type":"p2pkh"|"p2sh"|"data"|"other"}]}
# the store indexes CONFIRMED txs only; an unknown or not-yet-confirmed txid answers 404 {"error":<str>}
GET /api/v0/block/<h>      -> {"height":<int>,"hash":<str>,"merkleroot":<str>,"ntx":<int>,"time":<int>,"difficulty":<float>,"txids_truncated":true|false,"txids":[<str>]}
# <h> = block height OR block hash; txids capped at 500 entries, txids_truncated=true when more exist
GET /api/v0/proof/<height>/<txid> -> {"height":<int>,"blockhash":<str>,"txid":<str>,"merkleroot":<str>,"merkle":[<str>],"pos":<int>}
# 404 JSON {"error":<str>} when the txid is not in that block
GET /api/v0/search?q=      -> {"type":"address"|"tx"|"block"|"unknown","query":<str>}
GET /api/v0/stats          -> {"height":<int>,"total_txs":<int>,"address_count":<int>}
HEAD on any GET route     -> same status and headers as GET, empty body
Errors are ALWAYS JSON {"error":<str>} with status 404|405|413|429|500; a handler never drops a connection.
```

Plain-English reading of the same contract:

- **`/health`** - a liveness probe. It answers `200` with `ok:true` once the
  service is up. The installer's health gate polls this.
  `crawler_progress_age_s` is the crawl thread's loop-progress age in
  seconds (`null` until the crawler's first loop pass; refreshed at every
  crawl iteration and every RPC-pause retry wake). The samihost stall
  watchdog (`deploy/watchdog/maza-indexer-watchdog.sh`) heals on a sustained
  age over its threshold; tip rest and RPC pauses keep the age fresh, so a
  frozen height alone is never a stall signal.
- **`/api/v0/address/<addr>`** - the balance and the history of one
  address. History is **newest first**, capped at **100** entries; when
  more exist, `truncated` is `true` (so a client knows to keep paging or to
  narrow the query rather than to assume it has seen everything).
  `time` is the **block time** of the confirmed block the transaction is in.
- **`/api/v0/tx/<txid>`** - one transaction, in full: raw `hex`, every
  input and output. The store indexes **confirmed** transactions only: a
  `200` always carries the confirming `height`, and an unknown or
  not-yet-confirmed txid answers `404` with a JSON error body.
  `confirmations` is the count of blocks on top.
- **`/api/v0/block/<h>`** - `<h>` is a block **height or block hash**.
  `txids` is capped at **500** entries and `txids_truncated` says whether
  the list was cut.
- **`/api/v0/proof/<height>/<txid>`** - the Merkle proof that a transaction
  is in a given block: the sibling hashes and the position of the
  transaction in the tree. A wallet can verify this against the block
  header's merkle root without trusting the indexer. If the txid is not in
  that block, the answer is a `404` with a JSON error body. Re-verify
  offline without the indexer at all:
  `python3 -m maza_indexer.verify <txid_hex> <merkleroot_hex> '<merkle-json>' <pos>`
  prints `true`/`false` (exit `0`/`1`) -- pure stdlib, no network, the same
  math as this route. Malformed inputs are a usage error, never a `false`:
  `txid` and `merkleroot` must each be exactly 64 hex chars, every branch
  element exactly 64 hex chars, and `pos` an integer `>= 0` and
  `< 2**len(branch)` (a branch of L levels proves a tree of width 2^L, so a
  position at or beyond that width is unprovable); any violation prints a
  one-line error naming the offending argument to STDERR and exits `2`.
- **`/api/v0/search?q=`** - a best guess at what the query string is:
  an address, a transaction, a block, or `unknown`.
- **`/api/v0/stats`** - how far the index has got: height, total
  transactions indexed, and how many distinct addresses are indexed.

Errors are **always** JSON `{"error":<str>}` with a status of
**404**, **405** (method not allowed: this surface is GET/HEAD only),
**413** (payload too large), **429** (rate limited) or **500**. A
handler never drops a connection without answering.

## v1 - the wallet surface (additive, 2026-12-04)

v0 above is FROZEN and unchanged. v1 adds the two routes a self-custodial
wallet needs in order to SPEND, and they carry no credential: the wallet
signs on the device, so there is no key material and no spend authority on
this service. Same rate limiter, same JSON-error discipline as v0.

```
GET  /api/v1/utxos/<addr>
  -> {"address":<str>,"balance_sats":<int>,"truncated":true|false,
      "utxos":[{"txid":<str>,"vout":<int>,"value_sats":<int>}, ...]}
# Unspent outputs paying <addr>, largest first, cap 500 (truncated=true when
# more exist). A VALID address with no history answers 200 with balance 0 and
# an empty list (a fresh wallet address has no coins yet). A malformed
# address is 400. 503 {"error":"utxo index not built"} means the one-time
# per-address index has not been built on this database yet - never read that
# as "no coins".

POST /api/v1/wallet          body: {"addresses":["<addr>", ...]}
  -> {"height":<int>,"addresses":{"<addr>":{"balance_sats":<int>,
      "utxos":[{"txid":<str>,"vout":<int>,"value_sats":<int>,"height":<int>}, ...],
      "txs":[{"txid":<str>,"height":<int>,"time":<int>,
              "value_sats":<int>,"direction":"in"|"out"}, ...],
      "truncated":true|false}}}
# The same reads batched for a wallet's address set: 1..100 addresses, one
# request per poll. Unknown-but-valid addresses appear with balance 0.

GET  /api/v1/qr/<addr>[?amount=<8dp MAZA>]
  -> image/png
# A payment QR: the address, or the official maza:<addr>?amount=... URI when
# amount is supplied. Malformed address or amount is 400 JSON.

POST /api/v1/broadcast        body: {"hex":"<raw signed transaction hex>"}
  -> {"txid":<str>}
# Hands client-signed bytes to the daemon's sendrawtransaction. 400 carries
# the daemon's own rejection text; 413 = body/transaction too large; 503 =
# this deployment has no relay (read-only mirror). No retry is ever implied:
# a caller must not resubmit the same signed transaction on a timeout.

GET  /api/v1/inscriptions/<id>
  -> {"id":<int>,"txid":<str>,"height":<int>,"idx":<int>,
      "source":"op_return"|"envelope","vout":<int>|null,"vin":<int>|null,
      "source_index":<int>,"content_type":<str>,"content_hash":<str>,
      "size_bytes":<int>,"address":<str>|null}
# One stored inscription row (the read-only reader's metadata: data payloads
# already on the chain - OP_RETURN output payloads and OP_FALSE OP_IF..ENDIF
# scriptSig envelopes).  source_index is the vout index for op_return rows,
# the byte offset of OP_FALSE in the scriptSig for envelope rows.
# content_hash is sha256 over the raw payload bytes.  404 for a non-numeric
# id or an unknown id.  READ-ONLY: this service never creates inscriptions
# (the write side and the size policy are separate governance decisions).

GET  /api/v1/inscriptions/<id>/payload
  -> 200 raw payload bytes, Content-Type application/octet-stream
     (exact bytes the stored row describes)
# The raw payload for one stored row (INSC-3-b, 2026-12-06).  The
# inscriptions table keeps metadata only, so the payload is RE-PARSED from
# the stored raw tx hex (txs.hex) with the same deterministic parser the
# ingest path used - no node call.  The bytes are verified against the
# row's content_hash + size_bytes before serving; a row the chain data no
# longer reproduces is answered 500 {"error":"stored inscription does not
# reproduce"}, never guessed bytes.  404 {"error":...} for a non-numeric
# id, an unknown id, or a payload the stored tx no longer yields.
# 413 {"error":"payload too large to serve","limit_bytes":65536} when the
# stored row exceeds the SERVING cap (PAYLOAD_MAX_BYTES = 65536 bytes in
# api.py - a serving cap on existing chain data, NOT the undecided
# creation-side size policy; the wallet never creates inscriptions
# either way).  Rate-limited per client like every v1 route; the request
# line is logged (count-only) and the payload bytes never are.

GET  /api/v1/address/<addr>/inscriptions
  -> {"address":<str>,"truncated":true|false,
      "inscriptions":[<same row shape as above>, ...]}
# Inscription rows associated with <addr>, newest block first (height DESC,
# id DESC), cap 200 with truncated=true when more exist.  The association is
# the reader's documented holder heuristic - the first output address of the
# transaction - NOT an ownership claim.  A valid address with none answers
# 200 with an empty list; a malformed address is 400.
```

Operational notes:

- The UTXO index is maintained in the same database transaction as the
  output rows it describes, so a spend or a reorg can never leave it stale.
  An existing database builds it once with
  `python3 -m maza_indexer --backfill-utxos` (idempotent, batched, safe to
  run with the service up); until it finishes the route answers 503.
- The inscription surface (2026-12-05, read-only) has the same migration
  shape: fresh databases are ready at open; a database that predates the
  reader answers 503 on BOTH inscription routes until
  `python3 -m maza_indexer --backfill-inscriptions` re-parses the stored tx
  hex once (idempotent, resumable cursor, batched, safe to run with the
  service up) and sets the marker.  A 503 never means "no inscriptions" -
  it means this database has not finished its historical pass yet.
- Both routes are rate-limited per client like v0. The relay adds no spend
  authority: a transaction it accepts is one the daemon itself validated.

## Try each route

The examples below use `indexer.example.org` as the host - replace it with
your own. On the box itself the indexer listens on `127.0.0.1:18711`
unless you changed `MAZA_INDEXER_BIND` (host:port form, e.g.
`127.0.0.1:18711`; bracketed IPv6 such as `[::1]:18711` is supported).

```sh
# GET /health
curl -s https://indexer.example.org/indexer/health

# GET /api/v0/address/<addr>
curl -s "https://indexer.example.org/indexer/api/v0/address/<address>"

# GET /api/v0/tx/<txid>
curl -s "https://indexer.example.org/indexer/api/v0/tx/<txid>"

# GET /api/v0/block/<h>   (height or block hash)
curl -s "https://indexer.example.org/indexer/api/v0/block/1000"
curl -s "https://indexer.example.org/indexer/api/v0/block/<blockhash>"

# GET /api/v0/proof/<height>/<txid>
curl -s "https://indexer.example.org/indexer/api/v0/proof/1000/<txid>"

# offline re-verify a returned proof (exit 0 true / 1 false / 2 usage error,
# e.g. a branch element not exactly 64 hex chars, or pos >= 2**len(branch))
python3 -m maza_indexer.verify <txid_hex> <merkleroot_hex> '<merkle-json>' <pos>

# GET /api/v0/search?q=
curl -s "https://indexer.example.org/indexer/api/v0/search?q=<address-or-txid>"

# GET /api/v0/stats
curl -s https://indexer.example.org/indexer/api/v0/stats

# GET /api/v1/inscriptions/<id>   (404 = unknown id; 503 = backfill pending)
curl -s "https://indexer.example.org/indexer/api/v1/inscriptions/1"
# GET /api/v1/inscriptions/<id>/payload   (raw bytes; 413 over the serving cap)
curl -s "https://indexer.example.org/indexer/api/v1/inscriptions/1/payload"

# GET /api/v1/address/<addr>/inscriptions
curl -s "https://indexer.example.org/indexer/api/v1/address/<address>/inscriptions"
```

Without the reverse proxy (running directly on the host):

```sh
curl -s http://127.0.0.1:18711/health
curl -s http://127.0.0.1:18711/api/v0/stats
```

Every response body is JSON. Add `-i` to any of the commands above if you
want to see the HTTP status line as well - for example, a `404` with a
JSON `{"error": ...}` body is a normal answer for a transaction that is
not in the block you asked about.
