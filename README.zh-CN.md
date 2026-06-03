# Better Code Review

[English](README.md) | **简体中文**

Better Code Review 是一个基于临时快照的本地代码 review 网页工具。它适合在使用 Claude Code CLI、Codex CLI、Cursor、VS Code Copilot 等 AI 编程工具时，检查 AI 修改过的代码，并手动选择保存或退回文件。

在项目目录执行 `review` 后，工具会在本机 `1024` 端口启动网页服务，并把当前文件内容保存为一次性的内存快照。之后发生的文件改动会显示在浏览器中。

## 功能

- 本地网页服务：`http://127.0.0.1:1024`
- 不执行 Git 命令，不修改暂存区，也不会向项目写入隐藏 review 状态
- 每次启动都会从当前文件重新建立一次性内存快照
- 超过 5 MB 的大型二进制文件只按文件名和元数据跟踪，不复制完整内容到内存
- 文本文件双栏 diff
- 单文件 `Save` 和 `Rollback`
- 一键 `Save all` 和 `Rollback all`
- 运行时不依赖第三方 Python 包，只需要 Python 和 Python 标准库

## 安装

环境要求：

- Python 3.10+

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

1. 在项目中执行 `review`。
2. 保持 review 服务打开，再使用 AI 编程工具修改代码。
3. 在网页中逐个检查文件差异。
4. 对满意的文件或代码块点击 `Save`，它只会更新当前 review 会话里的 accepted 快照。
5. 对不满意的文件或代码块点击 `Rollback`，它会恢复到当前会话快照。
6. 结束后关闭 review 服务即可。关闭服务会丢掉临时快照，所以下次运行时，磁盘上的当前内容会被当作新的已保存状态。

每次 `review` 都从零开始，不记住上一次运行里 Save 或 Rollback 过哪些文件。

## 注意事项

- `Save` 不会创建 commit，也不会执行 `git add`，只会更新当前 review 会话里的 accepted 快照。
- `Rollback` 对当前文件是破坏性操作。
- 该服务默认只面向本机使用。除非你清楚安全影响，否则不要修改默认的 `127.0.0.1` 绑定地址。

## 开发

运行测试：

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```
