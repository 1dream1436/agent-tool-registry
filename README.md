# agent-tool-registry

<p align="center">
  <strong>Lightweight, zero-dependency, non-intrusive local tool registry &amp; Agent Skill for AI coding agents.</strong><br/>
  <strong>轻量、零侵入、单文件零依赖的本机 AI Agent 工具登记体系与开放标准 Skill。</strong>
</p>

<p align="center">
  <a href="README.md"><strong>English</strong></a> ·
  <a href="README.zh-CN.md"><strong>简体中文</strong></a>
</p>

<p align="center">
  <a href="https://github.com/1dream1436/agent-tool-registry/releases/tag/v2.0.0"><img src="https://img.shields.io/badge/version-2.0.0-blue.svg" alt="Version 2.0.0"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB.svg?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/dependencies-zero%20(stdlib%20only)-brightgreen.svg" alt="Zero Dependencies">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg" alt="Cross-Platform">
  <a href="https://agentskills.io"><img src="https://img.shields.io/badge/Agent%20Skills-open%20standard-8A2BE2.svg" alt="Agent Skills Open Standard"></a>
  <a href="https://github.com/1dream1436/agent-tool-registry/actions/workflows/ci.yml"><img src="https://github.com/1dream1436/agent-tool-registry/actions/workflows/ci.yml/badge.svg" alt="CI Status"></a>
</p>

> **Never move a single existing file on your machine — let every AI Agent remember what tools you already installed, how to invoke them, and every gotcha you already hit.**  
> **不搬动你电脑里的任何一个文件，让所有 AI Agent 记住你装过什么工具、怎么调用、踩过哪些坑。**

---

## Why `agent-tool-registry`?

Heavy users of AI coding agents (**Antigravity, Claude Code, Codex, Cursor, Gemini CLI, OpenClaw, Windsurf**) almost always run into the same four pain points:

- **Duplicate downloads**: Different agent sessions re-download the same CLI tool or open-source repo over and over, bloating your disk.
- **Forgotten entry points**: You installed a tool weeks ago, and the next agent session cannot find where it lives or which flags to pass.
- **Lost institutional memory**: Version conflicts, dependency quirks, and hardcoded path constraints are forgotten the moment a chat ends.
- **Multi-client Skill/MCP drift**: Shared Skills and MCP configurations silently fall out of sync across multiple AI agent clients.

`agent-tool-registry` packages a battle-tested plain-file tool registry into a **single-file, zero-dependency Python engine (`scripts/toolreg.py`)** paired with an **open-standard Agent Skill (`SKILL.md`, compatible with [agentskills.io](https://agentskills.io))**. It works out of the box across Windows, macOS, and Linux without touching your existing tool directories.

---

## Key Features

- **Single-File Zero-Dependency Engine (`toolreg.py` v2.0.0)**  
  Pure Python 3.10+ standard library — no `pip install`, no virtual environments required. Provides **9 unified subcommands**: `init`, `upgrade`, `query`, `register`, `update`, `rebuild`, `audit`, `scan-sessions`, and `sync`.
- **95%+ Context Token Savings (`query`)**  
  `toolreg.py query <keyword> --check-path --json` returns ranked top matches in ~30ms and checks your local `PATH` on the fly — eliminating the need for agents to read tens of kilobytes of raw CSV/Markdown tables.
- **Production-Grade Guardrails & Atomic Operations**  
  - Write locks + automatic rollback on publish failure.
  - Atomic `update` subcommand for edits, retirement (`--retire`), and explicit renames (`--allow-rename`) — no more fragile LLM hand-edits on an 18-column CSV.
  - `register --batch` imports multiple tools with a single backup and a single index rebuild, plus read-only Windows PE `VS_FIXEDFILEINFO` version probing.
  - Blocks duplicate IDs, accidental ID deletions, and silent renames; retains the latest 5 index backups and 5 master CSV backups; supports whole-folder relocation anytime.
- **Concurrent Read-Only Machine Audit (`audit`)**  
  Scans download folders, user bin directories, global package managers, and local MCP config files in parallel, collapses non-tool folders via fingerprinting, and surfaces missing paths without prematurely retiring them.
- **Structured Agent Session History Mining (`scan-sessions`)**  
  Parses real executed shell tool calls (filtering out chat and documentation prose) across **Antigravity, Antigravity CLI, Codex, Claude Code, Gemini CLI, Cursor** (`jsonl` + read-only `sqlite3`), **OpenClaw**, and custom `--session-dir`, verifies local presence, and deduplicates against your master registry.
- **Default-Enabled Multi-Client Sync Pre-Check (`sync`)**  
  Built-in `00_通用更新登记/` read-only pre-check supporting **9 check types** (`regex`, `regex_optional`, `json_field`, `skill_frontmatter_version`, `file_exists`, `exe_version`, `git_head`, `dir_sync_hash` with `ignore_files` safe mirror, and `manual_ui`) plus automatic backup ledger rotation. **Never backs up or overwrites client files without explicit user approval.**
- **Proactive Global Rules Template**  
  Ships with a compact 6-line rule snippet ([`references/global-rules-snippet.md`](references/global-rules-snippet.md)) so your agents automatically check before downloading and register after installing.

---

## The 5 Iron Rules

1. **Check before downloading**: Always run `query <keyword> --check-path --json` before installing any reusable tool; reuse existing active entries directly.
2. **Never move existing tools**: Register existing tools in place so historical sessions, MCP configs, scripts, and shortcuts never break.
3. **Never assume a missing path means deleted**: A missing path may simply mean the tool moved or a client upgraded its hash subdirectory — always verify locally first.
4. **Never back up or overwrite silently during multi-client sync**: Run `sync --check-only` first, present a concise summary and backup recommendation, and only run `--apply` after explicit user confirmation.
5. **Maintain via `register` / `update` only**: Never hand-edit generated indexes or delete existing IDs (`T001`, `T002`, ...); retire or supersede via `update --id T0xx --retire "..."`.

---

## Installation

### Option 1: Install as an Agent Skill via Git (Recommended)

Clone directly into your AI agent's skills directory:

```bash
# Universal / Antigravity / Codex / multi-agent skills directory
git clone https://github.com/1dream1436/agent-tool-registry.git ~/.agents/skills/agent-tool-registry

# Claude Code
git clone https://github.com/1dream1436/agent-tool-registry.git ~/.claude/skills/agent-tool-registry
```

### Option 2: Download Release Bundle (ZIP + SHA256)

1. Download `agent-tool-registry-v2.0.0.zip` and `SHA256SUMS.txt` from [GitHub Releases](https://github.com/1dream1436/agent-tool-registry/releases/tag/v2.0.0).
2. Verify the checksum and extract the `agent-tool-registry/` folder into your skills directory (e.g., `~/.agents/skills/agent-tool-registry` or `~/.claude/skills/agent-tool-registry`).

---

## Quick Start

> Replace `python3` with `python` or `py -3` on Windows as needed.

```bash
# 1. Initialize a brand-new local tool registry (multi-client sync pre-check enabled by default)
python3 scripts/toolreg.py init --target ~/ToolRegistry

# 2. Or non-destructively upgrade an existing registry to the unified engine
python3 scripts/toolreg.py upgrade --root ~/ToolRegistry

# 3. Fast ~30ms lookup before downloading anything (saves 95%+ tokens)
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py query ffmpeg --check-path --json

# 4. Concurrent read-only audit of unregistered local tools & MCP servers
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py audit

# 5. Mine past Agent sessions for already-installed reusable tools
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py scan-sessions --verified-only

# 6. Register a tool (single or batch)
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py register \
  --path "/path/to/tool" \
  --category "Developer Tools" \
  --purpose "One-line purpose" \
  --entry "tool --help" \
  --notes "Gotchas or path constraints"

# 7. Atomically update, rename, or retire an existing entry
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py update --id T001 --set 登记版本=2.0.0
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py update --id T001 --retire "已替代：T002"

# 8. Multi-client Skill/MCP read-only sync pre-check
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py sync --check-only

# 9. Validate or rebuild generated human/agent indexes
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py rebuild --check
```

---

## Subcommands Reference

| Subcommand | Description | Read-Only? |
| --- | --- | --- |
| `init` | Bootstrap a new registry directory (`--no-sync` to disable multi-client sync scaffold) | Writes new dir |
| `upgrade` | Non-destructively upgrade an existing registry to `toolreg.py` v2.0.0 | Engine only |
| `query` | Sub-30ms ranked lookup + local `PATH` probe (`--check-path`, `--json`) | ✅ Read-only |
| `register` | Register a single tool or `--batch <items.json\|csv>` with version probing | Atomic write |
| `update` | Atomically edit fields (`--set`), retire (`--retire`), or rename (`--allow-rename`) | Atomic write |
| `rebuild` | Validate (`--check`) or rebuild dual human/agent indexes from master CSV | `--check` only |
| `audit` | Concurrently discover unregistered local tools, package managers, MCPs, and missing paths | ✅ Read-only |
| `scan-sessions` | Extract verified installed tools from real shell calls across 7+ Agent session logs | ✅ Read-only |
| `sync` | Read-only multi-client Skill/MCP sync pre-check (`--check-only`) and opt-in `--apply` | ✅ Default read-only |

---

## Proactive Global Rules

To make your AI agents check the registry automatically **before** downloading tools without waiting for manual invocation, copy the compact 6-line rule template from [`references/global-rules-snippet.md`](references/global-rules-snippet.md) into your agent's global rules file:

| Agent / Client | Global Rules Location |
| --- | --- |
| **Antigravity** | User Rules / `~/.gemini/GEMINI.md` |
| **Claude Code** | `~/.claude/CLAUDE.md` |
| **Codex** | `~/.codex/AGENTS.md` |
| **Cursor** | Cursor Settings → Rules for AI (or `.cursor/rules/*.mdc`) |
| **Gemini CLI / Windsurf** | `~/.gemini/GEMINI.md` or Global Rules / `AGENTS.md` |

---

## Repository Structure

```text
agent-tool-registry/
├── SKILL.md                             # Open-standard Agent Skill instructions (agentskills.io)
├── README.md                            # English documentation
├── README.zh-CN.md                      # 简体中文文档
├── CHANGELOG.md                         # Bilingual release history
├── CONTRIBUTING.md                      # Bilingual contribution guidelines
├── SECURITY.md                          # Bilingual security policy
├── LICENSE                              # MIT License
├── references/
│   ├── global-rules-snippet.md          # 6-line proactive global rules template
│   └── schema-and-rules.md              # 18-column CSV schema, 9 sync check types & session log sources
├── scripts/
│   ├── toolreg.py                       # Single-file zero-dependency Python 3.10+ engine (v2.0.0)
│   └── test_registry.py                 # 29-case adversarial end-to-end test suite
└── .github/
    ├── workflows/ci.yml                 # Cross-platform CI (Ubuntu / Windows / macOS × Python 3.10 & 3.12)
    ├── ISSUE_TEMPLATE/                  # Bilingual bug report & feature request templates
    └── pull_request_template.md         # Bilingual PR template
```

---

## Running Tests

Run the built-in 29-case adversarial test suite (zero external test dependencies, uses `unittest`):

```bash
python3 scripts/test_registry.py
```

---

## Contributing, Security & License

- **Changelog**: See [`CHANGELOG.md`](CHANGELOG.md)
- **Contributing**: See [`CONTRIBUTING.md`](CONTRIBUTING.md)
- **Security**: See [`SECURITY.md`](SECURITY.md)
- **License**: [MIT License](LICENSE) © 2026 [1dream1436](https://github.com/1dream1436)
