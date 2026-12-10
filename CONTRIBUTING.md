# Contributing to `agent-tool-registry` / 贡献指南

Thank you for your interest in contributing to `agent-tool-registry`!  
感谢你关注并参与 `agent-tool-registry` 的开源建设！

---

## Core Design Principles / 核心设计原则

Please keep these principles in mind when proposing changes / 提交改动前请遵循以下原则：

1. **Zero external dependencies / 零外部依赖**：`scripts/toolreg.py` must run strictly on the Python 3.10+ standard library across Windows, macOS, and Linux.
2. **Non-intrusive by default / 默认零侵入**：Never move existing user tool directories, never silently overwrite client configs, and never mark a tool retired solely because a path was not found.
3. **Token efficiency first / 优先节省上下文 Token**：Agent-facing outputs (`--json`, `query`, `SKILL.md`) should stay compact and structured.
4. **Tests required / 必须附带测试**：Every bug fix or feature must pass all tests in `scripts/test_registry.py` and include new test cases when applicable.

---

## Development Workflow / 开发流程

1. Fork this repository and create a feature branch / Fork 本仓库并创建特性分支：
   ```bash
   git checkout -b feat/your-feature-name
   ```
2. Make your changes and run the full adversarial test suite / 完成修改并运行完整测试套件：
   ```bash
   python3 scripts/test_registry.py
   ```
   (On Windows / Windows 下可使用 `py -3 scripts/test_registry.py` 或 `python scripts/test_registry.py`.)
3. Verify no temporary files (`__pycache__`, `.zip`, local personal paths) are staged / 确认未误提交临时文件或个人路径。
4. Open a Pull Request describing the motivation, behavior changes, and test results / 提交 PR 并说明改动动机、行为变化与测试结果。

---

## Reporting Issues / 反馈问题

- Use the **Bug Report** or **Feature Request** issue templates under `.github/ISSUE_TEMPLATE/`.
- Please include your OS, Python version (`python3 --version`), AI Agent client (if relevant), and exact command output.
- 请尽量提供操作系统、Python 版本、所用 Agent 客户端以及复现步骤与报错输出。
