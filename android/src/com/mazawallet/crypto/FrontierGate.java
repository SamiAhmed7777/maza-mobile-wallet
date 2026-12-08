package com.mazawallet.crypto;

/**
 * FRONTIER-LOCK: the process-wide gate for the two monotonic counters
 * that more than one screen writes.
 *
 * Writers (all inside this one app process):
 *  - the receive frontier recv_idx (SelfCustody's prefs store):
 *    SelfCustody's NEXT mechanic advances it to the next unused receive
 *    index, and SwapActivity's claim path allocates the claim
 *    destination ONE past it and reserves it (D26/D28);
 *  - the swap-account allocation counter swap_key_alloc (D28 producer
 *    rule): SwapActivity's create path allocates one dedicated key per
 *    create attempt, counter BEFORE the POST.
 *
 * Every read-modify-write of either counter runs inside
 * synchronized (FrontierGate.LOCK) { ... } and rebases on the PERSISTED
 * value inside the gate - a screen's in-memory mirror can be stale
 * (SwapActivity reserves F+1 while SelfCustody's mirror still shows F),
 * and only the persisted value is the shared truth. Failure mode
 * without the gate: the same receive address handed out twice (address
 * reuse - hygiene, not fund loss; the watch set still covers it).
 *
 * Pure Java, zero android imports: the desktop SelfTest drives the
 * fail-closed destination decision and the gate's mutual-exclusion
 * behavior directly.
 */
public final class FrontierGate {

    /** The single lock object every frontier writer synchronizes on. */
    public static final Object LOCK = new Object();

    private FrontierGate() { }

    /**
     * The claim-destination decision (D28): ONE index past the current
     * receive frontier, fail-closed. Returns -1 when the destination
     * would reach the watch window limit (refused - a destination
     * outside the watched window would be a blind address), when the
     * frontier itself is negative (corrupt pref), or when frontier+1
     * would overflow int.
     */
    public static int claimDestinationIndex(int frontier, int limit) {
        if (limit < 0) {
            throw new IllegalArgumentException("limit < 0");
        }
        if (frontier < 0 || frontier + 1 < 0) {
            return -1;
        }
        int dest = frontier + 1;
        if (dest >= limit) {
            return -1;
        }
        return dest;
    }
}
