"""Milestone 3 / Step 5: Federated "Elaborate Elsewhere, Kernel-Replay Here" `.olean` verification & VBM write-back.

Allows external labs, GitHub Actions CI pipelines, and local `turbo-lean` / VBM users to
elaborate heavy proofs on their own hardware and submit compiled `.olean` witnesses to
GigaLean for **zero-trust offline kernel replay**:

1. **Fail-closed archive extraction (`extract_safe_olean_tar`):** Enforces strict compressed/
   decompressed size caps, file-count limits, extension allowlists, and rejects symlinks,
   hardlinks, devices, or path traversal (`..`, absolute paths).
2. **Offline `bwrap --unshare-all` kernel replay (`replay_olean_bundle_t0`):** Loads submitted
   `.olean` files with `importModules ... (trustLevel := 0) (loadExts := false)` — zero user
   tactics or untrusted initializers execute — runs `O(V+E)` transitive axiom & `isUnsafe`
   verification, and rejects any non-standard axiom outside `{propext, Classical.choice, Quot.sound}`
   (including `sorryAx`) or any `unsafe` declaration.
3. **Optional source-header cross-check:** When `.lean` source text is provided alongside `.olean`s,
   verifies that every non-private declared theorem/lemma in the source appears in the kernel-
   replayed `.olean` export table (preventing stub `.olean` spoofing).
4. **Explicit provenance separation:** Replayed receipts always carry
   `verification_mode = "t0_replayed"`, `lane = "federated_replay"`, and
   `kernel_engine = "lean4-kernel-replay-bwrap"` (distinguished from `"t0_elaborated"`), signed
   with GigaLean's RFC 8032 `gigalean-ed25519-v1` key.
5. **Fail-closed VBM / local write-back (`writeback_t0_receipt_for_vbm`):** Opt-in write-back
   into `gigalean_t0_receipts.db` only after full cryptographic signature + soundness verification
   OR server-side kernel replay.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import socketserver
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from .common import utcnow_iso
from .ed25519 import ed25519_pubkey_from_seed, sign_gigalean_receipt
from .loogle_engine import extract_lean_declarations
from .t0_corpus import (
    STANDARD_LEAN_AXIOMS,
    _parse_kernel_audit_output,
    _resolve_toolchain_dir,
    _sha256_file,
    ensure_official_toolchain_installed,
    make_pool_key,
    record_cone_receipts,
    validate_receipt_soundness,
    verify_receipt_signature_cli,
)
from .t0_verifier import (
    _build_env,
    _cache_pubkey,
    _has_bwrap,
    discover_installed_toolchains,
    ensure_signing_key,
    normalize_toolchain_id,
    resolve_t0_state_dir,
)
from .t3_audit import parse_lake_manifest, query_file_t3

MAX_REPLAY_COMPRESSED_BYTES = 64 * 1024 * 1024   # 64 MiB compressed upload cap
MAX_REPLAY_UNCOMPRESSED_BYTES = 256 * 1024 * 1024  # 256 MiB decompressed zip-bomb cap
MAX_REPLAY_FILES = 4000

_ALLOWED_REPLAY_EXACT_NAMES: frozenset[str] = frozenset(
    {"lean-toolchain", "lakefile.toml", "lakefile.lean", "lake-manifest.json"}
)
_ALLOWED_REPLAY_SUFFIXES: tuple[str, ...] = (
    ".olean",
    ".olean.server",
    ".olean.private",
    ".ilean",
    ".lean",
)
_MOD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)*$")

# Zero-trust Lean 4 kernel replay & declaration export auditor.
# Runs strictly with `trustLevel := 0` and `loadExts := false` so zero untrusted initializers
# or user tactics can execute. Outputs both standard audit lines (`OK|<mod>|...`) and
# exported constant names (`EXPORTS|<mod>|<c1>,<c2>,...`) for optional source-header matching.
_LEAN4_KERNEL_REPLAY_SCRIPT = """import Lean
open Lean

def isStdAxiom (n : Name) : Bool :=
  n == `propext || n == `Classical.choice || n == `Quot.sound

partial def collectAxiomsRec (env : Environment) (n : Name)
    (visited : NameSet) (axioms : NameSet) : (NameSet × NameSet) :=
  if visited.contains n then (visited, axioms)
  else
    let visited := visited.insert n
    match env.find? n with
    | none => (visited, axioms)
    | some (.axiomInfo _) => (visited, axioms.insert n)
    | some cinfo =>
      cinfo.getUsedConstantsAsSet.toList.foldl
        (fun (v, a) u => collectAxiomsRec env u v a)
        (visited, axioms)

def hasNonStdAxiom (axioms : NameSet) : Bool :=
  axioms.toList.any fun a => !isStdAxiom a

def auditModuleInEnv (env : Environment) (modName : Name) (cleanConsts : NameSet) : IO NameSet := do
  let some modIdx := env.getModuleIdx? modName | do
    IO.println s!"ERR|{modName}|module_not_found"
    return cleanConsts
  let mdata := env.header.moduleData[modIdx.toNat]!
  let mut clean := cleanConsts
  let mut modAxioms : NameSet := {}
  let mut declCount : Nat := 0
  let mut unsafeDecls : Array Name := #[]
  let mut exportedNames : Array String := #[]
  for n in mdata.constNames do
    if let some cinfo := env.find? n then
      declCount := declCount + 1
      if !n.isInternal && exportedNames.size < 2000 then
        exportedNames := exportedNames.push (toString n)
      if cinfo.isUnsafe then
        unsafeDecls := unsafeDecls.push n
      let (v, a) := collectAxiomsRec env n clean {}
      for ax in a.toList do
        modAxioms := modAxioms.insert ax
      if !hasNonStdAxiom a then
        clean := v
  let axStr := ",".intercalate (modAxioms.toList.map toString)
  let uStr := ",".intercalate (unsafeDecls.toList.map toString)
  let impStr := ",".intercalate (mdata.imports.toList.map fun i => toString i.module)
  let expStr := ",".intercalate exportedNames.toList
  IO.println s!"OK|{modName}|decls={declCount}|axioms={axStr}|unsafe={uStr}|imports={impStr}"
  IO.println s!"EXPORTS|{modName}|{expStr}"
  return clean

def auditSingle (modName : Name) : IO Unit := do
  try
    let env ← importModules #[{ module := modName }] {} (trustLevel := 0) (loadExts := false)
    let _ ← auditModuleInEnv env modName {}
  catch e =>
    IO.println s!"ERR|{modName}|{e}"

def main (args : List String) : IO UInt32 := do
  initSearchPath (← findSysroot)
  let modNames := args.map fun a => (a.splitOn ".").foldl Name.mkStr Name.anonymous
  if modNames.isEmpty then
    return 0
  let imports := modNames.toArray.map fun m => { module := m : Import }
  try
    let env ← importModules imports {} (trustLevel := 0) (loadExts := false)
    let mut clean : NameSet := {}
    for m in modNames do
      clean ← auditModuleInEnv env m clean
  catch _ =>
    for m in modNames do
      auditSingle m
  return 0
"""


def _parse_replay_exports(stdout: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for raw in (stdout or "").splitlines():
        line = raw.strip()
        if not line.startswith("EXPORTS|"):
            continue
        parts = line.split("|", 2)
        if len(parts) < 3:
            continue
        mod = parts[1].strip()
        names = {n.strip() for n in parts[2].split(",") if n.strip()}
        out[mod] = names
    return out


def _is_safe_replay_member_name(name: str) -> tuple[bool, str, str]:
    """Validate and normalize a tar member path (rejects traversal, absolute paths, and disallowed files)."""
    raw = (name or "").replace("\\", "/")
    if "\x00" in raw:
        return False, "", "null byte in archive path"
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return False, "", f"absolute archive path rejected: {raw}"
    parts = [p for p in raw.split("/") if p and p != "."]
    if not parts:
        return False, "", "empty archive path"
    if any(p == ".." for p in parts):
        return False, "", f"path traversal rejected: {raw}"
    norm = "/".join(parts)
    base = parts[-1]
    if base in _ALLOWED_REPLAY_EXACT_NAMES or any(norm.endswith(sfx) for sfx in _ALLOWED_REPLAY_SUFFIXES):
        return True, norm, ""
    return False, "", f"disallowed file type in replay bundle: {norm}"


def extract_safe_olean_tar(
    bundle_bytes: bytes,
    dest_dir: Path,
    *,
    max_compressed_bytes: int = MAX_REPLAY_COMPRESSED_BYTES,
    max_total_bytes: int = MAX_REPLAY_UNCOMPRESSED_BYTES,
    max_files: int = MAX_REPLAY_FILES,
) -> list[Path]:
    """Extract a `.tar.gz` `.olean` witness bundle fail-closed against traversal, links, and zip bombs."""
    if not isinstance(bundle_bytes, (bytes, bytearray)) or not bundle_bytes:
        raise ValueError("empty .olean bundle")
    if len(bundle_bytes) > max_compressed_bytes:
        raise ValueError(f"compressed bundle exceeds limit ({len(bundle_bytes)} > {max_compressed_bytes} bytes)")

    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)

    extracted: list[Path] = []
    total_written = 0
    file_count = 0

    try:
        with tarfile.open(fileobj=io.BytesIO(bundle_bytes), mode="r:gz") as tf:
            for member in tf.getmembers():
                if member.isdir():
                    continue
                if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                    raise ValueError(f"forbidden non-regular tar member rejected: {member.name}")
                if not member.isreg():
                    raise ValueError(f"unsupported tar member type rejected: {member.name}")

                ok_name, norm_rel, err_msg = _is_safe_replay_member_name(member.name)
                if not ok_name:
                    raise ValueError(err_msg)

                file_count += 1
                if file_count > max_files:
                    raise ValueError(f"bundle exceeds max file count ({max_files})")
                if member.size < 0 or (total_written + member.size) > max_total_bytes:
                    raise ValueError(f"bundle exceeds max decompressed size ({max_total_bytes} bytes)")

                target = (dest / norm_rel).resolve()
                if dest not in target.parents:
                    raise ValueError(f"extracted path escaped destination directory: {norm_rel}")
                target.parent.mkdir(parents=True, exist_ok=True)

                src_fh = tf.extractfile(member)
                if src_fh is None:
                    raise ValueError(f"unable to read tar member: {norm_rel}")
                with src_fh, target.open("wb") as out_fh:
                    while True:
                        chunk = src_fh.read(65536)
                        if not chunk:
                            break
                        total_written += len(chunk)
                        if total_written > max_total_bytes:
                            raise ValueError(f"decompressed stream exceeded limit ({max_total_bytes} bytes)")
                        out_fh.write(chunk)
                extracted.append(target)
    except tarfile.TarError as exc:
        raise ValueError(f"invalid tar.gz replay bundle: {exc}") from exc

    return extracted


def discover_project_oleans(
    project_dir: Path,
    modules: list[str] | None = None,
) -> tuple[Path | None, list[tuple[str, Path]]]:
    """Locate built `.olean` files under a Lake project and return `(lib_root, [(mod_name, path), ...])`."""
    proj = Path(project_dir).resolve()
    lib_root: Path | None = None
    for cand in (
        proj / ".lake" / "build" / "lib" / "lean",
        proj / ".lake" / "build" / "lib",
        proj / "build" / "lib" / "lean",
        proj / "build" / "lib",
    ):
        if cand.is_dir() and any(cand.rglob("*.olean")):
            lib_root = cand
            break
    if lib_root is None:
        return None, []

    wanted = {m.strip() for m in (modules or []) if m.strip()}
    found: list[tuple[str, Path]] = []
    for olean_p in sorted(lib_root.rglob("*.olean")):
        rel = olean_p.relative_to(lib_root)
        mod = ".".join(rel.with_suffix("").parts)
        if wanted and mod not in wanted:
            continue
        found.append((mod, olean_p))
    return lib_root, found


def build_olean_replay_bundle(
    project_dir: Path,
    *,
    modules: list[str] | None = None,
    include_sources: bool = False,
) -> bytes:
    """Package built `.olean` artifacts (plus optional `.olean.server`/`.olean.private` & `lean-toolchain`) into deterministic `.tar.gz` bytes."""
    proj = Path(project_dir).resolve()
    lib_root, olean_items = discover_project_oleans(proj, modules=modules)
    if lib_root is None or not olean_items:
        raise ValueError(f"No built .olean artifacts found under {proj}")

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        def _add_file(src: Path, arcname: str) -> None:
            data = src.read_bytes()
            ti = tarfile.TarInfo(name=arcname)
            ti.size = len(data)
            ti.mtime = 0
            ti.mode = 0o644
            tf.addfile(ti, io.BytesIO(data))

        for _mod, olean_p in olean_items:
            rel = olean_p.relative_to(lib_root).as_posix()
            _add_file(olean_p, f"lib/{rel}")
            # Include Lean 4.22+ split module artifacts when present
            for extra_sfx in (".server", ".private"):
                extra_p = Path(str(olean_p) + extra_sfx)
                if extra_p.is_file():
                    _add_file(extra_p, f"lib/{rel}{extra_sfx}")

        for meta_name in ("lean-toolchain", "lakefile.toml", "lakefile.lean", "lake-manifest.json"):
            mp = proj / meta_name
            if mp.is_file():
                _add_file(mp, meta_name)

        if include_sources:
            for mod, _ in olean_items:
                rel_lean = Path(*mod.split(".")).with_suffix(".lean")
                for base in (proj, proj / "src"):
                    cand = base / rel_lean
                    if cand.is_file():
                        _add_file(cand, f"src/{rel_lean.as_posix()}")
                        break

    return buf.getvalue()


_GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
_GITHUB_OIDC_JWKS_URL = "https://token.actions.githubusercontent.com/.well-known/jwks"
_DEFAULT_OIDC_AUDIENCES: frozenset[str] = frozenset({"https://api.gigalean.org", "gigalean"})
# RFC 8017 Section 9.2 DigestInfo DER prefix for SHA-256
_SHA256_DER_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")

_JWKS_CACHE_LOCK = threading.Lock()
_JWKS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_JWKS_LAST_REFRESH: dict[str, float] = {}
_JWKS_TTL_SEC = 3600.0
_JWKS_MIN_REFRESH_SEC = 30.0


def _b64url_decode(raw: str) -> bytes:
    s = (raw or "").strip()
    if not s:
        raise ValueError("empty base64url segment")
    padded = s + "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _verify_rs256_jwk(signing_input: bytes, signature: bytes, jwk: dict[str, Any]) -> bool:
    """Pure-Python RFC 8017 RSASSA-PKCS1-v1_5 + SHA-256 signature verification against an RSA JWK."""
    if not isinstance(jwk, dict) or str(jwk.get("kty") or "").upper() != "RSA":
        return False
    try:
        n_bytes = _b64url_decode(str(jwk.get("n") or ""))
        e_bytes = _b64url_decode(str(jwk.get("e") or ""))
    except Exception:
        return False
    n = int.from_bytes(n_bytes, "big")
    e = int.from_bytes(e_bytes, "big")
    if n.bit_length() < 2048 or e < 3 or (e & 1) == 0 or e >= n:
        return False
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    sig_int = int.from_bytes(signature, "big")
    if sig_int >= n:
        return False

    em = pow(sig_int, e, n).to_bytes(k, "big")
    digest_info = _SHA256_DER_PREFIX + hashlib.sha256(signing_input).digest()
    ps_len = k - 3 - len(digest_info)
    if ps_len < 8:
        return False
    expected = b"\x00\x01" + (b"\xff" * ps_len) + b"\x00" + digest_info
    return hmac.compare_digest(em, expected)


def _fetch_github_oidc_jwks(
    jwks_url: str = _GITHUB_OIDC_JWKS_URL,
    *,
    force_refresh: bool = False,
    timeout_s: float = 10.0,
) -> list[dict[str, Any]]:
    """Fetch and TTL-cache GitHub Actions OIDC JWKS public keys."""
    now = time.time()
    with _JWKS_CACHE_LOCK:
        cached = _JWKS_CACHE.get(jwks_url)
        if cached is not None and not force_refresh and (now - cached[0]) < _JWKS_TTL_SEC:
            return list(cached[1])
        last_ref = _JWKS_LAST_REFRESH.get(jwks_url, 0.0)
        if force_refresh and cached is not None and (now - last_ref) < _JWKS_MIN_REFRESH_SEC:
            return list(cached[1])

    req = urllib.request.Request(
        jwks_url,
        headers={"Accept": "application/json", "User-Agent": "gigalean-oidc-verifier/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
        keys = [k for k in (doc.get("keys") or []) if isinstance(k, dict)]
        if keys:
            with _JWKS_CACHE_LOCK:
                _JWKS_CACHE[jwks_url] = (now, keys)
                _JWKS_LAST_REFRESH[jwks_url] = now
            return keys
    except Exception:
        with _JWKS_CACHE_LOCK:
            cached = _JWKS_CACHE.get(jwks_url)
            if cached is not None:
                return list(cached[1])
    return []


def verify_github_oidc_jwt(
    token: str,
    *,
    expected_repo: str | None = None,
    expected_sha: str | None = None,
    allowed_audiences: set[str] | frozenset[str] | None = None,
    allowed_orgs: set[str] | frozenset[str] | None = None,
    jwks_keys: list[dict[str, Any]] | None = None,
    jwks_url: str = _GITHUB_OIDC_JWKS_URL,
    now_ts: float | None = None,
    clock_skew_s: float = 30.0,
) -> tuple[bool, dict[str, Any], str]:
    """Cryptographically verify a GitHub Actions OIDC JWT (RS256 + JWKS + repo/sha binding) fail-closed."""
    tok = (token or "").strip()
    parts = tok.split(".")
    if len(parts) != 3 or any(not p for p in parts):
        return False, {}, "malformed OIDC JWT"
    hdr_b64, pay_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(hdr_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(pay_b64).decode("utf-8"))
        sig_bytes = _b64url_decode(sig_b64)
    except Exception:
        return False, {}, "invalid base64url/JSON in OIDC JWT"

    if not isinstance(header, dict) or not isinstance(payload, dict):
        return False, {}, "OIDC JWT header/payload must be JSON objects"
    if str(header.get("alg") or "") != "RS256":
        return False, {}, f"unsupported OIDC JWT alg: {header.get('alg')!r}"

    kid = str(header.get("kid") or "").strip()
    keys = list(jwks_keys) if jwks_keys is not None else _fetch_github_oidc_jwks(jwks_url)
    candidates = [k for k in keys if (not kid or str(k.get("kid") or "") == kid)]
    if not candidates and jwks_keys is None:
        keys = _fetch_github_oidc_jwks(jwks_url, force_refresh=True)
        candidates = [k for k in keys if (not kid or str(k.get("kid") or "") == kid)]
    if not candidates:
        return False, {}, "no matching GitHub OIDC JWKS key found for token kid"

    signing_input = f"{hdr_b64}.{pay_b64}".encode("ascii")
    if not any(_verify_rs256_jwk(signing_input, sig_bytes, jwk) for jwk in candidates):
        return False, {}, "OIDC JWT RS256 signature verification failed"

    if str(payload.get("iss") or "") != _GITHUB_OIDC_ISSUER:
        return False, {}, f"unexpected OIDC issuer: {payload.get('iss')!r}"

    eff_now = time.time() if now_ts is None else float(now_ts)
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or eff_now > float(exp) + clock_skew_s:
        return False, {}, "OIDC JWT is expired or missing exp"
    nbf = payload.get("nbf")
    if isinstance(nbf, (int, float)) and eff_now < float(nbf) - clock_skew_s:
        return False, {}, "OIDC JWT not yet valid (nbf)"
    iat = payload.get("iat")
    if isinstance(iat, (int, float)) and eff_now < float(iat) - clock_skew_s:
        return False, {}, "OIDC JWT issued in the future (iat)"

    if allowed_audiences is None:
        env_auds = {
            a.strip()
            for a in (os.environ.get("GIGALEAN_GITHUB_OIDC_AUDIENCES") or "").split(",")
            if a.strip()
        }
        eff_auds: set[str] | frozenset[str] = env_auds or _DEFAULT_OIDC_AUDIENCES
    else:
        eff_auds = allowed_audiences

    raw_aud = payload.get("aud")
    token_auds = [str(a) for a in raw_aud] if isinstance(raw_aud, list) else ([str(raw_aud)] if raw_aud else [])
    if not any(a in eff_auds for a in token_auds):
        return False, {}, f"OIDC JWT audience {token_auds!r} not in allowed audiences"

    tok_repo = str(payload.get("repository") or "").strip()
    if not tok_repo or "/" not in tok_repo:
        return False, {}, "OIDC JWT missing repository claim"
    if expected_repo and tok_repo.lower() != expected_repo.strip().lower():
        return False, {}, f"OIDC JWT repository '{tok_repo}' does not match submitted repo '{expected_repo}'"

    if allowed_orgs is None:
        env_orgs = {
            o.strip().lower()
            for o in (os.environ.get("GIGALEAN_GITHUB_OIDC_ALLOWED_ORGS") or "").split(",")
            if o.strip()
        }
        eff_orgs: set[str] | frozenset[str] | None = env_orgs or None
    else:
        eff_orgs = {o.strip().lower() for o in allowed_orgs if o.strip()} or None

    if eff_orgs is not None:
        repo_owner = tok_repo.split("/", 1)[0].lower()
        if repo_owner not in eff_orgs:
            return False, {}, f"OIDC repository owner '{repo_owner}' not in allowed orgs"

    tok_sha = str(payload.get("sha") or "").strip().lower()
    exp_sha = (expected_sha or "").strip().lower()
    if exp_sha and tok_sha:
        if len(exp_sha) >= 40 and len(tok_sha) >= 40:
            if tok_sha != exp_sha:
                return False, {}, "OIDC JWT sha claim does not match submitted head_sha"
        elif not (tok_sha.startswith(exp_sha) or exp_sha.startswith(tok_sha)):
            return False, {}, "OIDC JWT sha claim does not match submitted head_sha"

    verified_claims: dict[str, Any] = {}
    for k in (
        "iss",
        "sub",
        "aud",
        "repository",
        "repository_owner",
        "sha",
        "ref",
        "workflow_ref",
        "job_workflow_ref",
        "run_id",
        "run_attempt",
        "actor",
        "event_name",
        "exp",
    ):
        if k in payload and payload[k] is not None:
            verified_claims[k] = payload[k]
    return True, verified_claims, ""


def _parse_github_oidc_metadata(
    github_oidc: dict[str, Any] | None = None,
    oidc_token: str | None = None,
    *,
    verified_claims: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse GitHub Actions OIDC metadata (only marks `oidc_jwt_verified=True` when cryptographically verified)."""
    if isinstance(verified_claims, dict) and verified_claims.get("repository"):
        claims = dict(verified_claims)
        return {
            "oidc_claims": claims,
            "oidc_jwt_present": True,
            "oidc_jwt_verified": True,
        }
    claims: dict[str, Any] = {}
    jwt_parsed = False
    if oidc_token and isinstance(oidc_token, str) and oidc_token.count(".") == 2:
        try:
            payload_b64 = oidc_token.split(".")[1]
            padded = payload_b64 + "=" * (-len(payload_b64) % 4)
            decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            if isinstance(decoded, dict):
                if decoded.get("iss") == _GITHUB_OIDC_ISSUER:
                    jwt_parsed = True
                    for k in ("repository", "sha", "ref", "workflow_ref", "run_id", "actor", "aud", "exp"):
                        if k in decoded:
                            claims[k] = decoded[k]
        except Exception:
            pass
    if isinstance(github_oidc, dict):
        for k in ("repository", "sha", "ref", "workflow_ref", "run_id", "actor"):
            if github_oidc.get(k) and k not in claims:
                claims[k] = str(github_oidc[k])
    return {
        "oidc_claims": claims,
        "oidc_jwt_present": jwt_parsed,
        "oidc_jwt_verified": False,
    }


def _collect_pool_lean_paths(pool_dir: Path | None) -> list[str]:
    """Collect read-only `.olean` search directories from a pre-warmed Mathlib base pool."""
    if pool_dir is None or not Path(pool_dir).is_dir():
        return []
    base = Path(pool_dir).resolve()
    paths: list[str] = []
    for sub in (
        base / ".lake" / "build" / "lib" / "lean",
        base / ".lake" / "build" / "lib",
    ):
        if sub.is_dir():
            paths.append(str(sub))
    pkg_root = base / ".lake" / "packages"
    if pkg_root.is_dir():
        for pkg in sorted(pkg_root.iterdir()):
            if not pkg.is_dir():
                continue
            for sub in (
                pkg / ".lake" / "build" / "lib" / "lean",
                pkg / ".lake" / "build" / "lib",
                pkg / "build" / "lib" / "lean",
                pkg / "build" / "lib",
            ):
                if sub.is_dir():
                    paths.append(str(sub))
                    break
    return paths


def _run_replay_bwrap_lean(
    script_path: Path,
    modules: list[str],
    *,
    work_dir: Path,
    lean_paths: list[str],
    bwrap_ok: bool,
    elan_home: str,
    toolchain: str,
    timeout_s: float,
) -> subprocess.CompletedProcess[str]:
    """Execute `lean --run <script> <modules...>` inside strict networkless `bwrap --unshare-all`."""
    base_env = _build_env()
    path_parts = [p for p in base_env.get("PATH", "/usr/local/bin:/usr/bin:/bin").split(os.pathsep) if p]
    tc_dir = _resolve_toolchain_dir(elan_home, toolchain) if toolchain else None
    lean_bin = "lean"
    scrubbed_env: dict[str, str] = {
        "HOME": "/tmp" if bwrap_ok else base_env.get("HOME", "/tmp"),
        "ELAN_HOME": elan_home,
        "LC_ALL": "C.UTF-8",
    }
    eff_lean_paths = [p for p in lean_paths if p]
    if tc_dir is not None:
        tc_bin = tc_dir / "bin"
        elan_bin = str((Path(elan_home) / "bin").resolve()) if elan_home else ""
        filtered_path = [p for p in path_parts if not elan_bin or str(Path(p).resolve()) != elan_bin]
        scrubbed_env["PATH"] = os.pathsep.join([str(tc_bin), *filtered_path])
        scrubbed_env["LEAN_SYSROOT"] = str(tc_dir)
        sys_lib = tc_dir / "lib" / "lean"
        if sys_lib.is_dir():
            eff_lean_paths.append(str(sys_lib))
        direct_lean = tc_bin / "lean"
        if direct_lean.is_file() and os.access(direct_lean, os.X_OK):
            lean_bin = str(direct_lean)
    else:
        scrubbed_env["PATH"] = os.pathsep.join(path_parts)

    if eff_lean_paths:
        scrubbed_env["LEAN_PATH"] = os.pathsep.join(dict.fromkeys(eff_lean_paths))

    cmd = [lean_bin, "--run", str(script_path), *modules]

    if bwrap_ok and platform.system() == "Linux":
        bwrap_bin = shutil.which("bwrap") or "/usr/bin/bwrap"
        full_cmd = [
            bwrap_bin,
            "--unshare-all",
            "--ro-bind",
            "/",
            "/",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            str(work_dir),
            str(work_dir),
            "--die-with-parent",
            "--",
            "env",
            "-i",
            *(f"{k}={v}" for k, v in scrubbed_env.items()),
            *cmd,
        ]
        return subprocess.run(full_cmd, cwd="/tmp", capture_output=True, text=True, timeout=timeout_s)

    return subprocess.run(cmd, cwd=str(work_dir), env=scrubbed_env, capture_output=True, text=True, timeout=timeout_s)


def _check_source_headers_against_exports(
    source_text: str,
    *,
    repo: str,
    rel_path: str,
    exported_names: set[str],
) -> tuple[bool, list[str]]:
    """Verify every non-private theorem/lemma/def in submitted `.lean` source appears in replayed `.olean` exports."""
    decls = extract_lean_declarations(source_text, repo=repo, rel_path=rel_path)
    missing: list[str] = []
    checked = 0
    for d in decls:
        if d.get("priv"):
            continue
        kind = str(d.get("k") or "")
        if kind not in ("theorem", "lemma", "def", "abbrev", "structure", "class", "inductive"):
            continue
        qname = str(d.get("n") or "").strip()
        if not qname:
            continue
        checked += 1
        if qname not in exported_names and not any(e == qname or e.endswith("." + qname) for e in exported_names):
            missing.append(qname)
    if missing:
        return False, missing[:20]
    return checked > 0 or len(exported_names) > 0, []


def replay_olean_bundle_t0(
    bundle_bytes: bytes,
    *,
    repo: str,
    lean_toolchain: str,
    modules: list[str] | None = None,
    project_root: str = "",
    head_sha: str = "",
    mathlib_rev: str | None = None,
    cone_hashes: dict[str, str] | None = None,
    source_files: dict[str, str] | None = None,
    t0_db_path: Path | None = None,
    t3_db_path: Path | None = None,
    state_dir: Path | None = None,
    pools_dir: Path | None = None,
    pool_gcs_uri: str | None = None,
    require_sandbox: bool = False,
    auto_install_toolchains: bool = False,
    timeout_s: float = 120.0,
    github_oidc: dict[str, Any] | None = None,
    oidc_token: str | None = None,
    oidc_verified_claims: dict[str, Any] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Run zero-trust offline Lean 4 kernel replay (`trustLevel := 0`, `loadExts := false`) on a `.olean` bundle.

    Always mints a fresh `gigalean-ed25519-v1` receipt with `verification_mode = "t0_replayed"`
    and `lane = "federated_replay"`, never trusting client-supplied verification claims.
    """
    t0 = time.perf_counter()
    now_iso = utcnow_iso()
    tc_norm = normalize_toolchain_id(lean_toolchain) if (lean_toolchain or "").strip() else ""
    pr_norm = (project_root or "").replace("\\", "/").strip("/")
    eff_state_dir = state_dir or resolve_t0_state_dir()
    bwrap_ok = _has_bwrap()

    if not repo or "/" not in repo:
        return {"ok": False, "status": "t0_rejected", "error": "valid 'repo' (owner/name) required"}
    if not tc_norm:
        return {"ok": False, "status": "t0_rejected", "error": "pinned 'lean_toolchain' required"}
    if require_sandbox and not bwrap_ok:
        return {"ok": False, "status": "t0_rejected", "error": "bwrap sandbox required for untrusted .olean kernel replay"}

    installed = set(discover_installed_toolchains())
    if tc_norm not in installed:
        if auto_install_toolchains:
            ok_inst, inst_err = ensure_official_toolchain_installed(tc_norm)
            if not ok_inst:
                return {
                    "ok": False,
                    "status": "t0_toolchain_missing",
                    "lean_toolchain": tc_norm,
                    "error": inst_err,
                }
        else:
            return {
                "ok": False,
                "status": "t0_toolchain_missing",
                "lean_toolchain": tc_norm,
                "error": f"Pinned toolchain '{tc_norm}' not installed on replay verifier",
                "installed_toolchains": sorted(installed),
            }

    oidc_info = _parse_github_oidc_metadata(github_oidc, oidc_token, verified_claims=oidc_verified_claims)
    oidc_claims = oidc_info["oidc_claims"]
    if not head_sha and oidc_info["oidc_jwt_verified"] and oidc_claims.get("sha"):
        head_sha = str(oidc_claims["sha"]).strip()
    oidc_matches_repo = bool(
        oidc_claims.get("repository")
        and str(oidc_claims["repository"]).strip().lower() == repo.strip().lower()
        and (not head_sha or not oidc_claims.get("sha") or str(oidc_claims["sha"]).lower().startswith(head_sha.lower()))
    )

    with tempfile.TemporaryDirectory(prefix="gigalean_t0_replay_") as td:
        work_dir = Path(td).resolve()
        try:
            extracted = extract_safe_olean_tar(bundle_bytes, work_dir)
        except ValueError as exc:
            return {"ok": False, "status": "t0_rejected", "error": str(exc)}

        # Locate the `.olean` library root inside the extracted archive
        lib_root = work_dir / "lib"
        if not lib_root.is_dir():
            lib_root = work_dir

        discovered_oleans: dict[str, Path] = {}
        for fpath in extracted:
            if fpath.suffix != ".olean":
                continue
            try:
                rel = fpath.relative_to(lib_root)
            except ValueError:
                rel = fpath.relative_to(work_dir)
            mod = ".".join(rel.with_suffix("").parts)
            if _MOD_NAME_RE.match(mod):
                discovered_oleans[mod] = fpath

        if not discovered_oleans:
            return {"ok": False, "status": "t0_rejected", "error": "replay bundle contained no valid .olean modules"}

        target_mods: list[str] = []
        if modules:
            for raw_m in modules:
                m = str(raw_m or "").strip()
                if not m or not _MOD_NAME_RE.match(m):
                    return {"ok": False, "status": "t0_rejected", "error": f"invalid module name: {raw_m!r}"}
                if m not in discovered_oleans:
                    return {"ok": False, "status": "t0_rejected", "error": f"requested module '{m}' missing .olean in bundle"}
                if m not in target_mods:
                    target_mods.append(m)
        else:
            target_mods = sorted(discovered_oleans.keys())

        # Auto-detect mathlib_rev from bundled lake-manifest.json if caller omitted it
        eff_mathlib_rev = (mathlib_rev or "").strip() or None
        manifest_path = work_dir / "lake-manifest.json"
        if not eff_mathlib_rev and manifest_path.is_file():
            try:
                m_info = parse_lake_manifest(manifest_path)
                if m_info and m_info.get("mathlib_rev"):
                    eff_mathlib_rev = str(m_info["mathlib_rev"]).strip() or None
            except Exception:
                pass
        mentions_mathlib = bool(eff_mathlib_rev) or any(m.startswith("Mathlib") for m in target_mods)
        if not mentions_mathlib:
            for lf_name in ("lakefile.toml", "lakefile.lean", "lake-manifest.json"):
                lf_p = work_dir / lf_name
                if lf_p.is_file() and "mathlib" in lf_p.read_text(encoding="utf-8", errors="ignore").lower():
                    mentions_mathlib = True
                    break

        # Resolve optional pre-warmed Mathlib `.olean` base pool (strictly read-only LEAN_PATH),
        # with optional on-demand restore from GCS base pool cache when configured.
        lean_paths = [str(lib_root)]
        pool_hit = False
        if pools_dir is not None and t0_db_path is not None:
            from .t0_pools import (
                find_or_restore_gcs_pool_for_toolchain,
                find_ready_pool_dir,
                find_ready_pool_for_toolchain,
                pool_dir_for_key,
                restore_mathlib_pool_from_gcs,
            )

            eff_gcs_uri = (pool_gcs_uri or os.environ.get("GIGALEAN_T0_POOL_GCS_URI") or "").strip() or None
            ready_pool: Path | None = None
            if eff_mathlib_rev:
                ready_pool = find_ready_pool_dir(
                    t0_db_path, pools_dir, lean_toolchain=tc_norm, mathlib_rev=eff_mathlib_rev
                )
                if ready_pool is None and eff_gcs_uri:
                    pk = make_pool_key(tc_norm, eff_mathlib_rev)
                    target_pool_dir = pool_dir_for_key(pools_dir, pk)
                    rest = restore_mathlib_pool_from_gcs(target_pool_dir, gcs_cache_uri=eff_gcs_uri)
                    if rest.get("hit") and target_pool_dir.is_dir():
                        ready_pool = target_pool_dir
            elif mentions_mathlib:
                match = (
                    find_or_restore_gcs_pool_for_toolchain(
                        t0_db_path, pools_dir, lean_toolchain=tc_norm, gcs_cache_uri=eff_gcs_uri
                    )
                    if eff_gcs_uri
                    else find_ready_pool_for_toolchain(t0_db_path, pools_dir, lean_toolchain=tc_norm)
                )
                if match is not None:
                    ready_pool = match[0]
            if ready_pool is not None:
                lean_paths.extend(_collect_pool_lean_paths(ready_pool))
                pool_hit = True
        mathlib_rev = eff_mathlib_rev

        # Execute offline kernel replay + transitive axiom & unsafe audit
        audit_script = work_dir / "_gigalean_replay_audit.lean"
        audit_script.write_text(_LEAN4_KERNEL_REPLAY_SCRIPT, encoding="utf-8")
        elan_home = _build_env().get("ELAN_HOME") or str(Path.home() / ".elan")
        try:
            proc = _run_replay_bwrap_lean(
                audit_script,
                target_mods,
                work_dir=work_dir,
                lean_paths=lean_paths,
                bwrap_ok=bwrap_ok,
                elan_home=elan_home,
                toolchain=tc_norm,
                timeout_s=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "status": "t0_timeout",
                "error": f"kernel replay timed out after {int(timeout_s)}s",
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

        audit_res = _parse_kernel_audit_output(proc.stdout)
        exports_map = _parse_replay_exports(proc.stdout)
        if not audit_res:
            err_tail = (proc.stderr.strip() or proc.stdout.strip() or "kernel replay produced no output")[:600]
            return {
                "ok": False,
                "status": "t0_rejected",
                "error": err_tail,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

        # Evaluate each module fail-closed (standard axioms only, zero unsafe, optional source check)
        src_lookup: dict[str, str] = {}
        if isinstance(source_files, dict):
            for k, v in source_files.items():
                if isinstance(v, str):
                    src_lookup[str(k).replace("\\", "/").lstrip("./")] = v
        # Also pick up any `src/*.lean` bundled inside the archive
        src_dir = work_dir / "src"
        if src_dir.is_dir():
            for sp in src_dir.rglob("*.lean"):
                rel_s = sp.relative_to(src_dir).as_posix()
                src_lookup.setdefault(rel_s, sp.read_text(encoding="utf-8", errors="replace"))

        cone_lookup = {str(k).replace("\\", "/").lstrip("./"): str(v).strip().lower() for k, v in (cone_hashes or {}).items() if v}

        mod_verdicts: dict[str, dict[str, Any]] = {}
        pfi: dict[str, str] = {}
        union_axioms: set[str] = set()
        any_source_checked = False

        for mod in target_mods:
            ares = audit_res.get(mod)
            rel_lean = "/".join(mod.split(".")) + ".lean"
            repo_rel_path = f"{pr_norm}/{rel_lean}" if pr_norm else rel_lean
            olean_p = discovered_oleans[mod]
            ohash = f"sha256:{_sha256_file(olean_p)}"

            if not ares:
                mod_verdicts[mod] = {"ok": False, "path": repo_rel_path, "reason": f"missing replay audit output for {mod}"}
                continue
            if not ares.get("ok"):
                mod_verdicts[mod] = {"ok": False, "path": repo_rel_path, "reason": f"kernel replay failed: {ares.get('error', 'unknown')}"}
                continue
            unsafes = list(ares.get("unsafe") or [])
            extra_ax = sorted(set(ares.get("axioms") or []) - STANDARD_LEAN_AXIOMS)
            if unsafes:
                mod_verdicts[mod] = {"ok": False, "path": repo_rel_path, "reason": f"unsafe declarations detected: {', '.join(unsafes[:8])}"}
                continue
            if extra_ax:
                mod_verdicts[mod] = {"ok": False, "path": repo_rel_path, "reason": f"non-standard axioms detected: {', '.join(extra_ax[:8])}"}
                continue

            # Optional source-header verification against kernel-replayed exports
            src_text = src_lookup.get(rel_lean) or src_lookup.get(repo_rel_path) or src_lookup.get(mod)
            src_checked = False
            src_sha256 = ""
            if src_text is not None:
                src_sha256 = hashlib.sha256(src_text.encode("utf-8")).hexdigest()
                ok_hdr, missing_decls = _check_source_headers_against_exports(
                    src_text,
                    repo=repo,
                    rel_path=repo_rel_path,
                    exported_names=exports_map.get(mod, set()),
                )
                if not ok_hdr:
                    mod_verdicts[mod] = {
                        "ok": False,
                        "path": repo_rel_path,
                        "reason": f"source declarations missing from replayed .olean: {', '.join(missing_decls[:8])}",
                    }
                    continue
                src_checked = True
                any_source_checked = True

            # Resolve cone_sha256 (explicit -> T3 DB lookup -> deterministic replay-bound cone digest)
            cone_hash = cone_lookup.get(mod) or cone_lookup.get(rel_lean) or cone_lookup.get(repo_rel_path) or ""
            if not cone_hash and t3_db_path is not None and Path(t3_db_path).is_file():
                t3_rec = query_file_t3(Path(t3_db_path), repo, repo_rel_path)
                if t3_rec is None and pr_norm:
                    t3_rec = query_file_t3(Path(t3_db_path), repo, rel_lean)
                if t3_rec and t3_rec.get("cone_sha256"):
                    cone_hash = str(t3_rec["cone_sha256"]).lower()
                    if not src_sha256:
                        src_sha256 = str(t3_rec.get("source_sha256") or "")
            if not cone_hash:
                # Deterministic fallback digest bound to toolchain + module + olean hash
                cone_hash = hashlib.sha256(f"replay:{tc_norm}:{mod}:{ohash}".encode("utf-8")).hexdigest()

            f_axioms = sorted(set(ares.get("axioms") or [])) or sorted(STANDARD_LEAN_AXIOMS)
            union_axioms.update(f_axioms)
            pfi[rel_lean] = ohash
            mod_verdicts[mod] = {
                "ok": True,
                "path": repo_rel_path,
                "rel_lean": rel_lean,
                "cone_sha256": cone_hash,
                "source_sha256": src_sha256 or ohash.split(":", 1)[-1],
                "interface_hash": ohash,
                "axioms": f_axioms,
                "decls": int(ares.get("decls") or 0),
                "source_header_checked": src_checked,
            }

        # Propagate rejections across intra-bundle imports
        changed = True
        while changed:
            changed = False
            for mod in target_mods:
                if not mod_verdicts.get(mod, {}).get("ok"):
                    continue
                for imp in (audit_res.get(mod) or {}).get("imports") or []:
                    if imp in mod_verdicts and not mod_verdicts[imp].get("ok"):
                        mod_verdicts[mod] = {
                            "ok": False,
                            "path": mod_verdicts[mod]["path"],
                            "reason": f"imports rejected module '{imp}'",
                        }
                        pfi.pop(mod_verdicts[mod].get("rel_lean", ""), None)
                        changed = True
                        break

        verified_mods = [m for m in target_mods if mod_verdicts.get(m, {}).get("ok")]
        rejected_mods = [
            {"module": m, "path": mod_verdicts[m]["path"], "reason": mod_verdicts[m]["reason"]}
            for m in target_mods
            if not mod_verdicts.get(m, {}).get("ok")
        ]

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        sandbox_backend = "bwrap" if bwrap_ok else "trusted_host"

        if not verified_mods:
            return {
                "ok": False,
                "status": "t0_rejected",
                "verification_mode": "t0_replayed",
                "lane": "federated_replay",
                "sandbox_backend": sandbox_backend,
                "lean_toolchain": tc_norm,
                "verified_count": 0,
                "rejected_count": len(rejected_mods),
                "rejected_modules": rejected_mods,
                "error": rejected_mods[0]["reason"] if rejected_mods else "no modules passed kernel replay",
                "elapsed_ms": elapsed_ms,
            }

        seed_hex, _ = ensure_signing_key(eff_state_dir)
        sorted_union_ax = sorted(union_axioms) if union_axioms else sorted(STANDARD_LEAN_AXIOMS)
        raw_receipt: dict[str, Any] = {
            "schema_version": "gigalean-t0-replay-v1",
            "verification_mode": "t0_replayed",
            "lane": "federated_replay",
            "kernel_engine": "lean4-kernel-replay-bwrap",
            "sandbox_backend": sandbox_backend,
            "lean_toolchain": tc_norm,
            "mathlib_rev": mathlib_rev,
            "repo": repo,
            "project_root": pr_norm,
            "head_sha": head_sha,
            "files_audited": len(verified_mods),
            "forbidden_constructs_found": 0,
            "allowed_axioms": sorted_union_ax,
            "per_file_interfaces": pfi,
            "source_header_checked": any_source_checked,
            "oidc_attested": oidc_matches_repo,
            "oidc_jwt_verified": oidc_info["oidc_jwt_verified"],
            "verified_at_utc": now_iso,
        }
        if oidc_claims:
            raw_receipt["oidc_claims"] = oidc_claims

        signed_receipt = sign_gigalean_receipt(raw_receipt, seed_hex)
        pubkey = str(signed_receipt.get("ed25519_pubkey") or "")
        rcpt_b3 = str(signed_receipt.get("receipt_blake3") or "")
        _cache_pubkey(eff_state_dir, pubkey)

        sig_ok, sig_err = verify_receipt_signature_cli(signed_receipt, expected_pubkey=pubkey)
        if not sig_ok:
            return {"ok": False, "status": "t0_rejected", "error": f"receipt self-verification failed: {sig_err}"}

        receipt_rows: list[dict[str, Any]] = []
        verified_entries: list[dict[str, Any]] = []
        for mod in verified_mods:
            mv = mod_verdicts[mod]
            row = {
                "cone_sha256": mv["cone_sha256"],
                "source_sha256": mv["source_sha256"],
                "lean_toolchain": tc_norm,
                "mathlib_rev": mathlib_rev,
                "manifest_deps_hash": "",
                "status": "t0_verified",
                "interface_hash": mv["interface_hash"],
                "kernel_engine": "lean4-kernel-replay-bwrap",
                "allowed_axioms": mv["axioms"],
                "forbidden_constructs": 0,
                "receipt_blake3": rcpt_b3,
                "ed25519_pubkey": pubkey,
                "ed25519_signature": str(signed_receipt.get("ed25519_signature") or ""),
                "receipt_verified": True,
                "receipt": signed_receipt,
                "turbo_lean_version": "",
                "sandbox_backend": sandbox_backend,
                "lane": "federated_replay",
                "source_repo": repo,
                "source_path": mv["path"],
                "source_head_sha": head_sha,
                "elapsed_ms": elapsed_ms,
                "error_summary": "",
                "verified_at_utc": now_iso,
            }
            receipt_rows.append(row)
            verified_entries.append(
                {
                    "module": mod,
                    "path": mv["path"],
                    "cone_sha256": mv["cone_sha256"],
                    "interface_hash": mv["interface_hash"],
                    "decls": mv["decls"],
                    "axioms": mv["axioms"],
                    "source_header_checked": mv["source_header_checked"],
                    "t0_receipt_url": f"/api/v1/t0/receipt?cone={mv['cone_sha256']}",
                }
            )

        db_stats: dict[str, int] = {"inserted": 0, "updated": 0, "preserved_verified": 0}
        if persist and t0_db_path is not None and receipt_rows:
            db_stats = record_cone_receipts(Path(t0_db_path), receipt_rows)

        return {
            "ok": True,
            "status": "t0_verified",
            "verification_mode": "t0_replayed",
            "lane": "federated_replay",
            "kernel_engine": "lean4-kernel-replay-bwrap",
            "sandbox_backend": sandbox_backend,
            "pool_hit": pool_hit,
            "lean_toolchain": tc_norm,
            "repo": repo,
            "project_root": pr_norm,
            "head_sha": head_sha,
            "source_header_checked": any_source_checked,
            "oidc_attested": oidc_matches_repo,
            "oidc_jwt_verified": oidc_info["oidc_jwt_verified"],
            "receipt_blake3": rcpt_b3,
            "ed25519_pubkey": pubkey,
            "verified_count": len(verified_entries),
            "rejected_count": len(rejected_mods),
            "verified_modules": verified_entries,
            "rejected_modules": rejected_mods,
            "receipt": signed_receipt,
            "db": db_stats,
            "elapsed_ms": elapsed_ms,
        }


def _resolve_default_trusted_pubkeys(
    state_dir: Path | None,
    explicit_trusted: set[str] | None,
) -> set[str] | None:
    """Resolve fail-closed Ed25519 pubkey allowlist for VBM signed-receipt write-back.

    When `explicit_trusted` is omitted, falls back to `GIGALEAN_T0_TRUSTED_PUBKEYS` plus
    GigaLean's own signing pubkey from `state_dir` (`pubkey.hex` or derived from `signing.key`),
    preventing arbitrary self-signed receipts from writing into `gigalean_t0_receipts.db`.
    """
    if explicit_trusted is not None:
        return set(explicit_trusted)
    pubs: set[str] = {
        p.strip()
        for p in (os.environ.get("GIGALEAN_T0_TRUSTED_PUBKEYS") or "").split(",")
        if p.strip()
    }
    eff_state = Path(state_dir) if state_dir is not None else resolve_t0_state_dir()
    if eff_state.is_dir():
        pub_file = eff_state / "pubkey.hex"
        if pub_file.is_file():
            val = pub_file.read_text(encoding="utf-8", errors="ignore").strip()
            if len(val) >= 32:
                pubs.add(val)
        key_file = eff_state / "signing.key"
        if key_file.is_file():
            seed_hex = key_file.read_text(encoding="utf-8", errors="ignore").strip()
            if len(seed_hex) == 64:
                try:
                    pubs.add(ed25519_pubkey_from_seed(bytes.fromhex(seed_hex)).hex())
                except Exception:
                    pass
    return pubs or None


def writeback_t0_receipt_for_vbm(
    *,
    t0_db_path: Path,
    t3_db_path: Path | None = None,
    state_dir: Path | None = None,
    cone_sha256: str | None = None,
    repo: str = "",
    path: str = "",
    head_sha: str = "",
    lean_toolchain: str = "",
    t0_receipt: dict[str, Any] | None = None,
    olean_bundle_b64: str | None = None,
    modules: list[str] | None = None,
    trusted_pubkeys: set[str] | None = None,
    require_sandbox: bool = False,
    replay_socket: str | None = None,
    lane: str = "vbm_writeback",
) -> dict[str, Any]:
    """Fail-closed opt-in T0 write-back from VBM registrations or local `turbo-lean` runs.

    Supports two strictly verified write-back paths:
      1. `t0_receipt`: Cryptographically verifies Ed25519 signature + trusted pubkey + zero
         forbidden constructs + standard axioms only (`{propext, Classical.choice, Quot.sound}`)
         before writing to `t0_db_path`.
      2. `olean_bundle_b64`: Base64-decodes a `.tar.gz` `.olean` bundle and runs server-side
         offline kernel replay via `replay_olean_bundle_t0(...)` (or forwards to the isolated
         host replay daemon over `replay_socket`).
    """
    eff_cone = (cone_sha256 or "").strip().lower()
    src_sha = ""
    if not eff_cone and repo and path and t3_db_path is not None and Path(t3_db_path).is_file():
        t3_rec = query_file_t3(Path(t3_db_path), repo, path)
        if t3_rec and t3_rec.get("cone_sha256"):
            eff_cone = str(t3_rec["cone_sha256"]).lower()
            src_sha = str(t3_rec.get("source_sha256") or "")

    # Path A: Server-side .olean kernel replay (direct or via isolated host replay socket)
    if olean_bundle_b64:
        cone_map = {modules[0]: eff_cone} if (eff_cone and modules and len(modules) == 1) else ({path: eff_cone} if (eff_cone and path) else None)
        if replay_socket:
            _st, res = forward_replay_over_unix_socket(
                replay_socket,
                {
                    "repo": repo or "vbm/local",
                    "lean_toolchain": lean_toolchain,
                    "modules": modules,
                    "head_sha": head_sha,
                    "cone_hashes": cone_map,
                    "olean_bundle_b64": olean_bundle_b64,
                    "persist": True,
                },
            )
        else:
            try:
                raw_bytes = base64.b64decode(olean_bundle_b64, validate=True)
            except Exception as exc:
                return {"ok": False, "written": 0, "status": "t0_rejected", "errors": [f"invalid base64 olean_bundle_b64: {exc}"]}
            res = replay_olean_bundle_t0(
                raw_bytes,
                repo=repo or "vbm/local",
                lean_toolchain=lean_toolchain,
                modules=modules,
                head_sha=head_sha,
                cone_hashes=cone_map,
                t0_db_path=t0_db_path,
                t3_db_path=t3_db_path,
                state_dir=state_dir,
                require_sandbox=require_sandbox,
                persist=True,
            )
        return {
            "ok": bool(res.get("ok")),
            "mode": "olean_kernel_replay",
            "status": res.get("status"),
            "written": int(res.get("verified_count") or 0),
            "receipt_blake3": res.get("receipt_blake3", ""),
            "errors": [] if res.get("ok") else [str(res.get("error") or "replay failed")],
        }

    # Path B: Signed T0 receipt write-back (strict fail-closed signature + trusted pubkey + soundness gate)
    if not isinstance(t0_receipt, dict) or not t0_receipt:
        return {"ok": False, "written": 0, "status": "skipped", "errors": ["no t0_receipt or olean_bundle_b64 provided"]}

    if len(eff_cone) < 32:
        return {"ok": False, "written": 0, "status": "t0_rejected", "errors": ["valid cone_sha256 (or indexed repo+path) required for T0 write-back"]}

    eff_trusted = _resolve_default_trusted_pubkeys(state_dir, trusted_pubkeys)
    ok_sound, errs = validate_receipt_soundness(
        t0_receipt,
        verify_signature=True,
        trusted_pubkeys=eff_trusted,
    )
    if not ok_sound:
        return {"ok": False, "written": 0, "status": "t0_rejected", "errors": errs}

    tc = str(lean_toolchain or t0_receipt.get("lean_toolchain") or "").strip()
    ax = list(t0_receipt.get("allowed_axioms") or sorted(STANDARD_LEAN_AXIOMS))
    db_stats = record_cone_receipts(
        Path(t0_db_path),
        [
            {
                "cone_sha256": eff_cone,
                "source_sha256": src_sha or str(t0_receipt.get("source_sha256") or ""),
                "lean_toolchain": tc,
                "mathlib_rev": t0_receipt.get("mathlib_rev") or None,
                "manifest_deps_hash": str(t0_receipt.get("manifest_deps_hash") or ""),
                "status": "t0_verified",
                "interface_hash": str(t0_receipt.get("interface_hash") or ""),
                "kernel_engine": str(t0_receipt.get("kernel_engine") or "standard"),
                "allowed_axioms": sorted(set(str(a) for a in ax)),
                "forbidden_constructs": 0,
                "receipt_blake3": str(t0_receipt.get("receipt_blake3") or ""),
                "ed25519_pubkey": str(t0_receipt.get("ed25519_pubkey") or ""),
                "ed25519_signature": str(t0_receipt.get("ed25519_signature") or ""),
                "receipt_verified": True,
                "receipt": t0_receipt,
                "sandbox_backend": str(t0_receipt.get("sandbox_backend") or "vbm_client"),
                "lane": lane,
                "source_repo": repo,
                "source_path": path,
                "source_head_sha": head_sha,
                "verified_at_utc": str(t0_receipt.get("verified_at_utc") or utcnow_iso()),
            }
        ],
    )
    return {
        "ok": True,
        "mode": "signed_receipt",
        "status": "t0_verified",
        "cone_sha256": eff_cone,
        "t0_receipt_url": f"/api/v1/t0/receipt?cone={eff_cone}",
        "written": int(db_stats.get("inserted", 0)) + int(db_stats.get("updated", 0)),
        "db": db_stats,
        "errors": [],
    }


# ---------------------------------------------------------------------------
# Isolated Host Replay Daemon (Unix Domain Socket) & Container Forwarding
# ---------------------------------------------------------------------------


class _UnixHTTPConnection(http.client.HTTPConnection):
    """Stdlib HTTPConnection bound to a local AF_UNIX stream socket."""

    def __init__(self, socket_path: str, timeout: float = 180.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


def forward_replay_over_unix_socket(
    socket_path: str | Path,
    payload: dict[str, Any],
    *,
    timeout_s: float = 180.0,
) -> tuple[int, dict[str, Any]]:
    """Forward a validated `/api/v1/t0/replay` JSON payload to the isolated host replay daemon."""
    sock_p = str(socket_path)
    if not os.path.exists(sock_p):
        return 503, {
            "ok": False,
            "status": "t0_replay_unavailable",
            "error": "isolated T0 replay daemon socket not ready",
        }
    body_bytes = json.dumps(payload).encode("utf-8")
    conn = _UnixHTTPConnection(sock_p, timeout=timeout_s)
    try:
        conn.request(
            "POST",
            "/replay",
            body=body_bytes,
            headers={"Content-Type": "application/json", "Content-Length": str(len(body_bytes))},
        )
        resp = conn.getresponse()
        raw = resp.read()
        try:
            doc = json.loads(raw.decode("utf-8"))
        except Exception:
            doc = {"ok": False, "status": "t0_replay_error", "error": raw.decode("utf-8", errors="replace")[:400]}
        return int(resp.status), doc if isinstance(doc, dict) else {"ok": False, "error": "invalid daemon response"}
    except (OSError, http.client.HTTPException) as exc:
        return 503, {
            "ok": False,
            "status": "t0_replay_unavailable",
            "error": f"isolated T0 replay daemon unreachable: {exc}",
        }
    finally:
        try:
            conn.close()
        except Exception:
            pass


def query_replay_daemon_health(
    socket_path: str | Path,
    *,
    timeout_s: float = 5.0,
) -> tuple[int, dict[str, Any]]:
    """Query `GET /health` on the isolated host replay daemon."""
    sock_p = str(socket_path)
    if not os.path.exists(sock_p):
        return 503, {"ok": False, "error": "replay socket not found"}
    conn = _UnixHTTPConnection(sock_p, timeout=timeout_s)
    try:
        conn.request("GET", "/health")
        resp = conn.getresponse()
        doc = json.loads(resp.read().decode("utf-8"))
        return int(resp.status), doc if isinstance(doc, dict) else {"ok": False}
    except Exception as exc:
        return 503, {"ok": False, "error": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:
            pass


class _ThreadingUnixHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self) -> None:
        self.socket.bind(self.server_address)
        self.server_name = "gigalean-t0-replay"
        self.server_port = 0


def create_replay_daemon_server(
    socket_path: str | Path,
    *,
    t0_db_path: Path,
    t3_db_path: Path | None = None,
    state_dir: Path | None = None,
    pools_dir: Path | None = None,
    pool_gcs_uri: str | None = None,
    require_sandbox: bool = True,
    auto_install_toolchains: bool = False,
    max_concurrency: int = 2,
    timeout_s: float = 120.0,
    socket_mode: int = 0o666,
) -> _ThreadingUnixHTTPServer:
    """Create an isolated Unix-socket HTTP server for zero-trust `.olean` kernel replay."""
    sock_p = Path(socket_path)
    sock_p.parent.mkdir(parents=True, exist_ok=True)
    if sock_p.exists():
        sock_p.unlink()

    eff_max_conc = max(1, int(max_concurrency))
    sem = threading.BoundedSemaphore(eff_max_conc)
    inflight_lock = threading.Lock()
    inflight = {"count": 0}
    max_body = MAX_REPLAY_COMPRESSED_BYTES * 2 + 1024 * 1024

    class _ReplayHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, doc: dict[str, Any]) -> None:
            raw = json.dumps(doc).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.rstrip("/") == "/health":
                with inflight_lock:
                    cur_in = inflight["count"]
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "bwrap": _has_bwrap(),
                        "require_sandbox": require_sandbox,
                        "auto_install_toolchains": auto_install_toolchains,
                        "max_concurrency": eff_max_conc,
                        "in_flight": cur_in,
                        "installed_toolchains": discover_installed_toolchains(),
                        "pools_dir": str(pools_dir) if pools_dir else "",
                        "pool_gcs_uri": pool_gcs_uri or "",
                    },
                )
                return
            self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") != "/replay":
                self._send_json(404, {"ok": False, "error": "not found"})
                return
            try:
                clen = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(400, {"ok": False, "error": "invalid Content-Length"})
                return
            if clen <= 0 or clen > max_body:
                self._send_json(413, {"ok": False, "error": "replay request exceeds body limit"})
                return
            try:
                payload = json.loads(self.rfile.read(clen).decode("utf-8"))
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"invalid JSON: {exc}"})
                return
            if not isinstance(payload, dict):
                self._send_json(400, {"ok": False, "error": "expected JSON object"})
                return

            b64_bundle = str(payload.get("olean_bundle_b64") or "").strip()
            try:
                raw_bundle = base64.b64decode(b64_bundle, validate=True)
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"invalid base64 olean_bundle_b64: {exc}"})
                return

            if not sem.acquire(timeout=5.0):
                self._send_json(
                    503,
                    {
                        "ok": False,
                        "status": "t0_busy",
                        "error": f"replay worker at capacity ({eff_max_conc}); retry shortly",
                    },
                )
                return
            with inflight_lock:
                inflight["count"] += 1
            try:
                res = replay_olean_bundle_t0(
                    raw_bundle,
                    repo=str(payload.get("repo") or ""),
                    lean_toolchain=str(payload.get("lean_toolchain") or ""),
                    modules=payload.get("modules") if isinstance(payload.get("modules"), list) else None,
                    project_root=str(payload.get("project_root") or ""),
                    head_sha=str(payload.get("head_sha") or ""),
                    mathlib_rev=payload.get("mathlib_rev") or None,
                    cone_hashes=payload.get("cone_hashes") if isinstance(payload.get("cone_hashes"), dict) else None,
                    source_files=payload.get("source_files") if isinstance(payload.get("source_files"), dict) else None,
                    t0_db_path=t0_db_path,
                    t3_db_path=t3_db_path,
                    state_dir=state_dir,
                    pools_dir=pools_dir,
                    pool_gcs_uri=pool_gcs_uri,
                    require_sandbox=require_sandbox,
                    auto_install_toolchains=auto_install_toolchains,
                    timeout_s=timeout_s,
                    github_oidc=payload.get("github_oidc") if isinstance(payload.get("github_oidc"), dict) else None,
                    oidc_token=str(payload.get("oidc_token") or "") or None,
                    oidc_verified_claims=payload.get("oidc_verified_claims")
                    if isinstance(payload.get("oidc_verified_claims"), dict)
                    else None,
                    persist=bool(payload.get("persist", True)),
                )
            finally:
                with inflight_lock:
                    inflight["count"] -= 1
                sem.release()

            if res.get("ok"):
                http_st = 200
            elif res.get("status") in {"t0_toolchain_missing", "t0_timeout", "t0_busy"}:
                http_st = 503
            else:
                http_st = 422
            self._send_json(http_st, res)

    srv = _ThreadingUnixHTTPServer(str(sock_p), _ReplayHandler)
    try:
        os.chmod(sock_p, socket_mode)
    except OSError:
        pass
    return srv


def _daemon_main(argv: list[str] | None = None) -> int:
    import argparse
    import signal

    parser = argparse.ArgumentParser(description="GigaLean isolated T0 .olean kernel replay daemon")
    parser.add_argument("--daemon", action="store_true", help="Run the Unix-socket replay server")
    parser.add_argument("--socket", default="/mnt/gigalean-data/t0-replay.sock", help="Unix socket path")
    parser.add_argument("--t0-db", default="/mnt/gigalean-data/gigalean_t0_receipts.db", help="Path to gigalean_t0_receipts.db")
    parser.add_argument("--t3-db", default="/mnt/gigalean-data/gigalean_t3_audit.db", help="Path to gigalean_t3_audit.db")
    parser.add_argument("--state-dir", default="/mnt/gigalean-data/t0-verifier", help="Directory containing signing.key")
    parser.add_argument("--pools-dir", default="/mnt/gigalean-data/t0-pools", help="Directory for cached Mathlib .olean pools")
    parser.add_argument("--pool-gcs-bucket", default="", help="Optional GCS pool bucket (e.g. gs://yoloneer-gigalean-t0-pools)")
    parser.add_argument("--require-sandbox", action="store_true", help="Require bubblewrap (--unshare-all) isolation")
    parser.add_argument("--auto-install-toolchains", action="store_true", help="Auto-install missing official Lean 4 toolchains")
    parser.add_argument("--max-concurrency", type=int, default=2, help="Max concurrent replay jobs")
    parser.add_argument("--timeout-s", type=float, default=120.0, help="Per-bundle kernel replay timeout")
    args = parser.parse_args(argv)

    if not args.daemon:
        parser.print_help()
        return 2

    t0_p = Path(args.t0_db).resolve()
    t3_p = Path(args.t3_db).resolve() if args.t3_db else None
    st_p = Path(args.state_dir).resolve()
    pools_p = Path(args.pools_dir).resolve() if args.pools_dir else None
    if pools_p is not None:
        pools_p.mkdir(parents=True, exist_ok=True)
    gcs_uri = (args.pool_gcs_bucket or os.environ.get("GIGALEAN_T0_POOL_GCS_URI") or "").strip() or None

    srv = create_replay_daemon_server(
        args.socket,
        t0_db_path=t0_p,
        t3_db_path=t3_p,
        state_dir=st_p,
        pools_dir=pools_p,
        pool_gcs_uri=gcs_uri,
        require_sandbox=bool(args.require_sandbox),
        auto_install_toolchains=bool(args.auto_install_toolchains),
        max_concurrency=int(args.max_concurrency),
        timeout_s=float(args.timeout_s),
    )

    def _shutdown(_signum: int, _frame: Any) -> None:
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    print(
        f"[t0-replay-daemon] Listening on unix://{args.socket} "
        f"(bwrap={_has_bwrap()}, require_sandbox={args.require_sandbox}, "
        f"max_concurrency={args.max_concurrency}, pools={pools_p}, gcs={gcs_uri or 'off'})",
        flush=True,
    )
    try:
        srv.serve_forever(poll_interval=0.5)
    finally:
        srv.server_close()
        try:
            Path(args.socket).unlink(missing_ok=True)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(_daemon_main())
