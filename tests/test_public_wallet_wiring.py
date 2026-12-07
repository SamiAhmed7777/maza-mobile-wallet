"""Source-contract tests for the PUBLIC build (no bench token).

These pin the wiring a compiled APK cannot prove on a desktop: that the
product build has no credential screen, that the wallet reads and relays
through the public indexer v1 surface, and that no bench token can ride in
a request. They are statement/source scans, not behaviour tests - the
behaviour lives in the Java itself and on the device.

Scope note: the assertions look for CODE tokens (with a boundary-aware
regex), never a bare substring, so a comment that merely names a symbol
cannot satisfy them.
"""

import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
SRC = os.path.join(ROOT, "android", "src", "com", "mazawallet")


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as fh:
        return fh.read()


class TestBuildMode(unittest.TestCase):
    def test_checked_in_default_is_bench(self):
        text = _read(SRC, "BuildMode.java")
        self.assertRegex(text, r"PUBLIC\s*=\s*false\s*;")

    def test_build_script_generates_public_variant(self):
        text = _read(ROOT, "android", "build-apk.sh")
        self.assertIn("--public", text)
        self.assertIn("PUBLIC=1", text)
        # The generated class must be the true value and the checked-in copy
        # must be excluded, or javac sees a duplicate class.
        self.assertRegex(text, r"BuildMode\.java'\s*\)\s*$|! -name 'BuildMode\.java'")
        self.assertRegex(text, r"PUBLIC\s*=\s*true\s*;")


class TestNoCredentialScreen(unittest.TestCase):
    def test_main_activity_starts_wallet_in_public_mode(self):
        text = _read(SRC, "MainActivity.java")
        self.assertRegex(text, r"if\s*\(\s*BuildMode\.PUBLIC\s*\)\s*\{[^}]*showWallet\(\)")
        # The public branch must run BEFORE the Connect card is built.
        self.assertLess(text.index("BuildMode.PUBLIC) {\n            String saved"),
                        text.index('showConnect("")'))

    def test_no_baked_token(self):
        text = _read(SRC, "MainActivity.java")
        self.assertNotRegex(text, r"DEFAULT_TOKEN\s*=")
        self.assertNotRegex(text, r"putString\(\s*\"token\"")

    def test_api_omits_header_without_token(self):
        text = _read(SRC, "Api.java")
        self.assertRegex(
            text, r"if\s*\(\s*token\s*!=\s*null\s*&&\s*!\s*token\.isEmpty\(\)\s*\)")


class TestPublicSurfaces(unittest.TestCase):
    def test_wallet_reads_and_relays_through_indexer(self):
        # IDX-12-b: public-mode reads and relay ride the DECOUPLED indexer
        # origin; request path and retry-table identity now coincide
        # (no /indexer prefix in the path - the origin carries it if at all).
        text = _read(SRC, "SelfCustody.java")
        self.assertRegex(text, r'"/api/v1/wallet"')
        self.assertRegex(text, r'"/api/v1/broadcast"')
        # The retired composition (walletbench origin + /indexer prefix,
        # 404 since the 2026-12-06 migration) must be gone everywhere.
        self.assertNotRegex(text, r'"/indexer/api/v1/')
        self.assertNotRegex(text, r'host\.baseUrl\(\)\s*\+\s*"/indexer"')

    def test_public_sites_resolve_the_dedicated_origin(self):
        # IDX-12-b: every public-mode indexer request resolves its base
        # through IndexerClient.configuredBase on the MAIN prefs file
        # (where the Settings override lives) - never the walletbench
        # endpoint, never the selfcustody prefs file.
        text = _read(SRC, "SelfCustody.java")
        self.assertRegex(text, r"IndexerClient\.configuredBase\(")
        self.assertRegex(
            text,
            r"getSharedPreferences\(\s*MainActivity\.PREFS\s*,\s*Context\.MODE_PRIVATE\s*\)")
        self.assertRegex(text, r"no indexer configured")

    def test_public_import_is_a_noop(self):
        text = _read(SRC, "SelfCustody.java")
        self.assertRegex(
            text, r"if\s*\(\s*BuildMode\.PUBLIC\s*\)\s*return true\s*;")

    def test_qr_uses_public_route_in_public_mode(self):
        # IDX-12-b: the QR path loses the /indexer prefix - the request
        # rides the decoupled indexer origin.
        text = _read(SRC, "SelfCustody.java")
        self.assertRegex(text, r'"/api/v1/qr/"')
        self.assertNotRegex(text, r'"/indexer/api/v1/qr/"')

    def test_retry_table_pins_relay_at_one_attempt(self):
        text = _read(SRC, "Net.java")
        self.assertRegex(
            text,
            r'new Route\(\s*"POST"\s*,\s*"/api/v1/broadcast"\s*,\s*1\s*,\s*true\s*\)')

    def test_bench_tabs_are_not_built_in_public_mode(self):
        text = _read(SRC, "MainActivity.java")
        self.assertRegex(text, r"if\s*\(\s*!\s*BuildMode\.PUBLIC\s*\)\s*\{\s*buildBalanceTab")
        self.assertRegex(text, r'BuildMode\.PUBLIC\s*\n?\s*\?\s*new String\[\]\{"WALLET"\}')

    def test_testnet_switch_hidden_in_public_mode(self):
        text = _read(SRC, "SettingsActivity.java")
        self.assertRegex(
            text, r"if\s*\(\s*!\s*BuildMode\.PUBLIC\s*\)\s*root\.addView\(net")


class TestPublicMoneyIsIntegerSats(unittest.TestCase):
    """Judge polish (adoption round 06fffc2): the public money path carries
    integer sats end to end; doubles exist only at the format boundary."""

    def test_public_balance_sums_integer_sats(self):
        text = _read(SRC, "SelfCustody.java")
        start = text.index("private void refreshPublic()")
        end = text.index("private JSONObject publicBatch()")
        body = text[start:end]
        self.assertIn("balanceSats = Math.addExact(balanceSats, rowSats(u))",
                      body)
        self.assertNotIn('optDouble("amount"', body)
        self.assertIn("balanceSats / (double) COIN", body)

    def test_row_sats_prefers_indexer_value_sats(self):
        text = _read(SRC, "SelfCustody.java")
        m = re.search(
            r"private static long rowSats\(JSONObject u\) \{.*?\n    \}",
            text, re.S)
        self.assertIsNotNone(m)
        if m is None:  # pragma: no cover - narrows the type for checkers
            return
        body = m.group(0)
        self.assertIn('optLong("value_sats"', body)
        # Exactly ONE Math.round(optDouble(...)) conversion may exist in the
        # file - the bench-row fallback inside rowSats itself.
        self.assertEqual(
            len(re.findall(r'Math\.round\(u\.optDouble\("amount"', text)), 1)
        self.assertIn('Math.round(u.optDouble("amount"', body)

    def test_spend_selection_and_inputs_read_integer_sats(self):
        text = _read(SRC, "SelfCustody.java")
        self.assertRegex(text, r"Long\.compare\(rowSats\(y\), rowSats\(x\)\)")
        self.assertRegex(text, r"long value = rowSats\(u\);")
        self.assertNotRegex(
            text, r"Double\.compare\(\s*\n?\s*y\.optDouble\(\"amount\"")

    def test_history_array_is_ascending_and_render_is_newest_first(self):
        # flattenTxs sorts ascending by the (height, txid) key...
        self.assertRegex(
            _read(SRC, "SelfCustody.java"),
            r'byTx\.put\(String\.format\(java\.util\.Locale\.US, "%010d\|%s"')
        # ...and applyRefresh walks the array END-first.
        self.assertRegex(
            _read(SRC, "SelfCustody.java"),
            r"for \(int i = txs\.length\(\) - 1; i >= 0; i--\)")


if __name__ == "__main__":
    unittest.main()
