"""Tests for #1 (Search/MCP/Catalog T0 surfacing, t0_only, soft boost, query-weighted T0%)
and #2 (Lane 0 hot-demand + 4-lane tier-weighted T0 queue priority & pool-affine sharding).
"""

from __future__ import annotations

import asyncio
import gzip
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gigalean.analytics import query_hot_files, record_search_hits
from gigalean.asgi_app import create_asgi_app
from gigalean.indexer import build_sqlite_fts
from gigalean.loogle_engine import build_decls_sqlite_fts, extract_lean_declarations, upsert_repo_decls, write_decl_shards
from gigalean.mcp_server import GigaLeanMCPCore
from gigalean.rlm_env import GigaLeanRLMEnv
from gigalean.t0_corpus import (
    enrich_hits_with_assurance,
    init_t0_receipts_db,
    lookup_files_assurance,
    query_t0_coverage,
    record_cone_receipts,
    select_unverified_t0_work_queue,
)
from gigalean.t3_audit import audit_repo_directory, init_t3_audit_db, upsert_repo_t3_audit


def _write(base: Path, rel: str, content: str) -> Path:
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def _write_gz_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records).encode("utf-8")
    with open(path, "wb") as raw_fh:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, compresslevel=6, mtime=0) as gz:
            gz.write(payload)


def _fake_receipt(
    file_rel: str,
    *,
    kernel_engine: str = "standard",
    lane: str = "lane1_lake",
    blake3: str = "c" * 64,
) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "mode": "untrusted",
        "kernel_engine": kernel_engine,
        "lane": lane,
        "lean_toolchain": "leanprover/lean4:v4.37.1",
        "interface_hash": "d" * 64,
        "files_audited": 1,
        "forbidden_constructs_found": 0,
        "per_file_interfaces": {file_rel: "e" * 64},
        "receipt_blake3": blake3,
        "signature_alg": "ed25519-v1",
        "ed25519_pubkey": "a" * 64,
        "ed25519_signature": "b" * 128,
    }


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


def _build_mini_corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Build a realistic 5-repo mini GigaLean corpus spanning T0-elaborated, T0-replayed,
    T3-transitive-clean, T3-sorry, and unaudited T5, plus a Mathlib core repo for ranking checks.
    """
    corpus_root = tmp_path / "corpus"
    t3_db = tmp_path / "gigalean_t3_audit.db"
    t0_db = tmp_path / "gigalean_t0_receipts.db"
    analytics_db = tmp_path / "gigalean_analytics.db"
    decls_db = corpus_root / ".cache" / "gigalean_decls.db"
    files_db = corpus_root / ".cache" / "gigalean.db"

    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)

    # Create source repos on disk to run genuine Milestone-1 T3 audits
    src_root = tmp_path / "src_repos"

    # 1. T0 elaborated repo (community, fully T0 verified)
    r1_dir = src_root / "t0_elab"
    _write(r1_dir, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r1_dir, "lakefile.toml", 'name = "t0elab"\n[[lean_lib]]\nname = "Elab"\n')
    r1_src = "namespace Elab\ntheorem zeta_bridge (n : Nat) : n + 0 = n := Nat.add_zero n\nend Elab\n"
    _write(r1_dir, "Elab/ZetaBridge.lean", r1_src)
    rep1 = audit_repo_directory(r1_dir, full_name="alice/t0-elab", head_sha="1" * 40)
    upsert_repo_t3_audit(t3_db, rep1)

    # 2. T0 replayed repo (curated, verified via federated_replay)
    r2_dir = src_root / "t0_replay"
    _write(r2_dir, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r2_dir, "lakefile.toml", 'name = "t0replay"\n[[lean_lib]]\nname = "Replay"\n')
    r2_src = "namespace Replay\ntheorem zeta_bridge_replay (n : Nat) : 0 + n = n := Nat.zero_add n\nend Replay\n"
    _write(r2_dir, "Replay/ZetaBridge.lean", r2_src)
    rep2 = audit_repo_directory(r2_dir, full_name="bob/t0-replay", head_sha="2" * 40)
    upsert_repo_t3_audit(t3_db, rep2)

    # 3. T3-transitive-clean (unverified T0, clean in T3)
    r3_dir = src_root / "t3_clean"
    _write(r3_dir, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r3_dir, "lakefile.toml", 'name = "t3clean"\n[[lean_lib]]\nname = "Clean"\n')
    r3_src = "namespace Clean\ntheorem zeta_bridge_clean (n : Nat) : n = n := rfl\nend Clean\n"
    _write(r3_dir, "Clean/ZetaBridge.lean", r3_src)
    rep3 = audit_repo_directory(r3_dir, full_name="carol/t3-clean", head_sha="3" * 40)
    upsert_repo_t3_audit(t3_db, rep3)

    # 4. T3-sorry (contains sorry)
    r4_dir = src_root / "t3_sorry"
    _write(r4_dir, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
    _write(r4_dir, "lakefile.toml", 'name = "t3sorry"\n[[lean_lib]]\nname = "Broken"\n')
    r4_src = "namespace Broken\ntheorem zeta_bridge_sorry (n : Nat) : n = n := by sorry\nend Broken\n"
    _write(r4_dir, "Broken/ZetaBridge.lean", r4_src)
    rep4 = audit_repo_directory(r4_dir, full_name="dave/t3-sorry", head_sha="4" * 40)
    upsert_repo_t3_audit(t3_db, rep4)

    # 5. Unaudited T5 mathlib4 core repo (NOT in t3_audit.db at all -> T5)
    r5_src = "namespace Mathlib\ntheorem zeta_bridge_mathlib (n : Nat) : n + 0 = n := Nat.add_zero n\nend Mathlib\n"

    cone_elab = rep1["files"][0]["cone_sha256"]
    cone_replay = rep2["files"][0]["cone_sha256"]
    cone_clean = rep3["files"][0]["cone_sha256"]

    # Record T0 receipts for repo 1 (t0_elaborated) and repo 2 (t0_replayed)
    record_cone_receipts(
        t0_db,
        [
            {
                "cone_sha256": cone_elab,
                "source_sha256": rep1["files"][0]["source_sha256"],
                "lean_toolchain": "leanprover/lean4:v4.37.1",
                "status": "t0_verified",
                "kernel_engine": "standard",
                "lane": "lane1_lake",
                "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"],
                "receipt_blake3": "1" * 64,
                "ed25519_pubkey": "a" * 64,
                "ed25519_signature": "b" * 128,
                "receipt_verified": True,
                "receipt": _fake_receipt("Elab/ZetaBridge.lean", kernel_engine="standard", lane="lane1_lake", blake3="1" * 64),
                "source_repo": "alice/t0-elab",
                "source_path": "Elab/ZetaBridge.lean",
                "source_head_sha": "1" * 40,
            },
            {
                "cone_sha256": cone_replay,
                "source_sha256": rep2["files"][0]["source_sha256"],
                "lean_toolchain": "leanprover/lean4:v4.37.1",
                "status": "t0_verified",
                "kernel_engine": "lean4-kernel-replay-bwrap",
                "lane": "federated_replay",
                "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"],
                "receipt_blake3": "2" * 64,
                "ed25519_pubkey": "a" * 64,
                "ed25519_signature": "b" * 128,
                "receipt_verified": True,
                "receipt": _fake_receipt(
                    "Replay/ZetaBridge.lean",
                    kernel_engine="lean4-kernel-replay-bwrap",
                    lane="federated_replay",
                    blake3="2" * 64,
                ),
                "source_repo": "bob/t0-replay",
                "source_path": "Replay/ZetaBridge.lean",
                "source_head_sha": "2" * 40,
            },
        ],
    )

    # Write api/repos.json, api/summary.json, api/domains.json, index/manifest.json, index/shards, index/decls
    repos_meta = [
        {
            "full_name": "alice/t0-elab",
            "head_sha": "1" * 40,
            "default_branch": "main",
            "trust_level": "community",
            "tier": "tier2-community",
            "proof_assistant": "lean4",
            "formal_files": 1,
            "paper_count": 0,
            "domain_counts": {"number-theory": 1},
            "lean_toolchain": "leanprover/lean4:v4.37.1",
        },
        {
            "full_name": "bob/t0-replay",
            "head_sha": "2" * 40,
            "default_branch": "main",
            "trust_level": "curated",
            "tier": "tier1-curated",
            "proof_assistant": "lean4",
            "formal_files": 1,
            "paper_count": 1,
            "domain_counts": {"number-theory": 1},
            "lean_toolchain": "leanprover/lean4:v4.37.1",
        },
        {
            "full_name": "carol/t3-clean",
            "head_sha": "3" * 40,
            "default_branch": "main",
            "trust_level": "community",
            "tier": "tier2-community",
            "proof_assistant": "lean4",
            "formal_files": 1,
            "paper_count": 0,
            "domain_counts": {"number-theory": 1},
            "lean_toolchain": "leanprover/lean4:v4.37.1",
        },
        {
            "full_name": "dave/t3-sorry",
            "head_sha": "4" * 40,
            "default_branch": "main",
            "trust_level": "community",
            "tier": "tier2-community",
            "proof_assistant": "lean4",
            "formal_files": 1,
            "paper_count": 0,
            "domain_counts": {"number-theory": 1},
            "lean_toolchain": "leanprover/lean4:v4.37.1",
        },
        {
            "full_name": "leanprover-community/mathlib4",
            "head_sha": "5" * 40,
            "default_branch": "master",
            "trust_level": "verified_core",
            "tier": "tier0-core",
            "proof_assistant": "lean4",
            "formal_files": 1,
            "paper_count": 0,
            "domain_counts": {"number-theory": 1},
            "lean_toolchain": "leanprover/lean4:v4.37.1",
        },
    ]
    _write(corpus_root, "api/repos.json", json.dumps({"repositories": repos_meta}))
    _write(corpus_root, "api/summary.json", json.dumps({"lean4_total_files": 5, "repository_count": 5}))
    _write(corpus_root, "api/domains.json", json.dumps({"domains": [{"slug": "number-theory", "label": "Number Theory"}]}))
    _write(corpus_root, "api/taxonomy.json", json.dumps({"domains": [{"slug": "number-theory", "label": "Number Theory"}]}))
    _write(corpus_root, "index/domains.json", json.dumps({"domains": [{"slug": "number-theory"}]}))

    shard_rows = [
        {"r": "alice/t0-elab", "p": "Elab/ZetaBridge.lean", "m": "Elab.ZetaBridge", "e": ".lean", "d": "number-theory", "t": "tier2-community", "a": "lean4", "tl": "community", "sf": 1},
        {"r": "bob/t0-replay", "p": "Replay/ZetaBridge.lean", "m": "Replay.ZetaBridge", "e": ".lean", "d": "number-theory", "t": "tier1-curated", "a": "lean4", "tl": "curated", "sf": 1},
        {"r": "carol/t3-clean", "p": "Clean/ZetaBridge.lean", "m": "Clean.ZetaBridge", "e": ".lean", "d": "number-theory", "t": "tier2-community", "a": "lean4", "tl": "community", "sf": 1},
        {"r": "dave/t3-sorry", "p": "Broken/ZetaBridge.lean", "m": "Broken.ZetaBridge", "e": ".lean", "d": "number-theory", "t": "tier2-community", "a": "lean4", "tl": "community", "sf": 0},
        {"r": "leanprover-community/mathlib4", "p": "Mathlib/ZetaBridge.lean", "m": "Mathlib.ZetaBridge", "e": ".lean", "d": "number-theory", "t": "tier0-core", "a": "lean4", "tl": "verified_core", "sf": 1},
    ]
    _write_gz_jsonl(corpus_root / "index" / "shards" / "all.jsonl.gz", shard_rows)
    _write(
        corpus_root,
        "index/manifest.json",
        json.dumps(
            {
                "repositories": repos_meta,
                "shards": [{"trust_level": "community", "files": ["index/shards/all.jsonl.gz"]}],
            }
        ),
    )

    from gigalean.common import repo_slug

    build_sqlite_fts(corpus_root, db_path=files_db, force=True)
    for rname, rsha, rpath, rsrc in [
        ("alice/t0-elab", "1" * 40, "Elab/ZetaBridge.lean", r1_src),
        ("bob/t0-replay", "2" * 40, "Replay/ZetaBridge.lean", r2_src),
        ("carol/t3-clean", "3" * 40, "Clean/ZetaBridge.lean", r3_src),
        ("dave/t3-sorry", "4" * 40, "Broken/ZetaBridge.lean", r4_src),
        ("leanprover-community/mathlib4", "5" * 40, "Mathlib/ZetaBridge.lean", r5_src),
    ]:
        rows_r = extract_lean_declarations(rsrc, repo=rname, rel_path=rpath, domain="number-theory")
        write_decl_shards(corpus_root, rname, rows_r)
        upsert_repo_decls(decls_db, rname, rsha, 1, rows_r)
        _write(corpus_root, f".cache/blobs/{repo_slug(rname)}/{rsha}/{rpath}", rsrc)

    monkeypatch.setenv("GIGALEAN_T3_DB", str(t3_db))
    monkeypatch.setenv("GIGALEAN_T0_RECEIPTS_DB", str(t0_db))
    monkeypatch.setenv("GIGALEAN_ANALYTICS_DB", str(analytics_db))
    monkeypatch.setenv("GIGALEAN_DECLS_DB", str(decls_db))
    monkeypatch.setenv("GIGALEAN_RATE_LIMIT_ENABLED", "0")

    return {
        "corpus_root": corpus_root,
        "t3_db": t3_db,
        "t0_db": t0_db,
        "analytics_db": analytics_db,
        "decls_db": decls_db,
        "files_db": files_db,
        "cone_elab": cone_elab,
        "cone_replay": cone_replay,
        "cone_clean": cone_clean,
    }


def test_batched_assurance_lookup_all_states(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _build_mini_corpus(tmp_path, monkeypatch)
    amap = lookup_files_assurance(
        ctx["t3_db"],
        ctx["t0_db"],
        [
            ("alice/t0-elab", "Elab/ZetaBridge.lean"),
            ("bob/t0-replay", "Replay/ZetaBridge.lean"),
            ("carol/t3-clean", "Clean/ZetaBridge.lean"),
            ("dave/t3-sorry", "Broken/ZetaBridge.lean"),
            ("leanprover-community/mathlib4", "Mathlib/ZetaBridge.lean"),
        ],
    )
    a1 = amap[("alice/t0-elab", "Elab/ZetaBridge.lean")]
    assert a1["assurance_level"] == "T0"
    assert a1["t0_verified"] is True
    assert a1["t0_verification_mode"] == "t0_elaborated"
    assert a1["t0_receipt_url"] == f"/api/v1/t0/receipt?cone={ctx['cone_elab']}"

    a2 = amap[("bob/t0-replay", "Replay/ZetaBridge.lean")]
    assert a2["assurance_level"] == "T0"
    assert a2["t0_verified"] is True
    assert a2["t0_verification_mode"] == "t0_replayed"
    assert a2["t0_lane"] == "federated_replay"
    assert a2["t0_receipt_url"] == f"/api/v1/t0/receipt?cone={ctx['cone_replay']}"

    a3 = amap[("carol/t3-clean", "Clean/ZetaBridge.lean")]
    assert a3["assurance_level"] == "T3-transitive-clean"
    assert a3["t0_verified"] is False
    assert a3["t0_receipt_url"] is None
    assert a3["transitive_status"] == "transitive_clean"

    a4 = amap[("dave/t3-sorry", "Broken/ZetaBridge.lean")]
    assert a4["assurance_level"] == "T3-sorry"
    assert a4["t0_verified"] is False
    assert a4["transitive_status"] == "transitive_sorry"

    a5 = amap[("leanprover-community/mathlib4", "Mathlib/ZetaBridge.lean")]
    assert a5["assurance_level"] == "T5"
    assert a5["t0_verified"] is False
    assert a5["transitive_status"] == "unknown"


def test_search_typesearch_repos_decls_mcp_and_query_weighted_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _build_mini_corpus(tmp_path, monkeypatch)
    app = create_asgi_app(ctx["corpus_root"])

    # 1. GET /api/v1/search enriches all hits and honors t0_only=true
    st, _, body = asyncio.run(_call_asgi(app, "GET", "/api/v1/search", query="q=ZetaBridge&sorry_free=false&limit=10"))
    assert st == 200
    sdoc = json.loads(body)
    assert sdoc["count"] == 5
    levels_by_repo = {h["repo"]: h["assurance_level"] for h in sdoc["results"]}
    assert levels_by_repo["alice/t0-elab"] == "T0"
    assert levels_by_repo["bob/t0-replay"] == "T0"
    assert levels_by_repo["carol/t3-clean"] == "T3-transitive-clean"
    assert levels_by_repo["dave/t3-sorry"] == "T3-sorry"
    assert levels_by_repo["leanprover-community/mathlib4"] == "T5"

    st_t0, _, body_t0 = asyncio.run(_call_asgi(app, "GET", "/api/v1/search", query="q=ZetaBridge&t0_only=true&limit=10"))
    assert st_t0 == 200
    sdoc_t0 = json.loads(body_t0)
    assert sdoc_t0["t0_only"] is True
    assert sdoc_t0["count"] == 2
    assert {h["repo"] for h in sdoc_t0["results"]} == {"alice/t0-elab", "bob/t0-replay"}
    assert all(h["t0_verified"] is True and h["t0_receipt_url"].startswith("/api/v1/t0/receipt?cone=") for h in sdoc_t0["results"])

    # 2. GET /api/v1/typesearch: t0_only=true filters strictly; prefer_mathlib=true keeps mathlib4 first!
    st_ts, _, body_ts = asyncio.run(
        _call_asgi(app, "GET", "/api/v1/typesearch", query='q="zeta_bridge"&include_loogle=false&t0_only=true&limit=10')
    )
    assert st_ts == 200
    ts_t0 = json.loads(body_ts)
    assert ts_t0["t0_only"] is True
    assert ts_t0["count"] == 2
    assert {h["repo"] for h in ts_t0["hits"]} == {"alice/t0-elab", "bob/t0-replay"}

    st_pm, _, body_pm = asyncio.run(
        _call_asgi(app, "GET", "/api/v1/typesearch", query='q="zeta_bridge"&include_loogle=false&prefer_mathlib=true&limit=10')
    )
    assert st_pm == 200
    ts_pm = json.loads(body_pm)
    assert ts_pm["hits"][0]["repo"] == "leanprover-community/mathlib4"
    # Soft boost keeps T0 community hits ahead of unverified T3-clean / T3-sorry community hits
    non_core = [h for h in ts_pm["hits"] if h["repo"] != "leanprover-community/mathlib4"]
    assert non_core[0]["t0_verified"] is True
    assert non_core[1]["t0_verified"] is True

    # 3. POST /api/v1/typesearch/batch, POST /api/v1/search/hybrid, POST /api/v1/subgoal-retrieve with t0_only=true
    st_b, _, body_b = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/typesearch/batch",
            body=json.dumps({"queries": ['"zeta_bridge"'], "t0_only": True, "include_upstream": False}).encode(),
        )
    )
    assert st_b == 200
    bdoc = json.loads(body_b)
    assert bdoc["t0_only"] is True
    assert bdoc["count"] == 2
    assert all(h["t0_verified"] is True for h in bdoc["merged_hits"])

    st_h, _, body_h = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/search/hybrid",
            body=json.dumps({"query": "zeta_bridge", "t0_only": True, "include_upstream": False}).encode(),
        )
    )
    assert st_h == 200
    hdoc = json.loads(body_h)
    assert hdoc["t0_only"] is True
    assert all(h["t0_verified"] is True for h in hdoc["declarations"])
    assert all(m["t0_verified"] is True for m in hdoc["modules"])

    st_sg, _, body_sg = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/subgoal-retrieve",
            body=json.dumps({"queries": ['"zeta_bridge"'], "t0_only": True}).encode(),
        )
    )
    assert st_sg == 200
    sgdoc = json.loads(body_sg)
    assert sgdoc["t0_only"] is True
    assert all(h["t0_verified"] is True for h in sgdoc["directly_callable"] + sgdoc["external_reference"])

    # 4. POST /api/v1/decls/batch + env.get_decl + env.read_decls all carry assurance_level
    st_db, _, body_db = asyncio.run(
        _call_asgi(
            app,
            "POST",
            "/api/v1/decls/batch",
            body=json.dumps(
                {
                    "items": [
                        {"repo": "alice/t0-elab", "qualified_name": "Elab.zeta_bridge"},
                        {"repo": "carol/t3-clean", "qualified_name": "Clean.zeta_bridge_clean"},
                    ]
                }
            ).encode(),
        )
    )
    assert st_db == 200
    db_res = json.loads(body_db)["results"]
    assert db_res[0]["declaration"]["assurance_level"] == "T0"
    assert db_res[0]["declaration"]["t0_verified"] is True
    assert db_res[1]["declaration"]["assurance_level"] == "T3-transitive-clean"
    assert db_res[1]["declaration"]["t0_verified"] is False

    env = GigaLeanRLMEnv(ctx["corpus_root"], db_path=ctx["files_db"], decls_db_path=ctx["decls_db"])
    decl_id = db_res[0]["declaration"]["decl_id"]
    gd = env.get_decl(decl_id)
    assert gd["assurance_level"] == "T0"
    assert gd["t0_verified"] is True
    rd = env.read_decls("alice/t0-elab", "Elab/ZetaBridge.lean")
    assert rd["assurance_level"] == "T0"
    assert rd["t0_verified"] is True

    # 5. GET /api/v1/repos enriches per-repo T0 counts and supports t0_only=true
    st_rp, _, body_rp = asyncio.run(_call_asgi(app, "GET", "/api/v1/repos", query="t0_only=true"))
    assert st_rp == 200
    rp_doc = json.loads(body_rp)
    assert len(rp_doc["repositories"]) == 2
    assert {r["full_name"] for r in rp_doc["repositories"]} == {"alice/t0-elab", "bob/t0-replay"}
    assert all(r["t0_verified_files"] == 1 and r["t0_verified_pct"] == 100.0 and r["assurance_level"] == "T0" for r in rp_doc["repositories"])

    # 6. MCP tools: gigalean_t0_coverage, gigalean_t0_receipt, gigalean_search(t0_only=True), gigalean_repos(t0_only=True)
    core = GigaLeanMCPCore(ctx["corpus_root"])
    mcp_t0_search = core.call_tool("gigalean_search", {"query": "ZetaBridge", "t0_only": True})
    assert len(mcp_t0_search) == 2
    assert all(h["t0_verified"] is True for h in mcp_t0_search)

    mcp_cov = core.call_tool("gigalean_t0_coverage", {})
    assert mcp_cov["t0_verified_files"] == 2
    assert mcp_cov["t0_eligible_files"] == 3
    assert mcp_cov["t3_audited_repos"] == 4
    assert mcp_cov["t0_fully_verified_repos"] == 2
    assert mcp_cov["repo_weighted_t0_pct"] == 50.0
    assert mcp_cov["repo_fully_verified_pct"] == 50.0
    assert mcp_cov["verified_by_mode"]["t0_elaborated"] == 1
    assert mcp_cov["verified_by_mode"]["t0_replayed"] == 1
    # Hot query tracking was populated automatically by the searches above!
    assert mcp_cov["hot_files_tracked"] >= 2
    assert mcp_cov["hot_file_hits_total"] >= 2
    assert mcp_cov["query_weighted_t0_pct"] > 0.0

    mcp_rcpt_cone = core.call_tool("gigalean_t0_receipt", {"cone_sha256": ctx["cone_replay"]})
    assert mcp_rcpt_cone["verified"] is True
    assert mcp_rcpt_cone["lane"] == "federated_replay"

    mcp_rcpt_file = core.call_tool("gigalean_t0_receipt", {"repo": "alice/t0-elab", "path": "Elab/ZetaBridge.lean"})
    assert mcp_rcpt_file["t0_verified"] is True
    assert mcp_rcpt_file["cone_sha256"] == ctx["cone_elab"]

    # 7. GET /api/v1/t0/coverage returns query-weighted T0%, repo-weighted T0%, and T3 breakdown
    st_cov, _, body_cov = asyncio.run(_call_asgi(app, "GET", "/api/v1/t0/coverage"))
    assert st_cov == 200
    cov_api = json.loads(body_cov)
    assert cov_api["t3_transitive_clean_files"] == 3
    assert cov_api["t3_transitive_sorry_files"] == 1
    assert cov_api["t3_clean_pct_of_audited"] == 75.0
    assert cov_api["query_weighted_t0_pct"] > 0.0
    assert cov_api["verified_by_mode"] == {"t0_elaborated": 1, "t0_replayed": 1}


def test_four_lane_t0_queue_priority_and_sharding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Lane 0 (hot demand) > Lane 1 (verified_core/curated/papers) > Lane 2 (<=100 files) > Lane 3 (>100 files)."""
    t3_db = tmp_path / "t3.db"
    t0_db = tmp_path / "t0.db"
    analytics_db = tmp_path / "analytics.db"
    repos_json = tmp_path / "api" / "repos.json"
    init_t3_audit_db(t3_db)
    init_t0_receipts_db(t0_db)

    src = tmp_path / "src"

    def _make_repo(name: str, n_files: int) -> None:
        rdir = src / name.replace("/", "__")
        _write(rdir, "lean-toolchain", "leanprover/lean4:v4.37.1\n")
        _write(rdir, "lakefile.toml", f'name = "{name.split("/")[-1]}"\n[[lean_lib]]\nname = "Mod"\n')
        for i in range(n_files):
            _write(rdir, f"Mod/F{i}.lean", f"theorem t_{i} : {i} = {i} := rfl\n")
        rep = audit_repo_directory(rdir, full_name=name, head_sha="a" * 40)
        upsert_repo_t3_audit(t3_db, rep)

    # Create 5 unverified projects covering all 4 lanes:
    _make_repo("org/large-community", 105)   # Lane 3 (>100 files, community)
    _make_repo("org/small-community", 3)     # Lane 2 (<=100 files, community)
    _make_repo("org/curated-paper", 5)       # Lane 1 (curated + paper_count=2)
    _make_repo("org/hot-low", 2)             # Lane 0 (hot hits = 2)
    _make_repo("org/hot-top", 2)             # Lane 0 (hot hits = 10)

    _write(
        tmp_path,
        "api/repos.json",
        json.dumps(
            {
                "repositories": [
                    {"full_name": "org/large-community", "trust_level": "community", "paper_count": 0},
                    {"full_name": "org/small-community", "trust_level": "community", "paper_count": 0},
                    {"full_name": "org/curated-paper", "trust_level": "curated", "paper_count": 2},
                    {"full_name": "org/hot-low", "trust_level": "community", "paper_count": 0},
                    {"full_name": "org/hot-top", "trust_level": "community", "paper_count": 0},
                ]
            }
        ),
    )

    # Record hot search demand for Lane 0 repos
    record_search_hits(analytics_db, [("org/hot-low", "Mod/F0.lean")] * 2 + [("org/hot-top", "Mod/F0.lean")] * 10)
    hot = query_hot_files(analytics_db)
    assert hot[("org/hot-top", "Mod/F0.lean")] == 10
    assert hot[("org/hot-low", "Mod/F0.lean")] == 2

    q = select_unverified_t0_work_queue(
        t3_db,
        t0_db,
        analytics_db_path=analytics_db,
        repos_json_path=repos_json,
    )
    assert [it["repo"] for it in q] == [
        "org/hot-top",
        "org/hot-low",
        "org/curated-paper",
        "org/small-community",
        "org/large-community",
    ]
    assert [it["priority_lane"] for it in q] == [0, 0, 1, 2, 3]
    assert [it["priority_label"] for it in q] == [
        "lane0_hot_demand",
        "lane0_hot_demand",
        "lane1_core_curated_papers",
        "lane2_small_community",
        "lane3_large_community",
    ]
    assert q[0]["hot_hit_count"] == 10
    assert q[2]["paper_count"] == 2

    # Lane filter returns exact lane subset
    q_l1 = select_unverified_t0_work_queue(
        t3_db,
        t0_db,
        analytics_db_path=analytics_db,
        repos_json_path=repos_json,
        priority_lane=1,
    )
    assert [it["repo"] for it in q_l1] == ["org/curated-paper"]

    # Pool-affine sharding across 2 shards produces disjoint complete partition
    s0 = select_unverified_t0_work_queue(
        t3_db, t0_db, analytics_db_path=analytics_db, repos_json_path=repos_json, shard_index=0, shard_count=2
    )
    s1 = select_unverified_t0_work_queue(
        t3_db, t0_db, analytics_db_path=analytics_db, repos_json_path=repos_json, shard_index=1, shard_count=2
    )
    r0 = {it["repo"] for it in s0}
    r1 = {it["repo"] for it in s1}
    assert r0.isdisjoint(r1)
    assert r0 | r1 == {it["repo"] for it in q}

    # Verify GET /api/v1/t0/queue?priority_lane=0 via ASGI
    _write(tmp_path, "api/summary.json", json.dumps({"lean4_total_files": 117, "repository_count": 5}))
    _write(tmp_path, "api/domains.json", json.dumps({"domains": []}))
    _write(tmp_path, "index/manifest.json", json.dumps({"repositories": []}))
    _write(tmp_path, "index/domains.json", json.dumps({"domains": []}))
    monkeypatch.setenv("GIGALEAN_T3_DB", str(t3_db))
    monkeypatch.setenv("GIGALEAN_T0_RECEIPTS_DB", str(t0_db))
    monkeypatch.setenv("GIGALEAN_ANALYTICS_DB", str(analytics_db))
    monkeypatch.setenv("GIGALEAN_RATE_LIMIT_ENABLED", "0")

    app = create_asgi_app(tmp_path)
    st_q, _, body_q = asyncio.run(_call_asgi(app, "GET", "/api/v1/t0/queue", query="priority_lane=0"))
    assert st_q == 200
    qdoc = json.loads(body_q)
    assert qdoc["priority_lane"] == 0
    assert [it["repo"] for it in qdoc["queue"]] == ["org/hot-top", "org/hot-low"]
