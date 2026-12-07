"""IDX-12-b: the indexer origin is decoupled from the walletbench endpoint.
IDX-12-c: the decoupled default home moved to the dedicated subdomain
(the bare apex became the Explorer SPA home).

The indexer moved to its own front door 2026-12-06; the walletbench
origin's /indexer route was retired (404). These pins hold the app-side
consequences: the resolution default is the dedicated home, a non-empty
indexer_url override still wins, the saved walletbench endpoint is no
longer an input, and the retired composition (walletbench origin + an
/indexer-prefixed path, which also double-prefixed through Api.http's
raw base+path concatenation) is gone from every construction site.

Scope note: assertions are CODE tokens with boundary-aware regexes or
function-body-scoped scans, never a bare substring, so a comment that
merely names a symbol cannot satisfy them.
"""

import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
SRC = os.path.join(ROOT, "android", "src", "com", "mazawallet")


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as fh:
        return fh.read()


def _function_body(text, name):
    """The source of one method: from its signature line through the
    braces that close it (brace-depth scan, not a next-member regex - a
    same-indent field declaration or a nested type must not truncate the
    span a negative assert scans)."""
    m = re.search(r"^\s+.*\b%s\s*\(" % re.escape(name), text, re.M)
    if not m:
        return ""
    start = m.start()
    depth = 0
    seen_open = False
    for i in range(m.end(), len(text)):
        c = text[i]
        if c == "{":
            depth += 1
            seen_open = True
        elif c == "}":
            depth -= 1
            if seen_open and depth <= 0:
                return text[start:i + 1]
    return text[start:]


class TestIndexerOriginResolution(unittest.TestCase):
    def test_default_is_the_dedicated_home(self):
        client = _read(SRC, "IndexerClient.java")
        self.assertRegex(
            client,
            r"DEFAULT_INDEXER_BASE\s*=\s*\"https://indexer\.mazaexplorer\.samitest\.space\"")
        # IDX-12-c negative pin: the bare apex fronts the Explorer SPA
        # (HTML on every path) - it must never be the API home again.
        self.assertNotIn('"https://mazaexplorer.samitest.space"', client)

    def test_override_wins_before_the_default(self):
        client = _read(SRC, "IndexerClient.java")
        body = _function_body(client, "configuredBase")
        override_pos = body.find('if (override.length() != 0)')
        default_pos = body.find("return DEFAULT_INDEXER_BASE")
        self.assertGreater(override_pos, -1, "override branch missing")
        self.assertGreater(default_pos, override_pos,
                           "default must come AFTER the override branch")

    def test_saved_wallet_endpoint_is_no_longer_an_input(self):
        client = _read(SRC, "IndexerClient.java")
        body = _function_body(client, "configuredBase")
        self.assertNotIn("KEY_URL", body)
        self.assertNotIn("/indexer", body)

    def test_malformed_override_still_returns_null(self):
        # Explorer's no-indexer note path stays reachable.
        client = _read(SRC, "IndexerClient.java")
        body = _function_body(client, "configuredBase")
        self.assertRegex(body, r"if \(override\.length\(\) != 0\) return validHttpBase\(override\);")

    def test_bench_endpoint_default_tracks_the_live_front_door(self):
        # The walletbench origin keeps serving the wallet; its front door
        # is the deploy-side lane's to move. IDX-13 (2026-12-06): repointed
        # after the THIRD front-door migration - the mazatest vhost was
        # removed from the Caddy config and its DNS retired; the wallet
        # now lives behind mazamobile.samitest.space (same backend).
        main = _read(SRC, "MainActivity.java")
        self.assertIn('DEFAULT_URL = "https://mazamobile.samitest.space"', main)
        # IDX-13 negative pin: no quoted https literal of the retired host
        # may survive anywhere in MainActivity (its site block is gone from
        # the Caddy config; prose mentions stay scheme-less by contract).
        self.assertNotIn('"https://mazatest.sami-host.me"', main)


class TestRetiredCompositionGone(unittest.TestCase):
    def test_no_indexer_prefixed_paths_anywhere_in_selfcustody(self):
        text = _read(SRC, "SelfCustody.java")
        self.assertNotRegex(text, r'"/indexer/api/v1/')
        self.assertNotRegex(text, r"baseUrl\(\)\s*\+\s*\"/indexer\"")

    def test_public_sites_compose_base_plus_root_paths(self):
        text = _read(SRC, "SelfCustody.java")
        self.assertRegex(
            text, r"Api\.http\(indexerBase\(\), null, \"POST\",\s*\"/api/v1/wallet\", body\)")
        self.assertRegex(text, r"\? \"/api/v1/qr/\" \+ addr")
        self.assertRegex(text, r'\? "/api/v1/broadcast" : "/api/broadcast"')

    def test_base_resolution_reads_main_prefs_file(self):
        # indexer_url lives in MainActivity.PREFS (the "maza" file where
        # ExplorerActivity and the Settings override read it) - NOT the
        # selfcustody file.
        text = _read(SRC, "SelfCustody.java")
        body = _function_body(text, "indexerBase")
        self.assertIn("IndexerClient.configuredBase", body)
        self.assertIn("MainActivity.PREFS", body)
        self.assertNotIn('"selfcustody"', body)
        self.assertRegex(body, r'throw new IOException\("no indexer configured"\)')


if __name__ == "__main__":
    unittest.main()
