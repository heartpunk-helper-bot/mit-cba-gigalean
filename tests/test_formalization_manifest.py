"""Tests for formalization.yaml v0.4 parsing, rich papers_fts search, and declaration-level paper links."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path

import pytest

from gigalean.formalization_manifest import (
    PaperLinkResolver,
    canonical_paper_url,
    parse_formalization_yaml,
)
from gigalean.indexer import _reconcile_all_shards, build_sqlite_fts, write_repo_shards
from gigalean.rlm_env import GigaLeanRLMEnv

SAMPLE_FORMALIZATION_YAML = """
version: "v0.4"

project:
  name: "arxiv-2606.21698"
  description: "Lean 4 formalization of symbolic SOS and syncrete bisimulation."
  authors:
    - "Sophie Smithburg (heartpunk)"
  license: "Apache-2.0"

sources:
  - title: "Correct and Complete Symbolic Execution for Free"
    authors:
      - "Erik Voogd"
      - "Einar Broch Johnsen"
      - "Alexandra Silva"
    id: "arxiv:2606.21698"
    type: "article"
    relationship: "formalizes"
    year: 2026
    url: "https://arxiv.org/abs/2606.21698v1"
    arxiv: "2606.21698"
    arxiv_version: "v1"

related_formalizations:
  - id: "https://github.com/google-deepmind/formal-papers"
    relationship: "builds-on"

status:
  axioms:
    - propext
    - Quot.sound
  sorry_count: 0

review:
  status: "agent-reviewed"

theorems:
  - lean_name: "SymEx.finitePathCompleteness"
    paper_ref: "Theorem 4.2"
"""


def test_parse_formalization_yaml_v04() -> None:
    meta = parse_formalization_yaml(
        SAMPLE_FORMALIZATION_YAML,
        manifest_path="arxiv/2606.21698/formalization.yaml",
    )
    assert meta is not None
    assert meta["paper_id"] == "arXiv:2606.21698"
    assert meta["arxiv_id"] == "2606.21698v1"
    assert meta["title"] == "Correct and Complete Symbolic Execution for Free"
    assert meta["authors"] == ["Erik Voogd", "Einar Broch Johnsen", "Alexandra Silva"]
    assert meta["year"] == 2026
    assert meta["source_url"] == "https://arxiv.org/abs/2606.21698v1"
    assert meta["axioms"] == ["propext", "Quot.sound"]
    assert meta["sorry_count"] == 0
    assert meta["review_status"] == "agent-reviewed"
    assert meta["claim_map"]["SymEx.finitePathCompleteness"] == "Theorem 4.2"


def test_canonical_paper_url_variants() -> None:
    assert canonical_paper_url("arXiv:2606.21698") == "https://arxiv.org/abs/2606.21698"
    assert canonical_paper_url("doi:10.5281/zenodo.25774907") == "https://doi.org/10.5281/zenodo.25774907"
    assert canonical_paper_url("AFP:JinjaThreads") == "https://www.isa-afp.org/entries/JinjaThreads.html"
    assert canonical_paper_url("PALOMAR-2026-12-05-000036") == "https://palomar-registry.org/entry?id=PALOMAR-2026-12-05-000036"
    assert canonical_paper_url("hexagon:2612.00034v1") == "https://isitsolved.com/papers/2612.00034v1"


def test_papers_fts_rich_metadata_and_declaration_paper_resolver(tmp_path: Path) -> None:
    parsed = parse_formalization_yaml(
        SAMPLE_FORMALIZATION_YAML,
        manifest_path="arxiv/2606.21698/formalization.yaml",
    )
    assert parsed is not None
    repo_cfg = {
        "full_name": "heartpunk/formalized-papers",
        "tier": "formalized-papers",
        "proof_assistant": "lean4",
        "default_domain": "computer-science-verification",
        "manifest_paper_dirs": ["arxiv/2606.21698"],
        "manifest_papers": {"arxiv/2606.21698": parsed},
    }
    paths = [
        "arxiv/2606.21698/SymEx/Completeness.lean",
        "Comparison/Boundaries.lean",
    ]
    shard_info = write_repo_shards(tmp_path, repo_cfg, paths)
    repo_rec = {
        **repo_cfg,
        "head_sha": "2ba2861401472e4b244721f1b3814d409e166860",
        "default_branch": "main",
        "formal_files": len(paths),
        **shard_info,
    }
    _reconcile_all_shards(tmp_path, [repo_rec])

    # Verify rich paper fields persisted to index/papers.jsonl.gz
    papers = [
        json.loads(line)
        for line in gzip.open(tmp_path / "index" / "papers.jsonl.gz", "rt", encoding="utf-8")
        if line.strip()
    ]
    assert len(papers) == 1
    assert papers[0]["paper_id"] == "arXiv:2606.21698"
    assert papers[0]["title"] == "Correct and Complete Symbolic Execution for Free"
    assert papers[0]["source_url"] == "https://arxiv.org/abs/2606.21698v1"
    assert "Alexandra Silva" in papers[0]["authors"]

    # Build manifest + FTS5 and verify paper search matches by title and author!
    manifest = {
        "generated_at_utc": "2026-12-30T00:00:00Z",
        "papers_shard": "index/papers.jsonl.gz",
        "shards": [{"repo": "heartpunk/formalized-papers", "trust_level": "curated", "files": shard_info["shard_files"]}],
    }
    (tmp_path / "index" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "api").mkdir(exist_ok=True)
    (tmp_path / "api" / "repos.json").write_text(json.dumps({"repositories": [repo_rec]}), encoding="utf-8")
    build_sqlite_fts(tmp_path, force=True)

    rlm = GigaLeanRLMEnv(tmp_path)
    by_title = rlm.papers("Symbolic Execution for Free")
    assert len(by_title) == 1
    assert by_title[0]["paper_id"] == "arXiv:2606.21698"
    assert by_title[0]["title"] == "Correct and Complete Symbolic Execution for Free"
    assert by_title[0]["source_url"] == "https://arxiv.org/abs/2606.21698v1"

    by_author = rlm.papers("Alexandra Silva")
    assert len(by_author) == 1
    assert by_author[0]["paper_id"] == "arXiv:2606.21698"

    # Verify declaration-level PaperLinkResolver attaches rich links inside manifest dir
    # and keeps Comparison/ declarations unlinked (not falsely tagged as a paper)!
    resolver = PaperLinkResolver(tmp_path)
    link = resolver.resolve(
        "heartpunk/formalized-papers",
        "arxiv/2606.21698/SymEx/Completeness.lean",
        repo_rec,
        decl_name="SymEx.finitePathCompleteness",
    )
    assert link is not None
    assert link["paper_id"] == "arXiv:2606.21698"
    assert link["paper_title"] == "Correct and Complete Symbolic Execution for Free"
    assert link["paper_url"] == "https://arxiv.org/abs/2606.21698v1"
    assert link["paper_ref"] == "Theorem 4.2"
    assert link["paper_repo_url"].endswith("/tree/2ba2861401472e4b244721f1b3814d409e166860/arxiv/2606.21698")

    cmp_link = resolver.resolve(
        "heartpunk/formalized-papers",
        "Comparison/Boundaries.lean",
        repo_rec,
        decl_name="Comparison.boundaryCheck",
    )
    assert cmp_link is None


@pytest.mark.parametrize("legacy_cache", [False, True])
def test_search_papers_by_doi_in_source_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy_cache: bool
) -> None:
    # Nested journal packages retain their path-derived paper ID, even when the
    # source URL carries a DOI instead of the manifest's short source ID.
    package = "journals/next-700-memory-models"
    parsed = parse_formalization_yaml(
        'version: "v0.4"\n'
        'sources:\n'
        '  - title: Compositional Symbolic Execution for the Next 700 Memory Models\n'
        '    id: next-700-memory-models\n'
        '    type: article\n'
        '    relationship: formalizes\n'
        '    url: https://doi.org/10.1145/3763151\n',
        manifest_path=f"{package}/formalization.yaml",
    )
    assert parsed is not None
    repo_cfg = {
        "full_name": "heartpunk/formalized-papers",
        "tier": "formalized-papers",
        "proof_assistant": "lean4",
        "default_domain": "computer-science-verification",
        "manifest_paper_dirs": [package],
        "manifest_papers": {package: parsed},
    }
    shard_info = write_repo_shards(tmp_path, repo_cfg, [f"{package}/Example.lean"])
    repo_rec = {
        **repo_cfg,
        "head_sha": "8e83561cdafc31bc3a4213dae46872b6ba5ff128",
        "default_branch": "main",
        "formal_files": 1,
        **shard_info,
    }
    _reconcile_all_shards(tmp_path, [repo_rec])
    (tmp_path / "index" / "manifest.json").write_text(
        json.dumps({
            "papers_shard": "index/papers.jsonl.gz",
            "shards": [{"repo": repo_cfg["full_name"], "trust_level": "curated",
                        "files": shard_info["shard_files"]}],
        }),
        encoding="utf-8",
    )
    (tmp_path / "api").mkdir(exist_ok=True)
    (tmp_path / "api" / "repos.json").write_text(
        json.dumps({"repositories": [repo_rec]}), encoding="utf-8"
    )
    db_path = build_sqlite_fts(tmp_path, force=True)
    if legacy_cache:
        # Reproduce the old FTS schema with an unchanged manifest signature.
        with sqlite3.connect(db_path) as conn:
            schema = conn.execute("SELECT sql FROM sqlite_master WHERE name='papers_fts'").fetchone()[0]
            rows = conn.execute("SELECT * FROM papers_fts").fetchall()
            conn.execute("DROP TABLE papers_fts")
            conn.execute(schema.replace("source_url,", "source_url UNINDEXED,"))
            conn.executemany("INSERT INTO papers_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)

    monkeypatch.setenv("GIGALEAN_ROOT", str(tmp_path))
    from gigalean.asgi_app import ProductionGigaLeanRuntime

    hits = ProductionGigaLeanRuntime(tmp_path).papers_fast("10.1145/3763151")
    assert len(hits) == 1
    assert hits[0]["repo"] == repo_cfg["full_name"]
    assert hits[0]["paper_id"] == "journal:next-700-memory-models"
    assert hits[0]["url"].endswith(f"/tree/{repo_rec['head_sha']}/{package}")
    assert GigaLeanRLMEnv(tmp_path).papers("10.1145/3763151")[0]["paper_id"] == hits[0]["paper_id"]
