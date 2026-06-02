# Better Code Review

[English](README.md) | **简体中文**

Better Code Review 是一个基于 Git 的本地代码 review 网页工具。它适合在使用 Claude Code CLI、Codex CLI、Cursor、VS Code Copilot 等 AI 编程工具后，检查 AI 修改过的代码，并手动选择保存或退回文件。

在项目目录执行 `review` 后，工具会在本机 `1024` 端口启动网页服务，读取当前项目的 Git 工作区改动，并在浏览器中展示每个被修改文件的 diff。

## 功能

- 本地网页服务：`http://127.0.0.1:1024`
- 非 Git 项目会自动执行 `git init`
- 没有提交记录的项目会自动创建 baseline commit
- 文本文件双栏 diff
- 单文件 `Save` 和 `Rollback`
- 一键 `Save all` 和 `Rollback all`
- 运行时不依赖第三方 Python 包，只需要 Python、Git 和 Python 标准库

## 安装

环境要求：

- Python 3.10+
- Git

推荐从 GitHub 使用 `pipx` 安装：

```bash
pipx install git+https://github.com/vexpaer/better_code_review.git
```

如果不使用 `pipx`，也可以用 `pip` 安装：

```bash
pip install git+https://github.com/vexpaer/better_code_review.git
```

本地开发安装：

```bash
git clone https://github.com/vexpaer/better_code_review.git
cd better_code_review
pip install -e .
```

## 使用

进入需要 review 的项目目录：

```bash
review
```

然后访问：

```text
http://127.0.0.1:1024
```

常用参数：

```bash
review --port 1025
review --repo /path/to/project
review --no-browser
```

## 推荐流程

1. 在项目中使用 AI 编程工具修改代码。
2. 执行 `review`。
3. 在网页中逐个检查文件差异。
4. 对满意的文件点击 `Save`，工具会执行 `git add` 暂存该文件。
5. 对不满意的文件点击 `Rollback`，工具会把已跟踪文件恢复到 `HEAD`，或删除未跟踪文件。
6. 最后用正常 Git 流程提交已暂存的代码。

如果目标目录还不是 Git 项目，请先运行一次 `review` 创建干净基线，再让 AI 修改代码。否则工具无法知道 AI 修改前的原始内容。

## 注意事项

- `Save` 不会创建 commit，只会暂存文件。
- `Rollback` 对当前文件是破坏性操作。
- 该服务默认只面向本机使用。除非你清楚安全影响，否则不要修改默认的 `127.0.0.1` 绑定地址。

## 开发

运行测试：

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```
