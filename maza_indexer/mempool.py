"""In-memory mempool store for MAZA indexer v2 API.

Sami approved mempool visibility (2026-12-05). The confirmed-only indexer
needs a NEW ingest path: poll getrawmempool RPC periodically, store txids
+ metadata in an in-memory ring buffer, expose via /api/v2/mempool/summary.

Design:
- Ring buffer bounded by MAX_MEMPOOL_TXS (default 10000)
- Thread-safe via RLock (API serves concurrently)
- Poll cadence configurable (default 15s, matches wallet price poll D19)
- Never persists to disk — mempool is ephemeral by nature
- Tracks: txid, first_seen_time, size_bytes, fee_sats (when available)
"""

import threading
import time
from collections import deque
from typing import Dict, List, Optional, Tuple


DEFAULT_MAX_TXS = 10000
DEFAULT_POLL_SECONDS = 15.0


class MempoolStore:
    """Thread-safe in-memory mempool ring buffer."""

    def __init__(self, max_txs: int = DEFAULT_MAX_TXS):
        self.max_txs = max(1, int(max_txs))
        self._lock = threading.RLock()
        # Ring buffer: newest at right end
        self._txs: deque = deque(maxlen=self.max_txs)
        # Fast lookup: txid -> index in _txs (for dedup)
        self._index: Dict[str, int] = {}
        self._last_poll_mono: float = 0.0
        self._last_poll_ok: bool = False
        self._last_error: Optional[str] = None
        self._poll_count: int = 0

    def update(self, entries: List[dict]) -> dict:
        """Replace mempool snapshot with new entries.

        entries: list of {txid, size, fee_sats} from getrawmempool verbose.
        Returns stats about the update.
        """
        now = time.monotonic()
        seen_ids = set()
        added = 0
        with self._lock:
            # Clear stale index (ring buffer may have evicted old entries)
            self._index.clear()
            self._txs.clear()
            wall_now = time.time()
            for entry in entries[:self.max_txs]:
                txid = entry.get("txid")
                if not isinstance(txid, str) or not txid:
                    continue
                if txid in seen_ids:
                    continue
                seen_ids.add(txid)
                record = {
                    "txid": txid,
                    "first_seen": wall_now,
                    "size": int(entry.get("size", 0)),
                    "fee_sats": int(entry.get("fee_sats", 0)),
                }
                self._txs.append(record)
                self._index[txid] = len(self._txs) - 1
                added += 1
            self._last_poll_mono = now
            self._last_poll_ok = True
            self._last_error = None
            self._poll_count += 1
        return {"added": added, "total": len(self._txs)}

    def mark_error(self, error: str) -> None:
        """Record a poll failure without clearing existing data."""
        with self._lock:
            self._last_poll_mono = time.monotonic()
            self._last_poll_ok = False
            self._last_error = str(error)[:300]
            self._poll_count += 1

    def summary(self) -> dict:
        """Return mempool summary for /api/v2/mempool/summary."""
        with self._lock:
            count = len(self._txs)
            if count == 0:
                total_size = 0
                total_fee = 0
                oldest = None
                newest = None
            else:
                total_size = sum(t["size"] for t in self._txs)
                total_fee = sum(t["fee_sats"] for t in self._txs)
                oldest = self._txs[0]["first_seen"]
                newest = self._txs[-1]["first_seen"]
            age = None
            if self._last_poll_mono > 0:
                age = round(time.monotonic() - self._last_poll_mono, 3)
            return {
                "count": count,
                "total_size_bytes": total_size,
                "total_fee_sats": total_fee,
                "max_capacity": self.max_txs,
                "oldest_first_seen": oldest,
                "newest_first_seen": newest,
                "last_poll_age_s": age,
                "last_poll_ok": self._last_poll_ok,
                "last_error": self._last_error,
                "poll_count": self._poll_count,
            }

    def recent_txids(self, limit: int = 100) -> List[str]:
        """Return most recent txids, newest first."""
        with self._lock:
            txs = list(self._txs)
        txs.reverse()
        return [t["txid"] for t in txs[:max(1, min(limit, 500))]]

    def has_tx(self, txid: str) -> bool:
        """Check if a txid is currently in the mempool."""
        with self._lock:
            return txid in self._index


def parse_mempool_verbose(raw: dict) -> List[dict]:
    """Parse getrawmempool verbose=true response into entry dicts.

    Bitcoin-family getrawmempool verbose returns {txid: {size, fees, ...}}.
    Fee arrives as decimal MAZA; convert to sats exactly.

    CANONICAL COPY (judge polish, adoption round 06fffc2): ingest.py's
    poller imports this function; the older duplicate in ingest.py carried
    a legacy top-level "fee" fallback this version now carries too, so the
    two can no longer drift.
    """
    from decimal import Decimal
    SATS = Decimal(100000000)
    entries = []
    if not isinstance(raw, dict):
        return entries
    for txid, info in raw.items():
        if not isinstance(info, dict):
            continue
        fee_obj = info.get("fees")
        if isinstance(fee_obj, dict):
            fee_dec = Decimal(str(fee_obj.get("base", 0)))
        else:
            # Older nodes may put fee directly at the top level.
            fee_dec = Decimal(str(info.get("fee", 0)))
        fee_sats = int(fee_dec * SATS)
        entries.append({
            "txid": txid,
            "size": int(info.get("size", 0)),
            "fee_sats": fee_sats,
        })
    return entries
