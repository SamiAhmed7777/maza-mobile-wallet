#!/usr/bin/env python3
"""Wiring contract for QUANT-1: quantum-hygiene spend warnings.

The BEHAVIOR lives where it is executed:
  - the pure decision table (addressRisk / txRisk / warningTitle /
    warningText) is driven on the desktop JVM by crypto/SelfTest.java
    quantumPolicyChecks() (10 rows incl. the EXPOSED-over-REUSED
    priority and the dialog-suppression contract);
  - the on-device demonstration is a device-lane item.

This file pins the WIRING the SelfTest cannot see: QuantumPolicy
purity (no Android imports), the SelfTest drive, the send-flow gate on
the FINAL selection (cancel must abort BEFORE the broadcast), the
bounded fail-closed dialog await, the persisted bounded spent-from set
(loaded at construction, cleared with the seed, best-effort recorded
only AFTER a successful broadcast), the incoming-count scan feeding
the gate from the refresh surfaces, the count-only log line, and the
docs honesty (DECISIONS D26 + the user-guide warning row).
"""
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QP = os.path.join(REPO, "android", "src", "com", "mazawallet",
                   "crypto", "QuantumPolicy.java")
SELFTEST = os.path.join(REPO, "android", "src", "com", "mazawallet",
                        "crypto", "SelfTest.java")
CUSTODY = os.path.join(REPO, "android", "src", "com", "mazawallet",
                       "SelfCustody.java")
DECISIONS = os.path.join(REPO, "DECISIONS.md")
USER_GUIDE = os.path.join(REPO, "docs", "user-guide.md")


def read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


class QuantumPolicyPurity(unittest.TestCase):
    """QuantumPolicy: pure decision class, no Android imports."""

    def test_no_android_imports(self):
        src = read(QP)
        self.assertIsNone(re.search(r"import\s+android\b", src),
                          "QuantumPolicy must stay Android-import-free")

    def test_shape(self):
        src = read(QP)
        self.assertIsNotNone(re.search(r"\bpublic\s+final\s+class\s+"
                                       r"QuantumPolicy\b", src))
        self.assertIsNotNone(re.search(r"\bprivate\s+QuantumPolicy\s*\(\s*\)",
                                       src), "no instances: static-only core")
        for sym in ("CLEAN", "REUSED", "EXPOSED", "SPENT_SET_MAX",
                    "addressRisk", "txRisk", "warningTitle", "warningText"):
            self.assertIsNotNone(re.search(r"\b%s\b" % sym, src),
                                 "missing symbol: %s" % sym)


class SelfTestDrive(unittest.TestCase):
    """The desktop SelfTest drives the decision table."""

    def test_quantum_checks_defined_and_called(self):
        src = read(SELFTEST)
        self.assertIsNotNone(re.search(r"\bquantumPolicyChecks\s*\(\s*\)\s*\{",
                                       src), "scenario method missing")
        self.assertIsNotNone(re.search(r"quantumPolicyChecks\s*\(\s*\)\s*;",
                                       src), "scenario not invoked in main")

    def test_rows_pin_the_contract(self):
        src = read(SELFTEST)
        for needle in ("EXPOSED and outranks reuse",
                       "WORST input class",
                       "CLEAN dialog suppressed",
                       "spent-from set is bounded"):
            self.assertIn(needle, src)


class SelfCustodyWiring(unittest.TestCase):
    """The send flow applies the decisions; cancel aborts pre-broadcast."""

    def test_import_and_gate(self):
        src = read(CUSTODY)
        self.assertIsNotNone(re.search(r"import\s+com\.mazawallet\.crypto\."
                                       r"QuantumPolicy;", src))
        self.assertIsNotNone(re.search(r"QuantumPolicy\.txRisk\s*\(", src),
                             "send flow must call the decision core")
        self.assertIsNotNone(re.search(
            r"if\s*\(risk\s*!=\s*QuantumPolicy\.CLEAN\s*\)\s*\{", src),
            "the CLEAN gate is what keeps silent sends silent")
        self.assertIn("nothing was broadcast", src),
        # cancel message never overstates: it names the no-broadcast fact
        self.assertIn("Send cancelled at the hygiene warning", src)

    def test_cancel_precedes_broadcast(self):
        src = read(CUSTODY)
        gate = src.find("if (risk != QuantumPolicy.CLEAN) {")
        broadcast = src.find('if (b.code != 200)')
        self.assertGreater(gate, 0)
        self.assertGreater(broadcast, gate,
                           "the hygiene gate must run BEFORE the broadcast")

    def test_dialog_fail_closed_and_bounded(self):
        src = read(CUSTODY)
        self.assertIsNotNone(re.search(r"new\s+AlertDialog\.Builder\(act\)",
                                       src))
        self.assertIsNotNone(re.search(
            r"latch\.await\(\s*120\s*,\s*TimeUnit\.SECONDS\s*\)\s*&&\s*go\[0\]",
            src), "await must be bounded AND the answer must be read")
        self.assertIn("fail closed", src)

    def test_spent_set_lifecycle(self):
        src = read(CUSTODY)
        self.assertIsNotNone(re.search(r'KEY_SPENT_ADDRS\s*=\s*"spent_addrs"',
                                       src))
        self.assertIsNotNone(re.search(r"loadSpentSet\s*\(", src),
                             "persisted facts must load at construction")
        self.assertIn("prefs.edit().remove(KEY_SPENT_ADDRS)", src),
        self.assertIn("rememberSpentFrom(finalSel)", src)
        recorded = src.find("rememberSpentFrom(finalSel)")
        ok200 = src.find('if (b.code != 200)')
        self.assertGreater(recorded, ok200,
                           "spend facts are recorded only AFTER a "
                           "successful broadcast")
        self.assertIn("QuantumPolicy.SPENT_SET_MAX", src)

    def test_usage_scan_feeds_the_gate(self):
        src = read(CUSTODY)
        self.assertIsNotNone(re.search(
            r"private\s+volatile\s+Map<String,\s*Integer>\s*"
            r"lastIncomingByAddr;", src),
            "cross-thread read (send worker) needs the volatile")
        self.assertIsNotNone(re.search(r"incomingCountScan\s*\(", src))
        self.assertIn("lastIncomingByAddr = scan.incomingByAddr;", src)
        self.assertIsNotNone(re.search(r"incomingCountsFor\s*\(", src))
        self.assertIsNotNone(re.search(r"spentFlagsFor\s*\(", src))

    def test_log_line_is_count_only(self):
        src = read(CUSTODY)
        line = 'AppLog.i("send hygiene warn class=" + risk);'
        self.assertIn(line, src)
        # the gate's own log line stays count-only: no address, no amount
        for token in ("finalSel", "toHash160", "amountSats"):
            self.assertNotIn(token, line)
        # and no second log line was added around the gate
        region = src[src.find("if (risk != QuantumPolicy.CLEAN) {"):
                     src.find("final long feeF = fee;")]
        self.assertEqual(region.count("AppLog."), 1,
                         "exactly one count-only log line at the gate")


class DocsHonesty(unittest.TestCase):
    """The decisions and the user guide carry the model and its bounds."""

    def test_decisions_d26(self):
        src = read(DECISIONS)
        self.assertIsNotNone(re.search(r"^##\s+D26\b.*$", src, re.M),
                             "DECISIONS.md D26 heading missing")

    def test_user_guide_mentions_the_warning(self):
        src = read(USER_GUIDE)
        self.assertIsNotNone(re.search(r"hygiene warning", src, re.I),
                             "user-guide warning row missing")


if __name__ == "__main__":
    unittest.main()
