from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from .snapshot_review import ReviewError, prepare_repository
from .server import serve


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="review",
        description="Open a local review UI for project file changes.",
    )
    parser.add_argument(
        "--repo",
        default=".",
        help="Project directory to review. Defaults to the current directory.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Server host.")
    parser.add_argument("--port", type=int, default=1024, help="Server port.")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start the server without opening a browser tab.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        repo = prepare_repository(Path(args.repo))
    except (ReviewError, FileNotFoundError) as exc:
        print(f"review: {exc}", file=sys.stderr)
        return 1

    url = f"http://{args.host}:{args.port}/"
    print(f"Reviewing: {repo.root}")
    print("Session: temporary in-memory snapshot")
    print(f"Server: {url}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        webbrowser.open(url)

    try:
        serve(repo, args.host, args.port)
    except KeyboardInterrupt:
        print("\nStopped.")
    except OSError as exc:
        print(f"review: cannot start server on {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    return 0
