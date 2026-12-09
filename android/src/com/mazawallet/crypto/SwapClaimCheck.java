package com.mazawallet.crypto;

import java.math.BigInteger;

/**
 * SWAP-3-c-ii (DECISIONS D28): the txverify-style OFFLINE check on the
 * signed claim bytes, run BEFORE any relay. This is the in-app analog of
 * tools/txverify.py (signature + low-S + output sanity) scoped to a swap
 * claim: the bytes that are ABOUT to leave the device are re-parsed and
 * every field is asserted against the facts the flow signed for. A
 * serialized transaction is the ground truth of what gets relayed - the
 * in-memory objects are not.
 *
 * Strict shape parser: a swap claim is a version-1 transaction with
 * exactly one input (the P2SH escrow) and one output (the destination).
 * Anything else - an extra input, an extra output, trailing bytes, a
 * non-final sequence, a nonzero locktime - is refused loud. The signature
 * is re-verified over the digest recomputed FROM THE PARSED BYTES
 * (Htlc.sighashSubscript), against the claim pubkey embedded in the redeem
 * script - so the check proves the relayed bytes are a valid claim of
 * THIS escrow to THIS destination, not just that some objects matched.
 *
 * No android deps: plain javac + desktop JVM, so SelfTest can drive it.
 */
public final class SwapClaimCheck {

    /** Bitcoin sighash-type byte: SIGHASH_ALL is the only type this wallet emits. */
    public static final int SIGHASH_ALL_TYPE = 0x01;

    private SwapClaimCheck() { }

    /**
     * Verify signed claim bytes against the swap view + destination + fee
     * the flow signed for. Throws IllegalArgumentException on ANY
     * mismatch; returns normally only when the bytes are a fully valid,
     * correctly-bound claim ready to relay.
     */
    public static void verifySignedClaim(byte[] rawTx, SwapClient.SwapView swap,
            String destAddress, long feeSat, NetworkParams params) {
        if (rawTx == null || rawTx.length == 0) {
            throw new IllegalArgumentException("no signed claim bytes");
        }
        if (swap == null) {
            throw new IllegalArgumentException("swap view required");
        }
        if (feeSat <= 0) {
            throw new IllegalArgumentException("claim fee must be positive");
        }
        byte[] escrowTxid = Hex.fromHex(swap.fundingTxid);
        byte[] redeemScript = Hex.fromHex(swap.redeemScript);
        byte[] secret = Hex.fromHex(swap.secret);
        byte[] claimPub = SwapKeys.claimPubkeyOf(redeemScript);
        byte[] destScript = SwapKeys.requireP2pkhDest(destAddress, params);
        long outValue = swap.satoshis - feeSat;
        if (outValue <= 0) {
            throw new IllegalArgumentException("fee exceeds the escrow value");
        }

        Cur c = new Cur(rawTx);
        require(c.u32() == 1, "claim tx version is not 1");
        require(c.varInt() == 1, "claim tx must have exactly one input");
        byte[] prevTxid = c.bytes(32);
        require(eq(prevTxid, TxBuilder.reverse(escrowTxid)),
                "prevout txid mismatch");
        long vout = c.u32();
        require(vout == swap.escrowVout, "prevout vout mismatch");
        long scriptLen = c.varInt();
        byte[] scriptSig = c.bytes((int) scriptLen);
        long sequence = c.u32();
        require(sequence == TxBuilder.SEQUENCE_FINAL,
                "claim input sequence must be final");

        // Parse the scriptSig push-wise. Shape: <sig> <secret> OP_1 <redeemScript>.
        // The selector is immediately before the redeem push because P2SH pops
        // the redeem script off the stack before OP_IF runs; putting OP_1 first
        // makes OP_IF test the signature and the claim fails OP_EQUALVERIFY.
        java.util.List<byte[]> pushes = Htlc.parsePushes(scriptSig);
        require(pushes.size() == 4, "claim scriptSig must be <sig> <secret> OP_1 <redeem>");
        byte[] sigPush = pushes.get(0);
        byte[] secretPush = pushes.get(1);
        byte[] selector = pushes.get(2);
        require(selector.length == 1 && (selector[0] & 0xFF) == Htlc.OP_1,
                "claim scriptSig selector is not OP_1 immediately before the redeem push");
        byte[] redeemPush = pushes.get(3);
        require(secretPush.length == 32 && eq(secretPush, secret),
                "scriptSig secret does not match the swap's revealed preimage");
        require(eq(redeemPush, redeemScript),
                "scriptSig redeem script does not match the escrow's");

        // One output, paying the destination exactly escrow - fee.
        require(c.varInt() == 1, "claim tx must have exactly one output");
        long value = c.u64();
        require(value == outValue, "claim output value mismatch");
        long outScriptLen = c.varInt();
        byte[] outScript = c.bytes((int) outScriptLen);
        require(eq(outScript, destScript), "claim destination script mismatch");
        long locktime = c.u32();
        require(locktime == 0, "claim tx locktime must be zero");
        require(c.at == c.b.length, "trailing bytes after the claim output");

        // Signature: DER strict, sighash-type byte, low-S, ECDSA verify
        // over the digest recomputed from the PARSED bytes, against the
        // claim pubkey embedded in the redeem script.
        require(sigPush.length >= 10 && sigPush[sigPush.length - 1] == SIGHASH_ALL_TYPE,
                "signature must end with the SIGHASH_ALL type byte");
        byte[] der = new byte[sigPush.length - 1];
        System.arraycopy(sigPush, 0, der, 0, der.length);
        Secp256k1.Signature sig = parseDer(der);
        require(sig.s.compareTo(Secp256k1.N.shiftRight(1)) <= 0,
                "signature s is not low-S");

        java.util.List<TxBuilder.Output> outs = new java.util.ArrayList<>();
        outs.add(new TxBuilder.Output(value, outScript));
        byte[] digest = Htlc.sighashSubscript(escrowTxid, (int) vout, redeemScript,
                outs, TxBuilder.SEQUENCE_FINAL, 0L);
        require(Secp256k1.verify(digest, sig, compressedForm(claimPub)),
                "claim signature does not verify against the redeem script's claim pubkey");
    }

    /** Compressed point form for verify(): 33-byte input passes through;
     *  a 65-byte uncompressed point is rebuilt from its x + y parity. */
    private static byte[] compressedForm(byte[] pub) {
        if (pub.length == 33) return pub;
        if (pub.length == 65 && pub[0] == 0x04) {
            byte[] out = new byte[33];
            out[0] = (byte) ((pub[64] & 0x01) == 0x01 ? 0x03 : 0x02);
            System.arraycopy(pub, 1, out, 1, 32);
            return out;
        }
        throw new IllegalArgumentException("claim pubkey is not a SEC point");
    }

    /** Strict minimal-DER parse of our own signature form (0x30 len
     *  0x02 r 0x02 s); the whole input must be consumed. */
    private static Secp256k1.Signature parseDer(byte[] der) {
        Cur d = new Cur(der);
        require(d.u8() == 0x30, "signature DER is not a sequence");
        long seqLen = d.u8();
        require(seqLen == der.length - 2, "signature DER length mismatch");
        require(d.u8() == 0x02, "signature DER r is not an integer");
        int rLen = d.u8();
        byte[] rb = d.bytes(rLen);
        require(d.u8() == 0x02, "signature DER s is not an integer");
        int sLen = d.u8();
        byte[] sb = d.bytes(sLen);
        require(d.at == d.b.length, "trailing bytes in signature DER");
        return new Secp256k1.Signature(new BigInteger(1, rb), new BigInteger(1, sb));
    }

    private static boolean eq(byte[] a, byte[] b) {
        return java.security.MessageDigest.isEqual(a, b);
    }

    private static void require(boolean ok, String what) {
        if (!ok) throw new IllegalArgumentException(what);
    }

    /** Bounds-checked little-endian cursor over the raw transaction. */
    private static final class Cur {
        final byte[] b;
        int at;

        Cur(byte[] b) { this.b = b; }

        int u8() { need(1); return b[at++] & 0xFF; }

        long u32() {
            need(4);
            long v = (b[at] & 0xFFL) | ((b[at + 1] & 0xFFL) << 8)
                    | ((b[at + 2] & 0xFFL) << 16) | ((b[at + 3] & 0xFFL) << 24);
            at += 4;
            return v;
        }

        long u64() {
            need(8);
            long v = 0;
            for (int i = 7; i >= 0; i--) {
                v = (v << 8) | (b[at + i] & 0xFFL);
            }
            at += 8;
            return v;
        }

        long varInt() {
            int o = u8();
            if (o < 0xFD) return o;
            if (o == 0xFD) return u16();
            if (o == 0xFE) return u32();
            return u64();
        }

        long u16() {
            need(2);
            long v = (b[at] & 0xFFL) | ((b[at + 1] & 0xFFL) << 8);
            at += 2;
            return v;
        }

        byte[] bytes(int n) {
            need(n);
            byte[] out = new byte[n];
            System.arraycopy(b, at, out, 0, n);
            at += n;
            return out;
        }

        void need(int n) {
            if (n < 0 || at + n > b.length) {
                throw new IllegalArgumentException("truncated transaction");
            }
        }
    }
}
