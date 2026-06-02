# Better Code Review

Better Code Review is a small local web app for reviewing AI-generated code changes after using tools such as Claude Code CLI, Codex CLI, Cursor, or VS Code Copilot.

Run `review` inside a project folder. It starts a local server on port `1024`, reads the project's Git working tree, and opens a browser UI where you can inspect each changed file. `Save` stages a file with `git add`; `Rollback` restores the file to `HEAD` or removes an untracked file.

## Features

- Local-only review server at `http://127.0.0.1:1024`
- Automatic Git initialization for folders that are not Git repositories
- Automatic baseline commit for repositories without any commits
- Side-by-side diff for changed text files
- File-level save and rollback actions
- Bulk save and rollback actions
- No Python runtime dependencies beyond Git and the standard library

## Install

Requirements:

- Python 3.10+
- Git

Install from the project folder:

```bash
pip install .
```

Recommended global install with pipx:

```bash
pipx install .
```

After publishing to GitHub, install with:

```bash
pipx install git+https://github.com/your-name/better-code-review.git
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

Options:

```bash
review --port 1025
review --repo /path/to/project
review --no-browser
```

## Workflow

1. Run an AI coding tool in your project.
2. Run `review`.
3. Review each changed file in the browser.
4. Click `Save` to stage accepted files.
5. Click `Rollback` to discard unwanted files.
6. Commit the accepted staged files with your normal Git workflow.

If the target folder is not already a Git repository, Better Code Review runs `git init` and creates a baseline commit from the current files. Run `review` before making AI edits in non-Git projects so there is a clean baseline to compare against.

## Notes

- `Save` does not create a commit. It stages the file so you can commit manually.
- `Rollback` is destructive for the selected file. It restores tracked files to `HEAD` and deletes selected untracked files.
- The server is intended for local use. Keep the default `127.0.0.1` host unless you understand the security implications.

## 中文说明

Better Code Review 是一个本地代码审查工具，用来补齐 Claude Code CLI、Codex CLI 等命令行 AI 编程工具在改完代码后缺少可视化 review 页面的问题。

在项目目录执行 `review` 后，工具会在本机 `1024` 端口启动网页服务，读取当前项目的 Git 改动，并在浏览器中展示每个被修改文件的差异。点击 `Save` 会执行 `git add` 保存为已接受改动；点击 `Rollback` 会把文件恢复到 `HEAD`，未跟踪的新文件会被删除。

### 功能

- 本地网页服务：`http://127.0.0.1:1024`
- 非 Git 项目会自动执行 `git init`
- 没有提交记录的项目会自动创建 baseline commit
- 文本文件双栏 diff
- 单文件保存和退回
- 一键保存全部和退回全部
- 不依赖第三方 Python 包，只需要 Python 和 Git

### 安装

环境要求：

- Python 3.10+
- Git

在本项目目录安装：

```bash
pip install .
```

推荐使用 pipx 全局安装：

```bash
pipx install .
```

上传 GitHub 后可使用：

```bash
pipx install git+https://github.com/your-name/better-code-review.git
```

### 使用

进入需要 review 的项目目录：

```bash
review
```

浏览器访问：

```text
http://127.0.0.1:1024
```

常用参数：

```bash
review --port 1025
review --repo /path/to/project
review --no-browser
```

### 推荐流程

1. 在项目中使用 AI 编程工具修改代码。
2. 执行 `review`。
3. 在网页中逐个检查文件差异。
4. 对满意的文件点击 `Save`，文件会被暂存。
5. 对不满意的文件点击 `Rollback`，文件会被恢复或删除。
6. 最后用正常 Git 流程提交已暂存的代码。

如果目标目录还不是 Git 项目，请先运行一次 `review` 创建干净基线，再让 AI 修改代码。否则工具无法知道 AI 修改前的原始内容。
