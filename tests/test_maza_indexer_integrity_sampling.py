"""Write-time integrity sampling: the expensive-address policy.

The signed-sum self-check costs O(rows of that address). Exchange addresses
carry tens of thousands of rows, so checking every touched address on every
block dominated ingest on the live database (250 ms/block versus 7 ms/block on
a small one). These tests pin the replacement policy:

  * cheap addresses are still verified on every block;
  * expensive addresses are verified on sampled heights;
  * a full pass is always available on demand and reports drift.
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
from maza_indexer.store import Store, StoreIntegrityError  # noqa: E402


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


def _ingestor(store, cfg):
    rpc = core.make_mock_rpc(core.build_chain(), tip=11)
    return Ingestor(store, rpc, cfg, poll_seconds=0.001,
                    sleep_fn=lambda s: (_ for _ in ()).throw(
                        AssertionError("poll must not run in tests")))


def _corrupt_one_address(store):
    row = store.conn.execute(
        "SELECT address, balance_sats FROM addresses ORDER BY tx_count DESC"
        " LIMIT 1").fetchone()
    store.conn.execute("UPDATE addresses SET balance_sats = balance_sats + 1"
                       " WHERE address=?", (row[0],))
    store.conn.commit()
    return row[0]


def _corrupt_all_addresses(store):
    """Corrupt every row: whichever address the next block touches will fail."""
    store.conn.execute("UPDATE addresses SET balance_sats = balance_sats + 1")
    store.conn.commit()


class TestIntegritySampling(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="maza-integrity-")

    def test_full_pass_is_clean_after_ingest(self):
        cfg = _config(self.dir)
        store = Store(cfg.db_path)
        try:
            _ingestor(store, cfg).run(max_blocks=12)
            summary = store.verify_integrity()
            self.assertGreater(summary["checked"], 0)
            self.assertEqual(summary["failures"], [])
        finally:
            store.close()

    def test_full_pass_reports_drift(self):
        cfg = _config(self.dir)
        store = Store(cfg.db_path)
        try:
            _ingestor(store, cfg).run(max_blocks=12)
            address = _corrupt_one_address(store)
            summary = store.verify_integrity()
            self.assertEqual(len(summary["failures"]), 1)
            self.assertEqual(summary["failures"][0]["address"], address)
        finally:
            store.close()

    def test_expensive_address_is_skipped_between_samples(self):
        """A drift on an expensive address is NOT verified on a block that is
        not a sampled height — this is what makes catch-up fast."""
        cfg = _config(self.dir)
        # Sampled heights are multiples of 8; block 4 is not one of them.
        store = Store(cfg.db_path, integrity_every=8, integrity_max_rows=0)
        try:
            ingestor = _ingestor(store, cfg)
            ingestor.run(max_blocks=4)          # heights 0..3
            _corrupt_all_addresses(store)
            ingestor.run(max_blocks=1)          # height 4: touches a corrupted
                                                # address, not sampled
            self.assertGreater(len(store.verify_integrity()["failures"]), 0)
        finally:
            store.close()

    def test_sampled_height_still_catches_the_drift(self):
        """The same drift IS caught as soon as a sampled height is ingested."""
        cfg = _config(self.dir)
        # Sampled heights are multiples of 4; block 4 is one of them.
        store = Store(cfg.db_path, integrity_every=4, integrity_max_rows=0)
        try:
            ingestor = _ingestor(store, cfg)
            ingestor.run(max_blocks=4)          # heights 0..3
            _corrupt_all_addresses(store)
            with self.assertRaises(StoreIntegrityError):
                ingestor.run(max_blocks=1)      # height 4: sampled
        finally:
            store.close()

    def test_cheap_addresses_are_checked_every_block(self):
        """A normal address (few rows) is still verified on every block."""
        cfg = _config(self.dir)
        store = Store(cfg.db_path, integrity_every=1000, integrity_max_rows=2000)
        try:
            ingestor = _ingestor(store, cfg)
            ingestor.run(max_blocks=2)
            _corrupt_all_addresses(store)
            with self.assertRaises(StoreIntegrityError):
                ingestor.run(max_blocks=1)      # height 2, not a sampled height
        finally:
            store.close()

    def test_sampling_disabled_verifies_everything(self):
        cfg = _config(self.dir)
        store = Store(cfg.db_path, integrity_every=0, integrity_max_rows=0)
        try:
            ingestor = _ingestor(store, cfg)
            ingestor.run(max_blocks=2)
            _corrupt_all_addresses(store)
            with self.assertRaises(StoreIntegrityError):
                ingestor.run(max_blocks=1)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
