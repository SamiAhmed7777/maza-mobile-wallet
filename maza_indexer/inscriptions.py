"""Inscription reader, Phase 1 (read-only detection + storage).

NO creation, NO mempool policy changes, NO block-size or OP_RETURN limit
changes: this module only PARSES bytes that are already on the chain
(sami ask 2026-12-04; the write-side and policy questions stay with the
open Payu/Owlhooter gates in the backlog).

Two payload shapes are detected:

- OP_RETURN payloads: an output script of the form OP_RETURN <push>...
  (all pushed data concatenated).  This is the coin-control inscription
  shape pinball.cash used: the data rides in an unspendable data output
  of the same transaction that pays the holder.

- ordinal-style envelopes: OP_FALSE OP_IF <push>... OP_ENDIF found in an
  INPUT scriptSig (the ordinal protocol stores content inside a false
  branch that can never execute).  The false-branch body up to the first
  matching OP_ENDIF (or OP_ELSE at the outermost depth) is the payload.

Contract decisions (documented here because they are load-bearing):

- Envelope bodies are stored RAW: the ord field structure ("ord"
  protocol-id chunk, chunked content-type and content fields) is NOT
  decoded in Phase 1.  content_type for an envelope body is the generic
  sniff result, never a parsed protocol field.
- Payloads of ANY size are stored (the backlog policy gate on inscription
  size limits is NOT DECIDED; until it is, the reader never filters).
  The wallet never creates inscriptions either way.
- Holder address heuristic: the inscription row carries the first
  address found among the transaction's outputs in vout order (the
  address that holds the paired value output of a coin-control
  inscription).  A pure-data transaction has no holder; its rows carry
  address NULL.  This is an association heuristic, not an on-chain fact.
- Empty payloads (OP_RETURN with no pushes, an empty envelope body) are
  not inscriptions; no row is produced.
- The parser is lenient by design and NEVER raises: a hostile or
  future-shaped script parses to "no payload" (or its complete prefix
  pushes), never to an ingest failure.  Every failure mode is covered by
  tests/test_maza_indexer_inscriptions.py.
"""

import hashlib
import json

# Script opcodes used here (Bitcoin-family script, MazaCore 0.16.3 base):
# OP_0/OP_FALSE = 0x00, push opcodes 0x01-0x4b, OP_PUSHDATA1/2/4 =
# 0x4c/0x4d/0x4e, OP_IF = 0x63, OP_NOTIF = 0x64, OP_ELSE = 0x67,
# OP_ENDIF = 0x68, OP_RETURN = 0x6a.
_OP_PUSHDATA1 = 0x4C
_OP_PUSHDATA2 = 0x4D
_OP_PUSHDATA4 = 0x4E
_OP_IF = 0x63
_OP_NOTIF = 0x64
_OP_ELSE = 0x67
_OP_ENDIF = 0x68
_OP_RETURN = 0x6A

# Defensive bound on the input/output counts a raw tx may claim.  A real
# transaction is bounded by the block size long before this; the cap only
# stops a hostile varint from driving a huge range() (the per-item bounds
# below already exit the loop fast, this makes it explicit).
_MAX_IO = 100000

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def parse_pushes(script: bytes):
    """Walk a script, return (tokens, complete).

    tokens is a list of (opcode, data, start) triples where data is the
    pushed bytes for push opcodes (0x01-0x4b, OP_PUSHDATA1/2/4) and None
    for every other opcode; start is the byte offset of the opcode within
    the script.  complete is False when the script ended inside a
    truncated push (the tokens collected so far are still returned).
    """
    tokens = []
    pos = 0
    n = len(script)
    while pos < n:
        start = pos
        op = script[pos]
        pos += 1
        if 0x01 <= op <= 0x4B:
            length = op
        elif op == _OP_PUSHDATA1:
            if pos + 1 > n:
                return tokens, False
            length = script[pos]
            pos += 1
        elif op == _OP_PUSHDATA2:
            if pos + 2 > n:
                return tokens, False
            length = int.from_bytes(script[pos:pos + 2], "little")
            pos += 2
        elif op == _OP_PUSHDATA4:
            if pos + 4 > n:
                return tokens, False
            length = int.from_bytes(script[pos:pos + 4], "little")
            pos += 4
        else:
            tokens.append((op, None, start))
            continue
        if pos + length > n:
            return tokens, False
        tokens.append((op, script[pos:pos + length], start))
        pos += length
    return tokens, True


def op_return_payload(script: bytes):
    """Concatenated push data after a leading OP_RETURN, or None.

    Only a script whose FIRST byte is OP_RETURN counts (a data output).
    A truncated (incomplete) push contributes nothing; only complete
    pushes before it count.  Non-push opcodes after the OP_RETURN
    contribute nothing.
    """
    if not script or script[0] != _OP_RETURN:
        return None
    tokens, _complete = parse_pushes(script[1:])
    return b"".join(data for _op, data, _start in tokens if data is not None)


def envelopes_with_offsets(script: bytes):
    """(offset, payload) for every OP_FALSE OP_IF ... OP_ENDIF body.

    offset is the byte position of OP_FALSE within the script (the
    envelope row's UNIQUE source_index, so several envelopes in one
    scriptSig each get a row).  Body rules are the module contract: the
    false-branch pushed data up to the first matching OP_ENDIF (or an
    OP_ELSE at the outermost depth); nested branches tracked as depth -
    pushes inside a nested branch ARE part of the body and concatenate
    with the outer pushes (deliberate: the reader does not interpret
    branch semantics beyond the outermost false branch);
    empty or unclosed envelopes produce nothing.
    """
    tokens, _complete = parse_pushes(script)
    found = []
    i = 0
    n = len(tokens)
    while i < n:
        op, _data, start = tokens[i]
        if op != 0x00 or i + 1 >= n or tokens[i + 1][0] != _OP_IF:
            i += 1
            continue
        depth = 1
        body = []
        j = i + 2
        ended = False
        while j < n:
            op2, data2, _start2 = tokens[j]
            if op2 in (_OP_IF, _OP_NOTIF):
                depth += 1
            elif op2 == _OP_ENDIF:
                depth -= 1
                if depth == 0:
                    ended = True
                    break
            elif op2 == _OP_ELSE and depth == 1:
                ended = True
                break
            if data2 is not None:
                body.append(data2)
            j += 1
        if ended and body:
            found.append((start, b"".join(body)))
        i = j + 1 if ended else j
    return found


def envelope_payloads(script: bytes):
    """Just the payloads of envelopes_with_offsets, in order (convenience
    for callers/tests that do not need the offsets)."""
    return [payload for _offset, payload in envelopes_with_offsets(script)]


def classify_content(payload: bytes) -> str:
    """Cheap content sniff for display purposes.

    Magic-byte families first; then UTF-8 text that parses as a JSON
    object/array is application/json; any other decodable text is plain
    text; everything else (and undecodable bytes) is octet-stream.  The
    sniff is heuristic, not validation: a payload can mislabel itself
    text and still be stored verbatim (hash + size are exact).
    """
    if payload.startswith(_PNG_MAGIC):
        return "image/png"
    if payload[:3] == b"GIF":
        return "image/gif"
    if payload[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if payload[:5] == b"%PDF-":
        return "application/pdf"
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return "application/octet-stream"
    if text.startswith("\ufeff"):  # BOM-prefixed UTF-8 is still JSON-able
        text = text[1:]
    if text[:1] in ("{", "["):
        try:
            value = json.loads(text)
        except ValueError:
            value = None
        if isinstance(value, (dict, list)):
            return "application/json"
    return "text/plain; charset=utf-8"


def _read_varint(raw: bytes, pos: int):
    """Compact-size varint -> (value, new_pos) or (None, pos) on truncation."""
    n = len(raw)
    if pos >= n:
        return None, pos
    prefix = raw[pos]
    pos += 1
    if prefix < 0xFD:
        return prefix, pos
    width = {0xFD: 2, 0xFE: 4, 0xFF: 8}.get(prefix)
    if width is None or pos + width > n:
        return None, pos
    return int.from_bytes(raw[pos:pos + width], "little"), pos + width


def _parse_raw_tx(raw: bytes):
    """Split a serialized tx into (vin_scripts, vout_scripts), or None.

    Never raises.  Returns None on any shape it cannot fully parse
    (truncation, leftover bytes, hostile counts).  A segwit marker/flag
    prefix is tolerated (and the witness skipped) so a future-shaped tx
    cannot misparse its outputs as witness data; MAZA itself has no
    segwit on this 0.16.3 base.
    """
    n = len(raw)
    try:
        pos = 4  # version
        # Defensive segwit shape (MAZA has no segwit; pools emit
        # marker/flag serializations - see the real-vector test).  The
        # false-positive case would be a legacy tx with n_vin == 0
        # followed by a 0x01 byte, which is not a valid transaction
        # shape anyway (n_vin == 0 is invalid), so the marker read at
        # pos 4 is safe without a version guard.
        segwit = raw[pos:pos + 2] == b"\x00\x01"
        if segwit:
            pos += 2
        n_vin, pos = _read_varint(raw, pos)
        if n_vin is None or n_vin > _MAX_IO:
            return None
        vin_scripts = []
        for _ in range(n_vin):
            pos += 36  # prevout txid + index
            if pos > n:
                return None
            slen, pos = _read_varint(raw, pos)
            if slen is None or pos + slen > n:
                return None
            vin_scripts.append(raw[pos:pos + slen])
            pos += slen + 4  # script + sequence
            if pos > n:
                return None
        n_vout, pos = _read_varint(raw, pos)
        if n_vout is None or n_vout > _MAX_IO:
            return None
        vout_scripts = []
        for _ in range(n_vout):
            pos += 8  # value
            if pos > n:
                return None
            slen, pos = _read_varint(raw, pos)
            if slen is None or pos + slen > n:
                return None
            vout_scripts.append(raw[pos:pos + slen])
            pos += slen
        if segwit:
            for _ in range(n_vin):
                n_items, pos = _read_varint(raw, pos)
                if n_items is None or n_items > _MAX_IO:
                    return None
                for _ in range(n_items):
                    slen, pos = _read_varint(raw, pos)
                    if slen is None or pos + slen > n:
                        return None
                    pos += slen
        pos += 4  # locktime
        if pos != n:
            return None
        return vin_scripts, vout_scripts
    except IndexError:
        return None


def _row(txid: str, source: str, vout, vin, source_index: int,
         payload: bytes, address):
    return {
        "txid": txid,
        "source": source,
        "vout": vout,
        "vin": vin,
        "source_index": source_index,
        "content_type": classify_content(payload),
        "content_hash": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "address": address,
    }


def extract_inscriptions(tx: dict):
    """Inscription rows for one parsed transaction (the parse_txs shape:
    txid, hex, vouts, vins).  Never raises; a tx it cannot parse yields
    no rows.

    source_index semantics: the vout index for op_return rows; the byte
    offset of OP_FALSE inside the scriptSig for envelope rows (so several
    envelopes in one scriptSig each get a row under the row's UNIQUE key).
    """
    hex_in = tx.get("hex")
    if not isinstance(hex_in, str):
        return []
    try:
        raw = bytes.fromhex(hex_in)
    except ValueError:
        return []
    parsed = _parse_raw_tx(raw)
    if parsed is None:
        return []
    vin_scripts, vout_scripts = parsed
    # Holder heuristic (module docstring): first address in vout order.
    holder = None
    for vout in tx.get("vouts") or ():
        addrs = vout.get("addresses") or []
        if addrs:
            holder = addrs[0]
            break
    rows = []
    txid = tx.get("txid") or ""
    for vout_idx, script in enumerate(vout_scripts):
        payload = op_return_payload(script)
        if not payload:
            continue
        rows.append(_row(txid, "op_return", vout=vout_idx, vin=None,
                         source_index=vout_idx, payload=payload,
                         address=holder))
    for vin_idx, script in enumerate(vin_scripts):
        for offset, payload in envelopes_with_offsets(script):
            rows.append(_row(txid, "envelope", vout=None, vin=vin_idx,
                             source_index=offset,
                             payload=payload, address=holder))
    return rows


def payload_for_row(tx_hex, source, vout, vin, source_index):
    """The raw payload bytes for one STORED inscription row's
    (source, source_index) key, re-parsed from the stored tx hex
    (INSC-3-b payload route; the inscriptions table keeps metadata
    only, so re-parse is the primary serving path).

    None when the tx no longer parses, the key is out of range, or no
    extractable payload matches the key -- the route answers 404 on
    None and never guesses bytes.  The route verifies the returned
    bytes against the row's content_hash/size_bytes before serving.
    """
    if not isinstance(tx_hex, str):
        return None
    try:
        raw = bytes.fromhex(tx_hex)
    except ValueError:
        return None
    parsed = _parse_raw_tx(raw)
    if parsed is None:
        return None
    vin_scripts, vout_scripts = parsed
    if source == "op_return":
        if not isinstance(vout, int) or isinstance(vout, bool) \
                or vout < 0 or vout >= len(vout_scripts):
            return None
        payload = op_return_payload(vout_scripts[vout])
        return payload if payload else None
    if source == "envelope":
        if not isinstance(vin, int) or isinstance(vin, bool) \
                or vin < 0 or vin >= len(vin_scripts):
            return None
        for offset, payload in envelopes_with_offsets(vin_scripts[vin]):
            if offset == source_index:
                return payload
        return None
    return None
