package com.mazawallet.crypto;

/**
 * Pure decision core for the wallet's swap screen (SWAP-3-a). No android
 * imports; SelfTest drives it on the desktop JVM.
 *
 * The one question the screen asks per swap view: which actions may be
 * offered right now? The policy mirrors SwapClient's signing guards
 * FAIL-CLOSED -- an action the client would refuse is never offered, and
 * the row's note always says why, so a disabled button is never silent.
 *
 * Decisions key off the STRUCTURAL facts the client actually enforces
 * (funded escrow outpoint, redeem script present, preimage revealed,
 * positive value, in-range vout), never off the server's status string:
 * the status vocabulary is the server's, the structural facts are what
 * buildClaim/buildRefund really check.
 *
 * Claim outranks refund as the primary action when both are legal (the
 * happy path); refund is the escape hatch that becomes legal only after
 * the escrow's CLTV locktime AND only with chain-height evidence -- a
 * refund built before locktime is non-final and the node rejects it, and
 * with no height evidence the screen cannot prove the window opened.
 */
public final class SwapFlowPolicy {

    public static final String ACT_NONE = "";
    public static final String ACT_FUND = "fund";
    public static final String ACT_CLAIM = "claim";
    public static final String ACT_REFUND = "refund";

    /** blocksToRefund: 0 = refundable now; >0 = blocks remaining;
     *  REFUND_UNKNOWN = no provable window (unfunded / no locktime /
     *  no chain-height evidence). */
    public static final long REFUND_UNKNOWN = -1L;

    /** One rendered decision row for a swap view. */
    public static final class Row {
        public final String action;        // primary action (ACT_*); claim outranks refund
        public final boolean canFund;
        public final boolean canClaim;
        public final boolean canRefund;
        public final long blocksToRefund;  // 0 / >0 / REFUND_UNKNOWN
        public final boolean expired;      // refund window open
        public final String note;          // user-facing state line (no secrets, ASCII)

        Row(String action, boolean canFund, boolean canClaim, boolean canRefund,
                long blocksToRefund, boolean expired, String note) {
            this.action = action;
            this.canFund = canFund;
            this.canClaim = canClaim;
            this.canRefund = canRefund;
            this.blocksToRefund = blocksToRefund;
            this.expired = expired;
            this.note = note;
        }
    }

    private SwapFlowPolicy() { }

    /** The decision row for one swap view at the given chain height. */
    public static Row row(SwapClient.SwapView swap, long chainHeight) {
        if (swap == null) {
            return new Row(ACT_NONE, false, false, false, REFUND_UNKNOWN,
                    false, "No swap selected");
        }
        if (!swap.isFunded()) {
            return new Row(ACT_FUND, true, false, false, REFUND_UNKNOWN,
                    false, "Awaiting escrow funding");
        }
        // Funded: mirror SwapClient.requireFunded + requireSpendable exactly.
        boolean spendable = swap.satoshis > 0
                && swap.escrowVout >= 0 && swap.escrowVout <= Integer.MAX_VALUE
                && swap.redeemScript != null && !swap.redeemScript.isEmpty();
        if (!spendable) {
            return new Row(ACT_NONE, false, false, false, REFUND_UNKNOWN,
                    false, "Escrow data incomplete - refresh");
        }
        boolean canClaim = swap.secret != null && !swap.secret.isEmpty();

        long blocksToRefund = REFUND_UNKNOWN;
        boolean canRefund = false;
        String refundNote;
        if (swap.locktime <= 0) {
            refundNote = "No refund window recorded";
        } else if (chainHeight <= 0) {
            refundNote = "Chain height unknown - refresh to check the refund window";
        } else if (chainHeight < swap.locktime) {
            blocksToRefund = swap.locktime - chainHeight;
            refundNote = "Locktime in " + blocksToRefund + " blocks";
        } else {
            blocksToRefund = 0;
            canRefund = true;
            refundNote = "Expired - refund available";
        }

        String action = canClaim ? ACT_CLAIM : (canRefund ? ACT_REFUND : ACT_NONE);
        String note = canClaim ? "Escrow funded - claim ready" : refundNote;
        return new Row(action, false, canClaim, canRefund, blocksToRefund,
                canRefund, note);
    }
}
