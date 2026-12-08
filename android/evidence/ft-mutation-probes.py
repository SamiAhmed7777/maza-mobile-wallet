#!/usr/bin/env python3
"""FRONTIER-LOCK mutation probes: the pins must bite. Each probe mutates
ONE load-bearing byte-span, runs the gate pin file, restores cmp-exact."""
import subprocess
import hashlib
import pathlib

ROOT = pathlib.Path("/root/maza-mobile-wallet")
GATE = ROOT / "android/src/com/mazawallet/crypto/FrontierGate.java"
SWAPACT = ROOT / "android/src/com/mazawallet/SwapActivity.java"

PROBES = [
    ("gate-limit-refusal-drop", GATE,
     "        int dest = frontier + 1;\n"
     "        if (dest >= limit) {\n"
     "            return -1;\n"
     "        }\n"
     "        return dest;",
     "        int dest = frontier + 1;\n"
     "        return dest;",
     ["python3", "-m", "unittest", "tests.test_frontier_gate_wiring"]),
    ("claim-gate-removed", SWAPACT,
     "            synchronized (FrontierGate.LOCK) {\n"
     "                int frontier = prefsSelf.getInt("
     "SelfCustody.KEY_RECV_IDX, 0);",
     "            {\n"
     "                int frontier = prefsSelf.getInt("
     "SelfCustody.KEY_RECV_IDX, 0);",
     ["python3", "-m", "unittest", "tests.test_frontier_gate_wiring"]),
    ("next-rebase-dropped", ROOT
     / "android/src/com/mazawallet/SelfCustody.java",
     "            int fresh = prefs.getInt(KEY_RECV_IDX, 0);",
     "            int fresh = recvIndex;",
     ["python3", "-m", "unittest", "tests.test_frontier_gate_wiring"]),
]

failures = 0
for name, target, old, new, runner in PROBES:
    before = target.read_bytes()
    text = before.decode("utf-8")
    n = text.count(old)
    assert n == 1, f"{name}: anchor count {n} != 1"
    target.write_text(text.replace(old, new), encoding="utf-8")
    r = subprocess.run(runner, capture_output=True, text=True,
                       cwd=str(ROOT), timeout=180)
    target.write_bytes(before)
    after = target.read_bytes()
    restored = after == before
    if not restored:
        failures += 1
    bit = r.returncode != 0
    if not bit:
        failures += 1
    lines = [ln.strip() for ln in (r.stderr + r.stdout).splitlines()
             if "FAILED" in ln or "AssertionError" in ln]
    print(f"{name}: {'BIT' if bit else 'NOT-CAUGHT'} rc={r.returncode} "
          f"restore={'OK' if restored else 'MISMATCH'} "
          f"{lines[:2]}")
print("PROBES-DONE failures=", failures)
