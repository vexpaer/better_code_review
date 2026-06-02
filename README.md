# Better Code Review

**English** | [简体中文](README.zh-CN.md)

Better Code Review is a local Git-backed review UI for inspecting AI-generated code changes. It is designed for developers who use tools such as Claude Code CLI, Codex CLI, Cursor, or VS Code Copilot and want a simple review screen before accepting or rolling back changed files.

Run `review` inside a project folder. The command starts a local web server on port `1024`, reads the project's Git working tree, and opens a browser UI that shows every changed file.

## Features

- Local-only review server at `http://127.0.0.1:1024`
- Automatic `git init` for folders that are not Git repositories
- Automatic baseline commit for repositories without commits
- Side-by-side diff for changed text files
- Per-file `Save` and `Rollback` actions
- Bulk `Save all` and `Rollback all` actions
- No runtime dependencies beyond Python, Git, and the Python standard library

## Installation

Requirements:

- Python 3.10+
- Git

Recommended install from GitHub:

```bash
pipx install git+https://github.com/vexpaer/better_code_review.git
```

If you do not use `pipx`, install with `pip`:

```bash
pip install git+https://github.com/vexpaer/better_code_review.git
```

For local development:

```bash
git clone https://github.com/vexpaer/better_code_review.git
cd better_code_review
pip install -e .
```

## Usage

Open a terminal in the project you want to review:

```bash
review
```

Then open:

```text
http://127.0.0.1:1024
```

Common options:

```bash
review --port 1025
review --repo /path/to/project
review --no-browser
```

## Workflow

1. Run an AI coding tool in your project.
2. Run `review`.
3. Inspect each changed file in the browser.
4. Click `Save` to stage accepted files with `git add`.
5. Click `Rollback` to restore unwanted files to `HEAD` or delete untracked files.
6. Commit the accepted staged files with your normal Git workflow.

If the target folder is not already a Git repository, run `review` before making AI edits. Better Code Review will create a clean baseline commit so later changes can be compared safely.

## Notes

- `Save` does not create a commit. It stages the file for your next commit.
- `Rollback` is destructive for the selected file.
- The server is intended for local use. Keep the default `127.0.0.1` host unless you understand the security implications.

## Development

Run the test suite:

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```
