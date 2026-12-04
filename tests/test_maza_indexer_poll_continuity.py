"""IDX-9e poll-continuity regression (live defect, samihost 2026-12-03).

LIVE DEFECT BEING PINNED
The lean indexer's crawl loop left its polling loop the moment it caught up
with the tip::

    if int(self.load_cursor()["height"]) >= tip:
        break  # caught up; outer loop re-decides crawl vs poll

There is no outer loop -- `while True:` IS the loop -- so that `break`
returned from run(), _run() shut the API down, and the PROCESS EXITED WITH
STATUS 0. The unit was therefore "down" between blocks. The samihost
watchdog (maza-indexer-watchdog) restarted it roughly every minute, and
after three consecutive failed heals it escalated to Telegram ("indexer
down/stalled; 3 consecutive restarts did not recover"). The unit's
`Restart=on-failure` never helped because the exit was CLEAN.

WHY NO TEST CAUGHT IT
Every existing indexer test drives run() with `max_blocks=N` -- a bounded
crawl -- which leaves through the `bounded` break BEFORE the caught-up
branch can be reached. The unbounded path, the one the systemd unit
actually uses (no arguments), had no test at all.

WHAT THIS TEST DOES
It drives the UNBOUNDED path against a fixed-tip chain (a chain that never
grows), with an injected `sleep_fn` that counts polls and raises a
sentinel once the crawler has polled. With the defect, run() returns
before the first sleep and the sentinel never fires.

MockRpc only -- no network in unit tests.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from maza_indexer.ingest import Ingestor, loop_progress_age, \
    reset_loop_progress_for_tests
from maza_indexer.store import Store
from test_maza_indexer_core import build_chain, make_config, make_mock_rpc


class _StopPolling(Exception):
    """Sentinel: the crawler reached the poll path and kept going."""


class TestPollContinuity(unittest.TestCase):
    """The crawl must keep polling after it catches up — never return."""

    def setUp(self):
        reset_loop_progress_for_tests()

    def _ingestor(self, datadir, tip, sleep_fn):
        cfg = make_config(datadir)
        store = Store(cfg.db_path)
        rpc = make_mock_rpc(build_chain(), tip=tip)
        return cfg, store, Ingestor(store, rpc, cfg, poll_seconds=0.001,
                                    sleep_fn=sleep_fn)

    def test_unbounded_run_keeps_polling_after_catching_up(self):
        """The whole chain is ingested, then the crawler must POLL, not return.

        This is the live shape: tip == cursor at the end of the crawl.
        """
        with tempfile.TemporaryDirectory() as datadir:
            polls = []

            def fake_sleep(seconds):
                polls.append(seconds)
                raise _StopPolling()

            _cfg, store, ing = self._ingestor(datadir, tip=11,
                                              sleep_fn=fake_sleep)
            # Without the fix run() RETURNS here and the sentinel never
            # fires -> assertRaises fails -> the defect is caught.
            with self.assertRaises(_StopPolling):
                ing.run()
            self.assertGreaterEqual(
                len(polls), 1,
                "the crawler reached the poll path (it slept at least once)")
            # The chain WAS ingested before the poll: the defect was not
            # "crawl less", it was "crawl then die".
            self.assertEqual(store.tip_height(), 11)
            self.assertEqual(int(ing.load_cursor()["height"]), 11)

    def test_poll_loop_keeps_the_liveness_registry_fresh(self):
        """The stall watchdog reads crawler_progress_age_s; a live poll loop
        must keep it fresh, otherwise a healthy idle indexer looks wedged."""
        with tempfile.TemporaryDirectory() as datadir:
            state = {"polls": 0}

            def fake_sleep(seconds):
                state["polls"] += 1
                if state["polls"] >= 3:
                    raise _StopPolling()

            _cfg, _store, ing = self._ingestor(datadir, tip=11,
                                                sleep_fn=fake_sleep)
            with self.assertRaises(_StopPolling):
                ing.run()
            self.assertGreaterEqual(state["polls"], 3)
            age = loop_progress_age()
            self.assertIsNotNone(age, "the crawl loop must have marked progress")
            self.assertLess(age, 300.0,
                            "progress age must stay under the stall threshold")

    def test_bounded_run_still_returns(self):
        """Guard the other door: max_blocks must still leave the loop."""
        with tempfile.TemporaryDirectory() as datadir:
            def fake_sleep(seconds):
                raise AssertionError("a bounded crawl must not poll")

            _cfg, store, ing = self._ingestor(datadir, tip=11,
                                              sleep_fn=fake_sleep)
            summary = ing.run(max_blocks=5)
            self.assertEqual(summary["crawled"], 5)
            self.assertEqual(int(ing.load_cursor()["height"]), 4)


if __name__ == "__main__":
    unittest.main()
