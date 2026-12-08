package com.mazawallet.crypto;

import java.security.MessageDigest;

/**
 * SWAP-3-c-i (DECISIONS D28): the wallet key that signs a MazaPay escrow
 * CLAIM, with every binding check fail-closed before a signature exists.
 *
 * Wire contract (inherited verbatim from MazaPay swaps.py create_swap):
 * the redeem script is built as build_htlc_redeem(secretHash, cp,
 * refundPub, locktime) where cp = the WALLET's key (supplied at swap
 * create as cp_pubkey) and refundPub = MazaPay's own server-side key.
 * Therefore the device signs ONLY the claim branch; the refund branch
 * needs a key the device does not hold, so a wallet-side refund SIGNING
 * is impossible by contract (the screen's refund affordance stays a
 * status line).
 *
 * Key source: a dedicated BIP44 account, m/44'/13'/1'/0/<index>. Account
 * 0 stays exactly as MazaCore inherited (receive/change/gap windows live
 * there); the swap account is additive so a swap key can never collide
 * with a watched or change address. Indexes are allocated monotonically
 * (nextIndex) and recorded per swap by the wiring half, so every key is
 * re-derivable from the seed alone; recovery scans the allocated window
 * against the redeem script's embedded claim pubkey.
 *
 * No android deps: plain javac + desktop JVM, so SelfTest can drive it.
 */
public final class SwapKeys {

    /** BIP44 account dedicated to swap claim keys (D28 engineering choice). */
    public static final int SWAP_ACCOUNT = 1;

    /** Chain inside the swap account (0 = external-style, one key per swap). */
    public static final int SWAP_CHAIN = 0;

    private SwapKeys() { }

    // ------------------------------------------------------------------ keys

    /** The claim key at m/44'/13'/1'/0/<index> for this seed. */
    public static Bip32.Node claimKey(byte[] seed, long index) {
        if (seed == null || seed.length < 16) {
            throw new IllegalArgumentException("seed required");
        }
        if (index < 0 || index > 0x7FFFFFFFL) {
            throw new IllegalArgumentException("swap key index out of range: " + index);
        }
        Bip32.Node account = Bip44Maza.accountNode(seed, SWAP_ACCOUNT);
        return Bip44Maza.keyAt(account, SWAP_CHAIN, (int) index);
    }

    /** The next index to allocate from a monotonic counter of already
     *  allocated swap keys. Never reuses an index: the escrow embeds the
     *  key's pubkey at create time, so a reused index would sign a second
     *  swap with a key whose recorded mapping belongs to the first. */
    public static long nextIndex(long allocated) {
        if (allocated < 0) {
            throw new IllegalArgumentException("counter must be >= 0: " + allocated);
        }
        return allocated;
    }

    // ------------------------------------------------------------- binding

    /**
     * The claim-branch pubkey pushed inside the redeem script's OP_IF arm,
     * or an exception when the script is not OUR HTLC shape:
     *
     *   OP_IF OP_SHA256 &lt;32&gt; OP_EQUALVERIFY &lt;claimPub&gt; OP_CHECKSIG
     *   OP_ELSE ... OP_ENDIF
     *
     * This is the recovery mechanism too: a lost swap-id to index mapping
     * is re-derived by scanning the allocated index window for a key whose
     * pubkey equals this push.
     */
    public static byte[] claimPubkeyOf(byte[] redeemScript) {
        java.util.List<byte[]> pushes = Htlc.parsePushes(redeemScript);
        if (pushes.size() < 13) {
            throw new IllegalArgumentException("redeem script is not the swap HTLC shape");
        }
        if (!isOp(pushes.get(0), Htlc.OP_IF) || !isOp(pushes.get(1), Htlc.OP_SHA256)) {
            throw new IllegalArgumentException("redeem script is not the swap HTLC shape");
        }
        if (pushes.get(2).length != 32 || !isOp(pushes.get(3), Htlc.OP_EQUALVERIFY)) {
            throw new IllegalArgumentException("redeem script is not the swap HTLC shape");
        }
        byte[] claimPub = pushes.get(4);
        boolean compressed = claimPub.length == 33
                && (claimPub[0] == 0x02 || claimPub[0] == 0x03);
        boolean uncompressed = claimPub.length == 65 && claimPub[0] == 0x04;
        if (!compressed && !uncompressed) {
            throw new IllegalArgumentException("redeem script is not the swap HTLC shape");
        }
        if (!isOp(pushes.get(5), Htlc.OP_CHECKSIG) || !isOp(pushes.get(6), Htlc.OP_ELSE)) {
            throw new IllegalArgumentException("redeem script is not the swap HTLC shape");
        }
        return claimPub;
    }

    private static boolean isOp(byte[] entry, int opcode) {
        return entry.length == 1 && (entry[0] & 0xFF) == opcode;
    }

    /**
     * Structural binding between the swap view, the redeem script and the
     * derived key. Refuses (loud) unless ALL hold:
     *
     *   - the view is funded with a positive in-range escrow outpoint
     *     (mirrors SwapClient's own signing guards, self-contained here),
     *   - the script parses as our HTLC shape and its claim-branch pubkey
     *     equals the derived key's pubkey (wrong seed / wrong swap = refuse),
     *   - the recomputed P2SH escrow address equals the view's address
     *     (a tampered or foreign escrow address = refuse).
     */
    public static void requireBinding(SwapClient.SwapView swap, Bip32.Node key) {
        if (swap == null) {
            throw new IllegalArgumentException("swap view required");
        }
        if (!swap.isFunded()) {
            throw new IllegalArgumentException("swap is not funded: " + swap.id);
        }
        if (swap.redeemScript == null || swap.redeemScript.isEmpty()) {
            throw new IllegalArgumentException("swap has no redeem script: " + swap.id);
        }
        if (swap.satoshis <= 0) {
            throw new IllegalArgumentException("swap satoshis must be positive: " + swap.satoshis);
        }
        if (swap.escrowVout < 0 || swap.escrowVout > Integer.MAX_VALUE) {
            throw new IllegalArgumentException("escrow_vout out of range: " + swap.escrowVout);
        }
        byte[] claimPub = claimPubkeyOf(Hex.fromHex(swap.redeemScript));
        if (!MessageDigest.isEqual(claimPub, key.pub())) {
            throw new IllegalArgumentException(
                    "derived key does not match the redeem script's claim pubkey");
        }
        if (swap.address == null || swap.address.isEmpty()
                || !Htlc.p2shAddress(Hex.fromHex(swap.redeemScript)).equals(swap.address)) {
            throw new IllegalArgumentException(
                    "swap address does not match the redeem script");
        }
    }

    /**
     * Claim precondition: the view carries the revealed preimage AND the
     * secret hash evidence, and sha256(preimage) equals the hash. A claim
     * whose preimage does not match is never signed. The 32-byte length
     * comes from the OP_SHA256 wire contract: swapbase.py hashes the
     * preimage with SHA-256, and the redeem script's
     * OP_SHA256 &lt;secretHash&gt; OP_EQUALVERIFY arm enforces it on chain -
     * a preimage of any other length could never satisfy the script.
     */
    public static void requirePreimageMatches(SwapClient.SwapView swap) {
        if (swap.secret == null || swap.secret.isEmpty()) {
            throw new IllegalArgumentException("preimage not yet revealed for " + swap.id);
        }
        if (swap.secretHash == null || swap.secretHash.isEmpty()) {
            throw new IllegalArgumentException("swap has no secret_hash evidence: " + swap.id);
        }
        byte[] secret = Hex.fromHex(swap.secret);
        byte[] hash = Hex.fromHex(swap.secretHash);
        if (secret.length != 32) {
            throw new IllegalArgumentException("preimage must be 32 bytes");
        }
        if (hash.length != 32) {
            throw new IllegalArgumentException("secret_hash must be 32 bytes");
        }
        if (!MessageDigest.isEqual(Htlc.sha256(secret), hash)) {
            throw new IllegalArgumentException("preimage does not match the secret hash");
        }
    }

    /**
     * Destination must be a well-formed MAZA P2PKH address of the given
     * network: base58check decodes to a 21-byte payload whose version byte
     * matches params.pubkeyVersion. Returns the destination scriptPubKey.
     * The FRESHNESS of the destination (a never-used receive address, D26
     * hygiene) is the wiring half's obligation - the pure class validates
     * address form and version only.
     */
    public static byte[] requireP2pkhDest(String destAddress, NetworkParams params) {
        if (destAddress == null || destAddress.isEmpty()) {
            throw new IllegalArgumentException("destination address required");
        }
        byte[] payload;
        try {
            payload = Base58Check.decode(destAddress);
        } catch (RuntimeException e) {
            throw new IllegalArgumentException(
                    "destination is not a valid base58check address");
        }
        if (payload.length != 21 || (payload[0] & 0xFF) != params.pubkeyVersion) {
            throw new IllegalArgumentException(
                    "destination is not a " + params.id + " P2PKH address");
        }
        byte[] h160 = new byte[20];
        System.arraycopy(payload, 1, h160, 0, 20);
        return Bip44Maza.p2pkhScriptForHash(h160);
    }

    // -------------------------------------------------------------- signing

    /**
     * The full fail-closed pipeline: derive the swap key, run every binding
     * check, then hand the SIGNED claim to Htlc.claim. Only the signed raw
     * transaction leaves this method. The fee is computed by the wiring
     * half at the inherited FeePolicy rate (D4); outValue = escrow - fee
     * must stay positive (Htlc's own guard).
     */
    public static Htlc.Spend buildSignedClaim(SwapClient.SwapView swap, byte[] seed,
            long index, String destAddress, long feeSat, NetworkParams params) {
        Bip32.Node key = claimKey(seed, index);
        requireBinding(swap, key);
        requirePreimageMatches(swap);
        byte[] dest = requireP2pkhDest(destAddress, params);
        return Htlc.claim(Hex.fromHex(swap.fundingTxid), (int) swap.escrowVout,
                swap.satoshis, Hex.fromHex(swap.redeemScript),
                Hex.fromHex(swap.secret), key.priv, dest, feeSat);
    }

    // -------------------------------------------------------------- recovery

    /**
     * D28 recovery fallback: scan the allocated swap-key window (indices
     * 0..allocated-1) for the key whose pubkey equals the redeem script's
     * embedded claim pubkey. Returns the matching index, or -1 when no
     * allocated key binds - a swap created by a different seed is refused,
     * never guessed. A redeemed id->index mapping in prefs is the fast
     * path; this scan is what re-derives it (and what runs when the map
     * is missing).
     */
    public static long findClaimIndex(byte[] seed, byte[] redeemScript, long allocated) {
        if (seed == null || seed.length < 16) {
            throw new IllegalArgumentException("seed required");
        }
        if (allocated < 0 || allocated > 0x7FFFFFFFL) {
            throw new IllegalArgumentException("allocated window out of range: " + allocated);
        }
        byte[] want = claimPubkeyOf(redeemScript);
        for (long i = 0; i < allocated; i++) {
            if (MessageDigest.isEqual(claimKey(seed, i).pub(), want)) {
                return i;
            }
        }
        return -1;
    }
}
