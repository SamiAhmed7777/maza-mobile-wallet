# MAZA Block Explorer Public API v2

Shared prefix: `/api/v2/`. All responses are JSON. Error format: `{"error": "..."}`.
Rate limiting reuses the existing per-IP token bucket (`MAZA_INDEXER_RATE`, default 60/min).
Money is integer satoshis everywhere (no floats). Mempool data is ephemeral (in-memory only).

## Endpoints

### GET /api/v2/blocks

Paginated block list, newest first.

| Param | Type | Default | Max | Description |
|-------|------|---------|-----|-------------|
| since | int | -1 | — | Return blocks with height > since |
| limit | int | 50 | 100 | Number of blocks to return |

**Response:**
```json
{
  "blocks": [
    {"height": 2, "hash": "...", "merkleroot": "...", "ntx": 5, "time": 1700000240, "difficulty": 2.0}
  ],
  "since": -1,
  "limit": 50,
  "has_more": false
}
```

### GET /api/v2/txs

Paginated transaction IDs for a specific block. Full pagination with explicit total count; no silent truncation.

| Param | Type | Default | Max | Description |
|-------|------|---------|-----|-------------|
| block | int | *required* | — | Block height |
| offset | int | 0 | — | Zero-based offset into the block's tx list |
| limit | int | 100 | 500 | Number of txids to return |

**Response:**
```json
{
  "block_height": 100,
  "block_hash": "...",
  "txids": ["abc...", "def..."],
  "total": 250,
  "offset": 0,
  "limit": 100,
  "has_more": true
}
```

**Errors:**
- `400` — missing or invalid `block` parameter
- `404` — block not indexed

### GET /api/v2/stats/chain

Chain-wide statistics: difficulty history, average block time, supply estimate.

No parameters.

**Response:**
```json
{
  "tip_height": 2500000,
  "current_difficulty": 1.234,
  "avg_block_time_s": 118.5,
  "supply_estimate_sats": 15000000000000,
  "difficulty_history": [
    {"height": 2500000, "difficulty": 1.234, "time": 1700000000}
  ],
  "history_window": 144
}
```

Fields:
- `tip_height`: highest indexed block height
- `current_difficulty`: difficulty of the tip block
- `avg_block_time_s`: mean interval between consecutive blocks over the last 144 blocks (null if < 2 blocks indexed)
- `supply_estimate_sats`: sum of all coinbase outputs (subsidy estimate)
- `difficulty_history`: last 144 blocks' height/difficulty/time, newest first

### GET /api/v2/search

Typed search across addresses, transactions, blocks, and mempool.

| Param | Type | Description |
|-------|------|-------------|
| q | string | Search query (address, txid, block height, or block hash) |

**Response:**
```json
{
  "type": "address",
  "query": "MAddr...",
  "result": {"balance_sats": 100000, "tx_count": 5}
}
```

Possible `type` values:
- `address` — result contains `{balance_sats, tx_count}`
- `tx` — result contains `{height, confirmations}`
- `block` — result contains full block object
- `mempool_tx` — result contains `{in_mempool: true}` (unconfirmed tx in mempool)
- `unknown` — result is null

### GET /api/v2/mempool/summary

In-memory mempool ring buffer statistics. Mempool is polled via `getrawmempool` RPC every 15 seconds (configurable). Data is ephemeral and lost on restart.

No parameters.

**Response:**
```json
{
  "count": 42,
  "total_size_bytes": 10500,
  "total_fee_sats": 42000,
  "max_capacity": 10000,
  "oldest_first_seen": 1700000100.0,
  "newest_first_seen": 1700000200.0,
  "last_poll_age_s": 3.5,
  "last_poll_ok": true,
  "last_error": null,
  "poll_count": 1500
}
```

**Errors:**
- `503` — mempool tracking not enabled (no RPC connection configured)

## Design Notes

- **v0/v1 routes untouched.** The v2 router dispatches first for `/api/v2/*` paths; all other paths fall through to existing handlers.
- **Single rate bucket.** All v2 endpoints share the same per-IP token bucket as v0/v1.
- **Mempool is best-effort.** Poll failures are recorded in `last_error` but never crash the process or clear existing data. The API keeps serving stale mempool data until the next successful poll.
- **Ring buffer bounded.** Mempool stores at most 10,000 entries (configurable). Oldest entries are evicted when capacity is reached.
- **Full pagination.** The `/api/v2/txs` endpoint returns `total` and `has_more` so clients can paginate without guessing. No silent truncation.
- **Supply estimate.** Computed from coinbase outputs (idx=0, vout=0) across all indexed blocks. This is an estimate; it does not account for unindexed genesis coins or fee burns.
