"""Per-address aggregation inside one block.

The ingest loop used to compute, for every touched address, a scan of the whole
per-block `nets` dict (O(addresses x rows) per block). On blocks that touch many
addresses that dominated ingest CPU -- measured on the live mainnet crawl at
~2.1M height, where the process sat at 78% CPU doing almost nothing else.

The aggregation is now precomputed in one pass. This test pins the RESULT: with
two transactions in the same block that both touch the same addresses, each
address must still get exactly one running-balance update whose value equals the
signed sum of that address's history rows in that block, and a tx_count equal to
the number of those rows.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from maza_indexer.ingest import Ingestor
from maza_indexer.rpc import MockRpc
from maza_indexer.store import Store

from test_maza_indexer_core import (ADDR_A, ADDR_B, ADDR_C, H_A, H_B, H_C,
                                    SAT, make_tx, make_block, script_p2pkh,
                                    make_config, _rpc_tx, _rpc_block)


def _make_config(datadir):
    return make_config(datadir)


def _build_two_tx_block_chain():
    """genesis -> b1 (A funded) -> b2 with TWO txs touching A and B again."""
    zeros = b"\x00" * 32
    cb0 = make_tx([(zeros, 0xFFFFFFFF, b"\x01\x00")],
                  [(10 * SAT, script_p2pkh(H_A))])
    t1 = make_tx([(cb0["internal"], 0, b"")],
                 [(4 * SAT, script_p2pkh(H_B)),
                  (6 * SAT, script_p2pkh(H_A))])
    # Two transactions in block 2, both touching A and B:
    t2 = make_tx([(t1["internal"], 0, b"")],
                 [(2 * SAT, script_p2pkh(H_A)),
                  (2 * SAT, script_p2pkh(H_B))])
    t3 = make_tx([(t1["internal"], 1, b"")],
                 [(3 * SAT, script_p2pkh(H_B)),
                  (2 * SAT, script_p2pkh(H_A)),
                  (1 * SAT, script_p2pkh(H_C))])

    blocks = []
    prev = zeros
    for height, txs in ((0, [cb0]), (1, [t1]), (2, [t2, t3])):
        blk = make_block(height, prev, txs, 1700000000 + 120 * height)
        blk["rpc_txs"] = [_rpc_tx(t) for t in txs]
        blocks.append(blk)
        from maza_indexer.hashutil import double_sha256
        prev = double_sha256(bytes.fromhex(blk["header_hex"]))
    return blocks


class TestPerAddressAggregation(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="idx-agg")
        self.blocks = _build_two_tx_block_chain()

    def _ingest(self):
        cfg = _make_config(self.dir)
        store = Store(cfg.db_path)
        by_hash = {blk["hash"]: blk for blk in self.blocks}
        rpc = MockRpc({
            "getblockchaininfo": {"chain": "main", "blocks": 2, "headers": 2,
                                  "initialblockdownload": False},
            "getblockhash": lambda p: self.blocks[p[0]]["hash"],
            "getblock": lambda p: _rpc_block(by_hash[p[0]]),
        })
        ing = Ingestor(store, rpc, cfg, poll_seconds=0.001,
                       sleep_fn=lambda s: (_ for _ in ()).throw(
                           AssertionError("poll must not run in tests")))
        ing.run(max_blocks=3)
        return store

    def test_balance_equals_signed_history_sum_per_address(self):
        store = self._ingest()
        try:
            for addr in (ADDR_A, ADDR_B, ADDR_C):
                rows = store.address_history(addr, cap=1000)[0]
                signed = sum(r["value_sats"] if r["direction"] == "in"
                             else -r["value_sats"] for r in rows)
                conn = store.conn  # test-only introspection
                got = conn.execute(
                    "SELECT balance_sats, tx_count FROM addresses"
                    " WHERE address=?", (addr,)).fetchone()
                self.assertIsNotNone(got, addr)
                self.assertEqual(got[0], signed, f"{addr} balance")
                self.assertEqual(got[1], len(rows), f"{addr} tx_count")
        finally:
            store.close()


    def test_bounded_checks_still_leave_clean_bookkeeping(self):
        """A small per-block check budget must not change the data written:
        the full audit still finds zero drift."""
        from maza_indexer.store import Store as _Store
        from maza_indexer.config import IndexerConfig  # noqa: F401
        cfg = make_config(self.dir + "-bounded")
        store = _Store(cfg.db_path, integrity_every=200,
                       integrity_max_rows=2000, integrity_checks_per_block=0)
        by_hash = {blk["hash"]: blk for blk in self.blocks}
        rpc = MockRpc({
            "getblockchaininfo": {"chain": "main", "blocks": 2, "headers": 2,
                                  "initialblockdownload": False},
            "getblockhash": lambda p: self.blocks[p[0]]["hash"],
            "getblock": lambda p: _rpc_block(by_hash[p[0]]),
        })
        ing = Ingestor(store, rpc, cfg, poll_seconds=0.001,
                       sleep_fn=lambda s: (_ for _ in ()).throw(
                           AssertionError("poll must not run in tests")))
        try:
            ing.run(max_blocks=3)
            report = store.verify_integrity()
            self.assertEqual(report["failures"], [])
            self.assertGreater(report["checked"], 0)
        finally:
            store.close()

    def test_two_rows_in_one_block_are_both_counted(self):
        """Block 2 has two txs touching A: tx_count must gain 2, not 1."""
        store = self._ingest()
        try:
            conn = store.conn
            rows = conn.execute(
                "SELECT COUNT(*) FROM addr_tx WHERE address=? AND height=2",
                (ADDR_A,)).fetchone()[0]
            self.assertEqual(rows, 2)
            got = conn.execute(
                "SELECT tx_count FROM addresses WHERE address=?",
                (ADDR_A,)).fetchone()[0]
            total = conn.execute(
                "SELECT COUNT(*) FROM addr_tx WHERE address=?",
                (ADDR_A,)).fetchone()[0]
            self.assertEqual(got, total)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
