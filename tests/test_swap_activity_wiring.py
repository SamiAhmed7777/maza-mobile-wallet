"""SWAP-3-b source-contract pins: SwapActivity + endpoint wiring.

Static pins only. The behavioral routeKey rows live in
SelfTest.swapRouteKeyChecks on the desktop JVM; the decision-row behavior
lives in SelfTest.swapFlowChecks (SWAP-3-a).
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ACTIVITY = ROOT / "android/src/com/mazawallet/SwapActivity.java"
TRANSPORT = ROOT / "android/src/com/mazawallet/SwapsTransport.java"
CLIENT = ROOT / "android/src/com/mazawallet/crypto/SwapClient.java"
NET = ROOT / "android/src/com/mazawallet/Net.java"
API = ROOT / "android/src/com/mazawallet/Api.java"
INDEXER = ROOT / "android/src/com/mazawallet/IndexerClient.java"
SETTINGS = ROOT / "android/src/com/mazawallet/SettingsActivity.java"
MANIFEST = ROOT / "android/AndroidManifest.xml"
STRINGS = ROOT / "android/res/values/strings.xml"
SELFTEST = ROOT / "android/src/com/mazawallet/crypto/SelfTest.java"


def _text(path):
    # ASCII read scoped to the files THIS change owns (house rule);
    # SettingsActivity/SelfTest are legacy and may carry em-dashes.
    enc = "ascii" if path in (ACTIVITY, TRANSPORT) else "utf-8"
    return path.read_text(encoding=enc)


class SwapActivityPins(unittest.TestCase):

    def test_activity_exists_top_level_ascii(self):
        text = ACTIVITY.read_bytes()
        text.decode("ascii")  # android/ sources are pure ASCII
        self.assertIn("public final class SwapActivity extends Activity", _text(ACTIVITY))

    def test_no_nested_class_capturing_outer(self):
        # d8 rule: no anonymous/named nested class in the activity file;
        # listeners are lambdas (desugar clean) and the transport is a
        # top-level class of its own.
        src = _text(ACTIVITY)
        self.assertNotRegex(src, r"new\s+\w[\w.<>]*\s*\([^)]*\)\s*\{",
                            "no anonymous inner class in SwapActivity (d8 rule)")
        # Declaration lines only (column 0); javadoc mentions of "class"
        # must not count.
        decls = re.findall(r"^(?:public\s+|final\s+)*class\s+\w+", src, re.M)
        self.assertEqual(len(decls), 1,
                         "exactly one class declaration: the top-level activity")

    def test_theme_applied_before_views(self):
        src = _text(ACTIVITY)
        apply_at = src.index("ThemeController.applyTheme(this,")
        build_at = src.index("buildScreen();")
        content_at = src.index("setContentView(")
        self.assertLess(apply_at, build_at)
        self.assertLess(apply_at, content_at,
                        "S-3 contract: applyTheme BEFORE any view")

    def test_endpoint_default_is_the_mazapay_front_door(self):
        # SUPERSEDED 2026-12-11 (Sami-directed in the maza-dev lane): the
        # swaps endpoint field now PRE-FILLS the MazaPay front door when no
        # URL is saved. The pref itself stays unsaved until the operator
        # taps Save (savedBase() still gates every action), and the baked
        # host is the only https literal in the activity - pinned here so
        # it cannot drift silently. D27 records the supersede.
        src = _text(ACTIVITY)
        self.assertIn('KEY_SWAPS_URL = "swaps_url"', src)
        self.assertIn('prefs.getString(KEY_SWAPS_URL, "")', src)
        self.assertIn("swaps_endpoint_empty", src)
        urls = re.findall(r'https?://[A-Za-z0-9.-]+', src)
        self.assertEqual(urls, ["https://mazapay.samitest.space"],
                         "exactly one baked endpoint: the MazaPay front door")
        self.assertIn('saved == null ? "https://mazapay.samitest.space" : saved', src)
        # The inline ternary form is intentional: this pin matches the exact
        # literal, so a future "cleanup" that extracts it to a constant is
        # expected to update this pin in the same change, not fight it.

    def test_endpoint_validation_shared_with_indexer(self):
        src = _text(ACTIVITY)
        self.assertIn("IndexerClient.validHttpBase(", src)
        indexer = _text(INDEXER)
        self.assertIn("static String validHttpBase(String value)", indexer)
        self.assertIn("SWAP-3-b", indexer)

    def test_no_second_endpoint_literal_baked(self):
        # The MazaPay front-door default is the ONE directed baked host
        # (pinned above); no other URL shape may appear in the activity.
        src = _text(ACTIVITY)
        self.assertNotIn("http://", src)
        self.assertNotIn("DEFAULT_", src, "no second baked swaps default exists")

    def test_fund_and_load_go_through_net_with_retry(self):
        transport = _text(TRANSPORT)
        self.assertIn("implements SwapClient.Http", transport)
        self.assertEqual(transport.count("Net.withRetry("), 2,
                         "both transport methods route through the table")
        self.assertIn("Api.httpRaw(", transport)
        self.assertIn("SwapClient.routeKey(path)", transport)

    def test_transport_is_top_level_ascii(self):
        src = _text(TRANSPORT)
        self.assertIn("final class SwapsTransport implements SwapClient.Http", src)
        self.assertNotIn("android.", src.split("import ")[0])
        self.assertTrue(src.startswith("package com.mazawallet;"))

    def test_height_evidence_fail_closed(self):
        src = _text(ACTIVITY)
        # Any failure -> 0 -> the policy refuses the refund window.
        self.assertIn("catch (IOException | JSONException | RuntimeException e) {\n            return 0;",
                      src)
        self.assertIn("json.optLong(\"height\", 0)", src)
        self.assertIn("return h > 0 ? h : 0;", src)

    def test_fund_has_confirmation_step(self):
        # Judge polish fold: fund authorizes a SERVER-SIDE spend - confirm
        # dialog first, cancel aborts before any network call.
        src = _text(ACTIVITY)
        self.assertIn("private void confirmFund()", src)
        self.assertIn("android.app.AlertDialog.Builder", src)
        self.assertIn("swaps_fund_confirm_body", src)
        self.assertIn("swaps_cancel", src)
        self.assertLess(src.index("v -> confirmFund()"),
                        src.index("private void fundCurrent()"))

    def test_endpoint_change_clears_stale_view(self):
        # Judge polish fold: a loaded swap view belongs to the OLD endpoint;
        # never leave it actionable against a new one.
        src = _text(ACTIVITY)
        self.assertIn("private void resetDecisionCard()", src)
        self.assertIn("current = null;", src)
        self.assertIn("swaps_state_reset", src)
        self.assertLess(src.index("resetDecisionCard();"),
                        src.index("private void loadSwap()"))

    def test_destroyed_guard(self):
        # Judge polish fold: every background->UI runnable checks the flag.
        # SWAP-3-c-ii added the claim flow's two guarded posts (success +
        # failure) and the lockTick early return on top of load(1)/fund(1);
        # SWAP-3-d adds the create flow's two guarded posts the same way -
        # the live count is 9; widened with each flow, never dropped.
        src = _text(ACTIVITY)
        self.assertIn("private volatile boolean destroyed;", src)
        self.assertIn("protected void onDestroy() {\n        destroyed = true;",
                      src)
        self.assertEqual(src.count("if (destroyed) return;"), 9)


class ManifestAndSettingsPins(unittest.TestCase):

    def test_activity_registered_not_exported_with_configchanges(self):
        manifest = _text(MANIFEST)
        self.assertIn('android:name=".SwapActivity"', manifest)
        idx = manifest.index(".SwapActivity")
        chunk = manifest[max(0, idx - 40):idx + 400]
        self.assertIn('android:exported="false"', chunk)
        self.assertIn("android:configChanges=", chunk)
        self.assertIn("uiMode", chunk)

    def test_settings_entry_card(self):
        src = _text(SETTINGS)
        self.assertIn("settings_swaps_open", src)
        self.assertIn("new Intent(this, SwapActivity.class)", src)
        self.assertLess(src.index("settings_swaps_open"), src.index(
            "new Intent(this, SwapActivity.class)"))

    def test_w3_count_widened(self):
        src = (ROOT / "tests/test_w3_network_repaint.py").read_text()
        self.assertIn('manifest.count("android:configChanges="), 4', src)


class StringsPins(unittest.TestCase):

    STRINGS = [
        "settings_swaps", "settings_swaps_note", "settings_swaps_open",
        "swaps_title", "swaps_subtitle", "swaps_endpoint_label",
        "swaps_endpoint_save", "swaps_endpoint_saved", "swaps_endpoint_cleared",
        "swaps_endpoint_bad", "swaps_endpoint_empty", "swaps_id_hint",
        "swaps_load", "swaps_loading", "swaps_working", "swaps_done",
        "swaps_ready", "swaps_no_id", "swaps_load_failed", "swaps_fund_failed",
        "swaps_fund_confirm_title", "swaps_fund_confirm_body",
        "swaps_fund_confirm_ok", "swaps_cancel", "swaps_state_reset",
        "swaps_refund_in_blocks", "swaps_signing_pending", "swaps_action_fund",
    ]

    def test_all_strings_present_and_ascii(self):
        src = _text(STRINGS)
        for key in self.STRINGS:
            self.assertIn(f'<string name="{key}">', src, key)
        STRINGS.read_bytes().decode("ascii")

    def test_format_args_declared(self):
        src = _text(STRINGS)
        self.assertIn("Swap load failed: %1$s", src)
        self.assertIn("Fund request failed: %1$s", src)
        self.assertIn("Refund window opens in %1$d blocks", src)
        self.assertIn("swap %1$s from its wallet", src)


class NetTablePins(unittest.TestCase):

    def test_swap_rows_registered(self):
        src = _text(NET)
        self.assertIn('new Route("POST", "/swaps", 1, false)', src)
        self.assertIn('new Route("POST", "/swaps/fund", 1, true)', src)
        self.assertIn('new Route("POST", "/swaps/reconcile", 1, true)', src)
        self.assertIn('new Route("GET", "/swaps", 3, false)', src)
        self.assertIn('new Route("GET", "/api/v0/stats", 3, false)', src)

    def test_spend_rows_pinned_at_one(self):
        # The SPEND shape is the row values themselves: fund and reconcile
        # are attempts==1 AND spend=true, on the same lines (no separate
        # order assumption).
        src = _text(NET)
        self.assertIn('new Route("POST", "/swaps/fund", 1, true)', src)
        self.assertIn('new Route("POST", "/swaps/reconcile", 1, true)', src)
        self.assertIn("can trigger the refund broadcast", src)
        # The conservative create row: non-idempotent, one attempt.
        self.assertIn('new Route("POST", "/swaps", 1, false)', src)

    def test_route_key_pure_and_registered_in_selftest(self):
        client = _text(CLIENT)
        self.assertIn("public static String routeKey(String path)", client)
        self.assertTrue(client.split("public final class")[0].startswith(
            "package com.mazawallet.crypto;"))
        self.assertNotIn("import android", client)
        st = _text(SELFTEST)
        self.assertIn('section("SwapClient.routeKey retry-route mapping (SWAP-3-b)")', st)
        self.assertIn("swapRouteKeyChecks();", st)
        self.assertIn("private static void swapRouteKeyChecks()", st)


class ApiRawBodyPins(unittest.TestCase):

    def test_raw_variant_exists_and_delegates(self):
        src = _text(API)
        self.assertIn("public static Resp httpRaw(String baseUrl, String token,",
                      src)
        self.assertIn("return httpRaw(baseUrl, token, method, path,", src)
        self.assertIn('body.getBytes("UTF-8")', src)
        self.assertNotIn("body.toString().getBytes", src)


if __name__ == "__main__":
    unittest.main()
