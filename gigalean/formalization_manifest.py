"""Parser for mathlib-initiative/formalization.yaml (v0.4+) and fast declaration-to-paper resolver.

Provides:
- ``parse_formalization_yaml(text, manifest_path=...)``: extracts structured paper metadata
  (``paper_id``, ``title``, ``authors``, ``year``, ``source_url``, ``arxiv_id``, ``doi``,
  ``license``, ``axioms``, ``sorry_count``, ``review_status``, ``related_formalizations``)
  from root or nested ``formalization.yaml`` manifests.
- ``canonical_paper_url(paper_id, fallback_url=...)``: resolves arXiv / DOI / Zenodo /
  Hexagon / Palomar / AFP identifiers to direct paper URLs.
- ``PaperLinkResolver``: lightweight, snapshot-cached in-memory lookup that attaches
  ``paper_id``, ``paper_title``, ``paper_authors``, ``paper_url``, and ``paper_repo_url``
  to individual declarations and files in microseconds without modifying ``gigalean_decls.db``.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import re
from typing import Any

from .classifier import (
    classify_file,
    extract_repo_paper_ids,
    manifest_paper_id_for_dir,
    match_manifest_paper_dir,
)

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore

_ARXIV_ID_RE = re.compile(r"^(?:arxiv:)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+/\d{7})$", re.IGNORECASE)
_DOI_RE = re.compile(r"^(?:doi:)?(10\.\d{4,9}/[^\s]+)$", re.IGNORECASE)
_HEXAGON_RE = re.compile(r"^hexagon:([A-Za-z0-9._-]+)$", re.IGNORECASE)
_PALOMAR_RE = re.compile(r"^PALOMAR-\d{4}-\d{2}-\d{2}-\d+$", re.IGNORECASE)
_AFP_RE = re.compile(r"^AFP:([A-Za-z0-9_.-]+)$", re.IGNORECASE)


def canonical_paper_url(paper_id: str | None, fallback_url: str | None = None) -> str | None:
    """Derive a direct external paper URL (arXiv, DOI, AFP, Palomar) from a canonical paper_id."""
    pid = (paper_id or "").strip()
    if not pid:
        return (fallback_url or "").strip() or None
    m_arxiv = _ARXIV_ID_RE.match(pid)
    if m_arxiv:
        return f"https://arxiv.org/abs/{m_arxiv.group(1)}"
    m_doi = _DOI_RE.match(pid)
    if m_doi:
        return f"https://doi.org/{m_doi.group(1)}"
    m_afp = _AFP_RE.match(pid)
    if m_afp:
        return f"https://www.isa-afp.org/entries/{m_afp.group(1)}.html"
    m_pal = _PALOMAR_RE.match(pid)
    if m_pal:
        return f"https://palomar-registry.org/entry?id={pid}"
    m_hex = _HEXAGON_RE.match(pid)
    if m_hex:
        return f"https://isitsolved.com/papers/{m_hex.group(1)}"
    fb = (fallback_url or "").strip()
    return fb or None


def _clean_str_list(raw: Any, limit: int = 16, max_len: int = 140) -> list[str]:
    if not isinstance(raw, list):
        if isinstance(raw, str) and raw.strip():
            return [raw.strip()[:max_len]]
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, dict):
            val = str(item.get("name") or item.get("id") or item.get("title") or "").strip()
        else:
            val = str(item or "").strip()
        if val and val not in out:
            out.append(val[:max_len])
        if len(out) >= limit:
            break
    return out


def _normalize_source_paper_id(src: dict[str, Any], manifest_dir: str) -> tuple[str | None, str | None, str | None]:
    """Return ``(paper_id, arxiv_id, doi)`` from a formalization.yaml source entry."""
    arxiv_raw = str(src.get("arxiv") or "").strip()
    arxiv_ver = str(src.get("arxiv_version") or "").strip()
    doi_raw = str(src.get("doi") or "").strip()
    src_id = str(src.get("id") or "").strip()

    arxiv_id: str | None = None
    if arxiv_raw:
        m = _ARXIV_ID_RE.match(arxiv_raw)
        if m:
            arxiv_id = m.group(1)
    elif src_id:
        m = _ARXIV_ID_RE.match(src_id)
        if m:
            arxiv_id = m.group(1)

    doi: str | None = None
    if doi_raw:
        m = _DOI_RE.match(doi_raw)
        if m:
            doi = m.group(1)
    elif src_id:
        m = _DOI_RE.match(src_id)
        if m:
            doi = m.group(1)

    paper_id: str | None = None
    if arxiv_id:
        # Strip trailing vN for canonical grouping across versions (keep vN on URL)
        base_arxiv = re.sub(r"v\d+$", "", arxiv_id, flags=re.IGNORECASE)
        paper_id = f"arXiv:{base_arxiv}"
    elif doi:
        paper_id = f"doi:{doi}"
    elif manifest_dir:
        paper_id = manifest_paper_id_for_dir(manifest_dir)
    elif src_id:
        paper_id = src_id[:120]

    # Attach version to arxiv_id only for display/URL if explicitly provided
    if arxiv_id and arxiv_ver and not re.search(r"v\d+$", arxiv_id, re.IGNORECASE):
        if re.fullmatch(r"v\d+", arxiv_ver, re.IGNORECASE):
            arxiv_id = f"{arxiv_id}{arxiv_ver.lower()}"

    return paper_id, arxiv_id, doi


def parse_formalization_yaml(text: str, *, manifest_path: str = "formalization.yaml") -> dict[str, Any] | None:
    """Parse a ``formalization.yaml`` (v0.4 or legacy GigaLean export) into compact paper metadata."""
    if not text or not text.strip():
        return None
    if yaml is None:
        return None
    try:
        doc = yaml.safe_load(text)
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None

    clean_mpath = manifest_path.strip("/")
    manifest_dir = clean_mpath.rsplit("/formalization.yaml", 1)[0] if clean_mpath.endswith("/formalization.yaml") else ""

    project = doc.get("project") if isinstance(doc.get("project"), dict) else {}
    sources = doc.get("sources") if isinstance(doc.get("sources"), list) else []
    primary_src: dict[str, Any] = next((s for s in sources if isinstance(s, dict)), {})
    status = doc.get("status") if isinstance(doc.get("status"), dict) else {}
    review = doc.get("review") if isinstance(doc.get("review"), dict) else {}
    related_raw = doc.get("related_formalizations") if isinstance(doc.get("related_formalizations"), list) else []

    paper_id, arxiv_id, doi = _normalize_source_paper_id(primary_src, manifest_dir)
    # Fallback for older/simple formalization.yaml with top-level paper_id / title / author
    if not paper_id:
        top_pid = str(doc.get("paper_id") or "").strip()
        if top_pid:
            paper_id = top_pid[:120]
        elif manifest_dir:
            paper_id = manifest_paper_id_for_dir(manifest_dir)

    title = str(primary_src.get("title") or project.get("title") or doc.get("title") or "").strip()[:280]
    description = str(project.get("description") or doc.get("description") or "").strip()[:400]
    paper_authors = _clean_str_list(primary_src.get("authors"), limit=16)
    formalization_authors = _clean_str_list(project.get("authors") or doc.get("author"), limit=12)

    year_raw = primary_src.get("year") or doc.get("year")
    year: int | None = None
    if isinstance(year_raw, int) and 1800 <= year_raw <= 2100:
        year = year_raw
    elif isinstance(year_raw, str) and year_raw.strip().isdigit():
        yi = int(year_raw.strip())
        if 1800 <= yi <= 2100:
            year = yi

    source_url = str(primary_src.get("url") or "").strip()[:300] or None
    if not source_url and arxiv_id:
        source_url = f"https://arxiv.org/abs/{arxiv_id}"
    elif not source_url and doi:
        source_url = f"https://doi.org/{doi}"
    elif not source_url and paper_id:
        source_url = canonical_paper_url(paper_id)

    axioms = _clean_str_list(status.get("axioms"), limit=12, max_len=64)
    sorry_count: int | None = None
    if isinstance(status.get("sorry_count"), int):
        sorry_count = int(status["sorry_count"])

    review_status = str(review.get("status") or "").strip()[:48] or None
    license_name = str(project.get("license") or doc.get("license") or "").strip()[:64] or None
    schema_version = str(doc.get("version") or "").strip()[:24] or None

    related: list[str] = []
    for rel in related_raw[:8]:
        if isinstance(rel, dict):
            rid = str(rel.get("url") or rel.get("id") or "").strip()
            if rid:
                related.append(rid[:200])
        elif isinstance(rel, str) and rel.strip():
            related.append(rel.strip()[:200])

    # Optional explicit theorem/claim-to-paper mappings if a manifest provides them
    claim_map: dict[str, str] = {}
    for key in ("theorems", "claims", "results"):
        raw_claims = doc.get(key)
        if isinstance(raw_claims, list):
            for item in raw_claims[:128]:
                if isinstance(item, dict):
                    decl_name = str(item.get("lean_name") or item.get("declaration") or item.get("name") or "").strip()
                    label = str(item.get("paper_ref") or item.get("theorem") or item.get("label") or item.get("section") or "").strip()
                    if decl_name and label:
                        claim_map[decl_name[:180]] = label[:120]

    result: dict[str, Any] = {
        "manifest_path": clean_mpath,
        "manifest_dir": manifest_dir,
        "paper_id": paper_id,
    }
    if schema_version:
        result["schema_version"] = schema_version
    if title:
        result["title"] = title
    if description:
        result["description"] = description
    if paper_authors:
        result["authors"] = paper_authors
    if formalization_authors:
        result["formalization_authors"] = formalization_authors
    if year is not None:
        result["year"] = year
    if source_url:
        result["source_url"] = source_url
    if arxiv_id:
        result["arxiv_id"] = arxiv_id
    if doi:
        result["doi"] = doi
    if license_name:
        result["license"] = license_name
    if axioms:
        result["axioms"] = axioms
    if sorry_count is not None:
        result["sorry_count"] = sorry_count
    if review_status:
        result["review_status"] = review_status
    if related:
        result["related_formalizations"] = related
    if claim_map:
        result["claim_map"] = claim_map
    return result


class PaperLinkResolver:
    """Fast, read-only in-memory resolver from ``(repo, path, decl_name?)`` to paper metadata.

    Loads ``index/papers.jsonl.gz`` once per mtime/snapshot (~5-20 ms) and combines it with
    ``repo_map`` + ``classify_file`` / ``manifest_papers`` so declaration search responses can
    attach ``paper_id``, ``paper_title``, ``paper_authors``, and ``paper_url`` in microseconds.
    """

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = Path(repo_root).resolve()
        self._papers_mtime: float = -1.0
        self._by_repo_pid: dict[tuple[str, str], dict[str, Any]] = {}
        self._by_repo_single: dict[str, dict[str, Any]] = {}

    def _ensure_loaded(self) -> None:
        p = self.repo_root / "index" / "papers.jsonl.gz"
        if not p.is_file():
            self._papers_mtime = -1.0
            self._by_repo_pid = {}
            self._by_repo_single = {}
            return
        try:
            mtime = p.stat().st_mtime
        except OSError:
            return
        if mtime == self._papers_mtime:
            return
        by_repo_pid: dict[tuple[str, str], dict[str, Any]] = {}
        per_repo: dict[str, list[dict[str, Any]]] = {}
        try:
            with gzip.open(p, "rt", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    fn = str(rec.get("repo") or "")
                    pid = str(rec.get("paper_id") or "")
                    if fn and pid:
                        by_repo_pid[(fn, pid)] = rec
                        per_repo.setdefault(fn, []).append(rec)
        except Exception:
            return
        self._by_repo_pid = by_repo_pid
        self._by_repo_single = {fn: recs[0] for fn, recs in per_repo.items() if len(recs) == 1}
        self._papers_mtime = mtime

    def resolve(
        self,
        repo: str,
        path: str,
        repo_meta: dict[str, Any] | None = None,
        *,
        decl_name: str | None = None,
    ) -> dict[str, Any] | None:
        """Resolve paper metadata for a file or declaration; returns ``None`` if not paper-linked."""
        if not repo:
            return None
        self._ensure_loaded()
        rmeta = repo_meta or {}

        # 1. Exact nested formalization.yaml directory match (if present on repo metadata)
        manifest_papers = rmeta.get("manifest_papers") if isinstance(rmeta.get("manifest_papers"), dict) else {}
        manifest_dirs = rmeta.get("manifest_paper_dirs") or [k for k in manifest_papers.keys() if k]
        matched_mdir = match_manifest_paper_dir(manifest_dirs, path) if (manifest_dirs and path) else None
        m_info: dict[str, Any] | None = None
        if matched_mdir is not None and matched_mdir in manifest_papers:
            m_info = manifest_papers[matched_mdir]
        elif not manifest_dirs and "" in manifest_papers:
            m_info = manifest_papers[""]

        # 2. Path-level paper_id via classifier (respects Comparison/ exclusion on multi-paper repos)
        pid: str | None = None
        if m_info and m_info.get("paper_id"):
            pid = str(m_info["paper_id"])
        elif path:
            try:
                _, _, c_pid, _ = classify_file(rmeta if rmeta else {"full_name": repo}, path)
                pid = c_pid
            except Exception:
                pid = None

        # 3. Single-paper repo fallback (ONLY when the repo does NOT use nested manifest dirs,
        #    so Comparison/ files outside manifest dirs stay unlinked as requested!)
        paper_rec = self._by_repo_pid.get((repo, pid)) if pid else None
        if not pid and not manifest_dirs:
            single = self._by_repo_single.get(repo)
            if single is not None:
                paper_rec = single
                pid = str(single.get("paper_id") or "") or None
            elif rmeta:
                rpids = extract_repo_paper_ids(rmeta)
                if len(rpids) == 1:
                    pid = rpids[0]
                    paper_rec = self._by_repo_pid.get((repo, pid))

        if not pid and not m_info:
            return None

        title = (
            (m_info or {}).get("title")
            or (paper_rec or {}).get("title")
            or None
        )
        authors = (
            (m_info or {}).get("authors")
            or (paper_rec or {}).get("authors")
            or None
        )
        year = (m_info or {}).get("year") if (m_info and m_info.get("year") is not None) else (paper_rec or {}).get("year")
        paper_repo_url = (paper_rec or {}).get("url") or None
        source_url = (
            (m_info or {}).get("source_url")
            or (paper_rec or {}).get("source_url")
            or canonical_paper_url(pid, fallback_url=paper_repo_url)
        )

        out: dict[str, Any] = {
            "paper_id": pid,
            "paper_url": source_url,
        }
        if paper_repo_url and paper_repo_url != source_url:
            out["paper_repo_url"] = paper_repo_url
        if title:
            out["paper_title"] = title
        if authors:
            out["paper_authors"] = authors
        if year is not None:
            out["paper_year"] = year
        if decl_name and m_info and isinstance(m_info.get("claim_map"), dict):
            ref = m_info["claim_map"].get(decl_name) or m_info["claim_map"].get(decl_name.rsplit(".", 1)[-1])
            if ref:
                out["paper_ref"] = ref
        return out
