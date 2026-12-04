"""The cheap-address guarantee: EVERY cheap touched address is verified on
every block, even when the block touches more addresses than the budget.

This is the regression test for the defect the judge gate found in the
re-grade of 3d7e572 + fd6fc4b (the two commits the backlog loop had marked
`[grade=pending]` because the gate was down): the bounded slice
(`integrity_checks_per_block`) was applied to ALL touched addresses, so a
block touching more than N cheap addresses left the extras unverified -
contradicting the documented policy ("cheap addresses are verified on every
block") and 3d7e572's own commit message. The drift went UNDETECTED, which
is the failure mode that matters.

The counter-test pins the other half: an EXPENSIVE address is still outside
the slice on a non-sampled height, so the catch-up speed the slice bought
is not given back.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_maza_indexer_core as core  # noqa: E402

from maza_indexer.config import IndexerConfig  # noqa: E402
from maza_indexer.ingest import Ingestor  # noqa: E402
from maza_indexer.store import Store  # noqa: E402

N_ADDRESSES = 12      # more than the budget used below (8)
BUDGET = 8


def _config(datadir):
    return IndexerConfig.from_env({
        "MAZA_INDEXER_RPC_URL": "http://127.0.0.1:1",
        "MAZA_INDEXER_RPC_USER": "user",
        "MAZA_INDEXER_RPC_PASSWORD": "s3cret-pw",
        "MAZA_INDEXER_DATADIR": datadir,
        "MAZA_INDEXER_BIND": "127.0.0.1:18711",
        "MAZA_INDEXER_BATCH": "1",
        "MAZA_INDEXER_RATE": "60",
    })


def _wide_chain(n=N_ADDRESSES):
    """Two blocks, each paying N distinct addresses.

    Block 0 creates the addresses; block 1 touches all of them again, so
    the second block's ingest is the one that exercises the slice.
    """
    zeros = b"\x00" * 32
    scripts = [core.script_p2pkh(bytes([i + 1]) * 20) for i in range(n)]
    blocks = []
    prev = zeros
    for h in range(2):
        outs = [(5 * core.SAT, s) for s in scripts]
        # The input script differs per height so the two blocks carry
        # DIFFERENT transactions (an identical tx would be a duplicate
        # txid, which the store refuses by design).
        tx = core.make_tx([(zeros, 0xFFFFFFFF, b"\x01" + bytes([h]))], outs)
        blk = core.make_block(h, prev, [tx], 1700000000 + 120 * h)
        blk["rpc_txs"] = [core._rpc_tx(tx)]
        blocks.append(blk)
        prev = core.double_sha256(bytes.fromhex(blk["header_hex"]))
    return blocks


def _ingestor(store, cfg, blocks):
    rpc = core.make_mock_rpc(blocks, tip=1)
    return Ingestor(store, rpc, cfg, poll_seconds=0.001,
                    sleep_fn=lambda s: (_ for _ in ()).throw(
                        AssertionError("poll must not run in tests")))


class TestCheapAddressEveryBlock(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="maza-cheap-")
        self.cfg = _config(self.dir)
        self.blocks = _wide_chain()

    def _verified_addresses(self, store, max_rows):
        """Ingest block 1 and return the addresses whose assert ran."""
        seen = []
        original = store._assert_address_integrity

        def spy(address):
            seen.append(address)
            return original(address)

        store._assert_address_integrity = spy
        try:
            _ingestor(store, self.cfg, self.blocks).run(max_blocks=1)
        finally:
            store._assert_address_integrity = original
        return seen

    def test_every_cheap_address_is_verified_beyond_the_budget(self):
        """A block touching 12 cheap addresses verifies all 12, not 8."""
        store = Store(self.cfg.db_path, integrity_every=8,
                      integrity_max_rows=100000, integrity_checks_per_block=BUDGET)
        try:
            _ingestor(store, self.cfg, self.blocks).run(max_blocks=1)  # height 0
            seen = self._verified_addresses(store, 100000)            # height 1
            self.assertEqual(
                len(seen), N_ADDRESSES,
                "every cheap touched address must be verified on every "
                "block; the bounded slice is for EXPENSIVE addresses only "
                "(got %d of %d)" % (len(seen), N_ADDRESSES))
            self.assertEqual(len(set(seen)), N_ADDRESSES,
                             "each cheap address verified exactly once")
        finally:
            store.close()

    def test_drift_in_a_cheap_address_beyond_the_budget_is_caught(self):
        """The same block with a drifted balance MUST fail the ingest."""
        from maza_indexer.store import StoreIntegrityError
        store = Store(self.cfg.db_path, integrity_every=8,
                      integrity_max_rows=100000, integrity_checks_per_block=BUDGET)
        try:
            _ingestor(store, self.cfg, self.blocks).run(max_blocks=1)  # height 0
            rows = store.conn.execute(
                "SELECT address FROM addresses ORDER BY address").fetchall()
            self.assertGreater(len(rows), BUDGET)
            # Drift the LAST address in the sorted order - the one a
            # budget-limited scan would never reach.
            store.conn.execute(
                "UPDATE addresses SET balance_sats = balance_sats + 1"
                " WHERE address=?", (rows[-1][0],))
            store.conn.commit()
            with self.assertRaises(StoreIntegrityError):
                _ingestor(store, self.cfg, self.blocks).run(max_blocks=1)
        finally:
            store.close()

    def test_expensive_addresses_stay_bounded(self):
        """The counter-test: expensive addresses ARE still sliced."""
        store = Store(self.cfg.db_path, integrity_every=8,
                      integrity_max_rows=0, integrity_checks_per_block=BUDGET)
        try:
            _ingestor(store, self.cfg, self.blocks).run(max_blocks=1)  # height 0
            seen = self._verified_addresses(store, 0)                 # height 1
            self.assertEqual(len(seen), BUDGET,
                             "the bounded slice must still cap the EXPENSIVE "
                             "addresses (got %d)" % len(seen))
        finally:
            store.close()

    def test_sampled_height_verifies_every_address(self):
        """On a sampled height nothing is sliced."""
        store = Store(self.cfg.db_path, integrity_every=1,
                      integrity_max_rows=0, integrity_checks_per_block=BUDGET)
        try:
            _ingestor(store, self.cfg, self.blocks).run(max_blocks=1)  # height 0
            seen = self._verified_addresses(store, 0)                 # height 1
            self.assertEqual(len(seen), N_ADDRESSES)
        finally:
            store.close()

    def test_config_defaults_are_zero_on_both_construction_paths(self):
        """The knob's default is 0 on BOTH construction paths.

        The judge gate caught the constructor default being left at 8 while
        the from_env fallback was moved to 0 - a direct IndexerConfig(...)
        would then have kept the old value. The expensive slice must be 0
        unless an operator asks for it.
        """
        direct = IndexerConfig(rpc_url="http://127.0.0.1:1", rpc_user="u",
                               rpc_password="p", datadir=self.dir,
                               host="127.0.0.1", port=18711, batch=1, rate=60)
        self.assertEqual(direct.integrity_checks_per_block, 0)
        from_env = IndexerConfig.from_env({
            "MAZA_INDEXER_RPC_URL": "http://127.0.0.1:1",
            "MAZA_INDEXER_RPC_USER": "u",
            "MAZA_INDEXER_RPC_PASSWORD": "p",
            "MAZA_INDEXER_DATADIR": self.dir,
            "MAZA_INDEXER_BIND": "127.0.0.1:18711",
        })
        self.assertEqual(from_env.integrity_checks_per_block, 0)
        # ... and the store's own default agrees.
        store = Store(self.cfg.db_path)
        try:
            self.assertEqual(store.integrity_checks_per_block, 0)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
