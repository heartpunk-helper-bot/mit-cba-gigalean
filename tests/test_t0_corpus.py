"""Tests for Milestone 2: content-addressed T0 receipts, cross-repo cone coverage,
Mathlib base-pool hardlink seeding & LRU pruning, ASGI T0 routes, and live turbo-lean verification.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gigalean.t0_corpus import (
    init_t0_receipts_db,
    list_base_pools,
    make_pool_key,
    query_cone_receipt,
    query_file_t0,
    query_t0_coverage,
    record_cone_receipts,
    select_unverified_t0_work_queue,
    upsert_base_pool,
    validate_receipt_soundness,
    verify_lake_project_t0,
)
from gigalean.t0_pools import find_ready_pool_dir, pool_dir_for_key, prune_pools, seed_workspace_from_pool
from gigalean.t0_verifier import discover_installed_toolchains, find_turbo_lean_binary
from gigalean.t3_audit import audit_repo_directory, init_t3_audit_db, upsert_repo_t3_audit


def _write(base: Path, rel: str, content: str) -> Path:
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def _fake_receipt(
    file_rel: str = "Shared/Top.lean",
    *,
    forbidden: int = 0,
    pubkey: str = "a" * 64,
    sig: str = "b" * 128,
    blake3: str = "c" * 64,
) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "mode": "untrusted",
        "kernel_engine": "standard",
        "lean_toolchain": "leanprover/lean4:v4.37.1",
        "interface_hash": "d" * 64,
        "files_audited": 1,
        "forbidden_constructs_found": forbidden,
        "per_file_interfaces": {file_rel: "e" * 64},
        "receipt_blake3": blake3,
        "signature_alg": "ed25519-v1",
        "ed25519_pubkey": pubkey,
        "ed25519_signature": sig,
    }


def test_receipt_soundness_gate_fail_closed() -> None:
    good = _fake_receipt("Lib/Good.lean")
    ok, errs = validate_receipt_soundness(
        good,
        allowed_axioms=["propext", "Classical.choice", "Quot.sound"],
        expected_file_rel="Lib/Good.lean",
        trusted_pubkeys={"a" * 64},
    )
    assert ok, errs

    # Reject non-standard axiom / sorryAx
    ok_ax, errs_ax = validate_receipt_soundness(good, allowed_axioms=["propext", "sorryAx"])
    assert not ok_ax
    assert any("non-standard axioms" in e for e in errs_ax)

    # Reject forbidden constructs
    ok_fb, errs_fb = validate_receipt_soundness(_fake_receipt("Lib/Good.lean", forbidden=1))
    assert not ok_fb
    assert any("forbidden_constructs_found" in e for e in errs_fb)

    # Reject file absent from per_file_interfaces
    ok_f, errs_f = validate_receipt_soundness(good, expected_file_rel="Lib/Other.lean")
    assert not ok_f
    assert any("per_file_interfaces" in e for e in errs_f)

    # Reject untrusted pubkey
    ok_pk, errs_pk = validate_receipt_soundness(good, trusted_pubkeys={"f" * 64})
    assert not ok_pk
    assert any("trusted worker pubkey" in e for e in errs_pk)

    # Reject missing signature
    ok_sig, _ = validate_receipt_soundness(_fake_receipt("Lib/Good.lean", sig="short"))
    assert not ok_sig


def test_cross_repo_cone_dedup_coverage_and_monotonic_preservation(tmp_path: Path) -> None:
    # Repo A has 2 clean files; Repo B has the exact same 2 files PLUS 1 extra clean file
    dir_a = tmp_path / "repoA"
    _write(dir_a, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(dir_a, "lakefile.toml", 'name = "shared"\n[[lean_lib]]\nname = "Shared"\n')
    _write(dir_a, "Shared/Base.lean", "theorem base_id (n : Nat) : n = n := rfl\n")
    _write(dir_a, "Shared/Top.lean", "import Shared.Base\ntheorem top_id (n : Nat) : n = n := base_id n\n")

    dir_b = tmp_path / "repoB"
    _write(dir_b, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(dir_b, "lakefile.toml", 'name = "shared"\n[[lean_lib]]\nname = "Shared"\n')
    _write(dir_b, "Shared/Base.lean", "theorem base_id (n : Nat) : n = n := rfl\n")
    _write(dir_b, "Shared/Top.lean", "import Shared.Base\ntheorem top_id (n : Nat) : n = n := base_id n\n")
    _write(dir_b, "Shared/Extra.lean", "import Shared.Top\ntheorem extra_id : 1 + 1 = 2 := rfl\n")

    rep_a = audit_repo_directory(dir_a, full_name="org/repoA", head_sha="1" * 40)
    rep_b = audit_repo_directory(dir_b, full_name="org/repoB", head_sha="2" * 40)

    t3_db = tmp_path / "t3.db"
    t0_db = tmp_path / "t0.db"
    init_t3_audit_db(t3_db)
    upsert_repo_t3_audit(t3_db, rep_a)
    upsert_repo_t3_audit(t3_db, rep_b)
    init_t0_receipts_db(t0_db)

    # Verify ONLY repoA's 2 cones
    rows_a = [
        {
            "cone_sha256": f["cone_sha256"],
            "source_sha256": f["source_sha256"],
            "lean_toolchain": "leanprover/lean4:v4.37.1",
            "status": "t0_verified",
            "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"],
            "receipt_blake3": "c" * 64,
            "ed25519_pubkey": "a" * 64,
            "ed25519_signature": "b" * 128,
            "receipt_verified": True,
            "receipt": _fake_receipt(f["path"]),
            "source_repo": "org/repoA",
            "source_path": f["path"],
            "source_head_sha": "1" * 40,
        }
        for f in rep_a["files"]
    ]
    st_ins = record_cone_receipts(t0_db, rows_a)
    assert st_ins == {"inserted": 2, "updated": 0, "preserved_verified": 0}

    # Coverage join: 2 unique verified cones automatically certify 4 of 5 eligible files (80%, 2.0x dedup!)
    cov = query_t0_coverage(t3_db, t0_db)
    assert cov["t0_verified_unique_cones"] == 2
    assert cov["t0_verified_files"] == 4
    assert cov["t0_eligible_files"] == 5
    assert cov["t0_verified_pct_of_eligible"] == 80.0
    assert cov["dedup_amplification_ratio"] == 2.0
    assert cov["t0_verified_repos"] == 2

    # RepoB's Shared/Top.lean inherits T0 status via cone_sha256 dedup!
    fb = query_file_t0(t3_db, t0_db, "org/repoB", "Shared/Top.lean")
    assert fb is not None
    assert fb["t0_verified"] is True
    assert fb["t0_inherited_via_cone_dedup"] is True
    assert fb["t0_receipt"]["provenance"]["repo"] == "org/repoA"

    # Unverified queue completely skips repoA and only schedules repoB (1 remaining unverified file)
    queue = select_unverified_t0_work_queue(t3_db, t0_db)
    assert len(queue) == 1
    assert queue[0]["repo"] == "org/repoB"
    assert queue[0]["unverified_files"] == 1

    # Monotonic preservation: later timeout MUST NOT overwrite an existing t0_verified cone
    st_downgrade = record_cone_receipts(
        t0_db,
        [
            {
                "cone_sha256": rep_a["files"][0]["cone_sha256"],
                "source_sha256": rep_a["files"][0]["source_sha256"],
                "lean_toolchain": "leanprover/lean4:v4.37.1",
                "status": "t0_timeout",
            }
        ],
    )
    assert st_downgrade["preserved_verified"] == 1
    rcpt_after = query_cone_receipt(t0_db, rep_a["files"][0]["cone_sha256"])
    assert rcpt_after is not None and rcpt_after["status"] == "t0_verified"


def test_pool_hardlink_seeding_and_lru_pruning(tmp_path: Path) -> None:
    pools_dir = tmp_path / "pools"
    t0_db = tmp_path / "t0.db"
    init_t0_receipts_db(t0_db)

    pk_old = make_pool_key("leanprover/lean4:v4.20.0", "1111aaaa2222bbbb")
    pk_new = make_pool_key("leanprover/lean4:v4.37.1", "3333cccc4444dddd")
    pdir_old = pool_dir_for_key(pools_dir, pk_old)
    pdir_new = pool_dir_for_key(pools_dir, pk_new)

    # Populate mock pool artifacts
    _write(pdir_old, ".lake/packages/batteries/Batteries.olean", "x" * 2048)
    _write(pdir_old, ".lake/build/lib/Mathlib.olean", "y" * 4096)
    _write(pdir_old, "Mathlib/Init.lean", "theorem m_init : True := trivial\n")
    _write(pdir_old, "lakefile.lean", "package mathlib\n")

    _write(pdir_new, ".lake/build/lib/Mathlib.olean", "z" * 4096)

    upsert_base_pool(
        t0_db,
        {
            "pool_key": pk_old,
            "lean_toolchain": "leanprover/lean4:v4.20.0",
            "mathlib_rev": "1111aaaa2222bbbb",
            "pool_dir": str(pdir_old),
            "status": "ready",
            "olean_count": 2,
            "size_bytes": 6200,
            "warmed_at_utc": "2026-01-01T00:00:00Z",
            "last_used_at_utc": "2026-01-01T00:00:00Z",
        },
    )
    upsert_base_pool(
        t0_db,
        {
            "pool_key": pk_new,
            "lean_toolchain": "leanprover/lean4:v4.37.1",
            "mathlib_rev": "3333cccc4444dddd",
            "pool_dir": str(pdir_new),
            "status": "ready",
            "olean_count": 1,
            "size_bytes": 4096,
            "warmed_at_utc": "2026-06-01T00:00:00Z",
            "last_used_at_utc": "2026-06-01T00:00:00Z",
        },
    )

    found = find_ready_pool_dir(t0_db, pools_dir, lean_toolchain="leanprover/lean4:v4.20.0", mathlib_rev="1111aaaa2222bbbb")
    assert found == pdir_old

    # Seed into a fresh project checkout (preserving any pre-existing file)
    proj = tmp_path / "downstream_proj"
    existing_f = _write(proj, ".lake/packages/batteries/Batteries.olean", "keep-me")
    stats = seed_workspace_from_pool(pdir_old, proj)
    assert stats["hardlinked"] >= 3
    assert stats["skipped"] >= 1
    assert existing_f.read_text(encoding="utf-8") == "keep-me"
    seeded_olean = proj / ".lake" / "packages" / "mathlib" / ".lake" / "build" / "lib" / "Mathlib.olean"
    assert seeded_olean.is_file()
    assert seeded_olean.stat().st_ino == (pdir_old / ".lake" / "build" / "lib" / "Mathlib.olean").stat().st_ino

    # Reset pk_old last_used to be older than pk_new, then LRU-prune to 5000 bytes
    upsert_base_pool(
        t0_db,
        {
            "pool_key": pk_old,
            "lean_toolchain": "leanprover/lean4:v4.20.0",
            "mathlib_rev": "1111aaaa2222bbbb",
            "pool_dir": str(pdir_old),
            "status": "ready",
            "olean_count": 2,
            "size_bytes": 6200,
            "warmed_at_utc": "2026-01-01T00:00:00Z",
            "last_used_at_utc": "2026-01-01T00:00:00Z",
        },
    )
    pruned = prune_pools(pools_dir, t0_db, max_bytes=5000)
    assert pruned["evicted_pools"] == [pk_old]
    assert not pdir_old.exists()
    assert pdir_new.is_dir()
    remaining = list_base_pools(t0_db)
    assert [p["pool_key"] for p in remaining] == [pk_new]


def test_asgi_t0_coverage_receipt_pools_queue_and_authenticated_push(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gigalean.asgi_app import create_asgi_app

    repo_dir = tmp_path / "mini_lean"
    _write(repo_dir, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(repo_dir, "lakefile.toml", 'name = "mini"\n[[lean_lib]]\nname = "Mini"\n')
    _write(repo_dir, "Mini/A.lean", "theorem a : 1 + 1 = 2 := rfl\n")

    t3_db = tmp_path / "gigalean_t3_audit.db"
    t0_db = tmp_path / "gigalean_t0_receipts.db"
    init_t3_audit_db(t3_db)
    rep = audit_repo_directory(repo_dir, full_name="demo/mini", head_sha="a" * 40)
    upsert_repo_t3_audit(t3_db, rep)
    init_t0_receipts_db(t0_db)

    monkeypatch.setenv("GIGALEAN_T3_DB", str(t3_db))
    monkeypatch.setenv("GIGALEAN_T0_RECEIPTS_DB", str(t0_db))
    monkeypatch.setenv("GIGALEAN_T0_WORKER_KEYS", "secret-worker-key")
    monkeypatch.setenv("GIGALEAN_T0_VERIFY_SIGNATURES", "0")

    mock_root = tmp_path / "mock_root"
    _write(mock_root, "api/summary.json", json.dumps({"lean4_total_files": 1, "repository_count": 1}))
    _write(mock_root, "api/domains.json", json.dumps({"domains": []}))
    _write(mock_root, "api/repos.json", json.dumps({"repositories": []}))
    _write(mock_root, "index/manifest.json", json.dumps({"repositories": [], "domains": {}}))
    _write(mock_root, "index/domains.json", json.dumps({"domains": []}))
    app = create_asgi_app(mock_root)

    async def _call(
        method: str,
        path: str,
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

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "https",
            "path": path,
            "query_string": query.encode("utf-8"),
            "headers": list(headers or []),
        }
        await app(scope, receive, send)
        start = next(m for m in sent if m["type"] == "http.response.start")
        hdrs = {k.decode("latin1").lower(): v.decode("latin1") for k, v in start["headers"]}
        payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return int(start["status"]), hdrs, payload

    # Initial queue has 1 unverified project; coverage is 0%
    st_q, _, body_q = asyncio.run(_call("GET", "/api/v1/t0/queue"))
    assert st_q == 200
    assert json.loads(body_q)["count"] == 1

    st_c0, _, body_c0 = asyncio.run(_call("GET", "/api/v1/t0/coverage"))
    assert st_c0 == 200
    assert json.loads(body_c0)["t0_verified_files"] == 0

    cone_hash = rep["files"][0]["cone_sha256"]
    src_hash = rep["files"][0]["source_sha256"]
    push_body = json.dumps(
        {
            "receipts": [
                {
                    "cone_sha256": cone_hash,
                    "source_sha256": src_hash,
                    "lean_toolchain": "leanprover/lean4:v4.37.1",
                    "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"],
                    "receipt": _fake_receipt("Mini/A.lean"),
                    "provenance": {"repo": "demo/mini", "path": "Mini/A.lean", "head_sha": "a" * 40},
                },
                {
                    "cone_sha256": "9" * 64,
                    "source_sha256": "8" * 64,
                    "lean_toolchain": "leanprover/lean4:v4.37.1",
                    "allowed_axioms": ["propext", "sorryAx"],
                    "receipt": _fake_receipt("Mini/Evil.lean"),
                },
            ]
        }
    ).encode("utf-8")

    # Unauthenticated POST rejected (401)
    st_unauth, _, _ = asyncio.run(_call("POST", "/api/v1/t0/receipts", body=push_body))
    assert st_unauth == 401

    # Authenticated POST accepts clean receipt and rejects sorryAx receipt
    st_ok, _, body_ok = asyncio.run(
        _call(
            "POST",
            "/api/v1/t0/receipts",
            body=push_body,
            headers=[(b"x-gigalean-key", b"secret-worker-key"), (b"content-type", b"application/json")],
        )
    )
    assert st_ok == 200
    p_doc = json.loads(body_ok)
    assert p_doc["accepted"] == 1
    assert p_doc["rejected"] == 1

    # Coverage is now 100%, queue is now empty, and receipt lookup works by cone or repo+path!
    st_c1, _, body_c1 = asyncio.run(_call("GET", "/api/v1/t0/coverage"))
    assert st_c1 == 200
    assert json.loads(body_c1)["t0_verified_pct_of_eligible"] == 100.0

    st_q2, _, body_q2 = asyncio.run(_call("GET", "/api/v1/t0/queue"))
    assert st_q2 == 200
    assert json.loads(body_q2)["count"] == 0

    st_r1, _, body_r1 = asyncio.run(_call("GET", "/api/v1/t0/receipt", f"cone={cone_hash}"))
    assert st_r1 == 200
    assert json.loads(body_r1)["verified"] is True

    st_r2, _, body_r2 = asyncio.run(_call("GET", "/api/v1/t0/receipt", "repo=demo/mini&path=Mini/A.lean"))
    assert st_r2 == 200
    assert json.loads(body_r2)["t0_verified"] is True

    st_p, _, body_p = asyncio.run(_call("GET", "/api/v1/t0/pools"))
    assert st_p == 200
    assert json.loads(body_p)["count"] == 0


@pytest.mark.skipif(not find_turbo_lean_binary(), reason="turbo-lean not installed")
def test_live_turbo_lean_verify_mixed_project_cone_cache_and_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    installed = discover_installed_toolchains()
    if not installed:
        pytest.skip("No elan Lean 4 toolchains installed locally")
    tc = installed[-1]

    # Mixed project: 2 clean modules + 1 sorry module + 1 transitively-sorry root
    proj_a = tmp_path / "mixed_a"
    _write(proj_a, "lean-toolchain", f"{tc}\n")
    _write(proj_a, "lakefile.toml", 'name = "mixlive"\n[[lean_lib]]\nname = "MixLive"\n')
    _write(proj_a, "MixLive.lean", "import MixLive.Top\nimport MixLive.Bad\n")
    _write(proj_a, "MixLive/Base.lean", "theorem base_add_zero (n : Nat) : n + 0 = n := Nat.add_zero n\n")
    _write(proj_a, "MixLive/Top.lean", "import MixLive.Base\ntheorem top_add_zero (n : Nat) : n + 0 = n := base_add_zero n\n")
    _write(proj_a, "MixLive/Bad.lean", "theorem unfinished : False := by sorry\n")

    t3_db = tmp_path / "live_t3.db"
    t0_db = tmp_path / "live_t0.db"
    state_dir = tmp_path / "state"

    rep_a = audit_repo_directory(proj_a, full_name="live/repoA", head_sha="a" * 40)
    assert rep_a["t0_eligible_files"] == 2
    assert rep_a["transitive_sorry_files"] == 2
    init_t3_audit_db(t3_db)
    upsert_repo_t3_audit(t3_db, rep_a)

    # 1. Real turbo-lean T0 kernel verification of the clean sub-DAG (excluding Bad.lean & MixLive.lean)
    res1 = verify_lake_project_t0(
        proj_a,
        full_name="live/repoA",
        project_root="",
        head_sha="a" * 40,
        t0_db_path=t0_db,
        state_dir=state_dir,
        audit_report=rep_a,
        require_sandbox=False,
        timeout_s=90.0,
    )
    assert res1["ok"] is True, res1
    assert res1["status"] == "t0_verified"
    assert res1["files_verified"] == 2
    assert res1["files_cached_cone"] == 0
    assert res1["receipt_blake3"]

    # 2. Re-running on same project hits the content-addressed cone cache immediately (0 Lean invocations)
    res2 = verify_lake_project_t0(
        proj_a,
        full_name="live/repoA",
        project_root="",
        head_sha="a" * 40,
        t0_db_path=t0_db,
        state_dir=state_dir,
        audit_report=rep_a,
        require_sandbox=False,
    )
    assert res2["status"] == "t0_cached"
    assert res2["files_cached_cone"] == 2
    assert res2["files_verified"] == 0

    # 3. Second repo with identical clean cone gets instant 100% coverage via cone_sha256 dedup!
    proj_b = tmp_path / "mixed_b"
    _write(proj_b, "lean-toolchain", f"{tc}\n")
    _write(proj_b, "lakefile.toml", 'name = "mixlive"\n[[lean_lib]]\nname = "MixLive"\n')
    _write(proj_b, "MixLive/Base.lean", "theorem base_add_zero (n : Nat) : n + 0 = n := Nat.add_zero n\n")
    _write(proj_b, "MixLive/Top.lean", "import MixLive.Base\ntheorem top_add_zero (n : Nat) : n + 0 = n := base_add_zero n\n")
    rep_b = audit_repo_directory(proj_b, full_name="live/repoB", head_sha="b" * 40)
    upsert_repo_t3_audit(t3_db, rep_b)

    cov = query_t0_coverage(t3_db, t0_db)
    assert cov["t0_verified_unique_cones"] == 2
    assert cov["t0_verified_files"] == 4
    assert cov["t0_verified_pct_of_eligible"] == 100.0
    assert cov["dedup_amplification_ratio"] == 2.0

    # 4. Smoke test CLI --local-dir + --coverage
    from scripts.run_t0_corpus_worker import main as worker_main

    rc = worker_main(
        [
            "--local-dir",
            str(proj_b),
            "--repo",
            "live/repoB",
            "--t3-db",
            str(t3_db),
            "--t0-db",
            str(t0_db),
            "--state-dir",
            str(state_dir),
            "--coverage",
        ]
    )
    assert rc == 0
    out_txt = capsys.readouterr().out
    assert '"t0_cached"' in out_txt
    assert '"t0_verified_pct_of_eligible": 100.0' in out_txt


def test_refresh_t3_meta_stats_and_large_corpus_unique_cones_swr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3
    import time
    from gigalean import t0_corpus
    from gigalean.t3_audit import refresh_t3_meta_stats

    t3_db = tmp_path / "t3.db"
    t0_db = tmp_path / "t0.db"
    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)

    # Two repos with identical files -> 4 eligible files, 2 unique global cones (repo sum = 4).
    for name, sha in (("org/dup1", "1" * 40), ("org/dup2", "2" * 40)):
        rdir = tmp_path / name.replace("/", "_")
        _write(rdir, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
        _write(rdir, "lakefile.toml", 'name = "dup"\n[[lean_lib]]\nname = "Dup"\n')
        _write(rdir, "Dup/A.lean", "theorem a : True := trivial\n")
        _write(rdir, "Dup/B.lean", "import Dup.A\ntheorem b : True := a\n")
        upsert_repo_t3_audit(t3_db, audit_repo_directory(rdir, full_name=name, head_sha=sha))

    # 1. refresh_t3_meta_stats persists exact global unique_eligible_cones into meta.
    stats = refresh_t3_meta_stats(t3_db)
    assert stats == {"t0_eligible_files": 4, "unique_eligible_cones": 2}
    cov_meta = query_t0_coverage(t3_db, t0_db)
    assert cov_meta["t0_eligible_files"] == 4
    assert cov_meta["unique_eligible_cones"] == 2

    # 2. Clear meta rows and exercise the large-corpus stale-while-revalidate path.
    conn = sqlite3.connect(str(t3_db))
    conn.execute("DELETE FROM meta WHERE key LIKE 'unique_eligible_cones%'")
    conn.commit()
    conn.close()

    path_key = str(t3_db.resolve())
    with t0_corpus._UNIQUE_ELIGIBLE_CONES_LOCK:
        t0_corpus._UNIQUE_ELIGIBLE_CONES_TTL_CACHE.pop(path_key, None)
        t0_corpus._UNIQUE_ELIGIBLE_CONES_REFRESHING.discard(path_key)

    monkeypatch.setattr(t0_corpus, "_LARGE_CORPUS_ELIGIBLE_THRESHOLD", 1)
    cov_cold = query_t0_coverage(t3_db, t0_db)
    assert cov_cold["t0_eligible_files"] == 4
    assert cov_cold["unique_eligible_cones"] in (2, 4)

    # Wait briefly for the background refresh thread to populate the exact count.
    deadline = time.monotonic() + 5.0
    exact_seen = False
    while time.monotonic() < deadline:
        with t0_corpus._UNIQUE_ELIGIBLE_CONES_LOCK:
            entry = t0_corpus._UNIQUE_ELIGIBLE_CONES_TTL_CACHE.get(path_key)
        if entry is not None:
            exact_seen = True
            break
        time.sleep(0.02)
    assert exact_seen, "background unique_eligible_cones refresh did not populate TTL cache"

    cov_warm = query_t0_coverage(t3_db, t0_db)
    assert cov_warm["unique_eligible_cones"] == 2


def test_receipt_driven_queue_partial_dedup_and_asgi_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gigalean import asgi_app

    t3_db = tmp_path / "t3.db"
    t0_db = tmp_path / "t0.db"
    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)

    # Repo 1: 3 eligible files on v4.37.1; Repo 2: 2 eligible files (1 shared with Repo 1) on v4.37.1;
    # Repo 3: 2 eligible files on v4.36.0.
    r1 = tmp_path / "r1"
    _write(r1, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r1, "lakefile.toml", 'name = "r1"\n[[lean_lib]]\nname = "R1"\n')
    _write(r1, "R1/Shared.lean", "theorem shared_t : True := trivial\n")
    _write(r1, "R1/One.lean", "theorem one_t : 1 = 1 := rfl\n")
    _write(r1, "R1/Two.lean", "theorem two_t : 2 = 2 := rfl\n")
    rep1 = audit_repo_directory(r1, full_name="org/r1", head_sha="1" * 40)
    upsert_repo_t3_audit(t3_db, rep1)

    r2 = tmp_path / "r2"
    _write(r2, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r2, "lakefile.toml", 'name = "r2"\n[[lean_lib]]\nname = "R2"\n')
    _write(r2, "R2/Shared.lean", "theorem shared_t : True := trivial\n")
    _write(r2, "R2/Extra.lean", "theorem extra_t : 3 = 3 := rfl\n")
    rep2 = audit_repo_directory(r2, full_name="org/r2", head_sha="2" * 40)
    upsert_repo_t3_audit(t3_db, rep2)

    r3 = tmp_path / "r3"
    _write(r3, "lean-toolchain", "leanprover/lean4:v4.36.0\n")
    _write(r3, "lakefile.toml", 'name = "r3"\n[[lean_lib]]\nname = "R3"\n')
    _write(r3, "R3/A.lean", "theorem r3a : True := trivial\n")
    _write(r3, "R3/B.lean", "theorem r3b : True := trivial\n")
    rep3 = audit_repo_directory(r3, full_name="org/r3", head_sha="3" * 40)
    upsert_repo_t3_audit(t3_db, rep3)

    # Verify Shared.lean and Extra.lean -> org/r2 becomes 100% verified (excluded!), org/r1 drops 3 -> 2!
    r2_files = {f["path"]: f for f in rep2["files"]}
    record_cone_receipts(
        t0_db,
        [
            {
                "cone_sha256": f["cone_sha256"],
                "source_sha256": f["source_sha256"],
                "lean_toolchain": "leanprover/lean4:v4.37.1",
                "status": "t0_verified",
                "lane": "lane1_lake",
                "receipt": _fake_receipt(f["path"]),
                "source_repo": "org/r2",
                "source_path": f["path"],
                "source_head_sha": "2" * 40,
            }
            for f in r2_files.values()
        ],
    )

    q_all = select_unverified_t0_work_queue(t3_db, t0_db)
    by_repo = {item["repo"]: item for item in q_all}
    assert "org/r2" not in by_repo
    assert by_repo["org/r1"]["unverified_files"] == 2
    assert by_repo["org/r3"]["unverified_files"] == 2

    q_min3 = select_unverified_t0_work_queue(t3_db, t0_db, min_unverified_files=3)
    assert q_min3 == []

    q_v436 = select_unverified_t0_work_queue(t3_db, t0_db, toolchain="leanprover/lean4:v4.36.0")
    assert [x["repo"] for x in q_v436] == ["org/r3"]

    # Exercise ProductionGigaLeanRuntime.t0_queue_cached() + invalidation.
    import threading

    rt = object.__new__(asgi_app.ProductionGigaLeanRuntime)
    rt.repo_root = tmp_path
    rt._t0_coverage_cache = {}
    rt._t0_coverage_lock = threading.Lock()
    rt._t0_queue_cache = {}
    rt._t0_queue_lock = threading.Lock()

    monkeypatch.setenv("GIGALEAN_T3_DB", str(t3_db))
    monkeypatch.setenv("GIGALEAN_T0_DB", str(t0_db))
    monkeypatch.setenv("GIGALEAN_T0_QUEUE_CACHE_TTL_SEC", "60")

    calls = {"n": 0}
    real_fn = asgi_app.select_unverified_t0_work_queue

    def _counting_queue(*args, **kwargs):
        calls["n"] += 1
        return real_fn(*args, **kwargs)

    monkeypatch.setattr(asgi_app, "select_unverified_t0_work_queue", _counting_queue)

    first = rt.t0_queue_cached(limit=10)
    second = rt.t0_queue_cached(limit=10)
    assert calls["n"] == 1
    assert [x["repo"] for x in first] == [x["repo"] for x in second]

    rt.invalidate_t0_coverage_cache()
    rt.t0_queue_cached(limit=10)
    assert calls["n"] == 2


def test_incremental_t0_t3_rollup_checkpoint_dedup_and_downgrade_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3
    from gigalean import t0_corpus
    from gigalean.t0_corpus import lookup_repos_t0_summary

    monkeypatch.setattr(t0_corpus, "_T3_SNAPSHOT_CACHE_MIN_BYTES", 0)
    monkeypatch.setattr(t0_corpus, "_T0_ROLLUP_DISK_MIN_CONES", 1)
    monkeypatch.setattr(t0_corpus, "_T0_ROLLUP_STAT_FASTPATH_MIN_CONES", 1)

    t3_db = tmp_path / "t3.db"
    t0_db = tmp_path / "t0.db"
    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)

    r1 = tmp_path / "r1"
    _write(r1, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r1, "lakefile.toml", 'name = "r1"\n[[lean_lib]]\nname = "R1"\n')
    _write(r1, "R1/A.lean", "theorem a : True := trivial\n")
    _write(r1, "R1/B.lean", "import R1.A\ntheorem b : True := a\n")
    rep1 = audit_repo_directory(r1, full_name="org/r1", head_sha="1" * 40)
    upsert_repo_t3_audit(t3_db, rep1)

    r2 = tmp_path / "r2"
    _write(r2, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r2, "lakefile.toml", 'name = "r2"\n[[lean_lib]]\nname = "R2"\n')
    _write(r2, "R2/C.lean", "theorem c : 1 + 1 = 2 := rfl\n")
    rep2 = audit_repo_directory(r2, full_name="org/r2", head_sha="2" * 40)
    upsert_repo_t3_audit(t3_db, rep2)

    # 1. Verify org/r1 via federated_replay (replayed mode) -> full build + sidecar checkpoint written
    rows_r1 = [
        {
            "cone_sha256": f["cone_sha256"],
            "source_sha256": f["source_sha256"],
            "lean_toolchain": "leanprover/lean4:v4.37.1",
            "status": "t0_verified",
            "lane": "federated_replay",
            "kernel_engine": "lean4-kernel-replay-bwrap",
            "receipt_verified": True,
            "receipt": _fake_receipt(f["path"]),
            "source_repo": "org/r1",
            "source_path": f["path"],
            "source_head_sha": "1" * 40,
        }
        for f in rep1["files"]
    ]
    st1 = record_cone_receipts(t0_db, rows_r1)
    assert st1 == {"inserted": 2, "updated": 0, "preserved_verified": 0}

    cov1 = query_t0_coverage(t3_db, t0_db)
    assert cov1["t0_verified_files"] == 2
    assert cov1["t0_verified_repos"] == 1
    assert cov1["t0_fully_verified_repos"] == 1
    assert cov1["verified_by_mode"]["t0_replayed"] == 2
    assert cov1["verified_by_mode"]["t0_elaborated"] == 0
    assert t0_corpus._rollup_checkpoint_path(t0_db).is_file()

    # 2. Re-submitting identical already-verified cones preserves them without bumping MAX(rowid)
    con0 = sqlite3.connect(str(t0_db))
    rid_before = con0.execute("SELECT MAX(rowid) FROM t0_cone_receipts").fetchone()[0]
    con0.close()
    st_dup = record_cone_receipts(t0_db, rows_r1)
    assert st_dup == {"inserted": 0, "updated": 0, "preserved_verified": 2}
    con0 = sqlite3.connect(str(t0_db))
    rid_after = con0.execute("SELECT MAX(rowid) FROM t0_cone_receipts").fetchone()[0]
    con0.close()
    assert rid_after == rid_before

    # 3. Simulate a cold worker (empty RAM cache) loading sidecar checkpoint + O(delta) advance on org/r2
    with t0_corpus._T0_ROLLUP_CACHE_LOCK:
        t0_corpus._T0_ROLLUP_CACHE.clear()
    rows_r2 = [
        {
            "cone_sha256": f["cone_sha256"],
            "source_sha256": f["source_sha256"],
            "lean_toolchain": "leanprover/lean4:v4.37.1",
            "status": "t0_verified",
            "lane": "lane1_lake",
            "kernel_engine": "standard",
            "receipt_verified": True,
            "receipt": _fake_receipt(f["path"]),
            "source_repo": "org/r2",
            "source_path": f["path"],
            "source_head_sha": "2" * 40,
        }
        for f in rep2["files"]
    ]
    assert record_cone_receipts(t0_db, rows_r2) == {"inserted": 1, "updated": 0, "preserved_verified": 0}
    cov2 = query_t0_coverage(t3_db, t0_db)
    assert cov2["t0_verified_files"] == 3
    assert cov2["t0_verified_repos"] == 2
    assert cov2["t0_fully_verified_repos"] == 2
    assert cov2["verified_by_mode"]["t0_replayed"] == 2
    assert cov2["verified_by_mode"]["t0_elaborated"] == 1
    assert select_unverified_t0_work_queue(t3_db, t0_db) == []
    repo_sum = lookup_repos_t0_summary(t3_db, t0_db, ttl_s=0.0)
    assert repo_sum["org/r1"]["assurance_level"] == "T0"
    assert repo_sum["org/r2"]["t0_verified_files"] == 1

    # 4. Upgrade t0_replayed -> t0_elaborated triggers exact rebuild
    upg_row = dict(rows_r1[0], lane="lane1_lake", kernel_engine="standard")
    st_upg = record_cone_receipts(t0_db, [upg_row])
    assert st_upg == {"inserted": 0, "updated": 1, "preserved_verified": 0}
    cov3 = query_t0_coverage(t3_db, t0_db)
    assert cov3["verified_by_mode"]["t0_replayed"] == 1
    assert cov3["verified_by_mode"]["t0_elaborated"] == 2
    assert cov3["t0_verified_files"] == 3

    # 5. Explicit downgrade triggers exact rebuild and returns org/r2 to queue
    st_down = record_cone_receipts(
        t0_db,
        [dict(rows_r2[0], status="t0_build_error")],
        allow_downgrade=True,
    )
    assert st_down["updated"] == 1
    cov4 = query_t0_coverage(t3_db, t0_db)
    assert cov4["t0_verified_files"] == 2
    assert cov4["t0_verified_repos"] == 1
    q_after_down = select_unverified_t0_work_queue(t3_db, t0_db)
    assert [x["repo"] for x in q_after_down] == ["org/r2"]

    # 6. Updating t3_db with a new repo invalidates cached T3 snapshot & rollup
    r3 = tmp_path / "r3"
    _write(r3, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r3, "lakefile.toml", 'name = "r3"\n[[lean_lib]]\nname = "R3"\n')
    _write(r3, "R3/D.lean", "theorem d : 2 + 2 = 4 := rfl\n")
    upsert_repo_t3_audit(t3_db, audit_repo_directory(r3, full_name="org/r3", head_sha="3" * 40))
    q_after_t3 = select_unverified_t0_work_queue(t3_db, t0_db)
    assert {x["repo"] for x in q_after_t3} == {"org/r2", "org/r3"}


def test_t0_queue_swr_cache_and_repos_metadata_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time
    from gigalean import asgi_app, t0_corpus

    # 1. _load_repos_priority_metadata caches parsed JSON and invalidates on file change
    repos_json = tmp_path / "api" / "repos.json"
    _write(
        tmp_path,
        "api/repos.json",
        json.dumps({"repositories": [{"full_name": "org/a", "trust_level": "curated", "paper_count": 2}]}),
    )
    m1 = t0_corpus._load_repos_priority_metadata(repos_json)
    m2 = t0_corpus._load_repos_priority_metadata(repos_json)
    assert m1 is m2
    assert m1["org/a"]["trust_level"] == "curated"

    _write(
        tmp_path,
        "api/repos.json",
        json.dumps(
            {
                "repositories": [
                    {"full_name": "org/a", "trust_level": "verified_core", "paper_count": 3},
                    {"full_name": "org/b", "trust_level": "community", "paper_count": 0},
                ]
            }
        ),
    )
    m3 = t0_corpus._load_repos_priority_metadata(repos_json)
    assert m3 is not m1
    assert m3["org/a"]["trust_level"] == "verified_core"
    assert "org/b" in m3

    # 2. ProductionGigaLeanRuntime.t0_queue_cached supports SWR under GIGALEAN_T0_COVERAGE_SWR_SEC
    rt = object.__new__(asgi_app.ProductionGigaLeanRuntime)
    rt.repo_root = tmp_path
    rt._t0_coverage_cache = {}
    rt._t0_coverage_lock = threading.Lock()
    rt._t0_queue_cache = {}
    rt._t0_queue_lock = threading.Lock()

    calls = {"n": 0}

    def fake_queue(*_args, **_kwargs):
        calls["n"] += 1
        return [{"repo": f"org/call_{calls['n']}"}]

    monkeypatch.setattr(asgi_app, "select_unverified_t0_work_queue", fake_queue)
    monkeypatch.setenv("GIGALEAN_T0_QUEUE_CACHE_TTL_SEC", "60")
    monkeypatch.setenv("GIGALEAN_T0_COVERAGE_SWR_SEC", "0.02")

    q1 = rt.t0_queue_cached(limit=8)
    assert q1 == [{"repo": "org/call_1"}]
    assert calls["n"] == 1

    # Invalidation under SWR marks stale without evicting or blocking
    rt.invalidate_t0_coverage_cache()
    q2 = rt.t0_queue_cached(limit=8)
    assert q2 == [{"repo": "org/call_1"}]
    assert calls["n"] == 1

    # After SWR interval elapses, serves stale immediately and refreshes in background
    time.sleep(0.03)
    q3 = rt.t0_queue_cached(limit=8)
    assert q3 == [{"repo": "org/call_1"}]
    for _ in range(50):
        if calls["n"] >= 2:
            break
        time.sleep(0.01)
    assert calls["n"] == 2
    time.sleep(0.01)
    q4 = rt.t0_queue_cached(limit=8)
    assert q4 == [{"repo": "org/call_2"}]

    # When SWR=0, invalidation clears synchronously
    monkeypatch.setenv("GIGALEAN_T0_COVERAGE_SWR_SEC", "0")
    rt.invalidate_t0_coverage_cache()
    q5 = rt.t0_queue_cached(limit=8)
    assert q5 == [{"repo": "org/call_3"}]
    assert calls["n"] == 3


def test_cone_lookup_query_plans_use_primary_key_not_status_scan(tmp_path: Path) -> None:
    """Prevent SQLite query-planner regression where `status = 't0_verified' AND cone_sha256 IN (...)`
    scans the entire `idx_t0_cone_status_tc` index instead of seeking PRIMARY KEY `cone_sha256`.
    """
    import sqlite3

    t0_db = tmp_path / "t0.db"
    init_t0_receipts_db(t0_db)
    con = sqlite3.connect(str(t0_db))
    try:
        plan_in = con.execute(
            "EXPLAIN QUERY PLAN SELECT cone_sha256, lane, kernel_engine FROM t0_cone_receipts WHERE cone_sha256 IN (?, ?) AND +status = 't0_verified'",
            ("a" * 64, "b" * 64),
        ).fetchall()
        plan_in_txt = " ".join(str(r[-1]) for r in plan_in)
        assert "idx_t0_cone_status_tc" not in plan_in_txt
        assert "cone_sha256=?" in plan_in_txt

        plan_delta = con.execute(
            "EXPLAIN QUERY PLAN SELECT rowid, cone_sha256 FROM t0_cone_receipts WHERE rowid > ? AND +status = 't0_verified'",
            (10,),
        ).fetchall()
        plan_delta_txt = " ".join(str(r[-1]) for r in plan_delta)
        assert "idx_t0_cone_status_tc" not in plan_delta_txt
        assert "rowid>?" in plan_delta_txt
    finally:
        con.close()


def test_t0_project_leases_claim_renew_release_and_streaming_protection(tmp_path: Path) -> None:
    """Verify server-side dynamic work leases eliminate cross-wave collisions and protect streaming giants."""
    from gigalean.t0_corpus import (
        claim_t0_projects,
        record_cone_receipts,
        release_t0_project_leases,
        renew_t0_project_leases,
    )

    t0_db = tmp_path / "t0.db"
    init_t0_receipts_db(t0_db)
    # Simulate an existing non-leasing worker actively streaming a 100k giant
    record_cone_receipts(
        t0_db,
        [
            {
                "cone_sha256": "f" * 64,
                "source_sha256": "e" * 64,
                "lean_toolchain": "leanprover/lean4:v4.36.0",
                "status": "t0_verified",
                "source_repo": "org/streaming-giant",
                "source_path": "Main.lean",
            }
        ],
    )
    cands = [
        {"repo": "org/streaming-giant", "project_root": "", "t0_eligible_files": 120000},
        {"repo": "org/repo-a", "project_root": "", "t0_eligible_files": 500},
        {"repo": "org/repo-b", "project_root": "sub", "t0_eligible_files": 400},
        {"repo": "org/repo-c", "project_root": "", "t0_eligible_files": 300},
    ]

    # Worker 1 claims 2 projects — skips streaming-giant automatically
    c1 = claim_t0_projects(t0_db, cands, worker_id="vm-1", limit=2, lease_sec=600)
    assert [(x["repo"], x["project_root"]) for x in c1] == [("org/repo-a", ""), ("org/repo-b", "sub")]

    # Worker 2 claims next available — gets strictly disjoint repo-c
    c2 = claim_t0_projects(t0_db, cands, worker_id="vm-2", limit=2, lease_sec=600)
    assert [(x["repo"], x["project_root"]) for x in c2] == [("org/repo-c", "")]

    # Renewing lease succeeds
    assert renew_t0_project_leases(t0_db, ["org/repo-a"], lease_sec=7200) >= 1

    # Releasing repo-a allows Worker 2 to claim it immediately
    assert release_t0_project_leases(t0_db, [("org/repo-a", "")], worker_id="vm-1") == 1
    c2b = claim_t0_projects(t0_db, cands, worker_id="vm-2", limit=2, lease_sec=600)
    assert [(x["repo"], x["project_root"]) for x in c2b] == [("org/repo-a", "")]


def test_build_project_dag_waves_partitioning_and_leaf_isolation() -> None:
    """Verify deterministic wave partitioning separates wide internal depths, narrow coalesced depths, and zero-sync leaves."""
    from gigalean.t0_corpus import build_project_dag_waves

    # Build a synthetic DAG:
    # - 40 wide d=0 internal modules (imported by d=1)
    # - 4 narrow d=1 internal modules (imported by d=2)
    # - 60 d=2 leaf modules (in_deg == 0)
    files: list[dict[str, Any]] = []
    for i in range(40):
        files.append({"module_name": f"Pkg.Base{i}", "cone_depth": 0, "imports": []})
    for j in range(4):
        deps = [f"Pkg.Base{i}" for i in range(j * 10, (j + 1) * 10)]
        files.append({"module_name": f"Pkg.Mid{j}", "cone_depth": 1, "imports": deps})
    for k in range(60):
        files.append({"module_name": f"Pkg.Leaf{k}", "cone_depth": 2, "imports": [f"Pkg.Mid{k % 4}"]})

    waves = build_project_dag_waves(files, shard_count=4, min_shard_wave_mods=32, max_narrow_batch=64)
    assert [w["kind"] for w in waves] == ["parallel", "single", "leaves"]
    # Wide d=0 split across 4 shards with complete coverage & disjointness
    d0_all = [m for sh in waves[0]["shards"] for m in sh]
    assert len(d0_all) == 40 and len(set(d0_all)) == 40
    # Narrow d=1 coalesced into single-owner wave
    assert sorted(waves[1]["mods"]) == [f"Pkg.Mid{j}" for j in range(4)]
    # Leaves split across 4 shards with complete coverage & disjointness
    leaf_all = [m for sh in waves[2]["shards"] for m in sh]
    assert len(leaf_all) == 60 and len(set(leaf_all)) == 60
    # Deterministic identical plan on repeated call
    assert waves == build_project_dag_waves(files, shard_count=4, min_shard_wave_mods=32, max_narrow_batch=64)


def test_parallel_audit_repo_directory_matches_serial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify ProcessPoolExecutor Phase-1 in `audit_repo_directory` produces bit-for-bit identical output to serial."""
    from gigalean.t3_audit import audit_repo_directory

    repo = tmp_path / "bigrepo"
    (repo / "Lib").mkdir(parents=True)
    (repo / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n", encoding="utf-8")
    (repo / "lakefile.toml").write_text('name = "bigrepo"\n[[lean_lib]]\nname = "Lib"\n', encoding="utf-8")
    # Create 1,520 tiny Lean files to cross the parallel threshold (>=1500)
    for i in range(1520):
        imp = f"import Lib.M{i - 1}\n" if i % 10 != 0 else ""
        (repo / "Lib" / f"M{i}.lean").write_text(f"{imp}theorem t{i} : True := trivial\n", encoding="utf-8")

    monkeypatch.setenv("GIGALEAN_T3_SERIAL_AUDIT", "1")
    rep_serial = audit_repo_directory(repo, full_name="org/bigrepo", head_sha="deadbeef")
    monkeypatch.delenv("GIGALEAN_T3_SERIAL_AUDIT", raising=False)
    rep_par = audit_repo_directory(repo, full_name="org/bigrepo", head_sha="deadbeef")

    assert len(rep_par["files"]) == 1520
    assert [(f["path"], f["cone_sha256"], f["cone_depth"]) for f in rep_par["files"]] == [
        (f["path"], f["cone_sha256"], f["cone_depth"]) for f in rep_serial["files"]
    ]


def test_asgi_t0_claim_release_verified_check_and_queue_repo_filter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end ASGI test of POST /api/v1/t0/claim, /release, /cones/verified-check and GET /queue?repo=..."""
    import asyncio
    from gigalean.asgi_app import create_asgi_app
    from gigalean.t0_corpus import record_cone_receipts

    t3_db = tmp_path / "gigalean_t3_audit.db"
    t0_db = tmp_path / "gigalean_t0_receipts.db"
    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)

    repo_a = tmp_path / "repo_a"
    (repo_a / "A").mkdir(parents=True)
    (repo_a / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n", encoding="utf-8")
    (repo_a / "lakefile.toml").write_text('name = "a"\n[[lean_lib]]\nname = "A"\n', encoding="utf-8")
    (repo_a / "A" / "One.lean").write_text("theorem one : True := trivial\n", encoding="utf-8")
    rep_a = audit_repo_directory(repo_a, full_name="org/alpha", head_sha="1" * 40)
    upsert_repo_t3_audit(t3_db, rep_a)

    repo_b = tmp_path / "repo_b"
    (repo_b / "B").mkdir(parents=True)
    (repo_b / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n", encoding="utf-8")
    (repo_b / "lakefile.toml").write_text('name = "b"\n[[lean_lib]]\nname = "B"\n', encoding="utf-8")
    (repo_b / "B" / "Two.lean").write_text("theorem two : True := trivial\n", encoding="utf-8")
    rep_b = audit_repo_directory(repo_b, full_name="org/beta", head_sha="2" * 40)
    upsert_repo_t3_audit(t3_db, rep_b)

    verified_cone = str(rep_a["files"][0]["cone_sha256"])
    unverified_cone = str(rep_b["files"][0]["cone_sha256"])
    record_cone_receipts(
        t0_db,
        [
            {
                "cone_sha256": verified_cone,
                "source_sha256": str(rep_a["files"][0]["source_sha256"]),
                "lean_toolchain": "leanprover/lean4:v4.36.0",
                "status": "t0_verified",
                "source_repo": "org/alpha",
                "source_path": "A/One.lean",
            }
        ],
    )

    monkeypatch.setenv("GIGALEAN_T3_DB", str(t3_db))
    monkeypatch.setenv("GIGALEAN_T0_DB", str(t0_db))
    monkeypatch.setenv("GIGALEAN_T0_WORKER_KEYS", "test-worker-secret")
    monkeypatch.setenv("GIGALEAN_T0_QUEUE_CACHE_TTL_SEC", "0")
    app = create_asgi_app(Path(__file__).resolve().parent.parent)

    async def _call(method: str, path: str, query: str = "", body: dict[str, Any] | None = None, key: str = "test-worker-secret") -> tuple[int, dict[str, Any]]:
        raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
        sent_body = False
        status_out = 0
        chunks: list[bytes] = []

        async def receive() -> dict[str, Any]:
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": raw_body, "more_body": False}
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(msg: dict[str, Any]) -> None:
            nonlocal status_out
            if msg["type"] == "http.response.start":
                status_out = int(msg["status"])
            elif msg["type"] == "http.response.body":
                chunks.append(msg.get("body", b""))

        headers = [(b"x-gigalean-key", key.encode("utf-8"))] if key else []
        if body is not None:
            headers.append((b"content-type", b"application/json"))
        scope = {
            "type": "http",
            "method": method,
            "path": path,
            "query_string": query.encode("utf-8"),
            "headers": headers,
        }
        await app(scope, receive, send)
        return status_out, json.loads(b"".join(chunks).decode("utf-8"))

    async def _run() -> None:
        # 1. verified-check returns only verified_cone
        st, doc = await _call(
            "POST",
            "/api/v1/t0/cones/verified-check",
            body={"cone_hashes": [verified_cone, unverified_cone]},
        )
        assert st == 200 and doc["ok"] is True
        assert doc["verified"] == [verified_cone]

        # 2. queue?repo=org/beta&project_root=. returns org/beta
        st_q, doc_q = await _call("GET", "/api/v1/t0/queue", query="repo=org/beta&project_root=.", key="")
        assert st_q == 200
        assert [x["repo"] for x in doc_q["queue"]] == ["org/beta"]

        # 3. claim locks org/beta to vm-1; vm-2 gets empty; release unlocks for vm-2
        st1, d1 = await _call("POST", "/api/v1/t0/claim", body={"worker_id": "vm-1", "limit": 5})
        assert st1 == 200 and [x["repo"] for x in d1["queue"]] == ["org/beta"]
        st2, d2 = await _call("POST", "/api/v1/t0/claim", body={"worker_id": "vm-2", "limit": 5})
        assert st2 == 200 and d2["queue"] == []
        st_r, d_r = await _call(
            "POST",
            "/api/v1/t0/release",
            body={"worker_id": "vm-1", "projects": [{"repo": "org/beta", "project_root": ""}]},
        )
        assert st_r == 200 and d_r["released"] == 1
        st3, d3 = await _call("POST", "/api/v1/t0/claim", body={"worker_id": "vm-2", "limit": 5})
        assert st3 == 200 and [x["repo"] for x in d3["queue"]] == ["org/beta"]

    asyncio.run(_run())


