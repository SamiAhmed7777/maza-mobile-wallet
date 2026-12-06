"""Inscription reader, Phase 1: detection + storage (read-only).

Covers maza_indexer/inscriptions.py (pure parser) and the store's
`inscriptions` table path:

- push parsing incl. PUSHDATA1/2/4 and truncated-push leniency;
- OP_RETURN payload concatenation and the not-first-byte refusals;
- OP_FALSE OP_IF..OP_ENDIF envelope extraction with byte offsets
  (UNIQUE source_index), nested-branch depth, OP_ELSE stop, unclosed and
  empty envelopes;
- content sniff families + the never-raise contract on hostile input;
- the PRODUCTION path end to end: ingest.parse_txs -> store._insert_block_
  locked, using the shared 12-block fixture whose genesis coinbase
  carries a REAL OP_RETURN output (script_opret(b"I1 genesis")), plus a
  hand-built one-block chain carrying an envelope scriptSig;
- counter coherence (counts() agrees with the table) after ingest,
  idempotent replay, and reorg_delete;
- legacy-DB migration: a pre-inscriptions database gains the table and
  the counter row at reopen (CREATE TABLE IF NOT EXISTS + the counters
  backfill), never a counts() StoreIntegrityError.

Vectors are synthetic raw serializations built with the shared fixture
helpers (test_maza_indexer_core) -- real byte shapes, no network.  The
fixture's OP_RETURN output flows through the same parse_txs path the
live crawler uses.
"""

import hashlib
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from maza_indexer.inscriptions import (
    classify_content,
    envelope_payloads,
    envelopes_with_offsets,
    extract_inscriptions,
    op_return_payload,
    parse_pushes,
    payload_for_row,
)
from maza_indexer.ingest import parse_script, parse_txs
from maza_indexer.hashutil import base58check_encode
from maza_indexer.store import Store

from test_maza_indexer_core import (
    ADDR_A,
    ADDR_B,
    H_A,
    H_B,
    SAT,
    _rpc_block,
    _rpc_vouts,
    build_chain,
    ingest_chain,
    make_block,
    make_tx,
    script_opret,
    script_p2pkh,
)


def _push(data: bytes) -> bytes:
    # 0x4B is a legal direct-push length (opcode range 0x01-0x4B);
    # longer pushes need PUSHDATA1 and are out of this helper's scope.
    assert 0 < len(data) <= 0x4B, "test helper only emits direct pushes"
    return bytes([len(data)]) + data


def _env(*payloads) -> bytes:
    """OP_FALSE OP_IF <pushes> OP_ENDIF."""
    return b"\x00\x63" + b"".join(_push(d) for d in payloads) + b"\x68"


def _tx_dict(tx):
    """The parse_txs shape for a fixture tx: txid, hex, vouts (with
    parsed addresses), vins."""
    vouts = []
    for n, o in enumerate(_rpc_vouts(tx)):
        script = o["scriptPubKey"]["hex"]
        stype, addrs = parse_script(script)
        vouts.append({"vout": n, "addresses": addrs,
                      "value_sats": int(round(o["value"] * 1e8)),
                      "script_type": stype})
    return {"txid": tx["txid"], "hex": tx["hex"], "vouts": vouts,
            "vins": []}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _store_chain(txs, height=0):
    """One-block fixture chain ingested through the REAL parse_txs path."""
    zeros = b"\x00" * 32
    blk = make_block(height, zeros, txs, 1700000000)
    blk["rpc_txs"] = [{"txid": t["txid"], "hex": t["hex"],
                       "vout": _rpc_vouts(t)} for t in txs]
    tmp = tempfile.TemporaryDirectory(prefix="idx-insc")
    store = Store(os.path.join(tmp.name, "idx.sqlite"))
    store.add_block(height, blk["hash"], blk["header_hex"],
                    blk["merkleroot"], len(txs), blk["time"], 4.0,
                    parse_txs(_rpc_block(blk)))
    return tmp, store, blk


class TestParsePushes(unittest.TestCase):
    def test_direct_push(self):
        tokens, complete = parse_pushes(b"\x03abc")
        self.assertTrue(complete)
        self.assertEqual(tokens, [(0x03, b"abc", 0)])

    def test_control_opcode_carries_no_data(self):
        tokens, complete = parse_pushes(b"\x6a\x51")
        self.assertTrue(complete)
        self.assertEqual([(op, data) for op, data, _s in tokens],
                         [(0x6A, None), (0x51, None)])

    def test_pushdata_shapes(self):
        script = (b"\x4c\x02hi" + b"\x4d\x03\x00abc"
                  + b"\x4e\x02\x00\x00\x00xy")
        tokens, complete = parse_pushes(script)
        self.assertTrue(complete)
        self.assertEqual([data for _op, data, _s in tokens],
                         [b"hi", b"abc", b"xy"])

    def test_truncated_push_returns_prefix_incomplete(self):
        tokens, complete = parse_pushes(b"\x05ab")
        self.assertFalse(complete)
        self.assertEqual(tokens, [])

    def test_truncated_push_keeps_complete_prefix(self):
        tokens, complete = parse_pushes(b"\x02ok\x09trunc")
        self.assertFalse(complete)
        self.assertEqual([data for _op, data, _s in tokens], [b"ok"])

    def test_empty_script(self):
        self.assertEqual(parse_pushes(b""), ([], True))


class TestOpReturnPayload(unittest.TestCase):
    def test_single_push(self):
        self.assertEqual(op_return_payload(b"\x6a\x05hello"), b"hello")

    def test_multiple_pushes_concatenate(self):
        script = b"\x6a" + _push(b"ab") + _push(b"cd")
        self.assertEqual(op_return_payload(script), b"abcd")

    def test_pushdata_after_op_return(self):
        long_data = b"z" * 200
        script = b"\x6a\x4c\xc8" + long_data
        self.assertEqual(op_return_payload(script), long_data)

    def test_non_op_return_script_is_none(self):
        self.assertIsNone(op_return_payload(script_p2pkh(H_A)))
        self.assertIsNone(op_return_payload(b""))
        # OP_RETURN present but not first: push first, then OP_RETURN.
        self.assertIsNone(op_return_payload(_push(b"x") + b"\x6a"))

    def test_op_return_with_no_pushes_is_empty(self):
        self.assertEqual(op_return_payload(b"\x6a"), b"")

    def test_truncated_push_after_op_return_contributes_nothing(self):
        # Incomplete pushes are not pushes: only complete pushes before
        # the truncation count (see parse_pushes' contract).
        self.assertEqual(op_return_payload(b"\x6a\x09part"), b"")
        self.assertEqual(op_return_payload(b"\x6a\x02ok\x09part"), b"ok")


class TestEnvelopePayloads(unittest.TestCase):
    def test_simple_envelope(self):
        script = _env(b"ord", b"body")
        self.assertEqual(envelope_payloads(script), [b"ordbody"])

    def test_offset_is_byte_position_of_op_false(self):
        script = _push(b"S" * 70) + _env(b"x")
        found = envelopes_with_offsets(script)
        self.assertEqual(found, [(71, b"x")])  # 1 opcode byte + 70 data

    def test_two_envelopes_distinct_offsets(self):
        env1 = _env(b"a")
        env2 = _env(b"b", b"c")
        script = _push(b"sig" * 24) + env1 + env2
        found = envelopes_with_offsets(script)
        self.assertEqual([p for _o, p in found], [b"a", b"bc"])
        self.assertEqual([o for o, _p in found],
                         [73, 73 + len(env1)])  # push(b"sig"*24) = 73 bytes

    def test_nested_branches_are_depth_not_terminators(self):
        script = (b"\x00\x63" + _push(b"a") + b"\x63" + _push(b"b")
                  + b"\x68" + _push(b"c") + b"\x68")
        self.assertEqual(envelope_payloads(script), [b"abc"])

    def test_else_at_outer_depth_ends_false_branch(self):
        script = (b"\x00\x63" + _push(b"true-body") + b"\x67"
                  + _push(b"false-branch") + b"\x68")
        self.assertEqual(envelope_payloads(script), [b"true-body"])

    def test_unclosed_envelope_produces_nothing(self):
        self.assertEqual(envelope_payloads(
            b"\x00\x63" + _push(b"never closed")), [])

    def test_empty_body_produces_nothing(self):
        self.assertEqual(envelope_payloads(b"\x00\x63\x68"), [])

    def test_op_false_without_if_is_ignored(self):
        # OP_FALSE not followed by OP_IF: not an envelope.
        self.assertEqual(envelope_payloads(b"\x00" + _push(b"x")), [])


class TestClassifyContent(unittest.TestCase):
    def test_magic_families(self):
        self.assertEqual(classify_content(b"\x89PNG\r\n\x1a\nrest"),
                         "image/png")
        self.assertEqual(classify_content(b"GIF89a...."), "image/gif")
        self.assertEqual(classify_content(b"\xff\xd8\xff\xe0"), "image/jpeg")
        self.assertEqual(classify_content(b"%PDF-1.7"), "application/pdf")

    def test_json_object_and_array(self):
        self.assertEqual(classify_content(b'{"a": 1}'), "application/json")
        self.assertEqual(classify_content(b"[1, 2]"), "application/json")

    def test_braces_that_do_not_parse_are_text(self):
        self.assertEqual(classify_content(b"{not json"),
                         "text/plain; charset=utf-8")

    def test_bom_prefixed_json_is_json(self):
        self.assertEqual(classify_content(b'\xef\xbb\xbf{"a": 1}'),
                         "application/json")

    def test_plain_text_and_binary(self):
        self.assertEqual(classify_content(b"hello world"),
                         "text/plain; charset=utf-8")
        self.assertEqual(classify_content(b"\xff\xfe\x00binary"),
                         "application/octet-stream")


class TestExtractInscriptions(unittest.TestCase):
    def test_op_return_row_with_holder_address(self):
        zeros = b"\x00" * 32
        payload = b"hello world"
        tx = _tx_dict(make_tx(
            [(zeros, 0xFFFFFFFF, b"\x01\x00")],
            [(5 * SAT, script_p2pkh(H_A)),
             (0, script_opret(payload))]))
        rows = extract_inscriptions(tx)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["txid"], tx["txid"])
        self.assertEqual(row["source"], "op_return")
        self.assertEqual(row["vout"], 1)
        self.assertIsNone(row["vin"])
        self.assertEqual(row["source_index"], 1)
        self.assertEqual(row["content_type"], "text/plain; charset=utf-8")
        self.assertEqual(row["content_hash"], _sha(payload))
        self.assertEqual(row["size_bytes"], len(payload))
        self.assertEqual(row["address"], ADDR_A)

    def test_op_return_as_vout_zero_keeps_holder_from_later_vout(self):
        zeros = b"\x00" * 32
        payload = b"first"
        tx = _tx_dict(make_tx(
            [(zeros, 0xFFFFFFFF, b"\x01\x00")],
            [(0, script_opret(payload)),
             (5 * SAT, script_p2pkh(H_A))]))
        rows = extract_inscriptions(tx)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["vout"], 0)
        self.assertEqual(rows[0]["source_index"], 0)
        self.assertEqual(rows[0]["address"], ADDR_A)

    def test_pure_data_tx_has_null_holder(self):
        zeros = b"\x00" * 32
        tx = _tx_dict(make_tx(
            [(zeros, 0xFFFFFFFF, b"\x01\x00")],
            [(0, script_opret(b"only data"))]))
        rows = extract_inscriptions(tx)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["address"])

    def test_envelope_row_in_scriptsig(self):
        zeros = b"\x00" * 32
        sig = b"S" * 70
        env_script = _push(sig) + _env(b"ord", b"MazaRockt")
        cb = make_tx([(zeros, 0xFFFFFFFF, b"\x01\x00")],
                     [(2 * SAT, script_p2pkh(H_A))])
        spend = make_tx([(cb["internal"], 0, env_script)],
                        [(1 * SAT, script_p2pkh(H_B)),
                         (0, script_opret(b"tag"))])
        tmp, store, _blk = _store_chain([cb, spend])
        try:
            rows = extract_inscriptions(_tx_dict(spend))
            self.assertEqual(len(rows), 2)
            envelope = [r for r in rows if r["source"] == "envelope"][0]
            self.assertEqual(envelope["vin"], 0)
            self.assertIsNone(envelope["vout"])
            self.assertEqual(envelope["source_index"], len(sig) + 1)
            self.assertEqual(envelope["content_hash"],
                             _sha(b"ord" + b"MazaRockt"))
            self.assertEqual(envelope["size_bytes"],
                             len(b"ord" + b"MazaRockt"))
            self.assertEqual(envelope["address"], ADDR_B)
            opret = [r for r in rows if r["source"] == "op_return"][0]
            self.assertEqual(opret["vout"], 1)
            self.assertEqual(opret["content_hash"], _sha(b"tag"))
            self.assertEqual(opret["address"], ADDR_B)
            # And the store actually persisted both rows.
            got = store.conn.execute(
                "SELECT txid, source, source_index, content_hash, address"
                " FROM inscriptions ORDER BY source").fetchall()
            self.assertEqual(
                sorted((r[1], r[2]) for r in got),
                [("envelope", len(sig) + 1), ("op_return", 1)])
        finally:
            store.close()
            tmp.cleanup()

    def test_two_envelopes_one_scriptsig_two_rows(self):
        zeros = b"\x00" * 32
        sig = b"K" * 70
        env1 = _env(b"one")
        env2 = _env(b"two", b"parts")
        env_script = _push(sig) + env1 + env2
        cb = make_tx([(zeros, 0xFFFFFFFF, b"\x01\x00")],
                     [(2 * SAT, script_p2pkh(H_A))])
        spend = make_tx([(cb["internal"], 0, env_script)],
                        [(1 * SAT, script_p2pkh(H_B))])
        rows = extract_inscriptions(_tx_dict(spend))
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["source_index"] for r in rows],
                         [len(sig) + 1, len(sig) + 1 + len(env1)])
        self.assertEqual([r["size_bytes"] for r in rows], [3, 8])

    def test_segwit_marker_tx_still_parses_outputs(self):
        """Defensive shape (MAZA has no segwit): a marker/flag prefix plus
        a witness stack must not stop the output scripts from parsing."""
        payload = b"after marker"
        raw = (b"\x01\x00\x00\x00" + b"\x00\x01"      # version + marker/flag
               + b"\x01"                               # one vin
               + b"\x00" * 32 + b"\xff\xff\xff\xff"    # prevout
               + b"\x00"                               # empty scriptSig
               + b"\xff\xff\xff\xff"                   # sequence
               + b"\x01"                               # one vout
               + b"\x00\x00\x00\x00\x00\x00\x00\x00"   # value 0
               + _push(script_opret(payload))          # varint + script
               + b"\x00"                               # witness: 0 items
               + b"\x00\x00\x00\x00")                  # locktime
        tx = {"txid": "segwit-shaped", "hex": raw.hex(),
              "vouts": [], "vins": []}
        rows = extract_inscriptions(tx)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["content_hash"], _sha(payload))

    # ---- never-raise contract -------------------------------------
    def test_hostile_inputs_yield_no_rows(self):
        base = {"txid": "x", "vouts": [], "vins": []}
        self.assertEqual(extract_inscriptions(dict(base, hex="")), [])
        self.assertEqual(extract_inscriptions(dict(base, hex=None)), [])
        self.assertEqual(extract_inscriptions(dict(base, hex=123)), [])
        self.assertEqual(extract_inscriptions(dict(base, hex="zzzz")), [])
        # Truncated raw tx (cut mid-output).
        good = make_tx([(b"\x11" * 32, 0, b"")],
                       [(1, script_opret(b"cut"))])
        self.assertEqual(extract_inscriptions(
            dict(base, hex=good["hex"][:len(good["hex"]) - 6])), [])
        # Leftover bytes after locktime.
        self.assertEqual(extract_inscriptions(
            dict(base, hex=good["hex"] + "00")), [])
        # Random hostile varint counts (0xFF prefix claims a huge count).
        hostile = "01000000" + "ff" + "ff" * 8 + "00"
        self.assertEqual(extract_inscriptions(dict(base, hex=hostile)), [])

    def test_tx_without_txid_still_yields_rows_with_empty_id(self):
        tx = {"hex": make_tx([(b"\x11" * 32, 0, b"")],
                             [(0, script_opret(b"noid"))])["hex"],
              "vouts": [], "vins": []}
        rows = extract_inscriptions(tx)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["txid"], "")


class TestStoreRoundtrip(unittest.TestCase):
    """The shared 12-block fixture carries a REAL OP_RETURN output (the
    genesis coinbase's second output); ingest through the production path
    must land exactly that row."""

    def test_fixture_ingest_stores_genesis_op_return(self):
        payload = b"I1 genesis"
        fixture = build_chain()
        cb0 = fixture[0]["txs"][0]
        expected_vout = 1  # cb0: P2PKH(H_A) then OP_RETURN
        tmp = tempfile.TemporaryDirectory(prefix="idx-insc-fixture")
        try:
            cfg, store, _ing = ingest_chain(tmp.name)
            self.assertEqual(store.counts()["inscriptions"], 1)
            row = store.conn.execute(
                "SELECT txid, height, idx, source, vout, vin,"
                " source_index, content_type, content_hash, size_bytes,"
                " address FROM inscriptions").fetchall()
            self.assertEqual(len(row), 1)
            row = row[0]
            self.assertEqual(row[0], cb0["txid"])
            self.assertEqual(row[1], 0)      # height
            self.assertEqual(row[2], 0)      # tx idx in block
            self.assertEqual(row[3], "op_return")
            self.assertEqual(row[4], expected_vout)
            self.assertIsNone(row[5])
            self.assertEqual(row[6], expected_vout)
            self.assertEqual(row[7], "text/plain; charset=utf-8")
            self.assertEqual(row[8], _sha(payload))
            self.assertEqual(row[9], len(payload))
            self.assertEqual(row[10], ADDR_A)
        finally:
            tmp.cleanup()

    def test_idempotent_replay_does_not_duplicate_rows(self):
        tmp = tempfile.TemporaryDirectory(prefix="idx-insc-replay")
        try:
            cfg, store, _ing = ingest_chain(tmp.name)
            before = store.counts()
            # Re-feed every fixture block through the store: same-hash
            # skip plus the UNIQUE(txid, source, source_index) guard.
            for blk in build_chain():
                store.add_blocks_window([{
                    "height": blk["height"], "block_hash": blk["hash"],
                    "header_hex": blk["header_hex"],
                    "merkleroot": blk["merkleroot"],
                    "ntx": len(blk["txs"]), "block_time": blk["time"],
                    "difficulty": 4.0,
                    "txs": parse_txs(_rpc_block(blk))}])
            self.assertEqual(store.counts(), before)
        finally:
            tmp.cleanup()

    def test_reorg_delete_removes_rows_and_counter_follows(self):
        tmp = tempfile.TemporaryDirectory(prefix="idx-insc-reorg")
        try:
            cfg, store, _ing = ingest_chain(tmp.name)
            self.assertEqual(store.counts()["inscriptions"], 1)
            store.reorg_delete(0)  # delete every block
            self.assertEqual(store.counts()["inscriptions"], 0)
            self.assertEqual(store.conn.execute(
                "SELECT COUNT(*) FROM inscriptions").fetchone()[0], 0)
        finally:
            tmp.cleanup()

    def test_reorg_keeps_rows_below_the_height(self):
        tmp = tempfile.TemporaryDirectory(prefix="idx-insc-reorg2")
        try:
            cfg, store, _ing = ingest_chain(tmp.name)
            store.reorg_delete(1)  # cb0 (height 0) survives
            self.assertEqual(store.counts()["inscriptions"], 1)
        finally:
            tmp.cleanup()

    def test_hand_built_tx_without_the_key_contributes_no_rows(self):
        """Backward compatibility: a store caller whose tx dicts predate
        the reader (no `inscriptions` key) works unchanged."""
        zeros = b"\x00" * 32
        tx = make_tx([(zeros, 0xFFFFFFFF, b"\x01\x00")],
                     [(0, script_opret(b"ignored - no key"))])
        hand = {"txid": tx["txid"], "hex": tx["hex"],
                "vouts": [{"vout": 0, "addresses": [],
                           "value_sats": 0, "script_type": "data"}],
                "vins": [{"prev_txid": None, "prev_vout": None,
                          "coinbase": True}]}
        zeros = b"\x00" * 32
        blk = make_block(0, zeros, [tx], 1700000000)
        tmp = tempfile.TemporaryDirectory(prefix="idx-insc-hand")
        store = Store(os.path.join(tmp.name, "idx.sqlite"))
        try:
            # NO parse_txs here on purpose: the hand dict carries no
            # `inscriptions` key, exactly like pre-reader callers.
            store.add_block(0, blk["hash"], blk["header_hex"],
                            blk["merkleroot"], 1, blk["time"], 4.0, [hand])
            self.assertEqual(store.counts()["inscriptions"], 0)
        finally:
            store.close()
            tmp.cleanup()

    def test_legacy_db_gains_table_and_counter_at_reopen(self):
        """A DB created before the reader (no inscriptions table, no
        counter row) upgrades in place at the next open -- the schema
        bootstrap + counters backfill -- and counts() never raises."""
        tmp = tempfile.TemporaryDirectory(prefix="idx-insc-legacy")
        db = os.path.join(tmp.name, "idx.sqlite")
        store = Store(db)
        store.close()
        conn = sqlite3.connect(db)
        conn.execute("DROP TABLE inscriptions")
        conn.execute("DELETE FROM counters WHERE name='inscriptions'")
        conn.commit()
        conn.close()
        reopened = Store(db)
        try:
            self.assertEqual(reopened.counts()["inscriptions"], 0)
            self.assertIn("inscriptions", reopened.counts())
        finally:
            reopened.close()
            tmp.cleanup()

    def test_parse_txs_attaches_rows_production_hook(self):
        fixture = build_chain()
        rpc_block = _rpc_block(fixture[0])
        recs = parse_txs(rpc_block)
        self.assertEqual(len(recs[0]["inscriptions"]), 1)
        self.assertEqual(recs[0]["inscriptions"][0]["source"], "op_return")
        self.assertEqual(recs[0]["inscriptions"][0]["content_hash"],
                         _sha(b"I1 genesis"))

    def test_real_mainnet_tx_vector(self):
        """REAL-CHAIN VECTOR, fetched 2026-12-05 from the deployed public
        indexer (GET /indexer/api/v0/tx/<txid>, served from the samihost
        mazad chain): height 4509281, block
        ae9d1cc429f795e17e1bb3ca1fd04b13dd7787ddc38201a1a6e8d288fbd2e1d7,
        confirmations 2 at fetch time.  The tx is SEGWIT-MARKER-SHAPED
        (marker 0x00 flag 0x01 -- a pool-built serialization; MAZA has no
        segwit) and carries TWO OP_RETURN outputs: vout 0 a 137-byte pool
        payload (control byte 0xbe, then pushes: 4 bytes, 4 bytes, a
        64-char ASCII pool string, a 32-byte hash), vout 2 a 36-byte
        aa21a9ed witness-commitment-format payload.  Any OP_RETURN found
        on chain is detected (filtering pool/commitment data is a future
        policy question behind the open gates); hashes below were
        re-derived from the embedded bytes by an independent inline
        decoder at fetch time and cross-checked against the module."""
        txid = ("1ecd941f115a1730bbcb08ef5f1c7a47d242d6f29dceae60d9c54"
                "ffc83d19a70")
        raw_hex = (
            "0100000000010100000000000000000000000000000000000000000000000000"
            "00000000000000ffffffff050361ce4400ffffffff030000000000000000906a"
            "be044a000000047ea44400004065413932346335323831423743313664393237"
            "4337396531393541353163463031386332353430373331303535356436313833"
            "65353045453863613544313763412091fbe271b27c0fe96ad23f81a0d198d5e2"
            "48eefa33e99707bc223cdba2d9c79c5af93dc2dfe5b9e2a5c398f3b0f5f21be4"
            "bbd46d5c30679b4bd5de3943aff44da829cb2e020000001976a914c824ffe745"
            "fe1929176b52637f5602f1174cab5588ac0000000000000000266a24aa21a9ed"
            "3df93950d3e47ecd5b1b5d716f54c9137cf54b3dd84bba4841c268a874882897"
            "0120000000000000000000000000000000000000000000000000000000000000"
            "000000000000")
        holder = base58check_encode(
            50, bytes.fromhex("c824ffe745fe1929176b52637f5602f1174cab55"))
        rows = extract_inscriptions(
            {"txid": txid, "hex": raw_hex, "vouts": [
                {"vout": 0, "addresses": [], "value_sats": 0,
                 "script_type": "data"},
                {"vout": 1,
                 "addresses": [holder],
                 "value_sats": 9375001000, "script_type": "p2pkh"},
                {"vout": 2, "addresses": [], "value_sats": 0,
                 "script_type": "data"}],
             "vins": [{"prev_txid": None, "prev_vout": None,
                       "coinbase": False}]})
        self.assertEqual(len(rows), 2)
        self.assertEqual([(r["vout"], r["source_index"]) for r in rows],
                         [(0, 0), (2, 2)])
        self.assertEqual(rows[0]["content_hash"],
                         "225b9ab9ad589e275ae5db2bec1c679d90bdf553222d9a5d"
                         "4edea2eb3bfa5d88")
        self.assertEqual(rows[0]["size_bytes"], 137)
        self.assertEqual(rows[1]["content_hash"],
                         "7289599802d583e8987828713ef4b005405670c265f9081"
                         "80e23fea303d24235")
        self.assertEqual(rows[1]["size_bytes"], 36)
        for row in rows:
            self.assertEqual(row["content_type"],
                             "application/octet-stream")
            self.assertEqual(row["txid"], txid)
            self.assertEqual(row["address"], holder)
            self.assertIsNone(row["vin"])


class TestPayloadForRow(unittest.TestCase):
    """payload_for_row (INSC-3-b): the raw bytes behind one STORED row's
    (source, source_index) key, re-parsed from the stored tx hex.  The
    route verifies the returned bytes against the row's content_hash and
    size_bytes; these tests pin the bytes AND that property."""

    def _op_return_fixture(self):
        zeros = b"\x00" * 32
        payload = b"payload round trip"
        cb = make_tx([(zeros, 0xFFFFFFFF, b"\x01\x00")],
                     [(2 * SAT, script_p2pkh(H_A)),
                      (0, script_opret(payload))])
        return cb, payload

    def test_op_return_key_returns_exact_bytes(self):
        cb, payload = self._op_return_fixture()
        rows = extract_inscriptions(_tx_dict(cb))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        got = payload_for_row(cb["hex"], row["source"], row["vout"],
                              row["vin"], row["source_index"])
        self.assertEqual(got, payload)
        self.assertEqual(hashlib.sha256(got).hexdigest(),
                         row["content_hash"])
        self.assertEqual(len(got), row["size_bytes"])

    def test_envelope_key_returns_exact_body_and_matches_offsets(self):
        zeros = b"\x00" * 32
        sig = b"S" * 70
        env1 = _env(b"one")
        env2 = _env(b"two", b"parts")
        env_script = _push(sig) + env1 + env2
        cb = make_tx([(zeros, 0xFFFFFFFF, b"\x01\x00")],
                     [(2 * SAT, script_p2pkh(H_A))])
        spend = make_tx([(cb["internal"], 0, env_script)],
                        [(1 * SAT, script_p2pkh(H_B))])
        rows = extract_inscriptions(_tx_dict(spend))
        self.assertEqual(len(rows), 2)
        for row in rows:
            got = payload_for_row(spend["hex"], row["source"], row["vout"],
                                  row["vin"], row["source_index"])
            self.assertEqual(
                got, b"one" if row["source_index"] == len(sig) + 1
                else b"two" + b"parts")
            self.assertEqual(hashlib.sha256(got).hexdigest(),
                             row["content_hash"])

    def test_out_of_range_keys_are_none(self):
        cb, _payload = self._op_return_fixture()
        # vout beyond the tx's output count (the tx has exactly 2 outputs)
        self.assertIsNone(payload_for_row(cb["hex"], "op_return", 2, None, 2))
        self.assertIsNone(payload_for_row(cb["hex"], "op_return", -1, None, -1))
        # an envelope key against a tx whose inputs carry no envelopes
        self.assertIsNone(payload_for_row(cb["hex"], "envelope", None, 0, 1))
        self.assertIsNone(payload_for_row(cb["hex"], "envelope", None, 5, 1))

    def test_unknown_source_is_none(self):
        cb, _payload = self._op_return_fixture()
        self.assertIsNone(
            payload_for_row(cb["hex"], "weird", 0, None, 0))

    def test_unparseable_hex_is_none(self):
        self.assertIsNone(payload_for_row("zznot-hex", "op_return", 0, None, 0))
        self.assertIsNone(payload_for_row(None, "op_return", 0, None, 0))
        # a structurally truncated serialization parses to None (the
        # parser never raises; the route answers 404)
        self.assertIsNone(payload_for_row("0100", "op_return", 0, None, 0))

    def test_envelope_offset_mismatch_is_none(self):
        zeros = b"\x00" * 32
        sig = b"S" * 70
        env_script = _push(sig) + _env(b"ord", b"MazaRockt")
        cb = make_tx([(zeros, 0xFFFFFFFF, b"\x01\x00")],
                     [(2 * SAT, script_p2pkh(H_A))])
        spend = make_tx([(cb["internal"], 0, env_script)],
                        [(1 * SAT, script_p2pkh(H_B))])
        # the real offset is len(sig)+1; a near-miss key yields nothing
        self.assertIsNone(
            payload_for_row(spend["hex"], "envelope", None, 0,
                            len(sig) + 2))


if __name__ == "__main__":
    unittest.main()
