"""Offline tests for the public-wallet v1 surface: the per-address UTXO index
(store maintenance through spends and reorgs, the readiness marker, the
one-time backfill) and the two v1 routes (utxos read, broadcast relay).

The chain is the same synthesized 12-block fixture the core/API tests use;
expected figures below are hand-computed from its transaction graph (see
build_chain in test_maza_indexer_core.py):

  A: cb0 pays 5; t1 spends it (A gets 3 back at t1:1); t2 spends t1:1 and
     pays A 3 (self-transfer, net 0); t3 pays A 1.  Unspent: t2:0=3, t3:0=1
     -> balance 4, TWO utxos.
  B: cb1 2 and t1:0 2 both spent by t3; t3:1=2 unspent -> balance 2, ONE.
  C: cb4 5.5 + t3:2 1 -> balance 6.5, TWO utxos.
  D: cb6 5 + five blocks of 5 -> balance 30, SIX utxos.
  E: cb5 5 (p2sh, testnet-version address) -> balance 5, ONE utxo.
"""

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from maza_indexer.api import IndexerApp, serve
from maza_indexer.hashutil import base58check_encode, hash160
from maza_indexer.rpc import RpcError

from test_maza_indexer_core import (ADDR_A, ADDR_B, ADDR_C, ADDR_D, ADDR_E,
                                    ingest_chain)

SAT = 100000000


class StubRpc:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def call(self, method, params=None):
        self.calls.append((method, params))
        if self.error is not None:
            raise self.error
        return self.result


class TestUtxoStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="idx-utxo")
        cls.cfg, cls.store, _ing = ingest_chain(cls._tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.store.close()
        cls._tmp.cleanup()

    def _balance(self, addr):
        s = self.store.address_summary(addr)
        return s["balance_sats"] if s else 0

    def test_index_is_ready_on_a_fresh_db(self):
        self.assertTrue(self.store.utxos_ready())

    def test_hand_computed_utxo_sets(self):
        expect = {ADDR_A: [3 * SAT, 1 * SAT],
                  ADDR_B: [2 * SAT],
                  ADDR_C: [int(5.5 * SAT), 1 * SAT],
                  ADDR_D: [5 * SAT] * 6,
                  ADDR_E: [5 * SAT]}
        for addr, values in expect.items():
            rows, truncated = self.store.utxos_for_address(addr)
            self.assertFalse(truncated, addr)
            self.assertEqual(sorted(r["value_sats"] for r in rows),
                             sorted(values), addr)

    def test_balance_equals_sum_of_unspent_outputs(self):
        # The invariant that makes the index safe to serve: every address's
        # stored balance must equal the sum of its unspent outputs.
        for addr in (ADDR_A, ADDR_B, ADDR_C, ADDR_D, ADDR_E):
            rows, _ = self.store.utxos_for_address(addr)
            self.assertEqual(sum(r["value_sats"] for r in rows),
                             self._balance(addr), addr)

    def test_cap_and_truncated_flag(self):
        rows, truncated = self.store.utxos_for_address(ADDR_D, cap=2)
        self.assertTrue(truncated)
        self.assertEqual(len(rows), 2)
        # largest first
        self.assertEqual([r["value_sats"] for r in rows], [5 * SAT, 5 * SAT])

    def test_backfill_is_idempotent_and_marks_ready(self):
        # Simulate a DB that predates the index: drop the rows + the marker,
        # then backfill and re-check the same hand-computed sets.
        with self.store._lock:
            c = self.store.conn
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM output_addresses")
            c.execute("DELETE FROM counters WHERE name='utxo_index'")
            c.execute("COMMIT")
        self.assertFalse(self.store.utxos_ready())
        n = self.store.backfill_output_addresses(batch=3)
        self.assertGreater(n, 0)
        self.assertTrue(self.store.utxos_ready())
        rows, _ = self.store.utxos_for_address(ADDR_A)
        self.assertEqual(sorted(r["value_sats"] for r in rows),
                         [1 * SAT, 3 * SAT])
        # idempotent: a second pass inserts nothing and keeps readiness
        n2 = self.store.backfill_output_addresses(batch=3)
        self.assertEqual(n2, 0)
        self.assertTrue(self.store.utxos_ready())

    def test_reorg_restores_unspent_state(self):
        # t3 (block 3) spends B's coins and pays C; deleting from height 3
        # must return those prevouts to unspent and drop C's history rows.
        summary = self.store.reorg_delete(3)
        self.assertGreater(summary["blocks"], 0)
        b_rows, _ = self.store.utxos_for_address(ADDR_B)
        self.assertEqual(sorted(r["value_sats"] for r in b_rows),
                         [2 * SAT, 2 * SAT])  # cb1:0 + t1:0 unspent again
        self.assertEqual(sum(r["value_sats"] for r in b_rows),
                         self._balance(ADDR_B))
        c_rows, _ = self.store.utxos_for_address(ADDR_C)
        self.assertEqual(c_rows, [])
        self.assertEqual(self._balance(ADDR_C), 0)
        a_rows, _ = self.store.utxos_for_address(ADDR_A)
        self.assertEqual([r["value_sats"] for r in a_rows], [3 * SAT])
        self.assertEqual(self._balance(ADDR_A), 3 * SAT)


class TestV1Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="idx-v1")
        cls.cfg, cls.store, _ing = ingest_chain(cls._tmp.name)
        cls.app = IndexerApp(cls.store, cls.cfg)
        cls.server = serve(cls.app, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.store.close()
        cls._tmp.cleanup()

    def _req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, (json.loads(raw.decode()) if raw else None)
        finally:
            conn.close()

    # -- utxos -----------------------------------------------------------
    def _raw(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body)
            resp = conn.getresponse()
            return resp.status, resp.getheader("Content-Type"), resp.read()
        finally:
            conn.close()

    # -- batched wallet read ---------------------------------------------
    def test_wallet_batch_returns_per_address_reads(self):
        body = json.dumps({"addresses": [ADDR_A, ADDR_B, ADDR_A]}).encode()
        status, obj = self._req("POST", "/api/v1/wallet", body=body)
        self.assertEqual(status, 200)
        self.assertEqual(obj["height"], 11)
        self.assertEqual(sorted(obj["addresses"].keys()), sorted([ADDR_A, ADDR_B]))
        self.assertEqual(obj["addresses"][ADDR_A]["balance_sats"], 4 * SAT)
        self.assertEqual(sorted(u["value_sats"] for u in
                                obj["addresses"][ADDR_A]["utxos"]),
                         [1 * SAT, 3 * SAT])
        self.assertEqual(obj["addresses"][ADDR_B]["balance_sats"], 2 * SAT)
        # history rows carry direction + sats, newest first
        txs = obj["addresses"][ADDR_A]["txs"]
        self.assertTrue(txs)
        self.assertIn(txs[0]["direction"], ("in", "out"))
        self.assertIsInstance(txs[0]["value_sats"], int)

    def test_wallet_batch_validation(self):
        for payload in ({"addresses": []},
                        {"addresses": ["bad"]},
                        {"addresses": ["M" + "1" * 40]},
                        {"addresses": ["%s" % ADDR_A] * 101},
                        {}):
            status, obj = self._req("POST", "/api/v1/wallet",
                                    body=json.dumps(payload).encode())
            self.assertEqual(status, 400, payload)
            self.assertIn("error", obj)
        status, _ = self._req("POST", "/api/v1/wallet", body=b"not json")
        self.assertEqual(status, 400)

    def test_wallet_batch_unbuilt_index_is_503(self):
        with self.store._lock:
            c = self.store.conn
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM counters WHERE name='utxo_index'")
            c.execute("COMMIT")
        try:
            status, obj = self._req("POST", "/api/v1/wallet",
                                    body=json.dumps({"addresses": [ADDR_A]}).encode())
            self.assertEqual(status, 503)
        finally:
            with self.store._lock:
                c = self.store.conn
                c.execute("BEGIN IMMEDIATE")
                c.execute("INSERT INTO counters(name, value)"
                          " VALUES('utxo_index', 1)")
                c.execute("COMMIT")

    # -- QR ---------------------------------------------------------------
    def test_qr_png(self):
        status, ctype, raw = self._raw("GET", "/api/v1/qr/" + ADDR_A)
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "image/png")
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(raw), 200)

    def test_qr_with_amount_and_validation(self):
        status, ctype, raw = self._raw(
            "GET", "/api/v1/qr/" + ADDR_A + "?amount=1.5")
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
        status, _, _ = self._raw("GET", "/api/v1/qr/" + ADDR_A + "?amount=1.123456789")
        self.assertEqual(status, 400)
        status, _, _ = self._raw("GET", "/api/v1/qr/not-an-address")
        self.assertEqual(status, 400)

    def test_utxos_for_a(self):
        status, obj = self._req("GET", "/api/v1/utxos/" + ADDR_A)
        self.assertEqual(status, 200)
        self.assertEqual(obj["address"], ADDR_A)
        self.assertEqual(obj["balance_sats"], 4 * SAT)
        self.assertEqual(sorted(u["value_sats"] for u in obj["utxos"]),
                         [1 * SAT, 3 * SAT])
        self.assertFalse(obj["truncated"])
        for u in obj["utxos"]:
            self.assertEqual(len(u["txid"]), 64)
            self.assertIsInstance(u["vout"], int)

    def test_utxos_unknown_but_valid_address_is_empty_200(self):
        fresh = base58check_encode(50, hash160(b"v1-nobody"))
        status, obj = self._req("GET", "/api/v1/utxos/" + fresh)
        self.assertEqual(status, 200)
        self.assertEqual(obj["balance_sats"], 0)
        self.assertEqual(obj["utxos"], [])

    def test_utxos_invalid_address_is_400(self):
        status, obj = self._req("GET", "/api/v1/utxos/not-an-address")
        self.assertEqual(status, 400)
        self.assertIn("error", obj)

    def test_utxos_unbuilt_index_is_503(self):
        with self.store._lock:
            c = self.store.conn
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM counters WHERE name='utxo_index'")
            c.execute("COMMIT")
        try:
            status, obj = self._req("GET", "/api/v1/utxos/" + ADDR_A)
            self.assertEqual(status, 503)
            self.assertIn("utxo", obj["error"])
        finally:
            with self.store._lock:
                c = self.store.conn
                c.execute("BEGIN IMMEDIATE")
                c.execute("INSERT INTO counters(name, value)"
                          " VALUES('utxo_index', 1)")
                c.execute("COMMIT")

    # -- broadcast -------------------------------------------------------
    def test_broadcast_relays_and_returns_txid(self):
        stub = StubRpc(result="ab" * 32)
        self.app.rpc = stub
        try:
            body = json.dumps({"hex": "0100000000"}).encode()
            status, obj = self._req("POST", "/api/v1/broadcast", body=body,
                                    headers={"Content-Type": "application/json"})
            self.assertEqual(status, 200)
            self.assertEqual(obj["txid"], "ab" * 32)
            self.assertEqual(stub.calls[0][0], "sendrawtransaction")
            self.assertEqual(stub.calls[0][1], ["0100000000"])
        finally:
            self.app.rpc = None

    def test_broadcast_daemon_rejection_is_400(self):
        self.app.rpc = StubRpc(error=RpcError("rpc sendrawtransaction error: "
                                              "{\"code\":-26,\"message\":"
                                              "\"txn-mempool-conflict\"}"))
        try:
            status, obj = self._req("POST", "/api/v1/broadcast",
                                    body=json.dumps({"hex": "00"}).encode())
            self.assertEqual(status, 400)
            self.assertIn("conflict", obj["error"])
        finally:
            self.app.rpc = None

    def test_broadcast_without_relay_is_503(self):
        self.app.rpc = None
        status, obj = self._req("POST", "/api/v1/broadcast",
                                body=json.dumps({"hex": "00"}).encode())
        self.assertEqual(status, 503)
        self.assertIn("relay", obj["error"])

    def test_broadcast_rejects_non_hex_and_bad_json(self):
        self.app.rpc = StubRpc(result="ab" * 32)
        try:
            status, _ = self._req("POST", "/api/v1/broadcast",
                                  body=b"not json")
            self.assertEqual(status, 400)
            status, _ = self._req("POST", "/api/v1/broadcast",
                                  body=json.dumps({"hex": "zz"}).encode())
            self.assertEqual(status, 400)
            status, _ = self._req("POST", "/api/v1/broadcast",
                                  body=json.dumps({"hex": "abc"}).encode())
            self.assertEqual(status, 413)
        finally:
            self.app.rpc = None

    def test_post_elsewhere_is_405(self):
        status, obj = self._req("POST", "/api/v0/address/" + ADDR_A, body=b"")
        self.assertEqual(status, 405)
        self.assertIn("error", obj)

    def test_oversized_body_is_413(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.putrequest("POST", "/api/v1/broadcast")
            conn.putheader("Content-Length", "70000")
            conn.endheaders()
            resp = conn.getresponse()
            self.assertEqual(resp.status, 413)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
