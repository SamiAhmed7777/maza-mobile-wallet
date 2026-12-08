"""SWAP-3-d source-contract pins: SwapActivity's swap-CREATE producer
(DECISIONS D28) - the create card, the gate-at-the-tap refusals, the
allocate-before-POST order (the load-bearing recovery-window rule), the
per-swap id->index map persisting only on success, the offer-only role,
and the wire-boundary amount validator.

Static pins only (the behavioral rows live in SelfTest.swapClientChecks
and SelfTest.swapClaimChecks on the desktop JVM).
"""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SWAPACT = ROOT / "android/src/com/mazawallet/SwapActivity.java"
SWAPCLIENT = ROOT / "android/src/com/mazawallet/crypto/SwapClient.java"
SELFTEST = ROOT / "android/src/com/mazawallet/crypto/SelfTest.java"
STRINGS = ROOT / "android/res/values/strings.xml"


def _text(path):
    return path.read_text(encoding="utf-8")


class SwapActivityCreatePins(unittest.TestCase):

    def test_activity_create_pins_are_ascii_scoped(self):
        # New android/ sources stay pure ASCII (house rule).
        raw = SWAPACT.read_bytes()
        raw.decode("ascii")

    def test_create_card_wired(self):
        text = _text(SWAPACT)
        self.assertIn("private EditText createTargetField", text)
        self.assertIn("private EditText createAmountField", text)
        self.assertIn("private Button createBtn", text)
        self.assertIn("createBtn.setOnClickListener(v -> createCurrent())",
                      text)
        self.assertIn("R.string.swaps_create_label", text)
        self.assertIn("R.string.swaps_create_target_hint", text)
        self.assertIn("R.string.swaps_create_amount_hint", text)
        self.assertIn('createTargetField.setText("BTC")', text)
        self.assertIn("InputType.TYPE_CLASS_NUMBER", text)

    def test_create_gates_are_visible_refusals_never_silent(self):
        text = _text(SWAPACT)
        # The S-2a dead-button rule: every refusal writes a message AND a
        # Diag step, and the gate order is fields -> seed -> LIVE guard.
        self.assertIn('Diag.step("create refused: no endpoint")', text)
        self.assertIn('Diag.step("create refused: bad target chain")', text)
        self.assertIn('Diag.step("create refused: bad amount")', text)
        self.assertIn('Diag.step("create refused: no seed")', text)
        self.assertIn('Diag.step("create refused: gate closed")', text)
        self.assertIn("R.string.swaps_create_bad_target", text)
        self.assertIn("R.string.swaps_create_bad_amount", text)
        self.assertIn("SelfCustody.SEED_FILE", text)
        self.assertIn("MainActivity.sActiveGuard", text)
        # The LIVE session guard is consulted, never a local instance.
        self.assertIn("session.gateNeeded()", text)

    def test_create_role_is_offer_only(self):
        text = _text(SWAPACT)
        self.assertIn('private static final String CREATE_ROLE = "offer"', text)
        self.assertIn("client.create(CREATE_ROLE, target,", text)
        # No accept-side secret_hash input exists anywhere in the Activity.
        self.assertNotIn("secret_hash", text)

    def test_allocate_before_post_order_is_load_bearing(self):
        text = _text(SWAPACT)
        # The allocation counter advances BEFORE the POST: a lost 1-attempt
        # create response must leave its key INSIDE the recovery scan
        # window (0..allocated-1), never outside it.
        self.assertIn("prefsSelf.edit().putInt(KEY_SWAP_ALLOC", text)
        self.assertIn("client.create(CREATE_ROLE, target,", text)
        self.assertLess(
            text.index("putInt(KEY_SWAP_ALLOC"),
            text.index("client.create(CREATE_ROLE, target,"),
            "allocation counter must be persisted before the create POST")

    def test_map_persists_only_after_a_successful_response(self):
        text = _text(SWAPACT)
        self.assertIn("putInt(KEY_SWAP_IDX_PREFIX + v.id", text)
        self.assertGreater(
            text.index("putInt(KEY_SWAP_IDX_PREFIX + v.id"),
            text.index("client.create(CREATE_ROLE, target,"),
            "the id->index map is written only after a successful create")

    def test_claim_key_derives_from_the_dedicated_swap_account(self):
        text = _text(SWAPACT)
        self.assertIn("SwapKeys.nextIndex(prefsSelf.getInt(KEY_SWAP_ALLOC, 0))",
                      text)
        self.assertIn("SwapKeys.claimKey(seed, next)", text)
        self.assertIn("Hex.toHex(key.pub())", text)

    def test_created_swap_renders_and_the_id_lands_in_the_load_field(self):
        text = _text(SWAPACT)
        self.assertIn("idField.setText(view.id)", text)
        self.assertIn("renderSwap(view, 0)", text)
        self.assertIn("R.string.swaps_create_ok", text)
        self.assertIn("R.string.swaps_create_failed", text)

    def test_destroyed_guard_on_the_create_ui_runnables(self):
        text = _text(SWAPACT)
        # The judge-polish rule: every background-to-UI runnable checks the
        # volatile destroyed flag before touching any view.
        create_block = text[text.index("private void createInBackground"):]
        self.assertIn("if (destroyed) return;", create_block)


class SwapClientAmountPins(unittest.TestCase):

    def test_client_create_pins_are_ascii_scoped(self):
        raw = SWAPCLIENT.read_bytes()
        raw.decode("ascii")

    def test_create_validates_the_amount_at_the_wire_boundary(self):
        text = _text(SWAPCLIENT)
        self.assertIn("if (!isValidAmount(amount))", text)
        self.assertIn(
            "amount must be a positive decimal with at most 8 decimals",
            text)
        self.assertIn("static boolean isValidAmount(String amount)", text)

    def test_validator_contract_is_stricter_than_the_engine(self):
        text = _text(SWAPCLIENT)
        # Plain digits with an optional fraction of at most 8 digits, at
        # most the 21M supply, positive: the engine's _parse_amount minus
        # its laxities (no sign, no exponent, no whitespace). The PUBLIC
        # modifier is pinned deliberately: the Activity's create gate
        # refuses AT THE TAP (S-2a) from another package, so a
        # package-private downgrade must fail this pin.
        self.assertIn('frac.length() > 8', text)
        self.assertIn('new java.math.BigDecimal("21000000")', text)
        self.assertIn("dec.signum() <= 0", text)
        self.assertIn('amount.indexOf(\'.\', dot + 1) >= 0', text)
        self.assertIn("public static boolean isValidAmount(String amount)",
                      text)


class SelfTestAndStringsPins(unittest.TestCase):

    def test_selftest_carries_the_behavioral_rows(self):
        text = _text(SELFTEST)
        for name in (
                "swapclient: amount 0.00000001 accepted",
                "swapclient: 9-decimal amount refused",
                "swapclient: create refuses an invalid amount",
                "swapclient: an invalid amount never reaches the transport",
                "swapclaim: producer window (alloc = N+1) binds key N",
                "swapclaim: a counter not yet advanced misses the new key",
        ):
            self.assertIn(name, text)

    def test_new_strings_exist(self):
        text = _text(STRINGS)
        for name in (
                "swaps_create_label", "swaps_create_target_hint",
                "swaps_create_amount_hint", "swaps_create",
                "swaps_create_bad_target", "swaps_create_bad_amount",
                "swaps_create_ok", "swaps_create_failed",
        ):
            self.assertIn(f'<string name="{name}">', text)


if __name__ == "__main__":
    unittest.main()
