from __future__ import annotations

import difflib
import os
import shutil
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


def _unified_range_start(start: int, count: int) -> int:
    if count == 0:
        return start
    return start + 1


def _format_unified_range(start: int, count: int) -> str:
    beginning = _unified_range_start(start, count)
    if count == 1:
        return str(beginning)
    return f"{beginning},{count}"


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

    def list_project_files(self, changes: list[Change] | None = None) -> list[str]:
        completed = self._git(
            ["ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            check=True,
        )
        paths = {_decode_git_path(record) for record in completed.stdout.split("\0") if record}
        review_changes = changes if changes is not None else self.list_changes()
        for change in review_changes:
            paths.add(change.path)
        return sorted(paths, key=str.lower)

    def get_file_review(self, path: str) -> dict[str, Any]:
        clean_path = self._clean_relative_path(path)
        change = self._find_change(clean_path)
        old_path = change.old_path if change and change.old_path else clean_path

        new_bytes = self._read_worktree_file(clean_path)
        if change and change.state == "pending":
            old_bytes = self._read_review_base_file(old_path)
        else:
            old_bytes = new_bytes

        old_text, old_binary = self._decode_file(old_bytes)
        new_text, new_binary = self._decode_file(new_bytes)
        is_binary = old_binary or new_binary

        diff = {"rows": [], "blocks": []} if is_binary else self._diff_text(old_text, new_text)
        return {
            "path": clean_path,
            "change": change.to_dict() if change else None,
            "oldText": "" if is_binary else old_text,
            "newText": "" if is_binary else new_text,
            "isBinary": is_binary,
            "rows": diff["rows"],
            "blocks": diff["blocks"],
        }

    def accept_file(self, path: str) -> None:
        clean_path = self._clean_relative_path(path)
        self._git(["add", "-A", "--", clean_path], check=True)

    def accept_block(self, path: str, block_id: int) -> None:
        clean_path = self._clean_relative_path(path)
        patch = self._patch_for_block(clean_path, block_id)
        self._git_apply(patch, ["--cached", "--unidiff-zero"])

    def discard_file(self, path: str) -> None:
        clean_path = self._clean_relative_path(path)
        change = self._find_change(clean_path)
        if change and change.state == "pending":
            self._discard_pending_file(clean_path, change)
            return

        self._discard_file_to_head(clean_path, change)

    def discard_block(self, path: str, block_id: int) -> None:
        clean_path = self._clean_relative_path(path)
        patch = self._patch_for_block(clean_path, block_id)
        self._git_apply(patch, ["--reverse", "--unidiff-zero"])

    def accept_all(self) -> None:
        self._git(["add", "-A"], check=True)

    def discard_all(self) -> None:
        for change in self.list_changes():
            self._discard_file_to_head(change.path, change)

    def status_payload(self) -> dict[str, Any]:
        changes = self.list_changes()
        return {
            "repo": str(self.root),
            "files": self.list_project_files(changes),
            "changes": [change.to_dict() for change in changes],
            "pendingCount": sum(1 for change in changes if change.state == "pending"),
            "acceptedCount": sum(1 for change in changes if change.state == "accepted"),
        }

    def _discard_pending_file(self, clean_path: str, change: Change) -> None:
        if change.kind == "untracked":
            self._git(["restore", "--staged", "--", clean_path], check=False)
            self._remove_worktree_path(clean_path)
            return

        restored = self._git(["restore", "--worktree", "--", clean_path], check=False)
        if restored.returncode == 0:
            return

        if self._exists_in_index(clean_path):
            self._git(["checkout-index", "-f", "--", clean_path], check=True)
            return

        self._remove_worktree_path(clean_path)

    def _discard_file_to_head(self, clean_path: str, change: Change | None = None) -> None:
        if change and change.old_path and self._exists_in_head(change.old_path):
            self._git(["restore", "--staged", "--worktree", "--", change.old_path], check=False)
            self._git(["restore", "--staged", "--", clean_path], check=False)
            self._remove_worktree_path(clean_path)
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
        self._remove_worktree_path(clean_path)

    def _remove_worktree_path(self, path: str) -> None:
        self._git(["clean", "-fd", "--", path], check=False)
        target = (self.root / path).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise GitError(f"File is outside the repository: {path}") from exc

        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)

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

    def _git_apply(self, patch: str, args: list[str]) -> None:
        completed = subprocess.run(
            ["git", "-C", str(self.root), "apply", *args, "-"],
            input=patch.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if completed.returncode != 0:
            message = completed.stderr.decode("utf-8", errors="replace").strip()
            message = message or completed.stdout.decode("utf-8", errors="replace").strip()
            raise GitError(message or "git apply failed")

    def _clean_relative_path(self, path: str) -> str:
        if not path:
            raise GitError("Missing file path")
        raw = Path(path.replace("\\", "/"))
        if raw.as_posix() == "." or raw.is_absolute() or ".." in raw.parts:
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

    def _exists_in_index(self, path: str) -> bool:
        return self._git(["cat-file", "-e", f":{path}"], check=False).returncode == 0

    def _read_head_file(self, path: str) -> bytes:
        completed = self._git_bytes(["show", f"HEAD:{path}"])
        if completed.returncode != 0:
            return b""
        return completed.stdout

    def _read_index_file(self, path: str) -> bytes:
        completed = self._git_bytes(["show", f":{path}"])
        if completed.returncode != 0:
            return b""
        return completed.stdout

    def _read_review_base_file(self, path: str) -> bytes:
        if self._exists_in_index(path):
            return self._read_index_file(path)
        if self._exists_in_head(path):
            return self._read_head_file(path)
        return b""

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

    def _patch_for_block(self, path: str, block_id: int) -> str:
        change = self._find_change(path)
        old_path = change.old_path if change and change.old_path else path
        old_bytes = self._read_review_base_file(old_path)
        new_bytes = self._read_worktree_file(path)
        old_text, old_binary = self._decode_file(old_bytes)
        new_text, new_binary = self._decode_file(new_bytes)
        if old_binary or new_binary:
            raise GitError("Cannot apply a single block operation to a binary file")

        diff = self._diff_text(old_text, new_text)
        block = next((item for item in diff["blocks"] if item["id"] == block_id), None)
        if block is None:
            raise GitError(f"Diff block not found: {block_id}")
        return self._build_block_patch(
            path,
            block,
            base_exists=self._exists_in_index(old_path) or self._exists_in_head(old_path),
            worktree_exists=(self.root / path).exists(),
        )

    @classmethod
    def _diff_rows(cls, old_text: str, new_text: str) -> list[dict[str, int | str | None]]:
        return cls._diff_text(old_text, new_text)["rows"]

    @staticmethod
    def _diff_text(old_text: str, new_text: str) -> dict[str, list[dict[str, Any]]]:
        old_lines = old_text.splitlines()
        new_lines = new_text.splitlines()
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
        rows: list[dict[str, int | str | None]] = []
        blocks: list[dict[str, Any]] = []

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

            block_start = len(rows)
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
            blocks.append(
                {
                    "id": len(blocks),
                    "type": tag,
                    "oldIndex": old_start,
                    "newIndex": new_start,
                    "oldStart": _unified_range_start(old_start, len(old_chunk)),
                    "newStart": _unified_range_start(new_start, len(new_chunk)),
                    "oldCount": len(old_chunk),
                    "newCount": len(new_chunk),
                    "startRow": block_start,
                    "endRow": len(rows),
                    "oldLines": old_chunk,
                    "newLines": new_chunk,
                }
            )
        return {"rows": rows, "blocks": blocks}

    @staticmethod
    def _build_block_patch(
        path: str,
        block: dict[str, Any],
        *,
        base_exists: bool,
        worktree_exists: bool,
    ) -> str:
        old_path = f"a/{path}"
        new_path = f"b/{path}"
        lines = [f"diff --git {old_path} {new_path}"]
        if not base_exists:
            lines.append("new file mode 100644")
            lines.append("--- /dev/null")
        else:
            lines.append(f"--- {old_path}")

        if base_exists and not worktree_exists:
            lines.append("+++ /dev/null")
        else:
            lines.append(f"+++ {new_path}")

        old_range = _format_unified_range(int(block["oldIndex"]), int(block["oldCount"]))
        new_range = _format_unified_range(int(block["newIndex"]), int(block["newCount"]))
        lines.append(f"@@ -{old_range} +{new_range} @@")
        lines.extend(f"-{line}" for line in block["oldLines"])
        lines.extend(f"+{line}" for line in block["newLines"])
        return "\n".join(lines) + "\n"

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
