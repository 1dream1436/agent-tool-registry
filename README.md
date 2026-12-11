<p align="center">
  <img src=".github/assets/logo.svg" alt="agent-tool-registry logo" width="128" height="128" />
</p>

<h1 align="center">agent-tool-registry</h1>

<p align="center">
  <strong>Lightweight, zero-dependency, non-intrusive local tool registry &amp; Agent Skill for AI coding agents.</strong><br/>
  <strong>轻量、零侵入、单文件零依赖的本机 AI Agent 工具登记体系与开放标准 Skill。</strong>
</p>

<p align="center">
  <a href="README.md"><strong>English</strong></a> ·
  <a href="README.zh-CN.md"><strong>简体中文</strong></a>
</p>

<p align="center">
  <a href="https://github.com/1dream1436/agent-tool-registry/releases"><img src="https://img.shields.io/badge/version-2.2.0-blue.svg" alt="Version 2.2.0"></a>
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

> **Name Distinction (Not the PyPI `atr` Package)**  
> This repository (`1dream1436/agent-tool-registry`) is a **zero-dependency, plain-file local tool inventory & Agent Skill** for tracking tools, repos, MCPs, and gotchas already on your machine. It is **unrelated** to `agent-tool-registry` on PyPI (`atr`, a Python framework / Docker-sandboxed runtime tool marketplace for autonomous agents). **Do not install this project via `pip install agent-tool-registry`** — install via `git clone` or GitHub Releases below.

---

## Key Features

- **Single-File Zero-Dependency Engine (`toolreg.py` v2.2.0)**  
  Pure Python 3.10+ standard library — no `pip install`, no virtual environments required. Provides **11 unified subcommands**: `init`, `upgrade`, `query`, `catalog`, `show`, `register`, `update`, `rebuild`, `audit`, `scan-sessions`, and `sync`.
- **Full English & Chinese Registry Modes (`--lang en` / `--lang zh`)**  
  Initialize a clean English workspace (`--lang en`: `02_registry/tools_master.csv`, `01_index/tool_index.md`, `00_sync/`, `90_history/`, snake_case CSV headers, `active`/`retired` statuses, and English CLI/Markdown output) or keep the classic Chinese layout (`--lang zh`, default for existing users). `update --set` accepts both English and Chinese column names, and `TOOLREG_LANG=en|zh` overrides CLI output anytime.
- **High-Recall Low-Token Lookup with Auto-Fallback (`query`)**  
  `toolreg.py query <keyword...> --check-path --json` runs in ~30ms with weighted OR scoring, strong full-term match bonus, lightweight zero-dep CN/EN capability synonyms (e.g., `gif/动图/压制 <-> ffmpeg/video`, `pdf/ocr/论文 <-> pdf/doc`, `tts/配音 <-> audio/tts`), and live `PATH` probing. On **zero-hit** or **low-confidence** weak hits, it automatically attaches the compact capability catalog (disable with `--no-fallback`) — while remaining **100% backward compatible** with existing v2.0.0 global rules.
- **Compact Capability Catalog (`catalog`) & Full Inspector (`show`)**  
  - `catalog` outputs a compact category-grouped capability index (`[Category] T003 FFmpeg(剪辑/转码/动图) | T011 yt-dlp(视频下载)`) with deterministic <=18 CJK-unit truncation so ~100 active tools stay around ~1,200–1,800 tokens. Supports repeatable substring `--category`, `--full`, `--all`, `--json`, and configurable expansion limit (`--max-expand` > `registry.config.json["catalog_expand_limit"]` > default `200`). When folded, fragmented 1–2 tool categories still print ID+name inline to avoid blind spots.
  - `show <ID...>` returns full 18-column metadata + optional live path check (`--check-path`) for one or more tool IDs.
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
- **Mandatory Consequence-Disclosure Global Rules Onboarding**  
  Installing a Skill alone does not auto-trigger before every download. `init` and `upgrade` guide the agent to clearly explain this consequence, show the compact snippet ([`references/global-rules-snippet.md`](references/global-rules-snippet.md)) + target file path, and ask user consent before appending (never overwriting).

---

## How It Compares

Why not just keep a `tools.md` file, rely on generic agent memory, or use a dotfile/rules syncer? They solve different layers of the problem:

| Solution | Primary Job | Pre-Install Dedupe & Token Cost | Live Path Check & Gotchas | Auto-Discovery (`audit` / `scan-sessions`) | Multi-Client Config Sync |
|---|---|---|---|---|---|
| **`agent-tool-registry`** | **Local installed-tool ledger & invocation memory across all Agents** | ~30ms weighted OR + CN/EN synonyms + auto-fallback compact catalog (~1.2k–1.8k tokens for ~100 tools) | Yes (`--check-path`, per-tool detail notes, atomic `update` / `--retire`) | **Yes** (`audit` + real shell tool-call mining across 7+ Agent logs) | Read-only pre-check + opt-in `--apply --backup` with ledger rotation |
| **Hand-written `tools.md` + Skill** | Static manual list of CLI tools | Whole Markdown file loaded into context; misses synonyms & grows unbounded | Manual only; easy for LLMs to corrupt or forget | None (you maintain every line by hand) | None |
| **Generic Agent Memory** (e.g. `agentmemory`) | Cross-session conversation facts & project decisions | Semantic/vector or keyword recall over general notes | No local path verification, version probing, or structured ID lifecycle | Does not scan `npm`/`uv`/`pip`/MCP configs or shell tool-call logs | None |
| **Rule/Config Syncers** (e.g. `ruler`, `rulesync`) | Compile or symlink `AGENTS.md`, rules, and MCP configs across clients | Not a tool inventory | None (does not track arbitrary local binaries, repos, or gotchas) | None | **Deep** (full rule/MCP compilation & symlinks; pairs well with this project) |
| **Cheatsheet CLIs** (e.g. `navi`, `pet`) | Interactive terminal command snippets for humans | `fzf` human UI; not structured for Agent pre-install checks | None | None | None |

---

## The 5 Iron Rules

1. **Check before downloading**: Always run `query <keyword> --check-path --json` before installing any reusable tool; reuse existing active entries directly, and inspect the auto-fallback catalog / `show <ID>` when needed.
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

1. Download the latest release ZIP and `SHA256SUMS.txt` from [GitHub Releases](https://github.com/1dream1436/agent-tool-registry/releases).
2. Verify the checksum and extract the `agent-tool-registry/` folder into your skills directory (e.g., `~/.agents/skills/agent-tool-registry` or `~/.claude/skills/agent-tool-registry`).

---

## Quick Start

> Replace `python3` with `python` or `py -3` on Windows as needed.

```bash
# 1. Initialize a brand-new local tool registry (use --lang en for English folders & CSV headers)
python3 scripts/toolreg.py init --target ~/ToolRegistry --lang en

# 2. Or non-destructively upgrade an existing registry to the unified engine
python3 scripts/toolreg.py upgrade --root ~/ToolRegistry

# 3. High-recall ~30ms lookup with CN/EN synonyms & auto-fallback capability catalog
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py query ffmpeg --check-path --json

# 4. Browse compact capability catalog (repeatable substring --category, configurable --max-expand)
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py catalog
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py catalog --category MCP --category Video

# 5. Inspect full details + live path check for specific tool IDs
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py show T001 T002 --check-path

# 6. Concurrent read-only audit of unregistered local tools & MCP servers
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py audit

# 7. Mine past Agent sessions for already-installed reusable tools
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py scan-sessions --verified-only

# 8. Register a tool (single or batch)
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py register \
  --path "/path/to/tool" \
  --category "Developer Tools" \
  --purpose "One-line purpose" \
  --entry "tool --help" \
  --notes "Gotchas or path constraints"

# 9. Atomically update, rename, or retire an existing entry (accepts EN or ZH field names)
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py update --id T001 --set version=2.2.0
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py update --id T001 --retire "superseded: T002"

# 10. Multi-client Skill/MCP read-only sync pre-check
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py sync --check-only

# 11. Validate or rebuild generated human/agent indexes
python3 ~/ToolRegistry/01_index/maintenance/toolreg.py rebuild --check
```

> Using the Chinese layout (`--lang zh`, default)? Replace `01_index/maintenance/toolreg.py` with `01_工具索引/维护/toolreg.py`.

---

## Subcommands Reference

| Subcommand | Description | Read-Only? |
| --- | --- | --- |
| `init` | Bootstrap a new registry directory (`--lang en\|zh`, `--no-sync`, `--portable-dir`) | Writes new dir |
| `upgrade` | Non-destructively upgrade an existing registry to `toolreg.py` v2.2.0 | Engine only |
| `query` | Weighted OR + CN/EN synonym lookup + `PATH` probe + auto-fallback catalog (`--check-path`, `--no-fallback`, `--max-expand`, `--json`) | ✅ Read-only |
| `catalog` | Compact category-grouped capability index (`--category` repeatable substring, `--max-expand`, `--full`, `--all`, `--json`) | ✅ Read-only |
| `show` | Full metadata + optional live path verification for one or more tool IDs (`show <ID...> --check-path --json`) | ✅ Read-only |
| `register` | Register a single tool or `--batch <items.json\|csv>` with version probing | Atomic write |
| `update` | Atomically edit fields (`--set`), retire (`--retire`), or rename (`--allow-rename`) | Atomic write |
| `rebuild` | Validate (`--check`) or rebuild dual human/agent indexes from master CSV | `--check` only |
| `audit` | Concurrently discover unregistered local tools, package managers, MCPs, and missing paths | ✅ Read-only |
| `scan-sessions` | Extract verified installed tools from real shell calls across 7+ Agent session logs | ✅ Read-only |
| `sync` | Read-only multi-client Skill/MCP sync pre-check (`--check-only`) and opt-in `--apply` | ✅ Default read-only |

---

## Proactive Global Rules (Mandatory Final Step After `init`)

Installing the Skill alone does **not** guarantee your AI agent checks the registry before every download — without global rules, you must manually remind the AI every time and will almost certainly forget. Append the compact rule snippet from [`references/global-rules-snippet.md`](references/global-rules-snippet.md) (after explicit user consent; never overwrite existing rules):

> **Zero-Edit Upgrade Note**: If your global rules already call `toolreg query ... --check-path --json`, upgrading to v2.1.0 requires **zero edits** — weighted OR scoring, CN/EN synonyms, and auto-fallback capability catalog work automatically.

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
│   ├── global-rules-snippet.md          # Proactive global rules template & consent onboarding guide
│   └── schema-and-rules.md              # 18-column CSV schema, 9 sync check types & session log sources
├── scripts/
│   ├── toolreg.py                       # Single-file zero-dependency Python 3.10+ engine (v2.2.0)
│   └── test_registry.py                 # 41-case adversarial end-to-end test suite
└── .github/
    ├── workflows/ci.yml                 # Cross-platform CI (Ubuntu / Windows / macOS × Python 3.10 & 3.12)
    ├── ISSUE_TEMPLATE/                  # Bilingual bug report & feature request templates
    └── pull_request_template.md         # Bilingual PR template
```

---

## Running Tests

Run the built-in 41-case adversarial test suite (zero external test dependencies, uses `unittest`):

```bash
python3 scripts/test_registry.py
```

---

## Contributing, Security & License

- **Changelog**: See [`CHANGELOG.md`](CHANGELOG.md)
- **Contributing**: See [`CONTRIBUTING.md`](CONTRIBUTING.md)
- **Security**: See [`SECURITY.md`](SECURITY.md)
- **License**: [MIT License](LICENSE) © 2026 [1dream1436](https://github.com/1dream1436)
