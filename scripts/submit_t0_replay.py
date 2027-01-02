#!/usr/bin/env python3
"""Package built Lean 4 `.olean` witnesses and submit them to GigaLean's federated T0 kernel replay endpoint.

Designed for author CI pipelines (GitHub Actions) and local/lab machines:
  1. Computes deterministic Merkle dependency cone hashes (`cone_sha256`) for the project's
     clean Lean files via `gigalean.t3_audit.audit_repo_directory` (or reads them standalone).
  2. Packages freshly built `.olean` files (and optional `.lean` sources for server-side
     declaration header cross-checking) into a deterministic `.tar.gz` replay bundle.
  3. Attaches optional GitHub Actions OIDC attestation metadata (and JWT if `ACTIONS_ID_TOKEN_REQUEST_URL`
     is present) and POSTs to `POST /api/v1/t0/replay`.

GigaLean NEVER trusts client verification claims: the server replays every `.olean` inside
an offline `bwrap --unshare-all` sandbox with `(trustLevel := 0) (loadExts := false)`, audits
every constant for zero `unsafe` and standard axioms `{propext, Classical.choice, Quot.sound}`,
and mints an RFC 8032 `gigalean-ed25519-v1` receipt marked `verification_mode = "t0_replayed"`.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gigalean.t0_replay import build_olean_replay_bundle, discover_project_oleans
from gigalean.t3_audit import audit_repo_directory


def _detect_git_sha(project_dir: Path) -> str:
    env_sha = (os.environ.get("GITHUB_SHA") or "").strip()
    if env_sha:
        return env_sha
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(project_dir), stderr=subprocess.DEVNULL, text=True
        )
        return out.strip()
    except Exception:
        return ""


def _detect_toolchain(project_dir: Path) -> str:
    for p in (project_dir / "lean-toolchain", project_dir.parent / "lean-toolchain"):
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0].strip()
    return ""


def _fetch_github_oidc_token(audience: str) -> str:
    req_url = (os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL") or "").strip()
    req_tok = (os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN") or "").strip()
    if not req_url or not req_tok:
        return ""
    sep = "&" if "?" in req_url else "?"
    url = f"{req_url}{sep}audience={audience}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {req_tok}",
            "Accept": "application/json",
            "User-Agent": "gigalean-t0-certify/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("value") or "")
    except Exception:
        return ""


def _collect_github_oidc_metadata() -> dict[str, Any]:
    meta: dict[str, Any] = {}
    for env_k, out_k in (
        ("GITHUB_REPOSITORY", "repository"),
        ("GITHUB_SHA", "sha"),
        ("GITHUB_REF", "ref"),
        ("GITHUB_WORKFLOW_REF", "workflow_ref"),
        ("GITHUB_RUN_ID", "run_id"),
        ("GITHUB_ACTOR", "actor"),
    ):
        val = (os.environ.get(env_k) or "").strip()
        if val:
            meta[out_k] = val
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Submit built Lean 4 .olean bundle to GigaLean federated T0 kernel replay")
    parser.add_argument("--project-dir", default=".", help="Path to built Lake project directory")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="Repository owner/name")
    parser.add_argument("--project-root", default="", help="Relative Lake project root inside repo (empty for repo root)")
    parser.add_argument("--head-sha", default="", help="Pinned git commit SHA (defaults to GITHUB_SHA or git rev-parse HEAD)")
    parser.add_argument("--toolchain", default="", help="Pinned lean-toolchain string (auto-detected if omitted)")
    parser.add_argument("--modules", default="", help="Comma-separated Lean module names (default: all built .olean modules)")
    parser.add_argument("--include-sources", action="store_true", help="Bundle matching .lean sources for server-side header cross-check")
    parser.add_argument("--api-base", default=os.environ.get("GIGALEAN_API_BASE", "https://api.gigalean.org"), help="GigaLean API base URL")
    parser.add_argument("--api-key", default=os.environ.get("GIGALEAN_API_KEY", ""), help="X-GigaLean-Key bearer/worker key")
    parser.add_argument("--oidc-audience", default="https://api.gigalean.org", help="GitHub Actions OIDC audience")
    parser.add_argument("--dry-run", action="store_true", help="Build replay bundle and print metadata without uploading")
    args = parser.parse_args(argv)

    proj_dir = Path(args.project_dir).resolve()
    repo = args.repo.strip()
    if not repo or "/" not in repo:
        print("Error: --repo owner/name (or GITHUB_REPOSITORY) is required.", file=sys.stderr)
        return 2

    tc = args.toolchain.strip() or _detect_toolchain(proj_dir)
    if not tc:
        print("Error: lean-toolchain not found; pass --toolchain explicitly.", file=sys.stderr)
        return 2

    head_sha = args.head_sha.strip() or _detect_git_sha(proj_dir)
    mod_list = [m.strip() for m in args.modules.split(",") if m.strip()] or None
    lib_root, olean_items = discover_project_oleans(proj_dir, modules=mod_list)
    if not olean_items:
        print(f"Error: no built .olean files found under {proj_dir} (run `lake build` first).", file=sys.stderr)
        return 1

    # Compute local T3 cone hashes so replayed receipts bind directly to GigaLean's cone_sha256 index
    cone_hashes: dict[str, str] = {}
    mathlib_rev: str | None = None
    try:
        rep = audit_repo_directory(proj_dir, full_name=repo, head_sha=head_sha or None)
        for p in rep.get("projects") or []:
            if p.get("mathlib_rev"):
                mathlib_rev = str(p["mathlib_rev"])
                break
        for f in rep.get("files") or []:
            if f.get("t0_eligible") and f.get("cone_sha256"):
                mn = str(f.get("module_name") or "").strip()
                if mn:
                    cone_hashes[mn] = str(f["cone_sha256"])
    except Exception:
        pass

    bundle_bytes = build_olean_replay_bundle(
        proj_dir,
        modules=[m for m, _ in olean_items],
        include_sources=bool(args.include_sources),
    )

    oidc_meta = _collect_github_oidc_metadata()
    oidc_token = _fetch_github_oidc_token(args.oidc_audience) if not args.dry_run else ""

    payload: dict[str, Any] = {
        "repo": repo,
        "project_root": args.project_root.strip().strip("/"),
        "head_sha": head_sha,
        "lean_toolchain": tc,
        "mathlib_rev": mathlib_rev,
        "modules": [m for m, _ in olean_items],
        "cone_hashes": cone_hashes,
        "olean_bundle_b64": base64.b64encode(bundle_bytes).decode("ascii"),
    }
    if oidc_meta:
        payload["github_oidc"] = oidc_meta
    if oidc_token:
        payload["oidc_token"] = oidc_token

    if args.dry_run:
        summary = {
            "dry_run": True,
            "repo": repo,
            "head_sha": head_sha,
            "lean_toolchain": tc,
            "mathlib_rev": mathlib_rev,
            "lib_root": str(lib_root),
            "modules": [m for m, _ in olean_items][:50],
            "modules_count": len(olean_items),
            "cone_hashes_count": len(cone_hashes),
            "bundle_bytes": len(bundle_bytes),
            "oidc_meta_present": bool(oidc_meta),
        }
        print(json.dumps(summary, indent=2))
        return 0

    url = args.api_base.rstrip("/") + "/api/v1/t0/replay"
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "gigalean-t0-certify/1.0",
    }
    if args.api_key:
        headers["X-GigaLean-Key"] = args.api_key
    elif oidc_token:
        headers["Authorization"] = f"Bearer {oidc_token}"
    else:
        print(
            "Warning: neither --api-key nor GitHub Actions OIDC (permissions: id-token: write) detected; request may be rejected with 401.",
            file=sys.stderr,
        )

    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            print(json.dumps(body, indent=2))
            return 0 if body.get("ok") else 1
    except urllib.error.HTTPError as exc:
        err_text = exc.read().decode("utf-8", errors="replace")
        print(f"HTTP {exc.code} from {url}: {err_text}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Failed to submit replay bundle to {url}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
