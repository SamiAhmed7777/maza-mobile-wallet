"""SWAP-3-a source-contract pins: SwapFlowPolicy is the pure swap-screen
decision core mirroring SwapClient's signing guards fail-closed.

Static pins only (the behavioral rows live in SelfTest.swapFlowChecks on
the desktop JVM): purity, registration, and the mirror contract.
"""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
POLICY = ROOT / "android/src/com/mazawallet/crypto/SwapFlowPolicy.java"
SELFTEST = ROOT / "android/src/com/mazawallet/crypto/SelfTest.java"


def _text(path):
    # SwapFlowPolicy is new and must be pure ASCII (own-file rule);
    # SelfTest.java is legacy and may carry em-dashes, so read it UTF-8.
    enc = "ascii" if path == POLICY else "utf-8"
    return path.read_text(encoding=enc)


def _imports(path):
    return [ln.strip() for ln in _text(path).splitlines()
            if ln.startswith("import ")]


class SwapFlowPolicyPins(unittest.TestCase):

    def test_policy_exists_and_is_ascii(self):
        text = POLICY.read_bytes()
        text.decode("ascii")
        self.assertGreater(len(text), 1000)
    def test_policy_is_pure_java_no_android_imports(self):
        for imp in _imports(POLICY):
            self.assertTrue(
                imp.startswith("import java."),
                f"non-java import in SwapFlowPolicy: {imp}")

    def test_policy_is_final_with_private_ctor(self):
        src = _text(POLICY)
        self.assertIn("public final class SwapFlowPolicy", src)
        self.assertIn("private SwapFlowPolicy()", src)

    def test_action_constants_and_unknown_refund_marker(self):
        src = _text(POLICY)
        for token in ('ACT_NONE = ""', 'ACT_FUND = "fund"',
                      'ACT_CLAIM = "claim"', 'ACT_REFUND = "refund"',
                      "REFUND_UNKNOWN = -1L"):
            self.assertIn(token, src)

    def test_selftest_registers_the_section_and_runner(self):
        src = _text(SELFTEST)
        self.assertIn('section("SwapFlowPolicy swap-screen decision core (SWAP-3-a)")', src)
        self.assertIn("swapFlowChecks();", src)
        self.assertIn("private static void swapFlowChecks()", src)

    def test_policy_mirrors_client_guards_by_structure(self):
        # The row must key off the same structural facts SwapClient's
        # requireFunded/requireSpendable enforce, not off a status string.
        src = _text(POLICY)
        self.assertIn("isFunded()", src)
        self.assertIn("satoshis > 0", src)
        self.assertIn("Integer.MAX_VALUE", src)
        self.assertIn("redeemScript != null && !swap.redeemScript.isEmpty()", src)
        # claim needs the revealed preimage, same guard as requireSecret.
        self.assertIn("swap.secret != null && !swap.secret.isEmpty()", src)

    def test_refund_window_never_opens_without_height_evidence(self):
        src = _text(POLICY)
        self.assertIn("chainHeight <= 0", src)
        self.assertIn("chainHeight < swap.locktime", src)
        self.assertLess(src.index("chainHeight < swap.locktime"),
                        src.index("canRefund = true"))

    def test_claim_outranks_refund_when_both_legal(self):
        src = _text(POLICY)
        self.assertIn("canClaim ? ACT_CLAIM : (canRefund ? ACT_REFUND : ACT_NONE)", src)


if __name__ == "__main__":
    unittest.main()
