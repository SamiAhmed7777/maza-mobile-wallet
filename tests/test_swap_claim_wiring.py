"""SWAP-3-c-ii source-contract pins: SwapActivity's claim wiring - the
fail-closed claim pipeline (DECISIONS D28), the txverify-style offline
check, the lock lifecycle (S-2b), and the spend-class relay registration.

Static pins only (the behavioral rows live in SelfTest.swapClaimChecks on
the desktop JVM): the gate checks, the SeedVault read, the D28 state
machinery (counter + map + scan fallback), the fresh-destination rule, the
offline check BEFORE relay, the one-attempt relay route, and the refund
row staying a status line.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SWAPACT = ROOT / "android/src/com/mazawallet/SwapActivity.java"
CLAIMCHECK = ROOT / "android/src/com/mazawallet/crypto/SwapClaimCheck.java"
SWAPKEYS = ROOT / "android/src/com/mazawallet/crypto/SwapKeys.java"
NET = ROOT / "android/src/com/mazawallet/Net.java"
STRINGS = ROOT / "android/res/values/strings.xml"


def _text(path):
    enc = "ascii" if path in (SWAPACT, CLAIMCHECK, SWAPKEYS) else "utf-8"
    return path.read_text(encoding=enc)


def _imports(path):
    return [ln.strip() for ln in _text(path).splitlines()
            if ln.startswith("import ")]


class SwapClaimCheckPins(unittest.TestCase):

    def test_claim_check_exists_ascii_pure(self):
        raw = CLAIMCHECK.read_bytes()
        raw.decode("ascii")
        self.assertIn("public final class SwapClaimCheck", raw.decode("ascii"))
        for imp in _imports(CLAIMCHECK):
            self.assertTrue(imp.startswith(("import java.", "package")),
                            f"non-java import in SwapClaimCheck: {imp}")

    def test_offline_check_verifies_signature_low_s_and_shape(self):
        text = _text(CLAIMCHECK)
        self.assertIn("Secp256k1.verify(digest, sig, compressedForm(claimPub))", text)
        self.assertIn("signature s is not low-S", text)
        self.assertIn("Htlc.sighashSubscript(escrowTxid, (int) vout, redeemScript",
                      text)
        self.assertIn("claim tx must have exactly one input", text)
        self.assertIn("claim tx must have exactly one output", text)
        self.assertIn("trailing bytes after the claim output", text)
        self.assertIn("claim tx locktime must be zero", text)
        self.assertIn("claim input sequence must be final", text)
        self.assertIn("SIGHASH_ALL_TYPE", text)

    def test_offline_check_binds_escrow_secret_and_dest(self):
        text = _text(CLAIMCHECK)
        self.assertIn("prevout txid mismatch", text)
        self.assertIn("prevout vout mismatch", text)
        self.assertIn("scriptSig secret does not match the swap's revealed preimage",
                      text)
        self.assertIn("scriptSig redeem script does not match the escrow's", text)
        self.assertIn("claim destination script mismatch", text)
        self.assertIn("claim signature does not verify against the redeem script's"
                      " claim pubkey", text)


class SwapActivityClaimPins(unittest.TestCase):

    def test_claim_button_wired_to_gate_checked_handler(self):
        text = _text(SWAPACT)
        self.assertIn("private Button claimBtn", text)
        self.assertIn("claimBtn.setOnClickListener(v -> claimCurrent())", text)

    def test_claim_gates_are_visible_refusals_never_silent(self):
        text = _text(SWAPACT)
        # The S-2a dead-button rule: every refusal writes a message AND a
        # Diag step, and the gate protects an EXISTING seed only.
        self.assertIn('Diag.step("claim refused: no seed")', text)
        self.assertIn('Diag.step("claim refused: gate closed")', text)
        self.assertIn("getFileStreamPath(SelfCustody.SEED_FILE).exists()", text)
        # Order scoped to the claimCurrent body (the class javadoc also
        # names sActiveGuard, so a whole-file index would be meaningless).
        start = text.index("private void claimCurrent()")
        end = text.index("new Thread(() -> claimInBackground(target)", start)
        body = text[start:end]
        self.assertLess(body.index("SEED_FILE).exists()"),
                        body.index("MainActivity.sActiveGuard"),
                        "seed check must precede the session gate in "
                        "claimCurrent")

    def test_gate_is_the_live_session_guard_not_a_local_instance(self):
        text = _text(SWAPACT)
        self.assertIn("MainActivity.sActiveGuard", text)
        self.assertNotIn("new PinGuard(this).gateNeeded()", text)
        # The isSet() store read in enforceResumeGate is the same usage
        # SettingsActivity makes; a local gateNeeded() would be the
        # always-locked bug the S-2b rule bans.

    def test_s2b_lock_lifecycle_present(self):
        text = _text(SWAPACT)
        self.assertIn("protected void onResume()", text)
        self.assertIn("session.onResumeLocked()", text)
        self.assertIn("session.onForegroundChildResumed()", text)
        self.assertIn("protected void onPause()", text)
        self.assertIn("session.onBackground()", text)
        self.assertIn("public void onUserInteraction()", text)
        self.assertIn("session.onActivity()", text)
        self.assertIn("SettingsResumePolicy.evaluate(", text)
        # d8 rule: the tick is a method-reference field + named body.
        self.assertIn("private final Runnable lockTick = this::lockTickRun;",
                      text)
        self.assertIn("private void lockTickRun()", text)

    def test_seed_read_via_seedvault_and_never_logged(self):
        text = _text(SWAPACT)
        self.assertIn("SeedVault.loadOrMigrate(this, SelfCustody.SEED_FILE)", text)
        # No mnemonic/seed value ever reaches an AppLog event: the ONLY
        # AppLog lines allowed in this Activity are this exact status-only
        # allowlist (compose event text, never values - the M24 contract).
        # Any NEW AppLog line fails this pin until it is added deliberately.
        allowed = {
            'AppLog.i("swap claim signed, checked, relayed")',
            'AppLog.i("swap offer created, claim key allocated")',
        }
        claims = re.findall(r"AppLog\.[a-z]\(\"[^\"]*\"[^)]*\)", text)
        self.assertEqual(
            [c for c in claims if c not in allowed], [],
            f"non-status or unknown AppLog line in SwapActivity: {claims}")
        self.assertEqual(sorted(claims), sorted(allowed),
                         "the allowlist must match the live lines exactly")

    def test_d28_state_machinery_counter_map_and_scan(self):
        text = _text(SWAPACT)
        self.assertIn('KEY_SWAP_ALLOC = "swap_key_alloc"', text)
        self.assertIn('KEY_SWAP_IDX_PREFIX = "swap_idx."', text)
        self.assertIn("SwapKeys.findClaimIndex(seed, redeemScript, allocated)", text)
        self.assertIn("prefsSelf.edit().putInt(KEY_SWAP_IDX_PREFIX + target.id",
                      text)

    def test_fresh_destination_inside_the_gap_window(self):
        text = _text(SWAPACT)
        # FRONTIER-LOCK: the destination is the gate's fail-closed
        # decision (ONE past the frontier, refused at ADDR_COUNT), not a
        # bare addition in the Activity.
        self.assertIn("int frontier = prefsSelf.getInt("
                      "SelfCustody.KEY_RECV_IDX, 0);", text)
        self.assertIn(
            "destIndex = FrontierGate.claimDestinationIndex(frontier,", text)
        self.assertIn("SelfCustody.ADDR_COUNT);", text)
        self.assertIn("Bip44Maza.keyAt(Bip44Maza.accountNode(seed),\n"
                      "                    Bip44Maza.RECEIVE_CHAIN, destIndex)",
                      text)
        # The gate RESERVES the destination at allocation time: the
        # frontier advances INSIDE the gate, before any signing or relay
        # (D26/D28). The old best-effort post-relay advance was a
        # cross-writer race (address reuse) - its re-check line is gone.
        gate_at = text.index(
            "destIndex = FrontierGate.claimDestinationIndex(frontier,")
        reserve_at = text.index(
            "prefsSelf.edit().putInt(SelfCustody.KEY_RECV_IDX, destIndex)")
        dest_at = text.index("Bip44Maza.keyAt(Bip44Maza.accountNode(seed)")
        self.assertLess(gate_at, reserve_at,
                        "the reservation must follow the gate decision")
        self.assertLess(reserve_at, dest_at,
                        "key derivation happens after the reservation")
        self.assertNotIn(
            "destIndex == prefsSelf.getInt(SelfCustody.KEY_RECV_IDX, 0) + 1",
            text)

    def test_fee_via_feepolicy_and_offline_check_before_relay(self):
        text = _text(SWAPACT)
        self.assertIn("FeePolicy.feeForSize", text)
        check_at = text.index("SwapClaimCheck.verifySignedClaim")
        relay_at = text.index('Net.withRetry("POST", "/api/v1/broadcast"')
        self.assertLess(check_at, relay_at,
                        "the offline check must run BEFORE the relay")

    def test_relay_is_the_spend_class_route_at_one_attempt(self):
        text = _text(SWAPACT)
        self.assertIn('Net.withRetry("POST", "/api/v1/broadcast"', text)
        net = _text(NET)
        row = [ln for ln in net.splitlines()
               if '"/api/v1/broadcast", 1, true' in ln]
        self.assertEqual(len(row), 1, f"broadcast row: {row}")

    def test_refund_stays_a_status_line(self):
        text = _text(SWAPACT)
        # D28: the device never signs the refund branch - no Htlc.refund
        # call site anywhere in the activity, and the pending note renders
        # for refund rows only.
        self.assertNotIn("Htlc.refund(", text)
        refund_at = text.index("boolean refundPending = SwapFlowPolicy.ACT_REFUND")
        note_at = text.index("signingNote.setVisibility(refundPending")
        self.assertLess(refund_at, note_at)

    def test_destroyed_guard_on_every_background_ui_post(self):
        text = _text(SWAPACT)
        runs = re.findall(r"runOnUiThread\(\(\) -> \{\s*if \(destroyed\) return;",
                          text)
        self.assertGreaterEqual(len(runs), 3, "claim/load/fund UI posts must "
                                "guard on the destroyed flag")

    def test_selftest_section_registered(self):
        st = _text(ROOT / "android/src/com/mazawallet/crypto/SelfTest.java")
        self.assertIn('section("Swap claim offline check + index recovery '
                      '(SWAP-3-c-ii)")', st)
        self.assertIn("swapClaimChecks();", st)


class ContractPins(unittest.TestCase):

    def test_find_claim_index_in_swapkeys(self):
        text = _text(SWAPKEYS)
        self.assertIn("public static long findClaimIndex(byte[] seed,"
                      " byte[] redeemScript, long allocated)", text)
        self.assertIn("return -1;", text)

    def test_strings_present_and_ascii(self):
        raw = STRINGS.read_bytes()
        raw.decode("ascii")
        text = raw.decode("ascii")
        for key in ("swaps_action_claim", "swaps_claim_no_seed",
                    "swaps_claim_refused_locked", "swaps_claim_no_key",
                    "swaps_claim_window_full", "swaps_claim_failed",
                    "swaps_claim_ok"):
            self.assertIn(f'<string name="{key}">', text)

    def test_format_args_declared(self):
        text = _text(STRINGS)
        for key, arg in (("swaps_claim_failed", "%1$s"),
                         ("swaps_claim_ok", "%1$s")):
            m = re.search(r'<string name="%s">([^<]*)</string>' % key, text)
            if m is None:
                self.fail(f"missing string: {key}")
            self.assertIn(arg, m.group(1))


if __name__ == "__main__":
    unittest.main()
