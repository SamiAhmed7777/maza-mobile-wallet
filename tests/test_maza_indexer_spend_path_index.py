"""M34 spend-path index pin (live-wedge fix 2026-12-05).

The ingest spend path runs
  UPDATE output_addresses SET spent_height=? WHERE txid=? AND vout=?
inside every block window. The table PK leads with `address` and the only
index was (address, spent_height) -- built for the UTXO read -- so the
spend UPDATE FULL-SCANNED the table per input: on the live db (13.3M rows)
that measured 100% CPU for 25+ min on ONE window and froze the cursor
~1111 blocks behind for ~19h, while the 300s stall watchdog's heal-restarts
cancelled the all-or-nothing window on every heal (doom loop).

Fix: the schema bootstrap creates
  CREATE INDEX IF NOT EXISTS output_addresses_txid_vout
      ON output_addresses(txid, vout)
at every open, so existing dbs migrate in place (counters-backfill pattern).

These tests pin the PLAN, because a tiny-store fixture cannot see a cost
class: EXPLAIN QUERY PLAN on the exact statement the store executes must
SHOW SEARCH ... USING INDEX output_addresses_txid_vout and never SCAN
output_addresses -- on a live-db-shaped fixture (the ingested chain plus
synthetic bulk rows across many addresses, mixed spent/unspent), on a
fresh db, and on a legacy db reopened after the index was dropped.
"""

import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from maza_indexer.store import Store

from test_maza_indexer_core import ingest_chain

SPEND_SQL = ("UPDATE output_addresses SET spent_height=?"
             " WHERE txid=? AND vout=?")
INDEX_NAME = "output_addresses_txid_vout"

# Live-db shape: the chain fixture alone is tiny (a planner would still
# pick the index for an equality, but the shape must resemble production,
# where output_addresses carries millions of rows across many addresses
# with a spent/unspent mix). 4000 synthetic rows over 200 addresses is
# cheap (~seconds) and gives the planner a real multi-address, mixed-
# state table to plan against.
_BULK_ROWS = 4000
_BULK_ADDRS = 200


def _index_names(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index'"
        " AND tbl_name='output_addresses'").fetchall()
    return sorted(r[0] for r in rows)


def _seed_live_shape(conn):
    """Insert synthetic (address, txid, vout) rows: unspent first, a
    third of them spent, mirroring the live table's mix."""
    rows = []
    for i in range(_BULK_ROWS):
        addr = "Mbulk%04d" % (i % _BULK_ADDRS)
        txid = "%064x" % (0xB1000000 + i)
        spent = 500 + i if i % 3 == 0 else None
        rows.append((addr, txid, 0, 1000 + i, spent))
    conn.executemany(
        "INSERT INTO output_addresses(address, txid, vout, value_sats,"
        " spent_height) VALUES(?,?,?,?,?)", rows)
    conn.commit()


def _plan_details(conn, sql, params=None):
    if params is None:
        # The spend UPDATE is parameterized; the PLAN does not depend on
        # the bound values (equality lookups), so representative dummies
        # satisfy the bindings.
        params = (0, "x" * 64, 0)
    return [row[-1] for row in
            conn.execute("EXPLAIN QUERY PLAN " + sql,
                         params).fetchall()]


def _assert_indexed_plan(testcase, conn, sql=SPEND_SQL, params=None):
    details = _plan_details(conn, sql, params)
    testcase.assertTrue(details, "EXPLAIN QUERY PLAN returned no rows")
    using = [d for d in details if "USING INDEX %s" % INDEX_NAME in d]
    testcase.assertTrue(
        using, "plan does not use %s; details=%r" % (INDEX_NAME, details))
    for d in details:
        testcase.assertNotIn(
            "SCAN output_addresses", d,
            "spend path scans output_addresses; details=%r" % (details,))


class TestSpendPathIndex(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="idx-spend-idx")
        self.cfg, self.store, _ing = ingest_chain(self._tmp.name)
        _seed_live_shape(self.store.conn)

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def test_fresh_db_creates_spend_path_index(self):
        self.assertIn(INDEX_NAME, _index_names(self.store.conn))

    def test_spend_update_plan_searches_not_scans(self):
        """The scan-shape pin on the EXACT SQL the spend path executes."""
        _assert_indexed_plan(self, self.store.conn)

    def test_update_through_index_matches_exactly_one_row(self):
        """Semantics unchanged: the spend UPDATE still matches exactly the
        one (txid, vout) row (rowcount 1), not a broader set the index
        might silently select. Fixture chain block 3 spends prevout
        (cb0, 0) -> re-marking it with a new height must touch one row."""
        row = self.store.conn.execute(
            "SELECT txid, vout, spent_height FROM output_addresses"
            " WHERE spent_height IS NOT NULL AND vout=0 LIMIT 1").fetchone()
        self.assertIsNotNone(row, "fixture produced no spent output row")
        txid, vout, old_h = row
        new_h = old_h + 1
        cur = self.store.conn.execute(SPEND_SQL, (new_h, txid, vout))
        self.assertEqual(cur.rowcount, 1)
        self.store.conn.commit()
        back = self.store.conn.execute(
            "SELECT spent_height FROM output_addresses"
            " WHERE txid=? AND vout=?", (txid, vout)).fetchone()[0]
        self.assertEqual(back, new_h)

    def test_legacy_db_without_index_migrates_at_open(self):
        """A pre-upgrade db (index absent -- the live db's exact state
        before the 2026-12-05 hotpatch) must migrate at open: reopen
        recreates the index and the plan is indexed again."""
        self.store.conn.execute("DROP INDEX %s" % INDEX_NAME)
        self.store.conn.commit()
        self.assertNotIn(INDEX_NAME, _index_names(self.store.conn))
        self.store.close()
        reopened = Store(self.cfg.db_path)
        try:
            self.assertIn(INDEX_NAME, _index_names(reopened.conn))
            _assert_indexed_plan(self, reopened.conn)
        finally:
            reopened.close()

    def test_reopen_is_noop_and_keeps_index(self):
        """Second open (the every-open bootstrap) keeps the index in place
        and the plan indexed -- migration must not be one-open-only."""
        self.store.close()
        reopened = Store(self.cfg.db_path)
        try:
            self.assertIn(INDEX_NAME, _index_names(reopened.conn))
            _assert_indexed_plan(self, reopened.conn)
        finally:
            reopened.close()

    def test_sibling_utxo_read_plan_still_indexed(self):
        """The new index must not disturb the UTXO read path
        (WHERE address=? AND spent_height IS NULL): still SEARCH via the
        (address, spent_height) index, never a scan."""
        sql = ("SELECT txid, vout, value_sats FROM output_addresses"
               " WHERE address=? AND spent_height IS NULL")
        details = _plan_details(self.store.conn, sql,
                                params=("Mbulk0000",))
        self.assertTrue(details, "EXPLAIN QUERY PLAN returned no rows")
        for d in details:
            self.assertNotIn("SCAN output_addresses", d,
                             "UTXO read scans; details=%r" % (details,))
        self.assertTrue(
            any("output_addresses_live" in d for d in details),
            "UTXO read lost its index; details=%r" % (details,))


class TestSchemaLinePresent(unittest.TestCase):
    """Source pin: the bootstrap carries the CREATE INDEX line (the plan
    tests catch removal on any fixture db; this names the line for a
    reader without running the store)."""

    def test_store_py_bootstrap_has_the_index_line(self):
        path = os.path.join(os.path.dirname(__file__), "..",
                            "maza_indexer", "store.py")
        with open(path, "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn(
            "CREATE INDEX IF NOT EXISTS %s\"\n"
            "                  \" ON output_addresses(txid, vout)"
            % INDEX_NAME, src)


if __name__ == "__main__":
    unittest.main()
