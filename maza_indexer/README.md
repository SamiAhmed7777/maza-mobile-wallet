# maza_indexer - MAZA lean chain indexer

Stdlib-only Python package that ingests the MAZA chain from a node's
JSON-RPC (the samihost `mazad`, RPC `127.0.0.1:12832`) and serves
address / tx / block / merkle-proof JSON.  This is the lean path that
replaces the txindex-blocked ElectrumX.

## Quickstart

```
export MAZA_INDEXER_RPC_URL=http://127.0.0.1:12832
export MAZA_INDEXER_RPC_USER=...        # mazad rpcuser
export MAZA_INDEXER_RPC_PASSWORD=...    # mazad rpcpassword
export MAZA_INDEXER_DATADIR=./maza-indexer-data
python3 -m maza_indexer run            # crawl + serve
python3 -m maza_indexer --status       # cursor + counts, no secrets
python3 -m maza_indexer --reorg-delete 12345   # manual reorg recovery
```

First sync is a full crawl from height 0; the cursor resumes after any
stop.  **Honest sync note: first full sync takes time on this chain;
measure and report; the cursor resumes -- never guess a rate you have not
measured.**  `--status` shows how far the crawl has actually gotten.

## Environment

| Variable                  | Default                  | Meaning                          |
|---------------------------|--------------------------|----------------------------------|
| MAZA_INDEXER_RPC_URL      | http://127.0.0.1:12832   | mazad JSON-RPC endpoint          |
| MAZA_INDEXER_RPC_USER     | (empty)                  | RPC user                         |
| MAZA_INDEXER_RPC_PASSWORD | (empty)                  | RPC password (never logged; masked in repr/str/errors) |
| MAZA_INDEXER_DATADIR      | ./maza-indexer-data      | where maza_indexer.db + cursor.json live |
| MAZA_INDEXER_BIND         | 127.0.0.1:18711          | HTTP bind                        |
| MAZA_INDEXER_BATCH        | 24                       | block-hash lookups per crawl batch |
| MAZA_INDEXER_RATE         | 60                       | per-IP req/min token bucket      |
| MAZA_INDEXER_INTEGRITY_EVERY | 200                  | verify *expensive* addresses on heights divisible by this (0 = every block) |
| MAZA_INDEXER_INTEGRITY_MAX_ROWS | 2000               | addresses with more history rows than this are "expensive" |
| MAZA_INDEXER_INTEGRITY_CHECKS_PER_BLOCK | 0          | extra *expensive* addresses verified per non-sampled height (0 = only on sampled heights) |

## Scope notes (design, not defects)

- **PoW trust.**  The indexer NEVER validates proof-of-work (MinotaurX/Hive
  are too heavy off-device).  It trusts the daemon's chain exactly like
  ElectrumX does: header IDENTITY checks only (double-SHA256 of the 80-byte
  header reproduces the RPC block hash for every block in every PoW era,
  MazaCore primitives/block.cpp:18-21; prevhash must link to the stored
  previous block).  PoW validity stays the daemon's job, as it is for every
  ElectrumX-backed fork (DECISIONS.md D2).
- **Reorg policy.**  No automatic reorg following.  A header identity or
  prevhash mismatch is a LOUD ABORT (message on stderr, nonzero exit): the
  operator runs `--reorg-delete <height>`, which deletes blocks >= height in
  one store transaction (un-marking outputs spent by deleted txs and
  recomputing every affected address), rewinds the cursor, and exits; the
  next `run` re-crawls the deleted span.
- **No txindex needed.**  getblock <hash> 2 returns full transactions with
  txindex OFF on this daemon build (Day-0 probe 2026-11-18); there is no
  `ntx` field at verbosity 2, so ntx is counted from the tx array.
- **Auth surface.**  The read-only HTTP surface has no per-route auth;
  /health included.  The Caddy front door is the TLS/hosts layer; the
  default bind is loopback-only.
- **Byte order.**  Hashes returned by the API are exactly as the RPC
  provided them (display order), never re-reversed.  Internally,
  double_sha256 returns INTERNAL order; comparisons reverse explicitly
  (maza_indexer/hashutil.py docstring).
- **Money.**  Int satoshis everywhere; sats -> display conversion is the
  CLIENT's job.  RPC decimal values are converted with Decimal (exact),
  never float math.

## API (v0)

GET-only, JSON in / JSON out; errors are ALWAYS `{"error": str}` with
status 404 | 413 | 429 | 500.

- `GET /health` -> `{"ok":true,"height":<int>,"chain":"main","txs_indexed":<int>}`
- `GET /api/v0/address/<addr>` -> balance_sats, tx_count, truncated,
  newest-first history capped at 100 (time = block time)
- `GET /api/v0/tx/<txid>` -> height, confirmations, blockhash, size, hex,
  vin (resolved AT SERVE TIME from the durable outputs table; coinbase:
  txid null, value_sats null, coinbase true), vout
- `GET /api/v0/block/<h>` (height or hash) -> merkleroot, ntx, time,
  difficulty, txids capped at 500 with txids_truncated
- `GET /api/v0/proof/<height>/<txid>` -> merkle branch + pos (Bitcoin Core
  pairing: concat left+right, double-SHA256, odd node duplicates itself);
  404 JSON when the txid is not in that block
- `GET /api/v0/search?q=` -> `{"type":"address"|"tx"|"block"|"unknown","query":<str>}`
- `GET /api/v0/stats` -> height, total_txs, address_count

## Verification helpers

`maza_indexer/verify.py` is PURE (stdlib + hashutil only) so it can lift to
a phone later: `verify_merkle_proof(txid, root, branch, pos)` and
`header_hash(header_hex)`.

## addr_tx aggregation semantics

One row per (address, tx), NET flow: `net = SUM(vouts paying A) -
SUM(inputs spent from A)`.  net > 0 -> direction "in", value_sats = net;
net < 0 -> direction "out", value_sats = abs(net); net == 0 (self-transfer)
-> direction "in", value_sats = 0, row kept for history completeness.
`tx_count` = COUNT of the address's addr_tx rows; `balance_sats` = SUM of
signed net, asserted against the history rows on every write.

### Integrity checking and why it is sampled

The signed-sum assertion costs O(rows of that address). Addresses that
transactions touch repeatedly (exchanges, pools) carry tens of thousands of
rows, so asserting every touched address on every block dominated ingest:
measured 2026-12-02 on the live 13 GB database, ingest ran at ~250 ms/block
(~3.6 blocks/s) with the assertion on every write, against ~7 ms/block for the
same code on a small database. The block fetch was ~21 ms and the disk ~1 ms
per random read, so the assertion was the cost.

Current policy:

* addresses with `tx_count <= MAZA_INDEXER_INTEGRITY_MAX_ROWS` are verified on
  **every** block (normal wallets and most addresses);
* expensive addresses are verified on heights divisible by
  `MAZA_INDEXER_INTEGRITY_EVERY` (default 200). Their rows only change when a
  block touches them, so drift on such an address is caught the next time that
  address is touched at a sampled height — not necessarily within a fixed
  number of blocks;
* `MAZA_INDEXER_INTEGRITY_CHECKS_PER_BLOCK` (default 0) additionally verifies
  up to N *expensive* addresses on each non-sampled height (one that is NOT
  divisible by `MAZA_INDEXER_INTEGRITY_EVERY`), rotating through the touched
  set. It is 0 by default because an expensive assert costs O(rows):
  measured on the live 13 GB database at 0.1-7 s per address, so 8 of them
  per block would turn a ~14 h catch-up into weeks. It does NOT bound the
  cheap addresses — those keep the every-block guarantee above;
* a failure rolls the whole window back exactly as before;
* `MAZA_INDEXER_INTEGRITY_EVERY=0` restores verify-everything behaviour.

Full verification on demand. It opens the database `mode=ro` and takes one read
transaction for the whole pass, so it never writes and never sees a torn
snapshot while the crawl is committing. Exit 1 on any drift, offending
addresses as JSON on stdout:

```sh
# run it with the service environment, so it finds the datadir:
set -a; . /etc/maza-indexer.env; set +a

python3 -m maza_indexer --verify-integrity                     # every address
python3 -m maza_indexer --verify-integrity --verify-limit 100  # 100 heaviest
python3 -m maza_indexer --verify-integrity --verify-min-rows 1000
```

Cost is O(rows of each checked address), and the order is heaviest-first. On the
live database the busiest addresses hold 100k-322k history rows each, so
`--verify-limit` on the heaviest ones takes minutes per address — it is an audit
tool for a quiet window, not a routine. For a quick health check, verify a
bounded sample instead (any SQL selection works, e.g. addresses with 100-500
rows): the comparison is `addresses.balance_sats`/`tx_count` against
`SUM(addr_tx)`/`COUNT(*)` for the same address.
