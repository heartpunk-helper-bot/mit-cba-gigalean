"""Exercise chunked publishing against an isolated, real Git remote."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from chunked_push import chunked_commit_and_push


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _configure_worktree(root: Path) -> None:
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "commit.gpgsign", "false")


def test_chunked_push_recovers_from_conflicting_rebase(tmp_path, monkeypatch) -> None:
    # Keep the test independent of deployment credentials.
    monkeypatch.delenv("FORGEJO_TOKEN", raising=False)
    remote = tmp_path / "remote.git"
    sync = tmp_path / "sync"
    writer = tmp_path / "writer"
    _git(tmp_path, "init", "--bare", "--initial-branch=main", str(remote))
    _git(tmp_path, "clone", str(remote), str(sync))
    _configure_worktree(sync)
    (sync / "index.txt").write_text("initial\n")
    _git(sync, "add", "index.txt")
    _git(sync, "commit", "-m", "initial index")
    _git(sync, "push", "-u", "origin", "main")

    _git(tmp_path, "clone", str(remote), str(writer))
    _configure_worktree(writer)
    (writer / "index.txt").write_text("concurrent update\n")
    (writer / "unrelated.txt").write_text("preserve this\n")
    _git(writer, "add", ".")
    _git(writer, "commit", "-m", "concurrent upstream update")
    concurrent_sha = _git(writer, "rev-parse", "HEAD")
    _git(writer, "push", "origin", "main")

    (sync / "index.txt").write_text("fresh sync output\n")
    (sync / "new-index.txt").write_text("second batch\n")
    published = chunked_commit_and_push(sync, max_bytes=1)

    assert len(published) == 2
    assert _git(remote, "rev-parse", "main") == published[-1]
    assert _git(sync, "rev-parse", "HEAD") == published[-1]
    _git(remote, "merge-base", "--is-ancestor", concurrent_sha, "main")
    # Preserve the helper's existing conflict policy: fresh generated data wins.
    assert _git(remote, "show", "main:index.txt") == "fresh sync output"
    assert _git(remote, "show", "main:new-index.txt") == "second batch"
    assert _git(remote, "show", "main:unrelated.txt") == "preserve this"
    assert not _git(sync, "status", "--porcelain")
