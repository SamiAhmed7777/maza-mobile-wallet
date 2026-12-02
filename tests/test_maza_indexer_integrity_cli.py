"""End-to-end CLI test for `python3 -m maza_indexer --verify-integrity`.

The store-level tests cover the comparison; this one proves the operator-facing
command: JSON on stdout, exit 0 on a clean database, exit 1 on drift, and the
two environment knobs actually reaching the store.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_maza_indexer_core as core  # noqa: E402

from maza_indexer.config import IndexerConfig  # noqa: E402
from maza_indexer.ingest import Ingestor  # noqa: E402
from maza_indexer.store import Store  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ingest(datadir, blocks=12, keep_open=False):
    cfg = IndexerConfig.from_env({
        "MAZA_INDEXER_RPC_URL": "http://127.0.0.1:1",
        "MAZA_INDEXER_RPC_USER": "user",
        "MAZA_INDEXER_RPC_PASSWORD": "s3cret-pw",
        "MAZA_INDEXER_DATADIR": datadir,
        "MAZA_INDEXER_BIND": "127.0.0.1:18711",
        "MAZA_INDEXER_BATCH": "24",
        "MAZA_INDEXER_RATE": "60",
    })
    store = Store(cfg.db_path)
    rpc = core.make_mock_rpc(core.build_chain(), tip=11)
    Ingestor(store, rpc, cfg, poll_seconds=0.001,
             sleep_fn=lambda s: (_ for _ in ()).throw(
                 AssertionError("poll must not run in tests"))).run(max_blocks=blocks)
    if keep_open:
        # Leaving the writer open keeps committed frames in the WAL, which is
        # what the read-only proof has to compare against.
        return cfg, store
    store.close()
    return cfg


def _run_cli(datadir, *extra, env_extra=None):
    env = dict(os.environ)
    env.update({
        "MAZA_INDEXER_RPC_URL": "http://127.0.0.1:1",
        "MAZA_INDEXER_RPC_USER": "user",
        "MAZA_INDEXER_RPC_PASSWORD": "s3cret-pw",
        "MAZA_INDEXER_DATADIR": datadir,
        "MAZA_INDEXER_BIND": "127.0.0.1:18711",
        "PYTHONPATH": REPO,
    })
    env.update(env_extra or {})
    return subprocess.run([sys.executable, "-m", "maza_indexer", *extra],
                          cwd=REPO, env=env, capture_output=True, text=True)


class TestVerifyIntegrityCli(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="maza-verify-cli-")

    def test_clean_database_exits_zero_with_json(self):
        _ingest(self.dir)
        completed = _run_cli(self.dir, "--verify-integrity")
        self.assertEqual(completed.returncode, 0, completed.stderr[-800:])
        summary = json.loads(completed.stdout)
        self.assertGreater(summary["checked"], 0)
        self.assertEqual(summary["failures"], [])

    def test_drift_exits_one_and_names_the_address(self):
        _ingest(self.dir)
        cfg = IndexerConfig.from_env({"MAZA_INDEXER_DATADIR": self.dir})
        store = Store(cfg.db_path)
        try:
            row = store.conn.execute(
                "SELECT address FROM addresses ORDER BY tx_count DESC LIMIT 1").fetchone()
            store.conn.execute("UPDATE addresses SET balance_sats = balance_sats + 7"
                               " WHERE address=?", (row[0],))
            store.conn.commit()
        finally:
            store.close()
        completed = _run_cli(self.dir, "--verify-integrity")
        self.assertEqual(completed.returncode, 1, completed.stderr[-800:])
        summary = json.loads(completed.stdout)
        self.assertEqual([f["address"] for f in summary["failures"]], [row[0]])

    def test_limit_and_min_rows_are_honoured(self):
        _ingest(self.dir)
        completed = _run_cli(self.dir, "--verify-integrity", "--verify-limit", "1")
        self.assertEqual(completed.returncode, 0, completed.stderr[-800:])
        summary = json.loads(completed.stdout)
        self.assertEqual(summary["checked"], 1)

        completed = _run_cli(self.dir, "--verify-integrity", "--verify-min-rows", "999")
        self.assertEqual(completed.returncode, 0, completed.stderr[-800:])
        self.assertEqual(json.loads(completed.stdout)["checked"], 0)

    def test_verify_does_not_write_to_the_database(self):
        """The CLI must be genuinely read-only.

        A writer stays open so committed frames remain in the WAL: both the
        database and the WAL are fingerprinted (SHA-256, size, mtime) before
        and after the CLI runs, and the WAL must exist on both sides — a
        checkpointed-and-removed WAL would make the comparison vacuous.
        """
        _cfg, store = _ingest(self.dir, keep_open=True)
        db = os.path.join(self.dir, "maza_indexer.db")
        wal = db + "-wal"

        def fingerprint(path):
            if not os.path.exists(path):
                return None
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            stat = os.stat(path)
            return (digest, stat.st_size, stat.st_mtime_ns)

        try:
            before = {"db": fingerprint(db), "wal": fingerprint(wal)}
            self.assertIsNotNone(before["wal"],
                                 "expected a WAL holding committed frames")
            completed = _run_cli(self.dir, "--verify-integrity")
            self.assertEqual(completed.returncode, 0, completed.stderr[-800:])
            after = {"db": fingerprint(db), "wal": fingerprint(wal)}
            self.assertEqual(after, before,
                             "verification changed the database or WAL bytes")
        finally:
            store.close()

    def test_environment_knobs_reach_the_config(self):
        cfg = IndexerConfig.from_env({
            "MAZA_INDEXER_DATADIR": self.dir,
            "MAZA_INDEXER_INTEGRITY_EVERY": "7",
            "MAZA_INDEXER_INTEGRITY_MAX_ROWS": "11",
        })
        self.assertEqual(cfg.integrity_every, 7)
        self.assertEqual(cfg.integrity_max_rows, 11)
        # and the defaults when unset
        defaults = IndexerConfig.from_env({"MAZA_INDEXER_DATADIR": self.dir})
        self.assertEqual(defaults.integrity_every, 200)
        self.assertEqual(defaults.integrity_max_rows, 2000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
