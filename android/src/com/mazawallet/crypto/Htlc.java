package com.mazawallet.crypto;

import java.io.ByteArrayOutputStream;
import java.math.BigInteger;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;

/**
 * HTLC (hash time-locked contract) support for atomic swaps.
 *
 * The wallet is the self-custody half of a MazaPay swap: MazaPay builds the
 * escrow and holds the swap record, this device holds the keys. Two spends
 * are possible and both are built and signed HERE, never on the server:
 *
 *   claim  -- &lt;sig&gt; &lt;secret&gt; OP_1 &lt;redeemScript&gt;   (we know the preimage)
 *   refund -- &lt;sig&gt; OP_0 &lt;redeemScript&gt;             (after the CLTV height)
 *
 * The branch selector is pushed LAST, immediately before the redeem script: a
 * P2SH spend pops the redeem script first, so the opcode underneath it is what
 * OP_IF tests. Pushing the selector first makes OP_IF test the signature,
 * take the claim branch with the signature as preimage, and fail
 * OP_EQUALVERIFY.
 *
 * Script shape (identical to mazapay/swapbase.py, which is the authority):
 *
 *   OP_IF OP_SHA256 &lt;secretHash&gt; OP_EQUALVERIFY &lt;claimPub&gt; OP_CHECKSIG
 *   OP_ELSE &lt;locktime&gt; OP_CHECKLOCKTIMEVERIFY OP_DROP &lt;refundPub&gt; OP_CHECKSIG
 *   OP_ENDIF
 *
 * No android deps: plain javac + desktop JVM, so SelfTest can drive it.
 */
public final class Htlc {

    public static final int OP_0 = 0x00;
    public static final int OP_1 = 0x51;
    public static final int OP_IF = 0x63;
    public static final int OP_ELSE = 0x67;
    public static final int OP_ENDIF = 0x68;
    public static final int OP_DROP = 0x75;
    public static final int OP_EQUALVERIFY = 0x88;
    public static final int OP_CHECKSIG = 0xAC;
    public static final int OP_SHA256 = 0xA8;
    public static final int OP_CHECKLOCKTIMEVERIFY = 0xB1;

    /** Sequence that keeps nLockTime active (CLTV requires < 0xffffffff). */
    public static final long SEQUENCE_CLTV = 0xFFFFFFFEL;

    private Htlc() {}

    // ---------------------------------------------------------------- script

    /** Minimal CScriptNum encoding (little-endian, positive sign bit). */
    public static byte[] scriptNum(long value) {
        if (value < 0) throw new IllegalArgumentException("locktime must be non-negative");
        if (value == 0) return new byte[] {0x00};
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        long v = value;
        while (v != 0) {
            out.write((int) (v & 0xFF));
            v >>>= 8;
        }
        byte[] body = out.toByteArray();
        if ((body[body.length - 1] & 0x80) != 0) {
            out.write(0x00); // keep the number positive
            body = out.toByteArray();
        }
        byte[] script = new byte[body.length + 1];
        script[0] = (byte) body.length;
        System.arraycopy(body, 0, script, 1, body.length);
        return script;
    }

    /**
     * The HTLC redeem script. secretHash must be SHA-256 of the preimage so
     * both legs of a cross-chain swap commit to the same hash function.
     */
    public static byte[] redeemScript(byte[] secretHash, byte[] claimPub,
            byte[] refundPub, long locktime) {
        if (secretHash == null || secretHash.length != 32) {
            throw new IllegalArgumentException("secretHash must be 32 bytes (SHA-256)");
        }
        requirePub(claimPub, "claimPub");
        requirePub(refundPub, "refundPub");
        if (locktime <= 0) throw new IllegalArgumentException("locktime must be positive");

        ByteArrayOutputStream w = new ByteArrayOutputStream();
        w.write(OP_IF);
        w.write(OP_SHA256);
        writeBytes(w, TxBuilder.pushData(secretHash));
        w.write(OP_EQUALVERIFY);
        writeBytes(w, TxBuilder.pushData(claimPub));
        w.write(OP_CHECKSIG);
        w.write(OP_ELSE);
        writeBytes(w, scriptNum(locktime));
        w.write(OP_CHECKLOCKTIMEVERIFY);
        w.write(OP_DROP);
        writeBytes(w, TxBuilder.pushData(refundPub));
        w.write(OP_CHECKSIG);
        w.write(OP_ENDIF);
        return w.toByteArray();
    }

    /** P2SH scriptPubKey: OP_HASH160 <hash160(redeem)> OP_EQUAL. */
    public static byte[] p2shScriptPubKey(byte[] redeemScript) {
        ByteArrayOutputStream w = new ByteArrayOutputStream();
        w.write(0xA9); // OP_HASH160
        writeBytes(w, TxBuilder.pushData(Base58Check.hash160(redeemScript)));
        w.write(0x87); // OP_EQUAL
        return w.toByteArray();
    }

    /**
     * MAZA P2SH address for a redeem script.
     *
     * MazaCoin's SCRIPT_ADDRESS version byte is 9 (chainparams.cpp), NOT
     * Bitcoin's 5 -- a swap escrow encoded with 5 is unspendable on MAZA.
     * Base58Check.encode takes the full payload, so the version byte is
     * prepended here.
     */
    public static String p2shAddress(byte[] redeemScript) {
        byte[] h160 = Base58Check.hash160(redeemScript);
        byte[] payload = new byte[h160.length + 1];
        payload[0] = (byte) NetworkParams.MAINNET.scriptVersion;
        System.arraycopy(h160, 0, payload, 1, h160.length);
        return Base58Check.encode(payload);
    }

    /** Extract the 32-byte preimage from a claim scriptSig, or null. */
    public static byte[] extractClaimSecret(byte[] scriptSig, byte[] secretHash) {
        List<byte[]> pushes;
        try {
            pushes = parsePushes(scriptSig);
        } catch (IllegalArgumentException e) {
            return null;
        }
        if (pushes.size() != 4) return null;
        byte[] sig = pushes.get(0);
        byte[] secret = pushes.get(1);
        byte[] selector = pushes.get(2);
        if (selector.length != 1 || selector[0] != (byte) OP_1) return null;
        if (secret.length != 32) return null;
        if (sig.length == 0) return null;
        byte[] got = sha256(secret);
        if (!MessageDigest.isEqual(got, secretHash)) return null;
        return secret;
    }

    /**
     * Parse a script into its pushes; opcodes appear as 1-byte entries.
     *
     * Unknown non-push opcodes are emitted as 1-byte entries rather than
     * rejected: this parser reads OUR OWN scriptSigs (and SelfTest fixtures)
     * only, never arbitrary chain scripts, so callers must not treat its
     * output as a script validator.
     */
    public static List<byte[]> parsePushes(byte[] script) {
        List<byte[]> out = new ArrayList<>();
        int i = 0;
        while (i < script.length) {
            int op = script[i] & 0xFF;
            i++;
            if (op == OP_0) {
                out.add(new byte[] {(byte) OP_0}); // selector, not an empty push
            } else if (op == OP_IF || op == OP_ELSE || op == OP_ENDIF || op == OP_DROP
                    || op == OP_EQUALVERIFY || op == OP_CHECKSIG || op == OP_SHA256
                    || op == OP_CHECKLOCKTIMEVERIFY) {
                out.add(new byte[] {(byte) op});
            } else if (op <= 0x4B) {
                if (i + op > script.length) throw new IllegalArgumentException("truncated push");
                out.add(slice(script, i, i + op));
                i += op;
            } else if (op == 0x4C) {
                if (i + 1 > script.length) throw new IllegalArgumentException("truncated PUSHDATA1");
                int n = script[i] & 0xFF;
                i++;
                if (i + n > script.length) throw new IllegalArgumentException("truncated payload");
                out.add(slice(script, i, i + n));
                i += n;
            } else if (op == 0x4D) {
                if (i + 2 > script.length) throw new IllegalArgumentException("truncated PUSHDATA2");
                int n = (script[i] & 0xFF) | ((script[i + 1] & 0xFF) << 8);
                i += 2;
                if (i + n > script.length) throw new IllegalArgumentException("truncated payload");
                out.add(slice(script, i, i + n));
                i += n;
            } else {
                out.add(new byte[] {(byte) op});
            }
        }
        return out;
    }

    // ----------------------------------------------------------- transactions

    /** A spend of the escrow output, fully signed on this device. */
    public static final class Spend {
        public final byte[] rawTx;
        public final byte[] txid;   // display order
        public final String txidHex;

        Spend(byte[] rawTx) {
            this.rawTx = rawTx;
            this.txid = TxBuilder.txidOf(rawTx);
            this.txidHex = Hex.toHex(this.txid);
        }
    }

    /**
     * Claim the escrow with the preimage.
     *
     * The signature commits to the REDEEM SCRIPT as the subscript (P2SH
     * signing), which is why TxBuilder's P2PKH path cannot be reused.
     *
     * The claim input stays SEQUENCE_FINAL with nLockTime 0 by design: a
     * non-final sequence would make the zero locktime meaningful and change
     * the spend's finality rules.
     */
    public static Spend claim(byte[] escrowTxid, int escrowVout, long escrowValue,
            byte[] redeemScript, byte[] secret, BigInteger claimPriv,
            byte[] destScriptPubKey, long feeSat) {
        if (secret == null || secret.length != 32) {
            throw new IllegalArgumentException("secret must be 32 bytes");
        }
        long outValue = escrowValue - feeSat;
        if (outValue <= 0) throw new IllegalArgumentException("fee exceeds escrow value");

        List<TxBuilder.Output> outputs = new ArrayList<>();
        outputs.add(new TxBuilder.Output(outValue, destScriptPubKey));

        byte[] sig = signSubscript(escrowTxid, escrowVout, redeemScript, outputs,
                TxBuilder.SEQUENCE_FINAL, 0L, claimPriv);
        byte[] scriptSig = concat(
                TxBuilder.pushData(sig),
                TxBuilder.pushData(secret),
                new byte[] {(byte) OP_1},
                TxBuilder.pushData(redeemScript));
        return new Spend(serialize(escrowTxid, escrowVout, scriptSig,
                TxBuilder.SEQUENCE_FINAL, outputs, 0L));
    }

    /**
     * Refund the escrow after its CLTV height.
     *
     * sequence must be < 0xffffffff and nLockTime must equal the script's
     * locktime, or consensus rejects the spend as non-final.
     */
    public static Spend refund(byte[] escrowTxid, int escrowVout, long escrowValue,
            byte[] redeemScript, long locktime, BigInteger refundPriv,
            byte[] destScriptPubKey, long feeSat) {
        long outValue = escrowValue - feeSat;
        if (outValue <= 0) throw new IllegalArgumentException("fee exceeds escrow value");

        List<TxBuilder.Output> outputs = new ArrayList<>();
        outputs.add(new TxBuilder.Output(outValue, destScriptPubKey));

        byte[] sig = signSubscript(escrowTxid, escrowVout, redeemScript, outputs,
                SEQUENCE_CLTV, locktime, refundPriv);
        byte[] scriptSig = concat(
                TxBuilder.pushData(sig),
                new byte[] {(byte) OP_0},
                TxBuilder.pushData(redeemScript));
        return new Spend(serialize(escrowTxid, escrowVout, scriptSig,
                SEQUENCE_CLTV, outputs, locktime));
    }

    /**
     * Legacy SIGHASH_ALL digest over a P2SH subscript, with real nLockTime
     * and per-input sequence (both absent from TxBuilder.sighash).
     */
    public static byte[] sighashSubscript(byte[] escrowTxid, int escrowVout,
            byte[] subscript, List<TxBuilder.Output> outputs, long sequence,
            long locktime) {
        TxBuilder.ByteWriter w = new TxBuilder.ByteWriter();
        w.u32(1);
        w.varInt(1);
        w.bytes(TxBuilder.reverse(escrowTxid));
        w.u32(escrowVout);
        w.varBytes(subscript);
        w.u32(sequence);
        w.varInt(outputs.size());
        for (TxBuilder.Output out : outputs) {
            w.u64(out.value);
            w.varBytes(out.scriptPubKey);
        }
        w.u32(locktime);
        w.u32(TxBuilder.SIGHASH_ALL);
        return Base58Check.doubleSha256(w.toByteArray());
    }

    private static byte[] signSubscript(byte[] escrowTxid, int escrowVout,
            byte[] subscript, List<TxBuilder.Output> outputs, long sequence,
            long locktime, BigInteger priv) {
        byte[] digest = sighashSubscript(escrowTxid, escrowVout, subscript, outputs,
                sequence, locktime);
        Secp256k1.Signature sig = Secp256k1.sign(digest, priv);
        byte[] der = Secp256k1.derEncode(sig.r, sig.s);
        byte[] withType = new byte[der.length + 1];
        System.arraycopy(der, 0, withType, 0, der.length);
        withType[der.length] = (byte) TxBuilder.SIGHASH_ALL;
        return withType;
    }

    private static byte[] serialize(byte[] escrowTxid, int escrowVout, byte[] scriptSig,
            long sequence, List<TxBuilder.Output> outputs, long locktime) {
        TxBuilder.ByteWriter w = new TxBuilder.ByteWriter();
        w.u32(1);
        w.varInt(1);
        w.bytes(TxBuilder.reverse(escrowTxid));
        w.u32(escrowVout);
        w.varBytes(scriptSig);
        w.u32(sequence);
        w.varInt(outputs.size());
        for (TxBuilder.Output out : outputs) {
            w.u64(out.value);
            w.varBytes(out.scriptPubKey);
        }
        w.u32(locktime);
        return w.toByteArray();
    }

    // ----------------------------------------------------------------- utils

    public static byte[] sha256(byte[] data) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(data);
        } catch (Exception e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    private static void requirePub(byte[] pub, String label) {
        if (pub == null) throw new IllegalArgumentException(label + " required");
        boolean compressed = pub.length == 33 && (pub[0] == 0x02 || pub[0] == 0x03);
        boolean uncompressed = pub.length == 65 && pub[0] == 0x04;
        if (!compressed && !uncompressed) {
            throw new IllegalArgumentException(label + " is not a SEC point");
        }
    }

    private static void writeBytes(ByteArrayOutputStream w, byte[] data) {
        w.write(data, 0, data.length);
    }

    private static byte[] slice(byte[] src, int from, int to) {
        byte[] out = new byte[to - from];
        System.arraycopy(src, from, out, 0, out.length);
        return out;
    }

    static byte[] concat(byte[]... parts) {
        int total = 0;
        for (byte[] p : parts) total += p.length;
        byte[] out = new byte[total];
        int at = 0;
        for (byte[] p : parts) {
            System.arraycopy(p, 0, out, at, p.length);
            at += p.length;
        }
        return out;
    }
}
