from __future__ import annotations

import difflib
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


BASELINE_COMMIT_MESSAGE = "chore: initialize better-code-review baseline"


class GitError(RuntimeError):
    """Raised when a Git command needed by the review server fails."""


@dataclass(frozen=True)
class Change:
    path: str
    index_status: str
    worktree_status: str
    kind: str
    state: str
    old_path: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)


def prepare_repository(path: str | os.PathLike[str]) -> "GitRepo":
    """Return a GitRepo, initializing a baseline commit when needed."""
    workdir = Path(path).resolve()
    if not workdir.exists():
        raise GitError(f"Repository path does not exist: {workdir}")
    if not workdir.is_dir():
        raise GitError(f"Repository path is not a directory: {workdir}")

    root_result = _run_git_at(workdir, ["rev-parse", "--show-toplevel"], check=False)
    if root_result.returncode != 0:
        _run_git_at(workdir, ["init"], check=True)
        root = workdir
    else:
        root = Path(root_result.stdout.strip()).resolve()

    repo = GitRepo(root)
    if not repo.has_head():
        repo.create_baseline_commit()
    return repo


def _run_git_at(
    path: Path,
    args: list[str],
    *,
    check: bool,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        ["git", "-C", str(path), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if check and completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip()
        raise GitError(message or f"git {' '.join(args)} failed")
    return completed


def _decode_git_path(path: str) -> str:
    return path.replace("\\", "/")


class GitRepo:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def has_head(self) -> bool:
        return self._git(["rev-parse", "--verify", "HEAD"], check=False).returncode == 0

    def create_baseline_commit(self) -> None:
        self._git(["add", "-A"], check=True)
        env = os.environ.copy()
        env.setdefault("GIT_AUTHOR_NAME", "Better Code Review")
        env.setdefault("GIT_AUTHOR_EMAIL", "better-code-review@local")
        env.setdefault("GIT_COMMITTER_NAME", "Better Code Review")
        env.setdefault("GIT_COMMITTER_EMAIL", "better-code-review@local")
        self._git(
            ["commit", "--allow-empty", "--no-verify", "-m", BASELINE_COMMIT_MESSAGE],
            check=True,
            env=env,
        )

    def list_changes(self) -> list[Change]:
        completed = self._git(
            ["status", "--porcelain=v1", "-z", "-uall"],
            check=True,
        )
        records = [record for record in completed.stdout.split("\0") if record]
        changes: list[Change] = []
        index = 0
        while index < len(records):
            record = records[index]
            if len(record) < 4:
                index += 1
                continue

            xy = record[:2]
            path = _decode_git_path(record[3:])
            old_path = None
            if xy[0] in {"R", "C"} or xy[1] in {"R", "C"}:
                index += 1
                if index < len(records):
                    old_path = _decode_git_path(records[index])

            changes.append(
                Change(
                    path=path,
                    index_status=xy[0],
                    worktree_status=xy[1],
                    kind=self._kind_for_status(xy),
                    state=self._state_for_status(xy),
                    old_path=old_path,
                )
            )
            index += 1

        return sorted(changes, key=lambda item: (item.state != "pending", item.path.lower()))

    def get_file_review(self, path: str) -> dict[str, Any]:
        clean_path = self._clean_relative_path(path)
        change = self._find_change(clean_path)
        old_path = change.old_path if change and change.old_path else clean_path

        old_bytes = self._read_head_file(old_path) if self._exists_in_head(old_path) else b""
        new_bytes = self._read_worktree_file(clean_path)

        old_text, old_binary = self._decode_file(old_bytes)
        new_text, new_binary = self._decode_file(new_bytes)
        is_binary = old_binary or new_binary

        rows = [] if is_binary else self._diff_rows(old_text, new_text)
        return {
            "path": clean_path,
            "change": change.to_dict() if change else None,
            "oldText": "" if is_binary else old_text,
            "newText": "" if is_binary else new_text,
            "isBinary": is_binary,
            "rows": rows,
        }

    def accept_file(self, path: str) -> None:
        clean_path = self._clean_relative_path(path)
        self._git(["add", "-A", "--", clean_path], check=True)

    def discard_file(self, path: str) -> None:
        clean_path = self._clean_relative_path(path)
        change = self._find_change(clean_path)
        if change and change.old_path and self._exists_in_head(change.old_path):
            self._git(["restore", "--staged", "--worktree", "--", change.old_path], check=False)
            self._git(["restore", "--staged", "--", clean_path], check=False)
            self._git(["clean", "-f", "--", clean_path], check=True)
            return

        if self._exists_in_head(clean_path):
            restored = self._git(
                ["restore", "--staged", "--worktree", "--", clean_path],
                check=False,
            )
            if restored.returncode != 0:
                self._git(["reset", "--", clean_path], check=False)
                self._git(["checkout", "--", clean_path], check=True)
            return

        self._git(["restore", "--staged", "--", clean_path], check=False)
        self._git(["rm", "--cached", "--ignore-unmatch", "--", clean_path], check=False)
        self._git(["clean", "-f", "--", clean_path], check=True)

    def accept_all(self) -> None:
        self._git(["add", "-A"], check=True)

    def discard_all(self) -> None:
        for change in self.list_changes():
            self.discard_file(change.path)

    def status_payload(self) -> dict[str, Any]:
        changes = self.list_changes()
        return {
            "repo": str(self.root),
            "changes": [change.to_dict() for change in changes],
            "pendingCount": sum(1 for change in changes if change.state == "pending"),
            "acceptedCount": sum(1 for change in changes if change.state == "accepted"),
        }

    def _git(
        self,
        args: list[str],
        *,
        check: bool,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return _run_git_at(self.root, args, check=check, env=env)

    def _git_bytes(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        completed = subprocess.run(
            ["git", "-C", str(self.root), *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return completed

    def _clean_relative_path(self, path: str) -> str:
        if not path:
            raise GitError("Missing file path")
        raw = Path(path.replace("\\", "/"))
        if raw.is_absolute() or ".." in raw.parts:
            raise GitError(f"Unsafe file path: {path}")

        candidate = (self.root / raw).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise GitError(f"File is outside the repository: {path}") from exc
        return raw.as_posix()

    def _find_change(self, path: str) -> Change | None:
        for change in self.list_changes():
            if change.path == path:
                return change
        return None

    def _exists_in_head(self, path: str) -> bool:
        return self._git(["cat-file", "-e", f"HEAD:{path}"], check=False).returncode == 0

    def _read_head_file(self, path: str) -> bytes:
        completed = self._git_bytes(["show", f"HEAD:{path}"])
        if completed.returncode != 0:
            return b""
        return completed.stdout

    def _read_worktree_file(self, path: str) -> bytes:
        target = (self.root / path).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise GitError(f"File is outside the repository: {path}") from exc
        if not target.exists() or target.is_dir():
            return b""
        return target.read_bytes()

    @staticmethod
    def _decode_file(data: bytes) -> tuple[str, bool]:
        if not data:
            return "", False
        if b"\x00" in data[:8192]:
            return "", True
        for encoding in ("utf-8-sig", "utf-16"):
            try:
                return data.decode(encoding), False
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace"), False

    @staticmethod
    def _diff_rows(old_text: str, new_text: str) -> list[dict[str, int | str | None]]:
        old_lines = old_text.splitlines()
        new_lines = new_text.splitlines()
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
        rows: list[dict[str, int | str | None]] = []

        for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
            old_chunk = old_lines[old_start:old_end]
            new_chunk = new_lines[new_start:new_end]
            if tag == "equal":
                for offset, (old_line, new_line) in enumerate(zip(old_chunk, new_chunk)):
                    rows.append(
                        {
                            "type": "equal",
                            "oldNo": old_start + offset + 1,
                            "newNo": new_start + offset + 1,
                            "old": old_line,
                            "new": new_line,
                        }
                    )
                continue

            max_length = max(len(old_chunk), len(new_chunk))
            for offset in range(max_length):
                has_old = offset < len(old_chunk)
                has_new = offset < len(new_chunk)
                row_type = "replace" if has_old and has_new else "delete" if has_old else "insert"
                rows.append(
                    {
                        "type": row_type,
                        "oldNo": old_start + offset + 1 if has_old else None,
                        "newNo": new_start + offset + 1 if has_new else None,
                        "old": old_chunk[offset] if has_old else "",
                        "new": new_chunk[offset] if has_new else "",
                    }
                )
        return rows

    @staticmethod
    def _kind_for_status(xy: str) -> str:
        if xy == "??":
            return "untracked"
        if "D" in xy:
            return "deleted"
        if "R" in xy:
            return "renamed"
        if "C" in xy:
            return "copied"
        if "A" in xy:
            return "added"
        return "modified"

    @staticmethod
    def _state_for_status(xy: str) -> str:
        if xy == "??" or xy[1] != " ":
            return "pending"
        return "accepted"
