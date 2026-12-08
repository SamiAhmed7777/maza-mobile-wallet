"""FRONTIER-LOCK wiring pins: one process-wide gate for the two counters
more than one screen writes - the receive frontier (SelfCustody's NEXT
mechanic vs SwapActivity's claim destination reservation) and the
swap-account allocation counter (SwapActivity's create path, D28).

Static pins only; the behavioral rows live in SelfTest.frontierGateChecks
on the desktop JVM (the fail-closed destination matrix + the multi-writer
hammer). Every writer synchronizes on the SAME object (FrontierGate.LOCK)
and rebases on the PERSISTED value inside the gate - a screen's in-memory
mirror can be stale, and only the persisted value is the shared truth.
"""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
GATE = ROOT / "android/src/com/mazawallet/crypto/FrontierGate.java"
SELFCUSTODY = ROOT / "android/src/com/mazawallet/SelfCustody.java"
SWAPACT = ROOT / "android/src/com/mazawallet/SwapActivity.java"
SELFTEST = ROOT / "android/src/com/mazawallet/crypto/SelfTest.java"

GATE_LOCK = "synchronized (FrontierGate.LOCK)"

# Every ordering anchor below must be UNIQUE in its file - a second
# occurrence would let .index() anchor the order pins to the wrong block
# (judge polish fold: uniqueness asserted before ordering).
UNIQ_SWAPACT = [
    "destIndex = FrontierGate.claimDestinationIndex(frontier,",
    "prefsSelf.edit().putInt(SelfCustody.KEY_RECV_IDX, destIndex)",
    "Bip44Maza.keyAt(Bip44Maza.accountNode(seed)",
    "next = SwapKeys.nextIndex(prefsSelf.getInt(KEY_SWAP_ALLOC, 0));",
    "putInt(KEY_SWAP_ALLOC",
    "client.create(CREATE_ROLE, target,",
]

UNIQ_SELFCUSTODY = [
    "int fresh = prefs.getInt(KEY_RECV_IDX, 0);",
    "GapPolicy.nextAfter(used, fresh, limit)",
]


def _uniq(self, text, anchors):
    for a in anchors:
        self.assertEqual(text.count(a), 1,
                         f"ordering anchor must be unique: {a}")


def _text(path):
    # ASCII read only where the convention holds (FrontierGate is new and
    # owned; SwapActivity's pin file already reads it ascii). SelfTest and
    # SelfCustody carry legacy em-dashes - utf-8 there.
    enc = "ascii" if path in (GATE, SWAPACT) else "utf-8"
    return path.read_text(encoding=enc)


class FrontierGateClassPins(unittest.TestCase):

    def test_gate_exists_pure_ascii(self):
        raw = GATE.read_bytes()
        text = raw.decode("ascii")  # pure-ASCII rule, raises on any em-dash
        self.assertIn("public final class FrontierGate", text)
        self.assertIn("public static final Object LOCK = new Object();",
                      text)
        self.assertIn(
            "public static int claimDestinationIndex(int frontier, "
            "int limit)", text)
        self.assertIn("private FrontierGate() { }", text)

    def test_gate_has_zero_android_imports(self):
        for ln in _text(GATE).splitlines():
            self.assertFalse(ln.startswith("import "),
                             f"unexpected import in FrontierGate: {ln}")

    def test_gate_decision_is_fail_closed(self):
        text = _text(GATE)
        # Refusal rows are the contract: at the limit, past it, negative
        # frontier, int overflow, zero limit.
        self.assertIn("if (dest >= limit) {", text)
        self.assertIn("if (frontier < 0 || frontier + 1 < 0) {", text)
        self.assertIn('throw new IllegalArgumentException("limit < 0");',
                      text)


class SelfCustodyGatePins(unittest.TestCase):

    def test_next_rebases_on_the_persisted_frontier_inside_the_gate(self):
        text = _text(SELFCUSTODY)
        self.assertIn("private void nextReceiveIndex()", text)
        self.assertIn(GATE_LOCK, text)
        _uniq(self, text, UNIQ_SELFCUSTODY)
        lock_at = text.index(GATE_LOCK)
        # The rebase INSIDE the gate: the persisted value is the shared
        # truth, never this screen's in-memory mirror.
        rebase_at = text.index("int fresh = prefs.getInt(KEY_RECV_IDX, 0);")
        next_at = text.index("GapPolicy.nextAfter(used, fresh, limit)")
        self.assertGreater(rebase_at, lock_at,
                           "the rebase must be inside the gate block")
        self.assertGreater(next_at, rebase_at,
                           "the scan starts from the rebased frontier")
        # The old mirror-based scan is gone.
        self.assertNotIn("GapPolicy.nextAfter(used, recvIndex,", text)
        self.assertNotIn("next = recvIndex + 1;", text)
        # The mirror re-sync branch: the display follows the shared truth
        # without consuming a new index.
        self.assertIn("recvIndex = fresh;", text)


class SwapActivityGatePins(unittest.TestCase):

    def test_claim_destination_reserved_under_the_gate(self):
        text = _text(SWAPACT)
        _uniq(self, text, UNIQ_SWAPACT)
        self.assertIn(
            "destIndex = FrontierGate.claimDestinationIndex(frontier,", text)
        # Exactly ONE gate block in the claim path: reservation persists
        # inside it, the destination derivation follows it.
        reserve_at = text.index(
            "prefsSelf.edit().putInt(SelfCustody.KEY_RECV_IDX, destIndex)")
        key_at = text.index("Bip44Maza.keyAt(Bip44Maza.accountNode(seed)")
        gate_at = text.index(
            "destIndex = FrontierGate.claimDestinationIndex(frontier,")
        self.assertLess(gate_at, reserve_at)
        self.assertLess(reserve_at, key_at)

    def test_old_post_relay_advance_is_gone(self):
        text = _text(SWAPACT)
        # The old best-effort re-check (a second, unsynchronized writer)
        # must not survive anywhere in the file.
        self.assertNotIn(
            "destIndex == prefsSelf.getInt(SelfCustody.KEY_RECV_IDX, 0) + 1",
            text)

    def test_create_counter_read_modify_write_holds_the_gate(self):
        text = _text(SWAPACT)
        self.assertIn(GATE_LOCK, text)
        # Counter RMW inside the gate; allocation still persisted BEFORE
        # the POST (the D28 producer rule survives the gate).
        alloc_at = text.index(
            "next = SwapKeys.nextIndex(prefsSelf.getInt(KEY_SWAP_ALLOC, 0));")
        persist_at = text.index("putInt(KEY_SWAP_ALLOC")
        post_at = text.index("client.create(CREATE_ROLE, target,")
        self.assertLess(alloc_at, persist_at)
        self.assertLess(persist_at, post_at,
                        "allocation counter must be persisted before the "
                        "create POST")

    def test_every_gate_writer_uses_the_same_lock_object(self):
        # The exact count of gate users across the tree. A NEW writer
        # must widen this pin in the same change (and a second lock
        # object would show up as a second `new Object()` gate).
        self.assertEqual(_text(SELFCUSTODY).count(GATE_LOCK), 1)
        self.assertEqual(_text(SWAPACT).count(GATE_LOCK), 2)
        self.assertEqual(_text(SELFTEST).count(GATE_LOCK), 1)
        self.assertEqual(_text(GATE).count("new Object()"), 1)


class SelfTestGatePins(unittest.TestCase):

    def test_selftest_drives_the_gate(self):
        text = _text(SELFTEST)
        self.assertIn("private static void frontierGateChecks()", text)
        self.assertIn('section("FrontierGate cross-writer gate '
                      '(FRONTIER-LOCK)");', text)
        self.assertIn("frontierGateChecks();", text)
        # The hammer: N writers, one shared counter, unique hand-out.
        self.assertIn('check("frontiergate: hammer allocates exactly '
                      'writers*rounds"', text)
        self.assertIn('check("frontiergate: hammer hands out every index '
                      'exactly once"', text)


if __name__ == "__main__":
    unittest.main()
