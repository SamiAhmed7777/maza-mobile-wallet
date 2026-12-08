"""SWAP-3-c-i source-contract pins: SwapKeys is the pure claim-key
derivation + fail-closed binding core for the MazaPay escrow claim
(DECISIONS D28).

Static pins only (the behavioral rows live in SelfTest.swapKeyChecks on
the desktop JVM): purity, the dedicated BIP44 swap account, the binding
pipeline's shape, and the additive Bip44Maza account overload.
"""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SWAPKEYS = ROOT / "android/src/com/mazawallet/crypto/SwapKeys.java"
BIP44 = ROOT / "android/src/com/mazawallet/crypto/Bip44Maza.java"
SELFTEST = ROOT / "android/src/com/mazawallet/crypto/SelfTest.java"


def _text(path):
    # SwapKeys is this change's owned file and must be pure ASCII;
    # Bip44Maza and SelfTest.java are legacy files that carry em-dashes,
    # so they are read UTF-8 (ASCII scope = the owned file only).
    enc = "ascii" if path == SWAPKEYS else "utf-8"
    return path.read_text(encoding=enc)


def _imports(path):
    return [ln.strip() for ln in _text(path).splitlines()
            if ln.startswith("import ")]


class SwapKeysPins(unittest.TestCase):

    def test_swapkeys_exists_and_is_ascii(self):
        raw = SWAPKEYS.read_bytes()
        raw.decode("ascii")
        self.assertGreater(len(raw), 3000)

    def test_swapkeys_is_pure_java_no_android_imports(self):
        for imp in _imports(SWAPKEYS):
            self.assertTrue(
                imp.startswith("import java."),
                f"non-java import in SwapKeys: {imp}")

    def test_swapkeys_is_final_class(self):
        self.assertIn("public final class SwapKeys", _text(SWAPKEYS))

    def test_swap_account_is_one_and_path_uses_coin_type(self):
        text = _text(SWAPKEYS)
        self.assertIn("SWAP_ACCOUNT = 1", text)
        self.assertIn("SWAP_CHAIN = 0", text)
        # The BIP44 coin type comes from Bip44Maza, never a literal 13.
        self.assertIn("Bip44Maza.accountNode(seed, SWAP_ACCOUNT)", text)
        self.assertIn("Bip44Maza.keyAt(account, SWAP_CHAIN, (int) index)", text)
        self.assertNotIn("'13'", text)

    def test_claim_key_fail_closed_guards(self):
        text = _text(SWAPKEYS)
        self.assertIn("seed.length < 16", text)
        self.assertIn("index < 0 || index > 0x7FFFFFFFL", text)

    def test_next_index_never_reuses(self):
        text = _text(SWAPKEYS)
        self.assertIn("public static long nextIndex(long allocated)", text)
        self.assertIn("counter must be >= 0", text)

    def test_claim_pubkey_parser_binds_script_shape(self):
        text = _text(SWAPKEYS)
        self.assertIn("public static byte[] claimPubkeyOf(byte[] redeemScript)", text)
        self.assertIn("Htlc.parsePushes(redeemScript)", text)
        self.assertIn("redeem script is not the swap HTLC shape", text)
        self.assertIn("Htlc.OP_IF", text)
        self.assertIn("Htlc.OP_EQUALVERIFY", text)
        self.assertIn("Htlc.OP_ELSE", text)

    def test_binding_pipeline_present_and_fail_closed(self):
        text = _text(SWAPKEYS)
        self.assertIn("public static void requireBinding("
                      "SwapClient.SwapView swap, Bip32.Node key)", text)
        self.assertIn("MessageDigest.isEqual(claimPub, key.pub())", text)
        self.assertIn("Htlc.p2shAddress(Hex.fromHex(swap.redeemScript))"
                      ".equals(swap.address)", text)
        self.assertIn("public static void requirePreimageMatches("
                      "SwapClient.SwapView swap)", text)
        self.assertIn("MessageDigest.isEqual(Htlc.sha256(secret), hash)", text)
        self.assertIn("preimage does not match the secret hash", text)

    def test_destination_is_address_form_not_script_bytes(self):
        text = _text(SWAPKEYS)
        self.assertIn("public static byte[] requireP2pkhDest("
                      "String destAddress, NetworkParams params)", text)
        self.assertIn("Base58Check.decode(destAddress)", text)
        self.assertIn("params.pubkeyVersion", text)
        self.assertIn("Bip44Maza.p2pkhScriptForHash(h160)", text)
        # The version byte lives in the ADDRESS payload; a script-bytes
        # version check would be wrong (hash160's first byte is arbitrary).
        self.assertNotIn("destScriptPubKey", text)

    def test_signing_goes_through_htlc_claim(self):
        text = _text(SWAPKEYS)
        self.assertIn("Htlc.claim(", text)
        # No EC math is used directly here at all - every signature goes
        # through Htlc (Secp256k1 appears nowhere in this class, not just
        # the .sign call).
        self.assertNotIn("Secp256k1", text)

    def test_only_signed_hex_leaves_the_pipeline(self):
        text = _text(SWAPKEYS)
        self.assertIn("public static Htlc.Spend buildSignedClaim("
                      "SwapClient.SwapView swap, byte[] seed,\n"
                      "            long index, String destAddress, long feeSat,"
                      " NetworkParams params)", text)
        self.assertIn("then hand the SIGNED claim to Htlc.claim", text)


class Bip44MazaAccountOverloadPins(unittest.TestCase):

    def test_account_overload_is_additive_and_account0_delegates(self):
        text = _text(BIP44)
        self.assertIn("public static Bip32.Node accountNode(byte[] seed, int account)", text)
        # The un-parameterized entry point stays account 0 (zero behavior
        # change for every existing derivation).
        self.assertIn("return accountNode(seed, 0);", text)
        self.assertIn("account must be >= 0", text)

    def test_account_path_composition_uses_coin_type(self):
        text = _text(BIP44)
        self.assertIn('"m/44\'/" + COIN_TYPE + "\'/" + account + "\'"', text)


class SelfTestRegistrationPins(unittest.TestCase):

    def test_swapkey_checks_registered_after_routekey(self):
        text = _text(SELFTEST)
        reg = "swapKeyChecks();"
        self.assertIn(reg, text)
        self.assertGreater(
            text.index(reg), text.index("swapRouteKeyChecks();"),
            "swapKeyChecks must be registered after swapRouteKeyChecks")
        self.assertIn('"SwapKeys claim-key derivation + binding (SWAP-3-c-i)"', text)

    def test_swapkey_rows_cover_the_pipeline(self):
        text = _text(SELFTEST)
        for row in [
            "swapkey: swap account 1 key != account-0 receive key 0",
            "swapkey: claimPubkeyOf returns the claim-branch pubkey",
            "swapkey: binding refuses a foreign derived key",
            "swapkey: binding refuses a tampered escrow address",
            "swapkey: wrong preimage refused",
            "swapkey: cross-network destination refused",
            "swapkey: P2SH destination refused",
            "swapkey: claim signing deterministic (RFC6979)",
            "swapkey: signing refuses a foreign derived key",
        ]:
            self.assertIn(row, text)


if __name__ == "__main__":
    unittest.main()
