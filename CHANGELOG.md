# Changelog / 更新日志

All notable changes to `agent-tool-registry` are documented in this file.  
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/).

本项目所有重要变更均记录于此，遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与[语义化版本](https://semver.org/lang/zh-CN/)规范。

---

## [2.2.0] - 2026-12-11

### Added / 新增
- **Full English Registry Layout & CLI Localization (`--lang en` / `TOOLREG_LANG`)** / **全英文目录布局与 CLI 适配**：
  - `init --lang en` scaffolds an English-native registry (`02_registry/tools_master.csv`, `01_index/tool_index.csv` & `tool_index.md`, `00_sync/`, `90_history/`, `00_START_HERE.md`), English snake_case CSV headers, `active` / `retired` default statuses, English detail docs, and English onboarding notices.
  - `update --set` now accepts both English (`version`, `notes`, `status`, etc.) and Chinese field names via `canonical_field()`, and `TOOLREG_LANG=en|zh` overrides CLI output language on any registry.
  - `upgrade` preserves each registry's detected layout (`zh` or `en`) non-destructively.
- **Documentation Clarity & Comparison Table** / **同名区分与方案对比表**：
  - Added an explicit distinction from the unrelated PyPI package `agent-tool-registry` (`atr`) and a comparison matrix against `tools.md` + Skill, generic agent memory (`agentmemory`), rule/config syncers (`ruler` / `rulesync`), and human cheatsheet CLIs (`navi` / `pet`).
- **41-Case Adversarial Test Suite (`scripts/test_registry.py`)** / **扩展至 41 项自动化测试**：Added `test_41_english_layout_end_to_end_and_env_lang` covering English init/register/query/fallback/show/update/audit-export/sync/upgrade/relocation and `TOOLREG_LANG` override.

---

## [2.1.0] - 2026-12-11

### Added / 新增
- **Compact Capability Catalog (`catalog`)** / **紧凑能力目录子命令 (`catalog`)**：
  - Outputs category-grouped capability lines (`[类别] T003 FFmpeg(剪辑/转码/动图) | T011 yt-dlp(视频下载)`) with deterministic <=18 CJK-unit purpose truncation so ~100 active tools fit in ~1,200–1,800 tokens.
  - Repeatable `--category` filter with case-insensitive substring matching (e.g., `--category MCP` expands multiple MCP-related categories at once).
  - Configurable expansion limit with precedence: CLI `--max-expand` > `registry.config.json["catalog_expand_limit"]` > default `200` (plus `--full` and `--all`).
  - Smart folding when active count exceeds the limit: folds large categories into count summaries while printing **1–2 tool fragmented categories inline (ID + name)** on the summary line so singleton categories never become blind spots.
- **Full Tool Inspector (`show <ID...>`)** / **按 ID 查看完整详情 (`show <ID...>`)**：
  - Returns full 18-column metadata and optional live path verification (`--check-path`) for one or more tool IDs in text or `--json` format.
- **High-Recall `query` Upgrade + Auto-Fallback Catalog** / **`query` 高召回升级与自动回退能力目录**：
  - Replaces strict-AND substring filtering with weighted OR scoring, strong full-term match bonus (exact/all-term matches always rank highest), and zero-dependency CN/EN capability synonym expansion (video/gif/ffmpeg, pdf/ocr/doc, audio/tts/whisper, download/crawl, 3d/blender/three, image, browser, archive, database, etc.).
  - Automatically attaches the compact capability catalog (unless `--no-fallback` is set) when `terms` is non-empty and either `matched == 0` (`fallback_reason="zero_hit"`) or the top hit is weak/low-confidence (`fallback_reason="low_confidence"`). Supports `--max-expand <N>`.
  - 100% backward compatible with existing `toolreg query <kw> --check-path --json` global rules (zero edits required); `--json` stdout remains strictly valid JSON with added `fallback_triggered`, `fallback_reason`, and `fallback_catalog` fields.
- **Mandatory Consequence-Disclosure Global Rules Onboarding** / **必做全局规则接入引导**：
  - `init` persists `"catalog_expand_limit": 200` in `registry.config.json` and prints a prominent `[下一步必做 · 全局规则接入]` block explaining why installing the Skill alone does not auto-trigger and instructing the Agent to show the snippet + target file and ask consent before appending.
  - `upgrade` preserves custom `catalog_expand_limit` via `setdefault` and clarifies that existing `toolreg query` global rules automatically gain v2.1.0 recall & fallback with zero edits.
- **Expanded Adversarial Test Suite (`scripts/test_registry.py`)** / **扩展至 40 项自动化对抗测试**：Added 11 new test cases covering `catalog` truncation/folding/precedence/repeatable substring categories, `show`, weighted OR + CN/EN synonyms, `zero_hit` & `low_confidence` fallback (text & strict JSON), backward compatibility, 100-tool token budget, and `init`/`upgrade` onboarding notices.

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
