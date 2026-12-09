package com.mazawallet.crypto;

import java.io.IOException;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;

/**
 * Cross-implementation wire-contract check (dev harness, like SelfTest).
 *
 * The engine emits a REAL funded swap as JSON; this parses it with the exact
 * parser the app uses, builds and signs the claim locally, runs the wallet's
 * own pre-relay verifier over the resulting bytes, and writes the raw
 * transaction for the engine to verify back. Neither side's unit tests can
 * catch a drift across this boundary - a renamed key, a number that becomes a
 * string, a field the engine stops emitting - because each suite tests its own
 * side against its own idea of the other.
 *
 * Usage:
 *   SwapContractCheck pubkey &lt;privHex&gt;
 *   SwapContractCheck claim  &lt;swap.json&gt; &lt;privHex&gt; &lt;feeSat&gt; &lt;outTxHex&gt;
 */
public final class SwapContractCheck {

    private static int failures = 0;

    public static void main(String[] args) throws IOException {
        if (args.length < 2) {
            System.err.println("usage: pubkey <privHex> | claim <swap.json> <privHex> <feeSat> <out>");
            System.exit(2);
        }
        if ("pubkey".equals(args[0])) {
            System.out.println(Hex.toHex(Secp256k1.pubFromPriv(priv(args[1]))));
            return;
        }
        if (!"claim".equals(args[0]) || args.length != 5) {
            System.err.println("usage: claim <swap.json> <privHex> <feeSat> <outTxHex>");
            System.exit(2);
        }

        String json = new String(Files.readAllBytes(Paths.get(args[1])), StandardCharsets.UTF_8);
        BigInteger claimPriv = priv(args[2]);
        long feeSat;
        try {
            feeSat = Long.parseLong(args[3]);
        } catch (NumberFormatException e) {
            System.err.println("usage: SwapContractCheck claim <swap.json> <privHex> <feeSat> <outTxHex>"
                    + " - <feeSat> must be an integer, got: " + args[3]);
            System.exit(2);
            return;
        }
        NetworkParams params = NetworkParams.MAINNET;

        // The parser the Activity's swap flow depends on.
        SwapClient.SwapView swap = SwapClient.SwapView.parse(json);

        check(swap.id != null && !swap.id.isEmpty(), "id present");
        check("locked".equals(swap.status), "status is locked, got " + swap.status);
        check("offer".equals(swap.role), "role is offer, got " + swap.role);
        check("BTC".equals(swap.targetChain), "target chain is BTC, got " + swap.targetChain);
        check(swap.address != null && !swap.address.isEmpty(), "escrow address present");
        check(swap.redeemScript != null && !swap.redeemScript.isEmpty(), "redeem script present");
        check(swap.secretHash != null && swap.secretHash.length() == 64, "secret hash is 32 bytes");
        check(swap.secret != null && swap.secret.length() == 64, "preimage revealed once funded");
        check(swap.fundingTxid != null && swap.fundingTxid.length() == 64, "funding txid present");
        check(swap.isFunded(), "isFunded() agrees");
        check(swap.satoshis > 0, "satoshis positive: " + swap.satoshis);
        check(swap.escrowVout >= 0, "escrow vout non-negative: " + swap.escrowVout);
        check(swap.locktime > 0, "locktime positive: " + swap.locktime);

        // Stop before dereferencing anything: a missing field must read as a
        // contract failure, not as a NullPointerException from deeper in.
        if (failures > 0) {
            System.err.println("CONTRACT FAILED: " + failures
                    + " field check(s) - the wire shape does not match");
            System.exit(1);
        }

        // The escrow address the engine published must be the P2SH address of
        // the redeem script it published - a mismatch means the app would show
        // the user one address and the chain would hold another.
        byte[] redeem = Hex.fromHex(swap.redeemScript);
        check(Htlc.p2shAddress(redeem).equals(swap.address),
                "published address is the P2SH of the published redeem script");

        // The revealed preimage must hash to the hash the counterparty was
        // given, or the claim can never satisfy OP_EQUALVERIFY.
        byte[] secret = Hex.fromHex(swap.secret);
        check(Hex.toHex(Htlc.sha256(secret)).equals(swap.secretHash),
                "SHA-256(revealed preimage) == secret_hash");

        // The signing key must be the one the escrow was built around.
        byte[] claimPub = SwapKeys.claimPubkeyOf(redeem);
        check(java.security.MessageDigest.isEqual(Secp256k1.pubFromPriv(claimPriv), claimPub),
                "signing key matches the escrow's claim pubkey");

        // Destination: a mainnet MAZA P2PKH address, resolved through the
        // wallet's own decoder so the check exercises the same path the app does.
        // The 20-byte payload is a fixed 0x33 filler, so this address is
        // syntactically valid but spends to a key nobody holds. That is correct
        // for a contract check and would be catastrophic on chain: the signed
        // claim this harness writes must NEVER be relayed on mainnet.
        byte[] destPayload = new byte[21];
        destPayload[0] = (byte) params.pubkeyVersion;
        System.arraycopy(Hex.fromHex("33".repeat(20)), 0, destPayload, 1, 20);
        String destAddress = Base58Check.encode(destPayload);
        byte[] destScript = SwapKeys.requireP2pkhDest(destAddress, params);

        SwapClient client = SwapClient.create(new SwapClient.Http() {
            @Override public String post(String path, String body) {
                throw new IllegalStateException("no transport in the contract check");
            }
            @Override public String get(String path) {
                throw new IllegalStateException("no transport in the contract check");
            }
        });

        Htlc.Spend spend = client.buildClaim(swap, claimPriv, destScript, feeSat);
        check(spend.rawTx.length > 0, "claim transaction built");

        // The wallet's own pre-relay gate must accept these bytes.
        try {
            SwapClaimCheck.verifySignedClaim(spend.rawTx, swap, destAddress, feeSat, params);
            check(true, "wallet pre-relay verifier accepts the claim");
        } catch (Throwable e) {
            // Any failure from the verifier is a contract failure, not a crash:
            // an exception OR an Error thrown deeper in the verifier must still
            // produce the uniform "CONTRACT FAILED" exit rather than a stack
            // trace and a build-tool error that reads like an infrastructure
            // problem. Throwable, not Exception, so the guarantee is airtight.
            check(false, "wallet pre-relay verifier accepts the claim - "
                    + e.getClass().getSimpleName() + ": " + e.getMessage());
        }

        if (failures > 0) {
            // Do not leave the signed claim on disk from a run that failed: a
            // stale file from a failing run could be picked up by whatever
            // consumes it and read as a pass. Delete it if an earlier run
            // wrote one, then fail.
            try {
                Files.deleteIfExists(Paths.get(args[4]));
            } catch (java.io.IOException ignored) {
                // Nothing to clean up, or not ours to clean up; the failure
                // below is what matters.
            }
            System.err.println("CONTRACT FAILED: " + failures + " check(s)");
            System.exit(1);
        }

        Files.write(Paths.get(args[4]), Hex.toHex(spend.rawTx).getBytes(StandardCharsets.UTF_8));
        System.out.println("txid=" + spend.txidHex);
        System.out.println("CONTRACT OK: wallet parsed the engine's swap and signed a valid claim");
    }

    private static BigInteger priv(String hex) {
        return new BigInteger(1, Hex.fromHex(hex));
    }

    private static void check(boolean ok, String label) {
        System.out.println("  " + (ok ? "PASS" : "FAIL") + "  " + label);
        if (!ok) failures++;
    }

    private SwapContractCheck() { }
}
