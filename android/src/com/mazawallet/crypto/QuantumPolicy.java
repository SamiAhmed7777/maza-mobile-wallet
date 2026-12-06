package com.mazawallet.crypto;

/**
 * Quantum-hygiene spend warnings (backlog QUANT-1).
 *
 * Pure decision logic, no Android imports - the desktop SelfTest drives
 * every row (SelfTest.quantumPolicyChecks) and the Android wiring in
 * SelfCustody only applies the decisions. NO coin policy is touched:
 * no fee, confirmation, URI or selection parameter changes here; the
 * policy only advises (a warning dialog before an otherwise-normal
 * send) and never blocks a send the user confirms.
 *
 * Model, inherited from Bitcoin-family P2PKH mechanics (MazaCore
 * script/standard.cpp: a P2PKH input scriptSig carries the signature
 * AND the public key):
 *  - SPENDING an address reveals its public key on-chain. Once a
 *    cryptographically relevant quantum computer exists, a revealed
 *    public key yields the private key (Shor), so every satoshi that
 *    SITS on a spent-from address is the easiest target - EXPOSED.
 *  - An address that has received more than once is REUSED: the
 *    standard hygiene is one address per receive (receive, spend fully,
 *    move on), which also keeps the address's own history unlinkable.
 *
 * Facts the wallet can see are BOUNDED (documented, honest limits, the
 * D15 style): incoming counts come from the backend's history surface
 * (a capped row list - an aged-out receive is invisible), and the
 * spent-from set is client-observed (this wallet's own successful
 * broadcasts, persisted in prefs) - a seed restored onto a fresh
 * install does not know exposures it has not yet observed again.
 */
public final class QuantumPolicy {

    /** No hygiene concern for the audited inputs. */
    public static final int CLEAN = 0;
    /** An input address received funds on more than one occasion. */
    public static final int REUSED = 1;
    /** An input address has spent before: its public key is on-chain. */
    public static final int EXPOSED = 2;

    /** Cap on the persisted spent-from address set (bounded prefs
     *  growth; the insertion-oldest entries are dropped first). */
    public static final int SPENT_SET_MAX = 64;

    private QuantumPolicy() {
    }

    /** Risk class for ONE address from its usage facts.
     *  EXPOSED outranks REUSED (the exposed key is the quantum-urgent
     *  one; reuse is privacy/hygiene). incomingCount < 0 is invalid. */
    public static int addressRisk(int incomingCount, boolean spentFrom) {
        if (incomingCount < 0) {
            throw new IllegalArgumentException("incomingCount < 0");
        }
        if (spentFrom) return EXPOSED;
        if (incomingCount >= 2) return REUSED;
        return CLEAN;
    }

    /** Worst risk across a transaction's input addresses. The arrays
     *  must be the same length (null/empty inputs are CLEAN: nothing
     *  is being spent, nothing to warn about). */
    public static int txRisk(int[] incomingCounts, boolean[] spentFrom) {
        if (incomingCounts == null || spentFrom == null) {
            throw new IllegalArgumentException("null inputs");
        }
        if (incomingCounts.length != spentFrom.length) {
            throw new IllegalArgumentException("length mismatch");
        }
        int worst = CLEAN;
        for (int i = 0; i < incomingCounts.length; i++) {
            int r = addressRisk(incomingCounts[i], spentFrom[i]);
            if (r > worst) worst = r;
        }
        return worst;
    }

    /** Dialog title for a risk class; null for CLEAN (no dialog). */
    public static String warningTitle(int risk) {
        if (risk == EXPOSED) return "Spend from an exposed key";
        if (risk == REUSED) return "Reused address in this spend";
        return null;
    }

    /** Dialog body for a risk class; empty for CLEAN (and for any
     *  unknown class - fail silent-safe: an unknown class must not
     *  invent a claim). Never throws. */
    public static String warningText(int risk) {
        if (risk == EXPOSED) {
            return "One of the addresses being spent has spent before, "
                    + "so its public key is already visible on-chain. "
                    + "Once quantum computers can break elliptic-curve "
                    + "signatures, any coins that stay on such an "
                    + "address are the easiest ones to steal. Your "
                    + "funds are not blocked; consider moving the rest "
                    + "of that address's balance to a fresh address.";
        }
        if (risk == REUSED) {
            return "One of the addresses being spent has received "
                    + "funds more than once. The usual hygiene for "
                    + "Bitcoin-style addresses is one address per "
                    + "receive: spend an address fully, then let the "
                    + "wallet move to a fresh one. This is a privacy "
                    + "and quantum-hygiene note, not an error.";
        }
        return "";
    }
}
