from __future__ import annotations

import difflib
import fnmatch
import os
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


LARGE_BINARY_LIMIT_BYTES = 5 * 1024 * 1024
BINARY_SAMPLE_BYTES = 8192
BINARY_EXTENSIONS = {
    ".7z",
    ".avi",
    ".bmp",
    ".dll",
    ".dmg",
    ".exe",
    ".gif",
    ".gz",
    ".ico",
    ".iso",
    ".jar",
    ".jpeg",
    ".jpg",
    ".mov",
    ".mp3",
    ".mp4",
    ".pdf",
    ".png",
    ".rar",
    ".tar",
    ".tif",
    ".tiff",
    ".webp",
    ".woff",
    ".woff2",
    ".zip",
}


DEFAULT_IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "htmlcov",
    "node_modules",
    "venv",
}


class ReviewError(RuntimeError):
    """Raised when the review session cannot safely read or write a file."""


@dataclass(frozen=True)
class OmittedFile:
    size: int
    mtime_ns: int


FileState = bytes | OmittedFile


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


def prepare_repository(path: str | os.PathLike[str]) -> "ReviewRepo":
    """Create a one-run, in-memory review snapshot for a project directory."""
    workdir = Path(path).resolve()
    if not workdir.exists():
        raise ReviewError(f"Project path does not exist: {workdir}")
    if not workdir.is_dir():
        raise ReviewError(f"Project path is not a directory: {workdir}")
    return ReviewRepo(workdir)


class ReviewRepo:
    """A temporary snapshot backend. Each process starts with base == accepted == disk."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.ignore_rules = self._load_ignore_rules()
        self.base = self._snapshot_worktree()
        self.accepted = dict(self.base)

    def list_changes(self) -> list[Change]:
        current = self._snapshot_worktree()
        changes: list[Change] = []
        for path in self._all_known_paths(current):
            base_state = self.base.get(path)
            accepted_state = self.accepted.get(path)
            current_state = current.get(path)

            if current_state != accepted_state:
                changes.append(
                    Change(
                        path=path,
                        index_status=self._status_code(base_state, accepted_state, index=True),
                        worktree_status=self._status_code(accepted_state, current_state),
                        kind=self._change_kind(accepted_state, current_state, pending=True),
                        state="pending",
                    )
                )
            elif accepted_state != base_state:
                changes.append(
                    Change(
                        path=path,
                        index_status=self._status_code(base_state, accepted_state, index=True),
                        worktree_status=" ",
                        kind=self._change_kind(base_state, accepted_state),
                        state="accepted",
                    )
                )

        return sorted(changes, key=lambda item: (item.state != "pending", item.path.lower()))

    def list_project_files(self, changes: list[Change] | None = None) -> list[str]:
        current = self._snapshot_worktree()
        paths = set(current) | set(self.base) | set(self.accepted)
        if changes is not None:
            paths.update(change.path for change in changes)
        return sorted(paths, key=str.lower)

    def get_file_review(self, path: str) -> dict[str, Any]:
        clean_path = self._clean_relative_path(path)
        change = self._find_change(clean_path)
        current_state = self._read_worktree_file(clean_path)

        if change and change.state == "pending":
            old_state = self.accepted.get(clean_path)
            new_state = current_state
        else:
            old_state = current_state
            new_state = current_state

        old_text, old_binary = self._decode_file(old_state)
        new_text, new_binary = self._decode_file(new_state)
        is_binary = old_binary or new_binary
        is_large_binary = self._is_omitted(old_state) or self._is_omitted(new_state)
        diff = {"rows": [], "blocks": []} if is_binary else self._diff_text(old_text, new_text)
        return {
            "path": clean_path,
            "change": change.to_dict() if change else None,
            "oldText": "" if is_binary else old_text,
            "newText": "" if is_binary else new_text,
            "isBinary": is_binary,
            "isLargeBinary": is_large_binary,
            "binaryMessage": self._binary_message(clean_path, old_state, new_state) if is_binary else "",
            "rows": diff["rows"],
            "blocks": diff["blocks"],
        }

    def accept_file(self, path: str) -> None:
        clean_path = self._clean_relative_path(path)
        self._set_accepted(clean_path, self._read_worktree_file(clean_path))

    def accept_block(self, path: str, block_id: int) -> None:
        clean_path = self._clean_relative_path(path)
        old_state = self.accepted.get(clean_path)
        new_state = self._read_worktree_file(clean_path)
        old_text, new_text, block = self._text_block(clean_path, old_state, new_state, block_id)
        self._set_accepted(
            clean_path,
            self._apply_text_block(old_text, block["oldIndex"], block["oldCount"], block["newLines"], new_text),
        )

    def discard_file(self, path: str) -> None:
        clean_path = self._clean_relative_path(path)
        change = self._find_change(clean_path)
        if change and change.state == "pending":
            self._restore_worktree_file(clean_path, self.accepted.get(clean_path))
            return

        self._restore_worktree_file(clean_path, self.base.get(clean_path))
        self._set_accepted(clean_path, self.base.get(clean_path))

    def discard_block(self, path: str, block_id: int) -> None:
        clean_path = self._clean_relative_path(path)
        old_state = self.accepted.get(clean_path)
        new_state = self._read_worktree_file(clean_path)
        old_text, new_text, block = self._text_block(clean_path, old_state, new_state, block_id)
        restored = self._apply_text_block(new_text, block["newIndex"], block["newCount"], block["oldLines"], old_text)
        self._restore_worktree_file(clean_path, restored)

    def accept_all(self) -> None:
        self.accepted = self._snapshot_worktree()

    def discard_all(self) -> None:
        current = self._snapshot_worktree()
        paths_to_restore = [
            path
            for path in self._all_known_paths(current)
            if current.get(path) != self.base.get(path) or self.accepted.get(path) != self.base.get(path)
        ]
        blocked = [
            path
            for path in paths_to_restore
            if self._is_omitted(self.base.get(path)) and current.get(path) != self.base.get(path)
        ]
        if blocked:
            names = ", ".join(sorted(blocked)[:3])
            suffix = "" if len(blocked) <= 3 else f", and {len(blocked) - 3} more"
            raise ReviewError(f"Cannot roll back large binary file contents that were not copied: {names}{suffix}")

        for path in paths_to_restore:
            self._restore_worktree_file(path, self.base.get(path))
        self.accepted = dict(self.base)

    def status_payload(self) -> dict[str, Any]:
        changes = self.list_changes()
        return {
            "repo": str(self.root),
            "files": self.list_project_files(changes),
            "changes": [change.to_dict() for change in changes],
            "pendingCount": sum(1 for change in changes if change.state == "pending"),
            "acceptedCount": sum(1 for change in changes if change.state == "accepted"),
        }

    def _snapshot_worktree(self) -> dict[str, FileState]:
        snapshot: dict[str, FileState] = {}
        for path in self._iter_project_files():
            try:
                snapshot[path] = self._read_file_state(self.root / path)
            except OSError:
                continue
        return snapshot

    def _iter_project_files(self) -> list[str]:
        files: list[str] = []
        for current_root, dir_names, file_names in os.walk(self.root):
            root_path = Path(current_root)
            rel_root = self._relative_path(root_path)
            dir_names[:] = [
                name
                for name in dir_names
                if name not in DEFAULT_IGNORED_DIRS and not self._is_ignored(self._join_rel(rel_root, name), is_dir=True)
            ]

            for name in file_names:
                rel_path = self._join_rel(rel_root, name)
                if self._is_ignored(rel_path, is_dir=False):
                    continue
                target = root_path / name
                if target.is_file() and not target.is_symlink():
                    files.append(rel_path)
        return sorted(files, key=str.lower)

    def _load_ignore_rules(self) -> list[str]:
        ignore_file = self.root / ".gitignore"
        if not ignore_file.exists():
            return []

        rules: list[str] = []
        try:
            lines = ignore_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []

        for line in lines:
            rule = line.strip()
            if not rule or rule.startswith("#") or rule.startswith("!"):
                continue
            rules.append(rule.lstrip("/").replace("\\", "/"))
        return rules

    def _is_ignored(self, rel_path: str, *, is_dir: bool) -> bool:
        path = rel_path.replace("\\", "/")
        name = path.rsplit("/", 1)[-1]
        for rule in self.ignore_rules:
            directory_rule = rule.endswith("/")
            clean_rule = rule.rstrip("/")
            if directory_rule and not is_dir:
                continue
            if "/" in clean_rule:
                if fnmatch.fnmatch(path, clean_rule) or path.startswith(clean_rule + "/"):
                    return True
            elif fnmatch.fnmatch(name, clean_rule):
                return True
        return False

    def _all_known_paths(self, current: dict[str, FileState]) -> set[str]:
        return set(self.base) | set(self.accepted) | set(current)

    def _find_change(self, path: str) -> Change | None:
        for change in self.list_changes():
            if change.path == path:
                return change
        return None

    def _read_worktree_file(self, path: str) -> FileState | None:
        target = (self.root / path).resolve()
        self._ensure_inside_root(target, path)
        if not target.exists() or target.is_dir():
            return None
        return self._read_file_state(target)

    def _read_file_state(self, target: Path) -> FileState:
        stat = target.stat()
        if stat.st_size > LARGE_BINARY_LIMIT_BYTES and (
            target.suffix.lower() in BINARY_EXTENSIONS or self._looks_binary(target)
        ):
            return OmittedFile(size=stat.st_size, mtime_ns=stat.st_mtime_ns)
        return target.read_bytes()

    def _restore_worktree_file(self, path: str, data: FileState | None) -> None:
        target = (self.root / path).resolve()
        self._ensure_inside_root(target, path)

        if data is None:
            self._remove_worktree_path(target)
            return
        if self._is_omitted(data):
            current = self._read_worktree_file(path)
            if current == data:
                return
            raise ReviewError(f"Large binary file was not copied and cannot be restored: {path}")

        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.is_dir():
            shutil.rmtree(target)
        target.write_bytes(data)

    def _remove_worktree_path(self, target: Path) -> None:
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)

    def _set_accepted(self, path: str, data: FileState | None) -> None:
        if data is None:
            self.accepted.pop(path, None)
        else:
            self.accepted[path] = data

    def _text_block(
        self,
        path: str,
        old_state: FileState | None,
        new_state: FileState | None,
        block_id: int,
    ) -> tuple[str, str, dict[str, Any]]:
        old_text, old_binary = self._decode_file(old_state)
        new_text, new_binary = self._decode_file(new_state)
        if old_binary or new_binary:
            raise ReviewError("Cannot apply a single block operation to a binary file")

        diff = self._diff_text(old_text, new_text)
        block = next((item for item in diff["blocks"] if item["id"] == block_id), None)
        if block is None:
            raise ReviewError(f"Diff block not found: {block_id}")
        return old_text, new_text, block

    def _apply_text_block(
        self,
        target_text: str,
        start: int,
        count: int,
        replacement: list[str],
        newline_source: str,
    ) -> bytes:
        lines = target_text.splitlines()
        updated = lines[:start] + replacement + lines[start + count :]
        newline = "\r\n" if "\r\n" in newline_source else "\n"
        text = newline.join(updated)
        if updated and newline_source.endswith(("\n", "\r")):
            text += newline
        return text.encode("utf-8")

    def _clean_relative_path(self, path: str) -> str:
        if not path:
            raise ReviewError("Missing file path")
        raw = Path(path.replace("\\", "/"))
        if raw.as_posix() == "." or raw.is_absolute() or ".." in raw.parts:
            raise ReviewError(f"Unsafe file path: {path}")

        candidate = (self.root / raw).resolve()
        self._ensure_inside_root(candidate, path)
        return raw.as_posix()

    def _ensure_inside_root(self, target: Path, original_path: str) -> None:
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise ReviewError(f"File is outside the project: {original_path}") from exc

    def _relative_path(self, path: Path) -> str:
        if path == self.root:
            return ""
        return path.relative_to(self.root).as_posix()

    @staticmethod
    def _join_rel(root: str, name: str) -> str:
        return f"{root}/{name}" if root else name

    @staticmethod
    def _is_omitted(data: FileState | None) -> bool:
        return isinstance(data, OmittedFile)

    @staticmethod
    def _binary_message(path: str, old_state: FileState | None, new_state: FileState | None) -> str:
        omitted = new_state if isinstance(new_state, OmittedFile) else old_state
        if isinstance(omitted, OmittedFile):
            return f"Large binary file tracked by name only: {path} ({ReviewRepo._format_size(omitted.size)})"
        return "Binary file changed."

    @staticmethod
    def _format_size(size: int) -> str:
        value = size / (1024 * 1024)
        return f"{value:.1f} MB"

    @staticmethod
    def _looks_binary(target: Path) -> bool:
        try:
            with target.open("rb") as file:
                sample = file.read(BINARY_SAMPLE_BYTES)
        except OSError:
            return False
        if not sample:
            return False
        if b"\x00" in sample:
            return not ReviewRepo._looks_utf16_text(sample)
        try:
            sample.decode("utf-8-sig")
        except UnicodeDecodeError:
            return True
        return False

    @staticmethod
    def _looks_utf16_text(sample: bytes) -> bool:
        if len(sample) < 4:
            return False

        even_nulls = sample[0::2].count(0)
        odd_nulls = sample[1::2].count(0)
        pair_count = max(1, len(sample) // 2)
        if max(even_nulls, odd_nulls) / pair_count < 0.35:
            return False

        for encoding in ("utf-16", "utf-16-le", "utf-16-be"):
            try:
                text = sample.decode(encoding)
            except UnicodeDecodeError:
                continue
            if not text:
                continue
            printable = sum(1 for char in text if char.isprintable() or char in "\r\n\t")
            if printable / len(text) > 0.8:
                return True
        return False

    @staticmethod
    def _decode_file(data: FileState | None) -> tuple[str, bool]:
        if not data:
            return "", False
        if isinstance(data, OmittedFile):
            return "", True
        if b"\x00" in data[:8192]:
            return "", True
        for encoding in ("utf-8-sig", "utf-16"):
            try:
                return data.decode(encoding), False
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace"), False

    @staticmethod
    def _status_code(old: FileState | None, new: FileState | None, *, index: bool = False) -> str:
        if old == new:
            return " "
        if old is None and new is not None:
            return "A" if index else "?"
        if old is not None and new is None:
            return "D"
        return "M"

    @staticmethod
    def _change_kind(old: FileState | None, new: FileState | None, *, pending: bool = False) -> str:
        if old is None and new is not None:
            return "untracked" if pending else "added"
        if old is not None and new is None:
            return "deleted"
        return "modified"

    @staticmethod
    def _unified_range_start(start: int, count: int) -> int:
        if count == 0:
            return start
        return start + 1

    @classmethod
    def _diff_rows(cls, old_text: str, new_text: str) -> list[dict[str, int | str | None]]:
        return cls._diff_text(old_text, new_text)["rows"]

    @classmethod
    def _diff_text(cls, old_text: str, new_text: str) -> dict[str, list[dict[str, Any]]]:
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
                    "oldStart": cls._unified_range_start(old_start, len(old_chunk)),
                    "newStart": cls._unified_range_start(new_start, len(new_chunk)),
                    "oldCount": len(old_chunk),
                    "newCount": len(new_chunk),
                    "startRow": block_start,
                    "endRow": len(rows),
                    "oldLines": old_chunk,
                    "newLines": new_chunk,
                }
            )
        return {"rows": rows, "blocks": blocks}
