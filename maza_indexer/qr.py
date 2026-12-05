"""QR rendering for the public wallet surface (v1).

Same encoder and same PNG layout as walletbench/qr.py - the vendored
Project Nayuki library (MIT, header in-file) rendered with stdlib zlib, so
the indexer package needs no third-party runtime beyond that one file. The
payload is a MAZA address or a `maza:` payment URI; the address is validated
by the route before it gets here.
"""

import struct
import zlib
from typing import List

from .vendor import qrcodegen

# ISO/IEC 18004 quiet zone: 4 modules on every side.
QUIET_ZONE_MODULES = 4
_ECC = qrcodegen.QrCode.Ecc.MEDIUM


def payload_svg(payload: str) -> str:
    if not isinstance(payload, str) or not payload:
        raise ValueError("qr payload must be a non-empty string")
    code = qrcodegen.QrCode.encode_text(payload, _ECC)
    size = code.get_size()
    total = size + 2 * QUIET_ZONE_MODULES
    parts: List[str] = []
    for y in range(size):
        for x in range(size):
            if code.get_module(x, y):
                parts.append(
                    f"M{x + QUIET_ZONE_MODULES},{y + QUIET_ZONE_MODULES}h1v1h-1z"
                )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {total} {total}" shape-rendering="crispEdges" '
        'role="img" aria-label="MAZA payment address QR code">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<path d="{"".join(parts)}" fill="#000000"/>'
        "</svg>"
    )


def payload_png(payload: str, scale: int = 6) -> bytes:
    if not isinstance(payload, str) or not payload:
        raise ValueError("qr payload must be a non-empty string")
    code = qrcodegen.QrCode.encode_text(payload, _ECC)
    size = code.get_size()
    total = size + 2 * QUIET_ZONE_MODULES
    width = height = total * scale

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0 per scanline
        qr_y = (y // scale) - QUIET_ZONE_MODULES
        for x in range(width):
            qr_x = (x // scale) - QUIET_ZONE_MODULES
            inside = 0 <= qr_x < size and 0 <= qr_y < size
            dark = inside and code.get_module(qr_x, qr_y)
            raw += b"\xff\xff\xff" if not dark else b"\x00\x00\x00"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))
