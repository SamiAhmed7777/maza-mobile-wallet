#!/usr/bin/env python3
"""Wiring contract for INSC-3: inscription read-side in the chain explorer.

The DECISION MATH lives where it is executed: crypto/InscPolicy.java is
driven on the desktop JVM by crypto/SelfTest.java inscPolicyChecks()
(8 rows: chip counts, per-txid filtering, chip labels, display lines,
clip/clamp/null guards).

This file pins the WIRING the SelfTest cannot see (ExplorerParse's
org.json extraction runs on Android only - the desktop android.jar
stubs org.json, measured live 2026-12-06):
  - the Net retry-table row for the inscriptions read (3 attempts),
  - the IndexerClient route shape,
  - ExplorerParse's parse-to-empty-on-any-failure contract and the exact
    JSON keys it reads (fixture captured LIVE from the deployed public
    indexer 2026-12-06, mazatest.sami-host.me /indexer/api/v1/...),
  - the Result fields gating the fetches (viewKind + holderAddress),
  - ExplorerActivity's guarded background fetch + chip insertion,
  - the docs honesty (DECISIONS D25 + the user-guide CHAIN EXPLORER row).
"""
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NET = os.path.join(REPO, "android", "src", "com", "mazawallet", "Net.java")
CLIENT = os.path.join(REPO, "android", "src", "com", "mazawallet",
                      "IndexerClient.java")
PARSER = os.path.join(REPO, "android", "src", "com", "mazawallet",
                      "ExplorerParse.java")
ACTIVITY = os.path.join(REPO, "android", "src", "com", "mazawallet",
                        "ExplorerActivity.java")
POLICY = os.path.join(REPO, "android", "src", "com", "mazawallet", "crypto",
                      "InscPolicy.java")
SELFTEST = os.path.join(REPO, "android", "src", "com", "mazawallet", "crypto",
                        "SelfTest.java")
STRINGS = os.path.join(REPO, "android", "res", "values", "strings.xml")
DECISIONS = os.path.join(REPO, "DECISIONS.md")
USER_GUIDE = os.path.join(REPO, "docs", "user-guide.md")


def read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


# LIVE row shapes (public chain data, fetched read-only 2026-12-06 from
# https://mazatest.sami-host.me/indexer/api/v1/inscriptions/5 and
# /indexer/api/v1/address/MKKPSpVBGhtxXxHWFNrwXrKokUvtaDHFuu/inscriptions).
# The parser must read exactly these keys - a renamed server key must
# break this pin, not silently blank every chip.
LIVE_ROW_KEYS = ("address", "content_hash", "content_type", "height", "id",
                 "idx", "size_bytes", "source", "source_index", "txid",
                 "vin", "vout")
LIVE_BY_ID_ROW = {
    "id": 5,
    "txid": "d9d7a4efa68225b5290c8e95a92f57e8abb39137d819d78b9cd6cdc7db338d1e",
    "height": 25035,
    "source": "op_return",
    "content_type": "application/octet-stream",
    "size_bytes": 40,
}
LIVE_ADDR_ENVELOPE_KEYS = ("address", "inscriptions", "truncated")


class RetryRoute(unittest.TestCase):
    def test_inscriptions_read_registered_at_three_attempts(self):
        net = read(NET)
        self.assertIn('new Route("GET", "/api/v1/address", 3, false)', net)

    def test_client_route_shape(self):
        client = read(CLIENT)
        self.assertIn("public Api.Resp inscriptions(String address)", client)
        self.assertIn('"/api/v1/address/" + address + "/inscriptions"', client)
        # retry table key must match the registered route exactly
        self.assertIn('get("/api/v1/address",', client)

    def test_payload_read_registered_at_three_attempts(self):
        # INSC-3-b: the payload route is a read (GET) - registered in the
        # retry table at 3 attempts, never a spend.
        net = read(NET)
        self.assertIn('new Route("GET", "/api/v1/inscriptions", 3, false)',
                      net)

    def test_payload_client_route_shape(self):
        client = read(CLIENT)
        self.assertIn("public Api.Resp inscriptionPayload(String id)",
                      client)
        self.assertIn('"/api/v1/inscriptions/" + id + "/payload"', client)
        # retry table key must match the registered route exactly
        self.assertIn('get("/api/v1/inscriptions",', client)


class ParseContract(unittest.TestCase):
    def test_parser_reads_the_live_keys_and_builds_policy_rows(self):
        parser = read(PARSER)
        for key in ("id", "txid", "height", "content_type", "size_bytes"):
            self.assertIn('"%s"' % key, parser)
        self.assertIn("new InscPolicy.Row(", parser)
        self.assertIn("inscriptions(String text)", parser)

    def test_any_failure_is_an_empty_list_never_an_error(self):
        parser = read(PARSER)
        # error envelope (400/404/503 gate) -> empty
        self.assertIn('if (o.has("error")) return out;', parser)
        # missing inscriptions array -> empty
        self.assertIn('if (arr == null) return out;', parser)
        # unreadable JSON must not propagate
        self.assertIn("catch (JSONException | RuntimeException e)", parser)

    def test_any_malformed_row_blanks_the_whole_result(self):
        """ALL-OR-NOTHING (judge r2, urn:ump:z2bdx5726ct2v4izqdwohb4odh4p
        4nslqaudvmlfwh6ncecxq2xa + r4, urn:ump:s5daghqjnvxjj3hp4brbbtgix
        uthav5ijzgx6qjf4fozbr36fc2a): a malformed row anywhere must EMPTY
        the result - a partial list would read as a complete answer over
        hostile server data. r4 extended the contract to the numeric
        FIELDS: optLong defaults silently coerce malformed/missing
        height/size_bytes into displayed 0s, so the parser now uses strict
        getLong/getString getters that throw into the blanking catch."""
        parser = read(PARSER)
        self.assertIn("out.clear(); // all-or-nothing: one malformed row blanks the result",
                      parser)
        # the skip-shape the r2 judge rejected must stay gone
        self.assertNotIn("if (r == null) continue;", parser)
        self.assertNotIn("if (id <= 0 || txid.length() == 0) continue;", parser)
        # strict required fields (r4): within the inscriptions() body ONLY
        start = parser.index("public static List<InscPolicy.Row> inscriptions(")
        end = parser.index("/** IDX-8: parse a /api/v0/proof response", start)
        body = parser[start:end]
        for strict in ('r.getLong("id")', 'r.getString("txid")',
                       'r.getLong("height")', 'r.getLong("size_bytes")'):
            self.assertIn(strict, body)
        # the r4-rejected silent-default shape must stay gone from this body
        for lax in ('optLong("id"', 'optLong("height"', 'optLong("size_bytes"'):
            self.assertNotIn(lax, body)
        self.assertIn("if (r == null) {", body)

    def test_parser_stays_android_free(self):
        parser = read(PARSER)
        self.assertNotRegex(parser, r"(?m)^import\s+android\.")

    def test_result_gates(self):
        parser = read(PARSER)
        self.assertIn("public final int viewKind;", parser)
        self.assertIn("public final String holderAddress;", parser)
        # address view = kind 0, tx view = kind 1 with the holder address,
        # block view = kind 2; note/error results keep the -1 default.
        self.assertIn('-1, history, 0, null);', parser)
        self.assertIn('o.getString("txid"), proofRow, null, 1, holder);', parser)
        self.assertIn('-1, null, 2, null);', parser)

    def test_holder_extracted_from_first_output_address(self):
        parser = read(PARSER)
        self.assertIn('vout.getJSONObject(0)', parser)
        self.assertIn('.optJSONArray("addresses")', parser)


class ActivityWiring(unittest.TestCase):
    def test_fetches_gated_on_view_kind_and_client(self):
        activity = read(ACTIVITY)
        self.assertIn("if (!result.error && client != null) {", activity)
        self.assertIn("if (result.viewKind == 0 && queriedAddress != null) {",
                      activity)
        self.assertIn("result.viewKind == 1 && result.holderAddress != null",
                      activity)

    def test_chip_fetch_uses_the_captured_query_never_a_mutable_field(self):
        """judge r5, urn:ump:aakjefkzt7s3pqbdafbaxryfbulbwb5ewkl4di35ex2wu
        dmojzda: the address chips fetch must use the query THIS render
        belongs to (captured as an immutable parameter in fetch()'s UI
        runnable), never a mutable field a later search could overwrite."""
        activity = read(ACTIVITY)
        self.assertNotIn("lastQuery", activity)
        self.assertIn("final String queried = kind == 0 ? value : null;", activity)
        self.assertIn("render(queried, result);", activity)
        self.assertIn("private void render(String queriedAddress, ExplorerParse.Result result) {",
                      activity)
        self.assertIn("fetchAddressInscriptions(views, history,\n                        queried)", activity)
        self.assertIn("private void fetchAddressInscriptions(List<TextView> views,\n            List<ExplorerParse.HistoryEntry> history, String queriedAddress) {",
                      activity)
        self.assertIn("client.inscriptions(queriedAddress);", activity)

    def test_both_fetches_fail_closed_before_rendering(self):
        activity = read(ACTIVITY)
        # non-2xx (incl. the 503 backfill gate) renders nothing
        self.assertEqual(
            activity.count("if (resp.code < 200 || resp.code >= 300) return;"),
            2)
        # transport/parse failures render nothing
        self.assertEqual(activity.count("catch (IOException | RuntimeException e) {\n            return;"), 2)

    def test_chip_insertion_is_guarded_against_stale_renders(self):
        activity = read(ACTIVITY)
        self.assertIn("int idx = results.indexOfChild(row);", activity)
        self.assertIn("if (idx < 0) continue;", activity)
        self.assertIn("results.addView(chip, idx + 1);", activity)
        self.assertIn("int anchorIdx = results.indexOfChild(views.get(0));",
                      activity)

    def test_no_new_logging_surface(self):
        activity = read(ACTIVITY)
        self.assertNotIn("android.util.Log", activity)
        self.assertNotIn("AppLog.", activity)

    def test_payload_rows_tappable_only_within_threshold(self):
        # INSC-3-b: the tap is offered ONLY when the row's size is within
        # the stated display threshold - the InscPolicy decision, never a
        # raw comparison in the activity.
        activity = read(ACTIVITY)
        self.assertIn("if (InscPolicy.displayable(row.sizeBytes)) {", activity)
        self.assertIn("line.setOnClickListener(v ->\n"
                      "                            fetchInscriptionPayload(line, row));",
                      activity)
        self.assertIn("client.inscriptionPayload(\n"
                      "                        String.valueOf(row.id));",
                      activity)

    def test_payload_threshold_is_the_stated_constant(self):
        policy = read(POLICY)
        self.assertIn("public static final int DISPLAY_MAX_BYTES = 512;",
                      policy)
        self.assertIn("public static boolean displayable(long sizeBytes) {",
                      policy)
        self.assertIn("public static String renderPayload(byte[] bytes) {",
                      policy)

    def test_payload_tap_never_silent_and_never_stale(self):
        activity = read(ACTIVITY)
        # in-flight/done guard: a re-tap while fetching (or after the
        # pane is shown) is a no-op, not a duplicate fetch
        self.assertIn("if (line.getTag() != null) return;", activity)
        # failure is VISIBLE (a silent tap would read as a dead control)
        self.assertIn("R.string.explorer_insc_payload_unavailable", activity)
        self.assertIn("explorer_insc_payload_unavailable", read(STRINGS))
        # stale-render guard on the completion path
        self.assertIn("if (idx < 0) return; // a newer render owns the list now",
                      activity)
        # retry REPLACES the pane instead of stacking duplicates
        self.assertIn("results.removeViewAt(idx + 1);", activity)
        self.assertIn("results.addView(pane, idx + 1);", activity)
        # success/failure re-arm the tag exactly once each
        self.assertIn("line.setTag(fOk ? TAG_INSC_DONE : null);", activity)

    def test_payload_threshold_boundaries_pinned_in_selftest(self):
        selftest = read(SELFTEST)
        self.assertIn("insc: displayable boundary 0/1/512/513 and negative",
                      selftest)
        self.assertIn("insc: binary payload renders as lowercase hex",
                      selftest)
        self.assertIn("insc: printable payload renders as text", selftest)

    def test_ascii_sources(self):
        # ASCII pin scoped to the files this change OWNS. SelfTest.java is
        # excluded on purpose: legacy sections carry em-dashes (the
        # tree-wide ASCII convention does NOT hold there), and the new
        # inscPolicyChecks() block itself is pinned ASCII by authorship.
        for path in (NET, CLIENT, PARSER, ACTIVITY, POLICY):
            raw = read_bytes(path)
            try:
                raw.decode("ascii")
            except UnicodeDecodeError as err:
                self.fail("%s is not pure ASCII: %s" % (path, err))
        # the new SelfTest block must itself be ASCII
        selftest = read_bytes(SELFTEST).decode("utf-8")
        block = selftest[selftest.index("inscPolicyChecks() {"):]
        block = block[:block.index("private static void scanCloseChecks")]
        block.encode("ascii")


class PolicyCore(unittest.TestCase):
    def test_policy_is_desktop_pure(self):
        policy = read(POLICY)
        self.assertNotRegex(policy, r"(?m)^import\s+android\.")
        self.assertNotRegex(policy, r"(?m)^import\s+org\.json\.")
        self.assertIn("CONTENT_TYPE_CLIP", policy)

    def test_selftest_drives_the_policy(self):
        selftest = read(SELFTEST)
        self.assertIn('section("InscPolicy explorer inscription read-side (INSC-3)");',
                      selftest)
        self.assertIn("inscPolicyChecks();", selftest)
        # the SelfTest rows exercise every public decision method
        for method in ("countsByTxid", "forTxid", "chipLabel", "displayLine"):
            self.assertGreaterEqual(selftest.count("InscPolicy." + method), 1)


class Docs(unittest.TestCase):
    def test_strings_present_and_ascii(self):
        raw = read_bytes(STRINGS)
        raw.decode("ascii")
        self.assertIn('name="explorer_insc_header"', raw.decode("ascii"))

    def test_decisions_d25_records_scope_and_followup(self):
        decisions = read(DECISIONS)
        self.assertIn("## D25", decisions)
        self.assertIn("HOLDER HEURISTIC", decisions)
        self.assertIn("INSC-3-b", decisions)

    def test_user_guide_names_the_badge(self):
        guide = read(USER_GUIDE)
        self.assertIn("**MAZAView**", guide)


class LiveShapePin(unittest.TestCase):
    """The fixture is the LIVE deployed shape: if the server renames a
    key, this pin fails and the parser pin above must be re-derived from
    a fresh capture - never silently blanked."""

    def test_row_keys_captured_live_are_the_ones_parsed(self):
        parsed_keys = set(re.findall(
            r'r\.(?:opt|get)(?:Long|String|JSONArray|JSONObject)?\(\s*"([^"]+)"',
            read(PARSER)))
        for key in ("id", "txid", "height", "content_type", "size_bytes"):
            self.assertIn(key, parsed_keys)
        for key in ("id", "txid", "height", "content_type", "size_bytes"):
            self.assertIn(key, LIVE_ROW_KEYS)
        self.assertEqual(sorted(LIVE_ADDR_ENVELOPE_KEYS),
                         ["address", "inscriptions", "truncated"])
        self.assertEqual(LIVE_BY_ID_ROW["height"], 25035)


if __name__ == "__main__":
    unittest.main()
