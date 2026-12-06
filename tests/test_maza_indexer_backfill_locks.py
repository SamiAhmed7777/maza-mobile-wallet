"""M35 regression pins: maintenance writers must not starve the ingest
writer.

The live incident (2026-12-05, samihost 24GB db, INSC-2-b deploy):
``backfill_inscriptions`` parsed INSIDE ``BEGIN IMMEDIATE`` -- one batch
held the SQLite write lock ~10s, the ingest writer's 5s busy_timeout
expired, ``add_blocks_window`` raised OperationalError, the service
exited 1 and systemd restarted it every ~11s (NRestarts 25+).  Three
pins here, one per defect half:

- pins M35(a): the backfill's read+parse phase holds NO write lock, so
  a crawl window written WHILE a batch is mid-parse succeeds
  immediately (the pre-fix code held the lock through the whole batch,
  so this write had to wait out the injected hold and raised);
- pins M35(b): ``add_blocks_window`` QUEUES for the write lock (the
  shared 24x5s rule) instead of crashing when a foreign writer holds
  it past the busy_timeout;
- pins the M35 reorg guard: a cursor invalidated UNDER a running
  backfill aborts the run loud instead of writing rows for txs the
  reorg deleted.

Tiny-store versions of the first two tests passed vacuously (the
backfill committed before the window write contended), so the fixture
carries batch-scale row counts AND the contention is injected
deterministically (an event + a hold in the patchable read/parse
phase), not by luck-scheduled thread timing.

Vectors are synthetic raw serializations built with the shared fixture
helpers (test_maza_indexer_core) -- real byte shapes, no network.
"""

import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from maza_indexer import store as store_mod
from maza_indexer.ingest import parse_script
from maza_indexer.store import Store

from test_maza_indexer_core import (
    ADDR_A,
    H_A,
    SAT,
    _rpc_vouts,
    double_sha256,
    make_block,
    make_tx,
    script_opret,
    script_p2pkh,
)


TXS_PER_BLOCK = 300
BLOCKS = 2  # 600 stored txs >= one realistic backfill batch's workload


def _tx_dict(tx):
    """The parse_txs shape for a fixture tx -- WITHOUT the
    "inscriptions" key, i.e. exactly the pre-reader stored state the
    backfill exists to fill."""
    vouts = []
    for n, o in enumerate(_rpc_vouts(tx)):
        script = o["scriptPubKey"]["hex"]
        stype, addrs = parse_script(script)
        vouts.append({"vout": n, "addresses": addrs,
                      "value_sats": int(round(o["value"] * 1e8)),
                      "script_type": stype})
    return {"txid": tx["txid"], "hex": tx["hex"], "vouts": vouts,
            "vins": []}


def _fixture_blocks(blocks=BLOCKS, txs_per_block=TXS_PER_BLOCK):
    """Synthetic chain: every tx is a coinbase-style tx paying ADDR_A;
    block 0's first coinbase also carries an OP_RETURN so the backfill
    extracts at least one real inscription row."""
    out = []
    prev = b"\x00" * 32
    for h in range(blocks):
        txs = []
        for i in range(txs_per_block):
            outs = [(5 * SAT, script_p2pkh(H_A))]
            if h == 0 and i == 0:
                outs.append((0, script_opret(b"M35 fixture")))
            txs.append(make_tx([(b"\x00" * 32, 0xFFFFFFFF,
                                 bytes([1, h]) + i.to_bytes(2, "big"))],
                               outs))
        blk = make_block(h, prev, txs, 1700000000 + 120 * h)
        blk["tx_dicts"] = [_tx_dict(t) for t in txs]
        out.append(blk)
        prev = double_sha256(bytes.fromhex(blk["header_hex"]))  # internal
    return out


def _window_record(blk):
    """The add_blocks_window record shape for a fixture block."""
    return {"height": blk["height"], "hash": blk["hash"],
            "header_hex": blk["header_hex"], "merkleroot": blk["merkleroot"],
            "ntx": len(blk["tx_dicts"]), "time": blk["time"],
            "difficulty": 4.0, "txs": blk["tx_dicts"]}


def _make_store(tmp, name="idx.sqlite"):
    return Store(os.path.join(tmp.name, name))


class M35BackfillLocks(unittest.TestCase):
    """Each test names the live defect it pins; see the module docstring."""

    def test_window_write_succeeds_while_backfill_parses(self):
        """M35(a): mid-parse backfill holds no write lock.

        Pre-fix, the parse ran inside BEGIN IMMEDIATE, so the window
        write below had to wait out the whole injected hold (> the 5s
        busy_timeout) and raised OperationalError into a restart loop.
        Post-fix the window commits while the backfill is still
        parsing, and the backfill finishes afterwards."""
        tmp = tempfile.TemporaryDirectory(prefix="idx-m35a")
        self.addCleanup(tmp.cleanup)
        blocks = _fixture_blocks()
        service = _make_store(tmp, "svc.sqlite")
        service.add_blocks_window([_window_record(b) for b in blocks])

        runner = _make_store(tmp, "svc.sqlite")
        inside = threading.Event()
        release = threading.Event()
        real = store_mod.Store._read_and_parse_inscription_batch

        def slow_read(store_self, cursor, batch):
            inside.set()
            # Injected "cold D-state read" latency: 6s > the 5s
            # busy_timeout, held with NO lock taken.
            release.wait(timeout=60)
            return real(store_self, cursor, batch)

        store_mod.Store._read_and_parse_inscription_batch = slow_read
        self.addCleanup(setattr, store_mod.Store,
                        "_read_and_parse_inscription_batch", real)

        result = {}

        def run_backfill():
            try:
                runner.backfill_inscriptions()
                result["err"] = None
            except Exception as exc:  # noqa: BLE001 - asserted below
                result["err"] = exc

        t = threading.Thread(target=run_backfill, daemon=True)
        t.start()
        self.assertTrue(inside.wait(timeout=15),
                        "backfill never reached its parse phase")
        # The backfill is now mid-batch.  This must NOT raise -- and
        # pre-M35(a) it DID (the injected hold was inside the write
        # transaction).  The window extends the stored chain (next
        # height, correct prev hash -- the store refuses anything else).
        ext_tx = make_tx([(b"\x00" * 32, 0xFFFFFFFF, b"\x01\xff\xff")],
                         [(5 * SAT, script_p2pkh(H_A))])
        ext_blk = make_block(
            len(blocks),
            double_sha256(bytes.fromhex(blocks[-1]["header_hex"])),
            [ext_tx], blocks[-1]["time"] + 120)
        service.add_blocks_window([_window_record(
            {**ext_blk, "tx_dicts": [_tx_dict(ext_tx)]})])
        release.set()
        t.join(timeout=60)
        self.assertFalse(t.is_alive(), "backfill thread hung")
        self.assertIsNone(result["err"], f"backfill raised: {result['err']}")
        # The backfill still did its full job on the stored chain.
        counters = runner.counts()
        self.assertGreaterEqual(counters["inscriptions"], 1)
        self.assertTrue(runner.inscriptions_ready())

    def test_window_write_queues_when_write_lock_held(self):
        """M35(b): the ingest writer queues instead of crashing.

        A foreign connection holds BEGIN IMMEDIATE past the 5s
        busy_timeout (the backfill-batch shape); add_blocks_window must
        acquire the lock through the 24x5s queue rule and succeed after
        the holder releases.  Pre-M35(b) this raised OperationalError
        and systemd restarted the unit ~every 11s."""
        tmp = tempfile.TemporaryDirectory(prefix="idx-m35b")
        self.addCleanup(tmp.cleanup)
        service = _make_store(tmp, "svc.sqlite")
        blocks = _fixture_blocks(blocks=1, txs_per_block=2)
        record = _window_record(blocks[0])

        holder = sqlite3.connect(service.path, isolation_level=None)
        self.addCleanup(holder.close)
        holder.execute("PRAGMA busy_timeout=5000")
        holder.execute("BEGIN IMMEDIATE")
        # A real write so the hold is unambiguous on every sqlite build.
        holder.execute(
            "INSERT INTO counters(name, value) VALUES('m35_hold', 1)")

        done = {}

        def write_window():
            try:
                service.add_blocks_window([record])
                done["ok"] = True
            except Exception as exc:  # noqa: BLE001 - asserted below
                done["err"] = exc

        t = threading.Thread(target=write_window, daemon=True)
        t.start()
        time.sleep(6.0)  # hold the write lock past busy_timeout (5s)
        holder.execute("ROLLBACK")
        t.join(timeout=90)
        self.assertFalse(t.is_alive(), "window write thread hung")
        self.assertNotIn("err", done,
                         f"window write raised instead of queueing: "
                         f"{done.get('err')}")
        self.assertTrue(done.get("ok"))

    def test_backfill_aborts_when_cursor_invalidated_under_it(self):
        """M35 reorg guard: cursor deleted under a running backfill ->
        loud ValueError, zero rows written for the stale batch.

        _reorg_delete_locked deletes the inscriptions_backfill_cursor
        row on every reorg (INSC-2 r2 polish).  Pre-guard, the resumed
        run wrote rows for txs the reorg had deleted (orphaned at stale
        heights) and advanced the cursor past the reorg region,
        silently skipping it on later passes."""
        tmp = tempfile.TemporaryDirectory(prefix="idx-m35c")
        self.addCleanup(tmp.cleanup)
        blocks = _fixture_blocks()
        store = _make_store(tmp, "svc.sqlite")
        store.add_blocks_window([_window_record(b) for b in blocks])

        # Batch 1 completes healthy: cursor 0 == stored (absent -> 0).
        first = store.backfill_inscriptions(batch=1)
        self.assertGreaterEqual(first, 1)  # the OP_RETURN coinbase row
        cursor_after_first = store._backfill_cursor()
        self.assertGreater(cursor_after_first, 0)
        count_after_first = store.counts()["inscriptions"]

        # Simulate the reorg invalidation happening UNDER the next
        # run: the patched read phase deletes the cursor row (exactly
        # what _reorg_delete_locked does) BEFORE the write phase runs.
        real = store_mod.Store._read_and_parse_inscription_batch
        raw = sqlite3.connect(store.path, isolation_level=None)
        self.addCleanup(raw.close)

        def reorg_mid_run(store_self, cursor, batch):
            rows_and_parsed = real(store_self, cursor, batch)
            raw.execute("DELETE FROM counters WHERE"
                        " name='inscriptions_backfill_cursor'")
            return rows_and_parsed

        store_mod.Store._read_and_parse_inscription_batch = reorg_mid_run
        self.addCleanup(setattr, store_mod.Store,
                        "_read_and_parse_inscription_batch", real)

        with self.assertRaises(ValueError) as ctx:
            store.backfill_inscriptions(batch=2)
        self.assertIn("cursor moved under the run", str(ctx.exception))
        # Nothing from the aborted batch landed.
        self.assertEqual(store.counts()["inscriptions"], count_after_first)
        # And a healthy run afterwards works from the invalidated (0)
        # cursor: idempotent rescans, ready marker set at the end.
        store_mod.Store._read_and_parse_inscription_batch = real
        store.backfill_inscriptions()
        self.assertTrue(store.inscriptions_ready())


if __name__ == "__main__":
    unittest.main()
