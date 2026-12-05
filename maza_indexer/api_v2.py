"""MAZA Block Explorer Public API v2 routes.

Shared /api/v2/ prefix, single rate bucket (reuses existing RateLimiter).
All responses are JSON. Error format matches v0/v1: {"error": "..."}.
Pagination uses offset/limit with explicit has_more flags; no silent
truncation. Money is int sats everywhere (no floats).

Routes:
  GET /api/v2/blocks?since=&limit=      paginated blocks, cap 100
  GET /api/v2/txs?block=&offset=&limit= paginated txids, cap 500
  GET /api/v2/stats/chain               difficulty history, avg time, supply
  GET /api/v2/search?q=                 typed search results
  GET /api/v2/mempool/summary           in-memory mempool ring buffer stats
"""

from typing import Optional, Tuple
from urllib.parse import parse_qs, urlsplit


def _parse_int(value: str, default: int, minimum: int = 0,
               maximum: Optional[int] = None) -> int:
    """Parse a query param as int with bounds; return default on failure."""
    if not value or not value.strip():
        return default
    try:
        n = int(value.strip())
    except (ValueError, TypeError):
        return default
    n = max(minimum, n)
    if maximum is not None:
        n = min(maximum, n)
    return n


class V2Router:
    """Dispatch for /api/v2/* routes. Stateless; reads from store + mempool."""

    def __init__(self, store, mempool_store=None):
        self.store = store
        self.mempool = mempool_store

    def route(self, method: str, path: str) -> Optional[Tuple[int, object]]:
        """Return (status, body) for v2 paths, or None if not a v2 path."""
        base = path.split("?", 1)[0]
        if not base.startswith("/api/v2/"):
            return None
        if method != "GET":
            return 405, {"error": "method not allowed"}

        suffix = base[len("/api/v2/"):]

        if suffix == "blocks":
            return self._blocks(path)
        if suffix == "txs":
            return self._txs(path)
        if suffix == "stats/chain":
            return self._stats_chain()
        if suffix == "search":
            return self._search(path)
        if suffix == "mempool/summary":
            return self._mempool_summary()

        return 404, {"error": "not found"}

    def _blocks(self, path: str) -> Tuple[int, dict]:
        """GET /api/v2/blocks?since=<height>&limit=<n> (cap 100)."""
        qs = parse_qs(urlsplit(path).query)
        since = _parse_int((qs.get("since") or [""])[0], default=-1,
                           minimum=-1)
        limit = _parse_int((qs.get("limit") or [""])[0], default=50,
                           minimum=1, maximum=100)
        blocks, has_more = self.store.blocks_since(since, limit)
        return 200, {
            "blocks": blocks,
            "since": since,
            "limit": limit,
            "has_more": has_more,
        }

    def _txs(self, path: str) -> Tuple[int, dict]:
        """GET /api/v2/txs?block=<height>&offset=<n>&limit=<n> (cap 500)."""
        qs = parse_qs(urlsplit(path).query)
        block_str = (qs.get("block") or [""])[0]
        if not block_str or not block_str.strip().isdigit():
            return 400, {"error": "block height required"}
        height = int(block_str.strip())
        offset = _parse_int((qs.get("offset") or [""])[0], default=0,
                            minimum=0)
        limit = _parse_int((qs.get("limit") or [""])[0], default=100,
                           minimum=1, maximum=500)
        # Verify block exists
        b = self.store.block_by_height(height)
        if b is None:
            return 404, {"error": "block not indexed"}
        txids, total, has_more = self.store.block_txids_paginated(
            height, offset, limit)
        return 200, {
            "block_height": height,
            "block_hash": b["hash"],
            "txids": txids,
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": has_more,
        }

    def _stats_chain(self) -> Tuple[int, dict]:
        """GET /api/v2/stats/chain."""
        stats = self.store.chain_stats()
        return 200, stats

    def _search(self, path: str) -> Tuple[int, dict]:
        """GET /api/v2/search?q=<query>."""
        qs = parse_qs(urlsplit(path).query)
        q = (qs.get("q") or [""])[0]
        result = self.store.search_v2(q)
        # Also check mempool for unconfirmed txids
        if (result["type"] == "unknown" and self.mempool is not None
                and q and self.mempool.has_tx(q)):
            result = {"type": "mempool_tx", "query": q,
                      "result": {"in_mempool": True}}
        return 200, result

    def _mempool_summary(self) -> Tuple[int, dict]:
        """GET /api/v2/mempool/summary."""
        if self.mempool is None:
            return 503, {"error": "mempool tracking not enabled"}
        return 200, self.mempool.summary()
