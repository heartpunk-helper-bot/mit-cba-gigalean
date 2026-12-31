"""Tests for statement-specification alignment, multi-toolchain T0 verification,
toolchain drift cascade retraction, and local-first bundle export in GigaLean.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gigalean.clm_bridge import (
    DEFAULT_LEAN_TOOLCHAIN,
    HOSTED_AUTHORITY_POLICY,
    VBMVerifiedStore,
)
from gigalean.spec_alignment import audit_statement_alignment
from gigalean.submissions import save_submission
from gigalean.t0_verifier import (
    discover_installed_toolchains,
    find_turbo_lean_binary,
    read_verifier_status,
    verify_submission_by_id,
)


async def _call_asgi(
    asgi_app,
    method: str,
    path: str,
    *,
    body: bytes = b"",
    query_string: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    sent = []
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg):
        sent.append(msg)

    hdrs = list(headers or [])
    if body and not any(k.lower() == b"content-type" for k, _ in hdrs):
        hdrs.append((b"content-type", b"application/json"))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "query_string": query_string,
        "headers": hdrs,
    }
    await asgi_app(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    out_headers = {
        k.decode("latin-1").lower(): v.decode("latin-1")
        for k, v in start.get("headers", [])
    }
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), out_headers, payload


# ---------------------------------------------------------------------------
# 1. Statement-Specification Alignment (Beyond Kernel Derivability & English Reader)
# ---------------------------------------------------------------------------


def test_spec_alignment_catches_formalization_traps_and_informal_drift() -> None:
    # 1) Nat truncated subtraction + unchecked division + unused binder
    tricky = "theorem bad_arith (a b c : Nat) : a - b + b / c = a := by omega\n"
    rep = audit_statement_alignment(tricky)
    codes = {f["code"] for f in rep["findings"]}
    assert "nat_truncated_subtraction" in codes
    assert "unchecked_division_by_zero" in codes
    assert "verification_scope" in rep
    assert "derivability" in rep["verification_scope"].lower()
    assert "informal theorem" in rep["verification_scope"].lower()
    assert rep["unchecked_boundaries"]

    # 2) Vacuous Nat hypothesis (n < 0)
    vac = "theorem vacuous_nat (n : Nat) (h : n < 0) : n = 42 := by omega\n"
    rep_vac = audit_statement_alignment(vac)
    assert rep_vac["alignment_status"] == "high_risk"
    assert "vacuous_hypothesis" in {f["code"] for f in rep_vac["findings"]}

    # 3) Trivial conclusion (`True`) + disconnected hypothesis + unused binder
    triv = "theorem triv_claim (n m : Nat) (h : n > 10) : True := trivial\n"
    rep_triv = audit_statement_alignment(triv)
    triv_codes = {f["code"] for f in rep_triv["findings"]}
    assert "trivial_conclusion" in triv_codes
    assert "unused_binder" in triv_codes

    # 4) Assumed axiom instead of proved theorem
    ax = "axiom fake_rh (n : Nat) : n = n\n"
    rep_ax = audit_statement_alignment(ax)
    assert "assumed_not_proved" in {f["code"] for f in rep_ax["findings"]}
    assert rep_ax["alignment_status"] == "high_risk"

    # 5) Informal-vs-formal alignment mismatch: informal mentions real/positive/unique,
    # formal uses Nat without positivity guard or ∃!
    formal = "theorem sq_nonneg (x : Nat) : 0 ≤ x * x := Nat.zero_le _\n"
    informal = "For every positive real number x, there exists a unique real y such that y^2 = x."
    rep_drift = audit_statement_alignment(formal, informal_statement=informal)
    checks = {c["check"]: c for c in rep_drift["informal_alignment"]["checks"]}
    assert checks["positivity_or_nonzero_guard"]["aligned"] is False
    assert checks["numeric_domain_alignment"]["aligned"] is False
    assert checks["uniqueness_quantifier"]["aligned"] is False
    assert rep_drift["informal_alignment"]["aligned"] is False
    assert rep_drift["informal_alignment"]["mismatch_count"] >= 3

    # 6) Clean aligned theorem passes cleanly
    clean = "theorem add_comm_nat (a b : Nat) : a + b = b + a := Nat.add_comm a b\n"
    rep_clean = audit_statement_alignment(
        clean, informal_statement="For all natural numbers a and b, a + b = b + a."
    )
    assert rep_clean["ok"] is True
    assert rep_clean["alignment_status"] == "aligned_no_flags"
    assert rep_clean["english_reading"]


@pytest.mark.skipif(not find_turbo_lean_binary(), reason="turbo-lean not installed")
def test_spec_alignment_with_live_turbo_lean_spec_card() -> None:
    src = "theorem add_assoc_t (a b c : Nat) : (a + b) + c = a + (b + c) := by omega\n"
    rep = audit_statement_alignment(src, run_turbo_lean=True)
    assert rep["ok"] is True
    assert rep["spec_card"] is not None
    assert rep["spec_card"].get("ok") is True or rep["spec_card"].get("cards")


# ---------------------------------------------------------------------------
# 2. VBM Registry: Legacy Schema Migration, Toolchain Drift Cascade & Local Export
# ---------------------------------------------------------------------------


def test_vbm_store_migrates_legacy_db_and_cascades_toolchain_drift(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_vbm.db"
    # Create an old-schema DB without lean_toolchain / lean_commit / spec_audit_json columns
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE blocks (
            block_id TEXT PRIMARY KEY,
            statement TEXT NOT NULL,
            lean_code TEXT NOT NULL,
            statement_hash TEXT NOT NULL,
            verification_tier TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            created_at TEXT NOT NULL,
            retracted_at TEXT,
            retraction_reason TEXT
        );
        CREATE TABLE block_deps (
            block_id TEXT NOT NULL,
            dep_repo TEXT NOT NULL,
            dep_path TEXT NOT NULL,
            pinned_sha TEXT NOT NULL,
            is_megatheorem INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE retraction_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            trigger_repo TEXT NOT NULL,
            old_sha TEXT NOT NULL,
            new_sha TEXT NOT NULL,
            affected_blocks_json TEXT NOT NULL,
            retracted_at TEXT NOT NULL
        );
        INSERT INTO blocks (block_id, statement, lean_code, statement_hash, verification_tier, status, created_at)
        VALUES ('b_legacy_436', 'Legacy block', 'theorem b_legacy_436 : True := trivial', 'legacyhash0000', 'T0_LEAN4', 'ACTIVE', '2026-01-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    store = VBMVerifiedStore(db_path)
    legacy = store.get_block("b_legacy_436")
    assert legacy is not None
    assert legacy["lean_toolchain"]  # migrated column populated

    # Register a v4.36.0 root block + downstream v4.37.1 dependent + unrelated v4.37.1 control
    store.register_block(
        "b_old_root",
        "Old 4.36 root lemma",
        "theorem b_old_root (a b : Nat) : a + b = b + a := Nat.add_comm a b",
        deps=[{"repo": "leanprover-community/mathlib4", "path": "Mathlib/Init.lean", "pinned_sha": "abc1234567"}],
        lean_toolchain="leanprover/lean4:v4.36.0",
    )
    store.register_block(
        "b_dep_on_old",
        "Child built on old root",
        "theorem b_dep_on_old (a b : Nat) : a + b = b + a := b_old_root a b",
        deps=[{"repo": "vbm", "path": "b_old_root", "pinned_sha": "local"}],
        lean_toolchain="leanprover/lean4:v4.37.1",
    )
    store.register_block(
        "b_control_437",
        "Independent 4.37.1 control",
        "theorem b_control_437 (n : Nat) : n + 0 = n := Nat.add_zero n",
        deps=[],
        lean_toolchain="leanprover/lean4:v4.37.1",
    )

    # Stats expose per-toolchain counts & hosted convenience authority policy
    st = store.stats()
    assert st["authority_policy"] == HOSTED_AUTHORITY_POLICY
    assert st["active_by_toolchain"]["leanprover/lean4:v4.36.0"] == 1
    assert st["active_by_toolchain"]["leanprover/lean4:v4.37.1"] >= 2

    # Audit toolchain drift against v4.37.1
    drift = store.audit_toolchain_drift("leanprover/lean4:v4.37.1")
    assert drift["drifted_count"] == 1
    assert drift["drifted_blocks"][0]["block_id"] == "b_old_root"
    assert drift["matching_active_blocks"] >= 2

    # Cascade-retract on toolchain change -> b_old_root AND b_dep_on_old retracted; control survives!
    ret = store.retract_on_toolchain_change("leanprover/lean4:v4.37.1")
    assert set(ret["retraction"]["retracted_blocks"]) == {"b_old_root", "b_dep_on_old"}
    assert ret["retraction"]["surviving_poisoned"] == 0
    assert store.get_block("b_old_root")["status"] == "RETRACTED"
    assert store.get_block("b_dep_on_old")["status"] == "RETRACTED"
    assert store.get_block("b_control_437")["status"] == "ACTIVE"

    # audit_upstream_changes also detects per-repo toolchain drift and target_lean_toolchain
    store.register_block(
        "b_repo_tc",
        "Depends on repo whose toolchain moved",
        "theorem b_repo_tc : True := trivial",
        deps=[{"repo": "org/repo", "path": "Main.lean", "pinned_sha": "same_sha_111"}],
        lean_toolchain="leanprover/lean4:v4.37.1",
    )
    up_audit = store.audit_upstream_changes(
        {
            "updated_repos": [
                {
                    "repo": "org/repo",
                    "curr_sha": "same_sha_111",
                    "prev_toolchain": "leanprover/lean4:v4.36.0",
                    "curr_toolchain": "leanprover/lean4:v4.37.1",
                }
            ]
        }
    )
    assert any(
        b["block_id"] == "b_repo_tc" and b.get("toolchain_changed") is True
        for b in up_audit["impacted_blocks"]
    )

    # Export local-first authoritative bundle
    bundle = store.export_local_bundle(target_toolchain="leanprover/lean4:v4.37.1")
    manifest = bundle["manifest"]
    assert manifest["authority_policy"]["hosted_registry_role"] == "convenience_cache"
    assert manifest["authority_policy"]["authoritative"] is False
    assert manifest["lean_toolchain"] == "leanprover/lean4:v4.37.1"
    assert "lean-toolchain" in bundle["files"]
    assert "lakefile.toml" in bundle["files"]
    assert "turbo-lean.toml" in bundle["files"]
    assert "recheck_local.sh" in bundle["files"]
    assert "vbm_manifest.json" in bundle["files"]
    for rel, expected_sha in manifest["file_sha256s"].items():
        assert hashlib.sha256(bundle["files"][rel].encode("utf-8")).hexdigest() == expected_sha
    assert len(bundle["bundle_sha256"]) == 64


# ---------------------------------------------------------------------------
# 3. Multi-Toolchain T0 Verifier Honoring & Fail-Closed on Unsupported Toolchain
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not find_turbo_lean_binary(), reason="turbo-lean not installed")
def test_t0_verifier_honors_requested_toolchain_and_fails_closed_when_unsupported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub_dir = tmp_path / "submissions" / "pending"
    state_dir = tmp_path / "t0-verifier"
    monkeypatch.setenv("GIGALEAN_SUBMISSIONS_DIR", str(sub_dir))
    monkeypatch.setenv("GIGALEAN_T0_STATE_DIR", str(state_dir))

    installed = discover_installed_toolchains()
    assert DEFAULT_LEAN_TOOLCHAIN in installed

    # 1) Unsupported toolchain fails closed with explicit local-recheck guidance
    ok_u, errs_u, rec_u = save_submission(
        tmp_path,
        {
            "kind": "proof_snippet",
            "title": "Future Lean 4.99.0 proof",
            "author": "Test Researcher",
            "lean_toolchain": "leanprover/lean4:v4.99.0",
            "lean_code": "theorem future_ok (n : Nat) : n + 0 = n := Nat.add_zero n\n",
        },
    )
    assert ok_u, errs_u
    assert rec_u["t0_verification"]["requested_toolchain"] == "leanprover/lean4:v4.99.0"
    upd_u = verify_submission_by_id(rec_u["submission_id"], sub_dir, state_dir, require_sandbox=False)
    assert upd_u is not None
    assert upd_u["verification_tier"] == "toolchain_unsupported"
    assert upd_u["t0_verification"]["toolchain_mismatch"] is True
    assert upd_u["t0_verification"]["requested_toolchain"] == "leanprover/lean4:v4.99.0"
    assert DEFAULT_LEAN_TOOLCHAIN in upd_u["t0_verification"]["supported_toolchains"]

    # 2) If Lean 4.36.0 is installed locally, verify a 4.36.0 submission directly on 4.36.0!
    if "leanprover/lean4:v4.36.0" in installed:
        ok_36, errs_36, rec_36 = save_submission(
            tmp_path,
            {
                "kind": "proof_snippet",
                "title": "Published study Lean 4.36.0 proof",
                "author": "Test Researcher",
                "lean_toolchain": "leanprover/lean4:v4.36.0",
                "lean_code": "theorem nat_zero_add_36 (n : Nat) : 0 + n = n := Nat.zero_add n\n",
            },
        )
        assert ok_36, errs_36
        upd_36 = verify_submission_by_id(rec_36["submission_id"], sub_dir, state_dir, require_sandbox=False)
        assert upd_36 is not None
        assert upd_36["verification_tier"] == "t0_kernel_verified", upd_36
        assert upd_36["t0_verification"]["toolchain"] == "leanprover/lean4:v4.36.0"
        assert upd_36["t0_verification"]["spec_alignment"]["alignment_status"] == "aligned_no_flags"

    st = read_verifier_status(state_dir)
    assert DEFAULT_LEAN_TOOLCHAIN in st["supported_toolchains"]
    assert "authority_note" in st


# ---------------------------------------------------------------------------
# 4. ASGI & MCP Integration for Spec Audit, Toolchain Audit & Bundle Export
# ---------------------------------------------------------------------------


def test_asgi_and_mcp_spec_audit_toolchain_audit_and_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gigalean.asgi_app import create_asgi_app
    from gigalean.mcp_server import GigaLeanMCPCore

    monkeypatch.setenv("GIGALEAN_VBM_DB", str(tmp_path / "vbm_api.db"))
    monkeypatch.delenv("GIGALEAN_API_KEY", raising=False)
    monkeypatch.delenv("GIGALEAN_API_KEYS", raising=False)

    app = create_asgi_app(REPO_ROOT)

    # POST /api/v1/spec-audit
    code, _, raw = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/spec-audit",
            body=json.dumps(
                {
                    "lean_code": "theorem t_sub (a b : Nat) : a - b + b = a := by omega",
                    "informal_statement": "For all integers a and b, (a - b) + b = a.",
                }
            ).encode("utf-8"),
        )
    )
    assert code == 200
    body = json.loads(raw)
    assert body["ok"] is False
    assert body["alignment_status"] == "high_risk"
    assert "nat_truncated_subtraction" in {f["code"] for f in body["findings"]}
    assert body["informal_alignment"]["aligned"] is False

    # POST /api/v1/translate with include_spec_audit=True
    code_tr, _, raw_tr = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/translate",
            body=json.dumps(
                {
                    "source": "theorem add_comm_tr (a b : Nat) : a + b = b + a := Nat.add_comm a b",
                    "include_spec_audit": True,
                }
            ).encode("utf-8"),
        )
    )
    assert code_tr == 200
    tr = json.loads(raw_tr)
    assert tr["spec_audit"]["alignment_status"] == "aligned_no_flags"

    # Register a v4.36.0 block via POST /api/v1/vbm/blocks
    code_reg, _, raw_reg = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/vbm/blocks",
            body=json.dumps(
                {
                    "block_id": "b_api_436",
                    "statement": "theorem b_api_436 (a b : Nat) : a + b = b + a",
                    "lean_code": "theorem b_api_436 (a b : Nat) : a + b = b + a := Nat.add_comm a b",
                    "lean_toolchain": "leanprover/lean4:v4.36.0",
                    "deps": [],
                }
            ).encode("utf-8"),
        )
    )
    assert code_reg == 201, raw_reg
    reg = json.loads(raw_reg)
    assert reg["lean_toolchain"] == "leanprover/lean4:v4.36.0"
    assert reg["authority_policy"]["hosted_registry_role"] == "convenience_cache"

    # GET /api/v1/vbm/export
    code_exp, _, raw_exp = asyncio.run(_call_asgi(app, "GET", "/api/v1/vbm/export"))
    assert code_exp == 200
    exp = json.loads(raw_exp)
    assert exp["ok"] is True
    assert exp["manifest"]["block_count"] == 1
    assert "lean-toolchain" in exp["files"]

    # GET /api/v1/vbm/audit-toolchain (read-only audit)
    code_aud, _, raw_aud = asyncio.run(
        _call_asgi(
            app,
            "GET",
            "/api/v1/vbm/audit-toolchain",
            query_string=b"target_toolchain=leanprover/lean4:v4.37.1",
        )
    )
    assert code_aud == 200
    aud = json.loads(raw_aud)
    assert aud["audit"]["drifted_count"] == 1

    # MCP server tool parity
    mcp = GigaLeanMCPCore(REPO_ROOT)
    tools_resp = mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert {
        "gigalean_spec_audit",
        "gigalean_vbm_export_bundle",
        "gigalean_vbm_audit_toolchain",
    }.issubset(tool_names)
    mcp_resp = mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "gigalean_spec_audit",
                "arguments": {"lean_code": "theorem vac_mcp (n : Nat) (h : n < 0) : False := by omega"},
            },
        }
    )
    assert mcp_resp["result"]["isError"] is False
    mcp_res = json.loads(mcp_resp["result"]["content"][0]["text"])
    assert mcp_res["alignment_status"] == "high_risk"
