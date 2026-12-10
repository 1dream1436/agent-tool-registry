# Changelog / 更新日志

All notable changes to `agent-tool-registry` are documented in this file.  
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

本项目所有重要变更均记录于此，遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与[语义化版本](https://semver.org/lang/zh-CN/)规范。

---

## [2.0.0] - 2026-12-10

### Added / 新增
- **Unified Single-File Zero-Dependency Engine (`scripts/toolreg.py`)** / **单文件零依赖统一引擎**：Pure Python 3.10+ standard library engine supporting 9 subcommands: `init`, `upgrade`, `query`, `register`, `update`, `rebuild`, `audit`, `scan-sessions`, and `sync`.
- **Sub-30ms Low-Token Lookup (`query`)** / **毫秒级省 Token 查重**：Saves 95%+ context tokens compared to reading full CSV/Markdown tables; automatically checks local non-sandbox `PATH` and verifies entry paths (`--check-path --json`).
- **Atomic Maintenance & Engineering Guardrails** / **原子维护与工程级防呆保护**：
  - `update` subcommand for atomic field edits, retirement (`--retire`), and explicit renames (`--allow-rename`) without hand-editing 18-column CSVs.
  - `register --batch` for bulk registration with a single backup and a single index rebuild.
  - Read-only Windows PE `VS_FIXEDFILEINFO` version detection.
  - Write locks, automatic rollback on publish failure, duplicate/deleted ID blocking, and rolling retention of the latest 5 index backups + 5 master CSV backups.
- **Concurrent Read-Only Machine Audit (`audit`)** / **并发只读本机盘点**：Scans download folders, user bin directories, global package managers, and local MCP configs with tool fingerprinting and missing-path reporting.
- **Structured Agent Session History Mining (`scan-sessions`)** / **结构化 Agent 历史会话挖掘**：Parses real executed shell tool calls (filtering out chat/doc prose) across Antigravity, Antigravity CLI, Codex, Claude Code, Gemini CLI, Cursor (`jsonl` + read-only `sqlite3`), OpenClaw, and custom `--session-dir`.
- **Default-Enabled Multi-Client Sync Pre-Check (`sync`)** / **默认启用的多端同步预检**：Supports 9 check types (`regex`, `regex_optional`, `json_field`, `skill_frontmatter_version`, `file_exists`, `exe_version`, `git_head`, `dir_sync_hash` with `ignore_files` safe mirror, and `manual_ui`), plus automatic backup ledger rotation. Never backs up or overwrites client files without explicit user approval.
- **Proactive Global Rules Template (`references/global-rules-snippet.md`)** / **主动触发全局规则模板**：6-line ready-to-paste snippet for Antigravity, Claude Code, Codex, Cursor, Gemini CLI, and Windsurf.
- **Adversarial Automated Test Suite (`scripts/test_registry.py`)** / **29 项自动化对抗测试套件**：29 end-to-end tests covering bootstrap, non-destructive upgrade, rollback, PE version probing, session parsing, sync mirror/rotation, and whole-folder relocation.
- **Open-Source Release Scaffolding** / **开源标准化发布**：MIT License, bilingual README (`README.md` / `README.zh-CN.md`), cross-platform GitHub Actions CI (Linux / Windows / macOS), issue & PR templates, security policy, and packaged `v2.0.0` release zip with `SHA256SUMS.txt`.
