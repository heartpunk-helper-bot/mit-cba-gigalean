"""Pure-Python stdlib RFC 8032 Ed25519 signing and offline verification for GigaLean T0 receipts.

Zero external dependencies: works identically across Linux Spot workers, Docker
`python:3.12-slim` API containers, and macOS developer machines using the same
32-byte Ed25519 private seed stored in `signing.key`.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

# Edwards25519 curve parameters (RFC 8032 Section 5.1)
_P = (1 << 255) - 19
_L = (1 << 252) + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BY = (4 * pow(5, _P - 2, _P)) % _P
_BX = _xrecover(_BY)
_B = (_BX % _P, _BY % _P, 1, (_BX * _BY) % _P)

GIGALEAN_SIGNATURE_ALG = "gigalean-ed25519-v1"
_DOMAIN_PREFIX = b"gigalean-t0-receipt-v1\n"


def _point_add(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * t1 * t2 * _D) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _point_mul(s: int, p: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _point_add(q, p)
        p = _point_add(p, p)
        s >>= 1
    return q


def _point_compress(p: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = p
    zi = pow(z, _P - 2, _P)
    rx = (x * zi) % _P
    ry = (y * zi) % _P
    return (ry | ((rx & 1) << 255)).to_bytes(32, "little")


def _point_decompress(encoded: bytes) -> tuple[int, int, int, int]:
    if len(encoded) != 32:
        raise ValueError("compressed point must be 32 bytes")
    y = int.from_bytes(encoded, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= _P:
        raise ValueError("y coordinate out of range")
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if xx == 0:
        if sign:
            raise ValueError("invalid sign bit for x=0")
        x = 0
    else:
        x = pow(xx, (_P + 3) // 8, _P)
        if (x * x - xx) % _P != 0:
            x = (x * _I) % _P
        if (x * x - xx) % _P != 0:
            raise ValueError("point not on Ed25519 curve")
        if (x & 1) != sign:
            x = _P - x
    return (x, y, 1, (x * y) % _P)


def ed25519_pubkey_from_seed(seed: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return _point_compress(_point_mul(a, _B))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    prefix = h[32:]
    pub = _point_compress(_point_mul(a, _B))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    r_enc = _point_compress(_point_mul(r, _B))
    k = int.from_bytes(hashlib.sha512(r_enc + pub + message).digest(), "little") % _L
    s = (r + k * a) % _L
    return r_enc + s.to_bytes(32, "little")


def ed25519_verify(pubkey: bytes, message: bytes, signature: bytes) -> bool:
    if len(pubkey) != 32 or len(signature) != 64:
        return False
    try:
        a_pt = _point_decompress(pubkey)
        r_pt = _point_decompress(signature[:32])
    except ValueError:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + pubkey + message).digest(), "little") % _L
    lhs = _point_mul(s, _B)
    rhs = _point_add(r_pt, _point_mul(k, a_pt))
    return _point_compress(lhs) == _point_compress(rhs)


def _canonical_payload_bytes(receipt: dict[str, Any]) -> bytes:
    body = {
        k: v
        for k, v in receipt.items()
        if k not in ("ed25519_signature", "receipt_blake3")
    }
    encoded = json.dumps(body, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return _DOMAIN_PREFIX + encoded


def sign_gigalean_receipt(receipt: dict[str, Any], seed_hex: str) -> dict[str, Any]:
    """Attach canonical digest (`receipt_blake3`), `ed25519_pubkey`, and RFC 8032 `ed25519_signature`."""
    seed = bytes.fromhex(seed_hex.strip())
    pubkey_hex = ed25519_pubkey_from_seed(seed).hex()
    out = dict(receipt)
    out["signature_alg"] = GIGALEAN_SIGNATURE_ALG
    out["ed25519_pubkey"] = pubkey_hex
    out.pop("ed25519_signature", None)
    out.pop("receipt_blake3", None)
    payload = _canonical_payload_bytes(out)
    digest_hex = hashlib.sha256(payload).hexdigest()
    sig_hex = ed25519_sign(seed, payload).hex()
    out["receipt_blake3"] = digest_hex
    out["ed25519_signature"] = sig_hex
    return out


def verify_gigalean_receipt_signature(
    receipt: dict[str, Any],
    *,
    expected_pubkey: str | None = None,
) -> tuple[bool, str]:
    """Verify a `gigalean-ed25519-v1` receipt digest and Ed25519 signature offline."""
    if not isinstance(receipt, dict):
        return False, "receipt must be a JSON object"
    if str(receipt.get("signature_alg") or "") != GIGALEAN_SIGNATURE_ALG:
        return False, f"unexpected signature_alg '{receipt.get('signature_alg')}'"
    pub_hex = str(receipt.get("ed25519_pubkey") or "").strip().lower()
    sig_hex = str(receipt.get("ed25519_signature") or "").strip().lower()
    digest_hex = str(receipt.get("receipt_blake3") or "").strip().lower()
    if expected_pubkey and pub_hex != expected_pubkey.strip().lower():
        return False, "ed25519_pubkey does not match expected_pubkey"
    try:
        pub_bytes = bytes.fromhex(pub_hex)
        sig_bytes = bytes.fromhex(sig_hex)
    except ValueError:
        return False, "malformed hex in ed25519_pubkey or ed25519_signature"
    payload = _canonical_payload_bytes(receipt)
    computed_digest = hashlib.sha256(payload).hexdigest()
    if digest_hex != computed_digest:
        return False, "receipt digest mismatch (tampered payload)"
    if not ed25519_verify(pub_bytes, payload, sig_bytes):
        return False, "invalid Ed25519 signature"
    return True, ""
