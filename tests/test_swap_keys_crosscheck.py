#!/usr/bin/env python3
"""SWAP-3-c-i cross-implementation check: the Java swap-claim key
derivation (SwapKeys.claimKey) vs tools/oracle.py's independent BIP32
math.

The design fact under test (DECISIONS D28): the wallet's escrow-claim
keys live at the DEDICATED BIP44 account m/44'/13'/1'/0/<index>, so they
can never collide with account 0's watched receive/change windows. The
oracle side is derived with tools/oracle.py (imported by a probed
interpreter, never reimplemented here), the Java side is compiled
standalone on the desktop JVM with a generated driver, and the test
asserts:

  - pub(index 0) and pub(index 1) match oracle.py's compressed pubkeys
    for m/44'/13'/1'/0/{0,1} byte-for-byte,
  - the swap-account pubkeys DIFFER from oracle.py's account-0
    receive/change keys at the same index (branch separation, both sides),
  - the MAZA mainnet address of the swap key equals
    oracle.address_from_pubkey(pub, 50).

The path string is pinned HERE as the design constant - the Java side is
graded against this independent re-derivation, not against its own
composition.

Interpreter note: tools/oracle.py needs the `ecdsa` dev dependency
(tools/requirements.txt), which the default `python3` on this host does
not carry. The test probes candidate interpreters and SKIPS honestly
when none can import it - the same shape as the electrumx integration
skips - rather than reimplementing the math or hard-failing environments
that lack the dev dependency.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CRYPTO = os.path.join(REPO, "android", "src", "com", "mazawallet", "crypto")
JAVAC = shutil.which("javac")
JAVA = shutil.which("java")

# Fixed 64-byte seed for BOTH implementations (deterministic, not a real
# wallet seed; nothing sensitive here).
SEED_HEX = hashlib.sha256(b"maza-swapkeys-crosscheck-seed").digest().hex() * 2

# D28 design constants, pinned here as the authority.
SWAP_PATH_0 = "m/44'/13'/1'/0/0"
SWAP_PATH_1 = "m/44'/13'/1'/0/1"
ACCT0_RECV_0 = "m/44'/13'/0'/0/0"
ACCT0_CHANGE_0 = "m/44'/13'/0'/1/0"

PY_SIDE = r"""
import hashlib
import json
import sys

sys.path.insert(0, %r)

from tools.oracle import address_from_pubkey, compressed_pubkey, derive_path

SEED = hashlib.sha256(b"maza-swapkeys-crosscheck-seed").digest() * 2
k0, _ = derive_path(SEED, %r)
k1, _ = derive_path(SEED, %r)
r0, _ = derive_path(SEED, %r)
c0, _ = derive_path(SEED, %r)
print(json.dumps({
    "pub0": compressed_pubkey(k0).hex(),
    "pub1": compressed_pubkey(k1).hex(),
    "recv0": compressed_pubkey(r0).hex(),
    "change0": compressed_pubkey(c0).hex(),
    "addr0": address_from_pubkey(compressed_pubkey(k0), 50),
}))
""" % (REPO, SWAP_PATH_0, SWAP_PATH_1, ACCT0_RECV_0, ACCT0_CHANGE_0)

DRIVER = """
import com.mazawallet.crypto.Bip44Maza;
import com.mazawallet.crypto.Bip32;
import com.mazawallet.crypto.Hex;
import com.mazawallet.crypto.SwapKeys;

public class SwapKeysDriver {
    public static void main(String[] args) {
        byte[] seed = Hex.fromHex(args[0]);
        Bip32.Node k0 = SwapKeys.claimKey(seed, 0);
        Bip32.Node k1 = SwapKeys.claimKey(seed, 1);
        Bip32.Node recv0 = Bip44Maza.keyAt(Bip44Maza.accountNode(seed), 0, 0);
        Bip32.Node change0 = Bip44Maza.keyAt(Bip44Maza.accountNode(seed), 1, 0);
        System.out.println("pub0=" + Hex.toHex(k0.pub()));
        System.out.println("pub1=" + Hex.toHex(k1.pub()));
        System.out.println("recv0=" + Hex.toHex(recv0.pub()));
        System.out.println("change0=" + Hex.toHex(change0.pub()));
        System.out.println("addr0=" + Bip44Maza.address(k0));
    }
}
"""


def _oracle_interpreter():
    """An interpreter that can import tools.oracle's dev deps, or None."""
    candidates = [sys.executable, "python3.12", "python3.11", "python3.10"]
    for cand in candidates:
        exe = shutil.which(cand) or (cand if os.path.sep in cand else None)
        if not exe:
            continue
        probe = subprocess.run([exe, "-c", "import ecdsa"],
                               capture_output=True)
        if probe.returncode == 0:
            return exe
    return None


def java_driver_output(seed_hex):
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "SwapKeysDriver.java")
        with open(src, "w") as handle:
            handle.write(DRIVER)
        proc = subprocess.run(
            [JAVAC, "-sourcepath", os.path.join(REPO, "android", "src"),
             "-d", tmp, src],
            capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError("javac failed: " + proc.stderr[-2000:])
        run = subprocess.run(
            [JAVA, "-cp", tmp + os.pathsep + CRYPTO, "SwapKeysDriver", seed_hex],
            capture_output=True, text=True)
        if run.returncode != 0:
            raise RuntimeError("java failed: " + run.stderr[-2000:])
        return dict(re.findall(r"(\w+)=(\S+)", run.stdout))


class SwapKeysCrossCheck(unittest.TestCase):

    def test_swap_account_keys_match_oracle_and_differ_from_account0(self):
        interp = _oracle_interpreter()
        if interp is None:
            self.skipTest("tools/oracle.py dev deps (ecdsa) unavailable in "
                          "every candidate interpreter")
        self.assertIsNotNone(JAVAC, "desktop javac required")
        self.assertIsNotNone(JAVA, "desktop java required")

        out = subprocess.run([interp, "-c", PY_SIDE], capture_output=True,
                             text=True)
        if out.returncode != 0:
            self.fail("oracle side failed: " + out.stderr[-2000:])
        py = json_loads(out.stdout)

        got = java_driver_output(SEED_HEX)

        self.assertEqual(got["pub0"], py["pub0"],
                         "swap claim key index 0 diverges from oracle.py")
        self.assertEqual(got["pub1"], py["pub1"],
                         "swap claim key index 1 diverges from oracle.py")

        # Branch separation, on BOTH implementations.
        self.assertNotEqual(got["pub0"], got["recv0"])
        self.assertNotEqual(got["pub0"], got["change0"])
        self.assertNotEqual(py["pub0"], py["recv0"])
        self.assertNotEqual(py["pub0"], py["change0"])

        # The MAZA mainnet address of the swap key (version 50), oracle-side.
        self.assertEqual(got["addr0"], py["addr0"])

    def test_two_indexes_never_share_a_pubkey(self):
        if JAVAC is None or JAVA is None:
            self.skipTest("desktop JDK not available")
        got = java_driver_output(SEED_HEX)
        self.assertNotEqual(got["pub0"], got["pub1"])


def json_loads(text):
    import json
    return json.loads(text.strip().splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
