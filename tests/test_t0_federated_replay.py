"""Tests for #3: Federated 'Elaborate Elsewhere, Kernel-Replay Here' `.olean` verification,
safe tar extraction, live Lean 4 kernel replay (`trustLevel := 0`, `loadExts := false`),
ASGI `POST /api/v1/t0/replay`, CLI `scripts/submit_t0_replay.py`, and fail-closed VBM write-back.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gigalean.asgi_app import create_asgi_app
from gigalean.ed25519 import sign_gigalean_receipt, verify_gigalean_receipt_signature
from gigalean.mcp_server import GigaLeanMCPCore
from gigalean.t0_corpus import init_t0_receipts_db, query_cone_receipt
from gigalean.t0_replay import (
    build_olean_replay_bundle,
    create_replay_daemon_server,
    extract_safe_olean_tar,
    forward_replay_over_unix_socket,
    query_replay_daemon_health,
    replay_olean_bundle_t0,
    verify_github_oidc_jwt,
    writeback_t0_receipt_for_vbm,
)
from gigalean.t0_verifier import _build_env, discover_installed_toolchains, ensure_signing_key
from gigalean.t3_audit import audit_repo_directory, init_t3_audit_db, upsert_repo_t3_audit


def _write(base: Path, rel: str, content: str) -> Path:
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def _make_tar_gz(entries: list[tuple[str, bytes | None, int | None, str | None]]) -> bytes:
    """Build custom tar.gz bytes for security testing: (name, data, tar_type, linkname)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data, ttype, linkname in entries:
            ti = tarfile.TarInfo(name=name)
            if ttype is not None:
                ti.type = ttype
            if linkname is not None:
                ti.linkname = linkname
            if data is not None:
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            else:
                tf.addfile(ti)
    return buf.getvalue()


async def _call_asgi(
    asgi_app: Any,
    method: str,
    path: str,
    *,
    query: str = "",
    body: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    sent: list[dict[str, Any]] = []
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        sent.append(msg)

    req_headers: list[tuple[bytes, bytes]] = [(b"content-type", b"application/json")]
    if headers:
        req_headers.extend(headers)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "query_string": query.encode("utf-8"),
        "headers": req_headers,
    }
    await asgi_app(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    hdrs = {k.decode("latin1").lower(): v.decode("latin1") for k, v in start["headers"]}
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), hdrs, payload


def test_extract_safe_olean_tar_fail_closed(tmp_path: Path) -> None:
    # 1. Valid archive succeeds
    ok_tar = _make_tar_gz(
        [
            ("lib/Demo/A.olean", b"olean-bytes", tarfile.REGTYPE, None),
            ("lean-toolchain", b"leanprover/lean4:v4.37.1\n", tarfile.REGTYPE, None),
            ("src/Demo/A.lean", b"theorem a : True := trivial\n", tarfile.REGTYPE, None),
        ]
    )
    out = extract_safe_olean_tar(ok_tar, tmp_path / "ok")
    assert len(out) == 3

    # 2. Path traversal rejected
    trav = _make_tar_gz([("../escape.olean", b"x", tarfile.REGTYPE, None)])
    with pytest.raises(ValueError, match="traversal"):
        extract_safe_olean_tar(trav, tmp_path / "trav")

    # 3. Absolute path rejected
    abs_t = _make_tar_gz([("/etc/passwd.olean", b"x", tarfile.REGTYPE, None)])
    with pytest.raises(ValueError, match="absolute"):
        extract_safe_olean_tar(abs_t, tmp_path / "abs")

    # 4. Symlink rejected
    sym_t = _make_tar_gz([("lib/link.olean", None, tarfile.SYMTYPE, "/etc/passwd")])
    with pytest.raises(ValueError, match="non-regular"):
        extract_safe_olean_tar(sym_t, tmp_path / "sym")

    # 5. Disallowed executable/script file rejected
    bad_ext = _make_tar_gz([("lib/pwn.sh", b"#!/bin/sh\nid\n", tarfile.REGTYPE, None)])
    with pytest.raises(ValueError, match="disallowed file type"):
        extract_safe_olean_tar(bad_ext, tmp_path / "bad_ext")

    # 6. Zip-bomb decompressed cap enforced
    big_tar = _make_tar_gz([("lib/Huge.olean", b"\x00" * 4096, tarfile.REGTYPE, None)])
    with pytest.raises(ValueError, match="decompressed"):
        extract_safe_olean_tar(big_tar, tmp_path / "bomb", max_total_bytes=1024)


def test_live_lean4_federated_olean_replay_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed = discover_installed_toolchains()
    if not installed:
        pytest.skip("No elan Lean 4 toolchains installed locally")
    tc = installed[-1]

    # Build a real Lean 4 Lake project with 3 modules: Clean, BadAxiom, BadUnsafe
    proj = tmp_path / "replay_proj"
    _write(proj, "lean-toolchain", f"{tc}\n")
    _write(proj, "lakefile.toml", 'name = "replaydemo"\n[[lean_lib]]\nname = "Demo"\n')
    clean_src = "namespace Demo\ntheorem clean_add (n : Nat) : n + 0 = n := Nat.add_zero n\nend Demo\n"
    bad_ax_src = "namespace Demo\naxiom bogus_ax : False\ntheorem bad_from_ax : False := bogus_ax\nend Demo\n"
    bad_unsafe_src = "namespace Demo\nunsafe def bad_unsafe_fn : Nat := 42\nend Demo\n"
    _write(proj, "Demo/Clean.lean", clean_src)
    _write(proj, "Demo/BadAxiom.lean", bad_ax_src)
    _write(proj, "Demo/BadUnsafe.lean", bad_unsafe_src)

    build_proc = subprocess.run(
        ["lake", "build", "Demo.Clean", "Demo.BadAxiom", "Demo.BadUnsafe"],
        cwd=str(proj),
        env=_build_env(),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert build_proc.returncode == 0, f"lake build failed:\n{build_proc.stdout}\n{build_proc.stderr}"

    bundle_bytes = build_olean_replay_bundle(proj, include_sources=True)
    assert len(bundle_bytes) > 100

    # Set up T3 & T0 DBs + signing state dir
    t3_db = tmp_path / "t3.db"
    t0_db = tmp_path / "t0.db"
    state_dir = tmp_path / "state"
    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)
    rep = audit_repo_directory(proj, full_name="demo/replay", head_sha="a" * 40)
    upsert_repo_t3_audit(t3_db, rep)
    clean_cone = next(f["cone_sha256"] for f in rep["files"] if f["path"] == "Demo/Clean.lean")

    # A. Clean module passes zero-trust kernel replay with source-header + OIDC checks + valid Ed25519 receipt
    res_ok = replay_olean_bundle_t0(
        bundle_bytes,
        repo="demo/replay",
        lean_toolchain=tc,
        modules=["Demo.Clean"],
        head_sha="a" * 40,
        t0_db_path=t0_db,
        t3_db_path=t3_db,
        state_dir=state_dir,
        github_oidc={"repository": "demo/replay", "sha": "a" * 40, "run_id": "12345"},
    )
    assert res_ok["ok"] is True, res_ok
    assert res_ok["verification_mode"] == "t0_replayed"
    assert res_ok["lane"] == "federated_replay"
    assert res_ok["source_header_checked"] is True
    assert res_ok["oidc_attested"] is True
    assert res_ok["verified_count"] == 1
    assert res_ok["verified_modules"][0]["cone_sha256"] == clean_cone
    sig_ok, sig_err = verify_gigalean_receipt_signature(res_ok["receipt"])
    assert sig_ok, sig_err

    # Receipt persisted cleanly in t0_receipts.db
    stored = query_cone_receipt(t0_db, clean_cone)
    assert stored is not None
    assert stored["verified"] is True
    assert stored["lane"] == "federated_replay"
    assert stored["kernel_engine"] == "lean4-kernel-replay-bwrap"

    # B. Bogus axiom rejected fail-closed
    res_ax = replay_olean_bundle_t0(
        bundle_bytes,
        repo="demo/replay",
        lean_toolchain=tc,
        modules=["Demo.BadAxiom"],
        t0_db_path=t0_db,
        t3_db_path=t3_db,
        state_dir=state_dir,
    )
    assert res_ax["ok"] is False
    assert res_ax["status"] == "t0_rejected"
    assert "bogus_ax" in res_ax["error"]

    # C. Unsafe declaration rejected fail-closed
    res_un = replay_olean_bundle_t0(
        bundle_bytes,
        repo="demo/replay",
        lean_toolchain=tc,
        modules=["Demo.BadUnsafe"],
        t0_db_path=t0_db,
        t3_db_path=t3_db,
        state_dir=state_dir,
    )
    assert res_un["ok"] is False
    assert res_un["status"] == "t0_rejected"
    assert "unsafe" in res_un["error"].lower()

    # D. Stub source-header spoofing rejected fail-closed
    bundle_no_src = build_olean_replay_bundle(proj, modules=["Demo.Clean"], include_sources=False)
    res_spoof = replay_olean_bundle_t0(
        bundle_no_src,
        repo="demo/replay",
        lean_toolchain=tc,
        modules=["Demo.Clean"],
        source_files={"Demo/Clean.lean": "namespace Demo\ntheorem fake_riemann : False := by sorry\nend Demo\n"},
        t0_db_path=t0_db,
        state_dir=state_dir,
    )
    assert res_spoof["ok"] is False
    assert res_spoof["status"] == "t0_rejected"
    assert "missing from replayed .olean" in res_spoof["error"]

    # E. Mixed bundle certifies Clean and rejects BadAxiom without leaking BadAxiom
    res_mix = replay_olean_bundle_t0(
        bundle_bytes,
        repo="demo/replay",
        lean_toolchain=tc,
        modules=["Demo.Clean", "Demo.BadAxiom"],
        t0_db_path=t0_db,
        t3_db_path=t3_db,
        state_dir=state_dir,
    )
    assert res_mix["ok"] is True
    assert res_mix["verified_count"] == 1
    assert res_mix["rejected_count"] == 1
    assert res_mix["rejected_modules"][0]["module"] == "Demo.BadAxiom"

    # F. ASGI POST /api/v1/t0/replay auth (missing & wrong keys rejected even when GIGALEAN_WRITE_API_KEYS is unset!)
    mock_root = tmp_path / "mock_api"
    _write(mock_root, "api/summary.json", json.dumps({"lean4_total_files": 1, "repository_count": 1}))
    _write(mock_root, "api/domains.json", json.dumps({"domains": []}))
    _write(mock_root, "api/repos.json", json.dumps({"repositories": []}))
    _write(mock_root, "index/manifest.json", json.dumps({"repositories": []}))
    _write(mock_root, "index/domains.json", json.dumps({"domains": []}))

    t0_api_db = tmp_path / "t0_api.db"
    init_t0_receipts_db(t0_api_db)
    monkeypatch.setenv("GIGALEAN_T3_DB", str(t3_db))
    monkeypatch.setenv("GIGALEAN_T0_RECEIPTS_DB", str(t0_api_db))
    monkeypatch.setenv("GIGALEAN_T0_STATE_DIR", str(state_dir))
    monkeypatch.setenv("GIGALEAN_T0_WORKER_KEYS", "replay-worker-secret")
    monkeypatch.delenv("GIGALEAN_WRITE_API_KEYS", raising=False)
    monkeypatch.delenv("GIGALEAN_API_KEYS", raising=False)
    monkeypatch.setenv("GIGALEAN_RATE_LIMIT_ENABLED", "0")

    app = create_asgi_app(mock_root)
    payload_bytes = json.dumps(
        {
            "repo": "demo/replay",
            "lean_toolchain": tc,
            "modules": ["Demo.Clean"],
            "head_sha": "a" * 40,
            "olean_bundle_b64": base64.b64encode(bundle_bytes).decode("ascii"),
        }
    ).encode("utf-8")

    st_no_key, _, _ = asyncio.run(_call_asgi(app, "POST", "/api/v1/t0/replay", body=payload_bytes))
    assert st_no_key == 401

    st_bad_key, _, _ = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/t0/replay",
            body=payload_bytes,
            headers=[(b"x-gigalean-key", b"wrong-key")],
        )
    )
    assert st_bad_key == 401

    st_ok, _, body_ok = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/t0/replay",
            body=payload_bytes,
            headers=[(b"x-gigalean-key", b"replay-worker-secret")],
        )
    )
    assert st_ok == 200, body_ok.decode("utf-8", errors="replace")
    api_res = json.loads(body_ok)
    assert api_res["ok"] is True
    assert api_res["verified_count"] == 1

    # Queryable via GET /api/v1/t0/receipt
    st_r, _, body_r = asyncio.run(_call_asgi(app, "GET", "/api/v1/t0/receipt", query=f"cone={clean_cone}"))
    assert st_r == 200
    assert json.loads(body_r)["verified"] is True

    # G. CLI submit_t0_replay.py --dry-run succeeds
    cli_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "submit_t0_replay.py"),
            "--project-dir",
            str(proj),
            "--repo",
            "demo/replay",
            "--modules",
            "Demo.Clean",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert cli_proc.returncode == 0, cli_proc.stderr
    cli_doc = json.loads(cli_proc.stdout)
    assert cli_doc["dry_run"] is True
    assert cli_doc["modules"] == ["Demo.Clean"]
    assert cli_doc["bundle_bytes"] > 100


def test_vbm_register_and_mcp_opt_in_t0_writeback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t3_db = tmp_path / "t3.db"
    t0_db = tmp_path / "t0.db"
    state_dir = tmp_path / "state"
    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)

    seed_hex, _ = ensure_signing_key(state_dir)
    valid_cone = "f" * 64
    raw_rcpt = {
        "schema_version": "gigalean-t0-v1",
        "kernel_engine": "lean4-kernel-replay-bwrap",
        "lean_toolchain": "leanprover/lean4:v4.37.1",
        "forbidden_constructs_found": 0,
        "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"],
        "per_file_interfaces": {"Demo/Vbm.lean": "sha256:" + "1" * 64},
    }
    valid_signed = sign_gigalean_receipt(raw_rcpt, seed_hex)
    tampered = dict(valid_signed)
    tampered["ed25519_signature"] = "0" * 128

    # 1. Direct writeback rejects tampered signature fail-closed
    bad_wb = writeback_t0_receipt_for_vbm(
        t0_db_path=t0_db,
        cone_sha256=valid_cone,
        repo="demo/vbm",
        path="Demo/Vbm.lean",
        lean_toolchain="leanprover/lean4:v4.37.1",
        t0_receipt=tampered,
    )
    assert bad_wb["ok"] is False
    assert query_cone_receipt(t0_db, valid_cone) is None

    # 2. ASGI POST /api/v1/vbm/register with tampered receipt + require_t0_writeback -> 422 fail-closed
    mock_root = tmp_path / "mock_vbm"
    _write(mock_root, "api/summary.json", json.dumps({"lean4_total_files": 1, "repository_count": 1}))
    _write(mock_root, "api/domains.json", json.dumps({"domains": []}))
    _write(mock_root, "api/repos.json", json.dumps({"repositories": []}))
    _write(mock_root, "index/manifest.json", json.dumps({"repositories": []}))
    _write(mock_root, "index/domains.json", json.dumps({"domains": []}))

    monkeypatch.setenv("GIGALEAN_T3_DB", str(t3_db))
    monkeypatch.setenv("GIGALEAN_T0_RECEIPTS_DB", str(t0_db))
    monkeypatch.setenv("GIGALEAN_T0_STATE_DIR", str(state_dir))
    monkeypatch.delenv("GIGALEAN_WRITE_API_KEYS", raising=False)
    monkeypatch.setenv("GIGALEAN_RATE_LIMIT_ENABLED", "0")

    app = create_asgi_app(mock_root)
    base_vbm = {
        "statement_title": "Natural number right zero identity",
        "lean_statement": "theorem nat_add_zero_vbm (n : Nat) : n + 0 = n := Nat.add_zero n",
        "lean_toolchain": "leanprover/lean4:v4.37.1",
        "dependencies": [{"repo": "demo/vbm", "path": "Demo/Vbm.lean", "pinned_sha": "a" * 40}],
        "cone_sha256": valid_cone,
    }

    st_tamper, _, body_tamper = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/vbm/register",
            body=json.dumps({**base_vbm, "t0_receipt": tampered, "require_t0_writeback": True}).encode(),
        )
    )
    assert st_tamper == 422
    assert json.loads(body_tamper)["t0_writeback"]["ok"] is False
    assert query_cone_receipt(t0_db, valid_cone) is None

    # 3. ASGI POST /api/v1/vbm/register with validly signed receipt -> 201 + writes to t0_receipts.db
    st_good, _, body_good = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/vbm/register",
            body=json.dumps({**base_vbm, "t0_receipt": valid_signed}).encode(),
        )
    )
    assert st_good == 201
    good_doc = json.loads(body_good)
    assert good_doc["t0_writeback"]["ok"] is True
    assert good_doc["t0_writeback"]["t0_receipt_url"] == f"/api/v1/t0/receipt?cone={valid_cone}"
    stored = query_cone_receipt(t0_db, valid_cone)
    assert stored is not None and stored["verified"] is True and stored["lane"] == "vbm_writeback"

    # 4. MCP gigalean_vbm_register also supports opt-in signed T0 write-back
    cone_mcp = "e" * 64
    core = GigaLeanMCPCore(mock_root)
    mcp_res = core.call_tool(
        "gigalean_vbm_register",
        {
            "statement_title": "MCP zero right identity",
            "lean_statement": "theorem mcp_add_zero (n : Nat) : n + 0 = n := Nat.add_zero n",
            "domain": "algebra",
            "lean_toolchain": "leanprover/lean4:v4.37.1",
            "dependencies": [{"repo": "demo/vbm", "path": "Demo/Vbm.lean", "pinned_sha": "a" * 40}],
            "cone_sha256": cone_mcp,
            "t0_receipt": valid_signed,
        },
    )
    assert mcp_res["t0_writeback"]["ok"] is True
    stored_mcp = query_cone_receipt(t0_db, cone_mcp)
    assert stored_mcp is not None and stored_mcp["verified"] is True and stored_mcp["lane"] == "vbm_writeback"

    # 5. Fail-closed untrusted Ed25519 key rejection: validly signed by a random third-party key -> 422
    rogue_dir = tmp_path / "rogue_state"
    rogue_seed, _ = ensure_signing_key(rogue_dir)
    rogue_signed = sign_gigalean_receipt(raw_rcpt, rogue_seed)
    rogue_cone = "d" * 64
    st_rogue, _, body_rogue = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/vbm/register",
            body=json.dumps({**base_vbm, "cone_sha256": rogue_cone, "t0_receipt": rogue_signed, "require_t0_writeback": True}).encode(),
        )
    )
    assert st_rogue == 422, body_rogue.decode("utf-8", errors="replace")
    assert json.loads(body_rogue)["t0_writeback"]["ok"] is False
    assert query_cone_receipt(t0_db, rogue_cone) is None


def _generate_test_rsa_keypair(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    """Generate a real 2048-bit RSA keypair via `openssl` and export its public JWK (zero Python deps)."""
    priv_pem = tmp_path / "oidc_test_priv.pem"
    subprocess.run(
        ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(priv_pem)],
        check=True,
        capture_output=True,
    )
    mod_out = subprocess.check_output(
        ["openssl", "rsa", "-in", str(priv_pem), "-modulus", "-noout"],
        text=True,
    ).strip()
    assert mod_out.startswith("Modulus="), mod_out
    mod_bytes = bytes.fromhex(mod_out.split("=", 1)[1].strip()).lstrip(b"\x00")
    exp_val = 65537
    exp_bytes = exp_val.to_bytes((exp_val.bit_length() + 7) // 8, "big")
    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": "test-gh-oidc-key-1",
        "n": base64.urlsafe_b64encode(mod_bytes).rstrip(b"=").decode("ascii"),
        "e": base64.urlsafe_b64encode(exp_bytes).rstrip(b"=").decode("ascii"),
    }
    return priv_pem, jwk


def _sign_test_rs256_jwt(priv_pem: Path, header: dict[str, Any], payload: dict[str, Any]) -> str:
    def _b64u(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    h_b64 = _b64u(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64u(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = subprocess.check_output(
        ["openssl", "dgst", "-sha256", "-sign", str(priv_pem)],
        input=signing_input,
    )
    return f"{h_b64}.{p_b64}.{_b64u(sig)}"


def test_github_oidc_rs256_verification_and_keyless_replay_and_daemon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil
    import threading
    import time

    if not shutil.which("openssl"):
        pytest.skip("openssl CLI not available for RSA test key generation")

    priv_pem, jwk = _generate_test_rsa_keypair(tmp_path)
    now_ts = int(time.time())
    hdr = {"alg": "RS256", "typ": "JWT", "kid": "test-gh-oidc-key-1"}
    good_claims = {
        "iss": "https://token.actions.githubusercontent.com",
        "aud": "https://api.gigalean.org",
        "sub": "repo:demo/oidc-repo:ref:refs/heads/main",
        "repository": "demo/oidc-repo",
        "repository_owner": "demo",
        "sha": "b" * 40,
        "ref": "refs/heads/main",
        "run_id": "999001",
        "iat": now_ts - 10,
        "nbf": now_ts - 10,
        "exp": now_ts + 300,
    }
    good_jwt = _sign_test_rs256_jwt(priv_pem, hdr, good_claims)

    # 1. Valid JWT passes strict RS256 + issuer + aud + repo + sha checks
    ok, claims, err = verify_github_oidc_jwt(
        good_jwt,
        expected_repo="demo/oidc-repo",
        expected_sha="b" * 40,
        jwks_keys=[jwk],
    )
    assert ok is True, err
    assert claims["repository"] == "demo/oidc-repo"
    assert claims["sha"] == "b" * 40

    # 2. Tampered signature rejected
    tampered_jwt = good_jwt[:-4] + ("AAAA" if not good_jwt.endswith("AAAA") else "BBBB")
    ok_t, _, err_t = verify_github_oidc_jwt(tampered_jwt, expected_repo="demo/oidc-repo", jwks_keys=[jwk])
    assert ok_t is False and "signature" in err_t.lower()

    # 3. Repo spoofing rejected fail-closed
    ok_r, _, err_r = verify_github_oidc_jwt(good_jwt, expected_repo="victim/other-repo", jwks_keys=[jwk])
    assert ok_r is False and "repository" in err_r.lower()

    # 4. SHA mismatch rejected fail-closed
    ok_s, _, err_s = verify_github_oidc_jwt(
        good_jwt, expected_repo="demo/oidc-repo", expected_sha="c" * 40, jwks_keys=[jwk]
    )
    assert ok_s is False and "sha" in err_s.lower()

    # 5. Wrong audience rejected
    bad_aud_jwt = _sign_test_rs256_jwt(priv_pem, hdr, {**good_claims, "aud": "https://evil.example"})
    ok_a, _, err_a = verify_github_oidc_jwt(bad_aud_jwt, expected_repo="demo/oidc-repo", jwks_keys=[jwk])
    assert ok_a is False and "audience" in err_a.lower()

    # 6. Expired JWT rejected
    exp_jwt = _sign_test_rs256_jwt(priv_pem, hdr, {**good_claims, "exp": now_ts - 120})
    ok_e, _, err_e = verify_github_oidc_jwt(exp_jwt, expected_repo="demo/oidc-repo", jwks_keys=[jwk])
    assert ok_e is False and "expired" in err_e.lower()

    # 7. Allowed orgs filter enforced
    ok_o, _, err_o = verify_github_oidc_jwt(
        good_jwt, expected_repo="demo/oidc-repo", allowed_orgs={"mit-cba"}, jwks_keys=[jwk]
    )
    assert ok_o is False and "allowed orgs" in err_o.lower()

    # 8. End-to-end keyless OIDC POST /api/v1/t0/replay -> isolated Unix-socket replay daemon
    installed = discover_installed_toolchains()
    if not installed:
        return
    tc = installed[-1]
    proj = tmp_path / "oidc_proj"
    _write(proj, "lean-toolchain", f"{tc}\n")
    _write(proj, "lakefile.toml", 'name = "oidcdemo"\n[[lean_lib]]\nname = "OidcMod"\n')
    _write(proj, "OidcMod/Main.lean", "theorem oidc_ok : 1 + 1 = 2 := rfl\n")
    build_proc = subprocess.run(
        ["lake", "build", "OidcMod.Main"],
        cwd=str(proj),
        env=_build_env(),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert build_proc.returncode == 0, build_proc.stderr
    bundle_bytes = build_olean_replay_bundle(proj, include_sources=True)

    t3_db = tmp_path / "t3_oidc.db"
    t0_db = tmp_path / "t0_oidc.db"
    state_dir = tmp_path / "state_oidc"
    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)

    import os as _os
    sock_path = Path(f"/tmp/gl_t0_replay_{_os.getpid()}_{now_ts}.sock")
    srv = create_replay_daemon_server(
        sock_path,
        t0_db_path=t0_db,
        t3_db_path=t3_db,
        state_dir=state_dir,
        require_sandbox=False,
        max_concurrency=2,
    )
    srv_thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    srv_thread.start()
    try:
        hst, hdoc = query_replay_daemon_health(sock_path)
        assert hst == 200 and hdoc["ok"] is True and hdoc["max_concurrency"] == 2

        mock_root = tmp_path / "mock_oidc_api"
        _write(mock_root, "api/summary.json", json.dumps({"lean4_total_files": 1, "repository_count": 1}))
        _write(mock_root, "api/domains.json", json.dumps({"domains": []}))
        _write(mock_root, "api/repos.json", json.dumps({"repositories": []}))
        _write(mock_root, "index/manifest.json", json.dumps({"repositories": []}))
        _write(mock_root, "index/domains.json", json.dumps({"domains": []}))

        monkeypatch.setenv("GIGALEAN_T3_DB", str(t3_db))
        monkeypatch.setenv("GIGALEAN_T0_RECEIPTS_DB", str(t0_db))
        monkeypatch.setenv("GIGALEAN_T0_STATE_DIR", str(state_dir))
        monkeypatch.setenv("GIGALEAN_T0_WORKER_KEYS", "worker-secret-only")
        monkeypatch.setenv("GIGALEAN_T0_REPLAY_ALLOW_OIDC", "1")
        monkeypatch.setenv("GIGALEAN_T0_REPLAY_SOCKET", str(sock_path))
        monkeypatch.setenv("GIGALEAN_RATE_LIMIT_ENABLED", "0")
        monkeypatch.setattr("gigalean.t0_replay._fetch_github_oidc_jwks", lambda *a, **kw: [jwk])

        app = create_asgi_app(mock_root)

        # Spoofed repo with valid JWT -> 401
        bad_payload = json.dumps(
            {
                "repo": "victim/spoofed",
                "head_sha": "b" * 40,
                "lean_toolchain": tc,
                "modules": ["OidcMod.Main"],
                "olean_bundle_b64": base64.b64encode(bundle_bytes).decode("ascii"),
                "oidc_token": good_jwt,
            }
        ).encode("utf-8")
        st_spoof, _, _ = asyncio.run(_call_asgi(app, "POST", "/api/v1/t0/replay", body=bad_payload))
        assert st_spoof == 401

        # Keyless matching GitHub OIDC JWT -> 200 via Unix-socket daemon!
        ok_payload = json.dumps(
            {
                "repo": "demo/oidc-repo",
                "head_sha": "b" * 40,
                "lean_toolchain": tc,
                "modules": ["OidcMod.Main"],
                "olean_bundle_b64": base64.b64encode(bundle_bytes).decode("ascii"),
                "oidc_token": good_jwt,
            }
        ).encode("utf-8")
        st_ok, _, body_ok = asyncio.run(_call_asgi(app, "POST", "/api/v1/t0/replay", body=ok_payload))
        assert st_ok == 200, body_ok.decode("utf-8", errors="replace")
        doc = json.loads(body_ok)
        assert doc["ok"] is True
        assert doc["verification_mode"] == "t0_replayed"
        assert doc["oidc_jwt_verified"] is True
        assert doc["oidc_attested"] is True
        assert doc["verified_count"] == 1
        assert doc["receipt"]["oidc_jwt_verified"] is True
    finally:
        srv.shutdown()
        srv.server_close()
        sock_path.unlink(missing_ok=True)
