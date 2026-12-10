# agent-tool-registry

<p align="center">
  <strong>轻量、零侵入、单文件零依赖的本机 AI Agent 工具登记体系与开放标准 Skill。</strong><br/>
  <strong>Lightweight, zero-dependency, non-intrusive local tool registry &amp; Agent Skill for AI coding agents.</strong>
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

> **不搬动你电脑里的任何一个文件，让所有 AI Agent 记住你装过什么工具、怎么调用、踩过哪些坑。**  
> **Never move a single existing file on your machine — let every AI Agent remember what tools you already installed, how to invoke them, and every gotcha you already hit.**

---

## 为什么需要 `agent-tool-registry`？

大多数人在高频使用 AI 编程 Agent（**Antigravity / Claude Code / Codex / Cursor / Gemini CLI / OpenClaw / Windsurf**）时，都会遇到同一套痛点：

- **重复下载**：同一个 CLI 工具或开源项目被不同会话重复下载三遍，磁盘越来越满；
- **装过就忘**：工具装在某个角落，下次新开会话 Agent 找不到入口或调用参数；
- **踩坑失忆**：之前排查过的版本冲突、依赖坑、固定路径限制，换个会话全忘光；
- **多端漂移**：多个 Agent 共用 Skill / MCP 配置时，版本悄悄不同步，甚至互相覆盖。

`agent-tool-registry` 把一套经过长期实战打磨的纯文件工具登记表封装成 **单文件零依赖 Python 引擎（`scripts/toolreg.py`）+ 开放标准 Agent Skill（`SKILL.md`，遵循 [agentskills.io](https://agentskills.io) 规范）**，开箱即用、跨平台（Windows / macOS / Linux）、零侵入。

---

## 核心特性

- **单文件零依赖统一引擎（`toolreg.py` v2.0.0）**  
  纯 Python 3.10+ 标准库，无需安装任何第三方包；提供 `init`、`upgrade`、`query`、`register`、`update`、`rebuild`、`audit`、`scan-sessions`、`sync` 共 **9 大子命令**。
- **省 95%+ 上下文 Token 的毫秒级查重（`query`）**  
  `toolreg.py query <关键词> --check-path --json` 在 ~30ms 内返回 Top 匹配结果并顺带探测本机 `PATH`，不用每次让 Agent 读几万字节的完整 CSV/Markdown 表格。
- **工程级防呆保护与原子操作**  
  - 原子写入锁 + 发布失败自动回滚；
  - `update` 子命令实现原子修订、停用（`--retire`）与显式改名（`--allow-rename`），彻底告别 LLM 手改 18 列 CSV；
  - `register --batch` 一次命令批量登记、一次备份、一次重建索引，内置 Windows PE `VS_FIXEDFILEINFO` 只读版本探测；
  - 拦截重复 ID、误删 ID、静默改名；自动轮转保留最近 5 组完整索引备份与 5 份主表备份；整库随时可搬家。
- **并发只读盘点 + 工具指纹分级（`audit`）**  
  并发扫描下载目录、常见用户 bin 目录、全局包管理器与本地 MCP 配置文件，自动折叠非工具普通文件夹，并列出登记后缺失的路径（严格遵循“先排查再定状态”铁律）。
- **结构化 Agent 历史会话挖掘（`scan-sessions`）**  
  精准解析 **Antigravity / Antigravity CLI / Codex / Claude Code / Gemini CLI / Cursor**（JSONL + 只读 `sqlite3`）/ **OpenClaw** 及自定义 `--session-dir` 中的真实 Shell Tool-Call（彻底过滤文档引用与闲聊噪音），核验本机存在并与主表去重。
- **默认启用的多端同步预检（`sync`）**  
  内置 `00_通用更新登记/` 只读预检，支持 **9 种检查类型**（`regex`、`regex_optional`、`json_field`、`skill_frontmatter_version`、`file_exists`、`exe_version`、`git_head`、`dir_sync_hash` 含 `ignore_files` 安全镜像同步、`manual_ui`）以及备份台账自动轮转回写；**默认绝不擅自备份或覆盖任何客户端文件**。
- **主动触发全局规则模板**  
  附带 6 行精简规则模板（[`references/global-rules-snippet.md`](references/global-rules-snippet.md)），接入各 Agent 全局规则后即可实现“下载前自动查重、装完自动登记”。

---

## 5 条不可违背的铁律

1. **下载前先查重**：准备下载或安装任何可复用工具前，先运行 `query <关键词> --check-path --json`；命中「在用」条目则直接按其调用方式与避坑注意复用。
2. **禁止擅自移动已有工具**：已有工具一律原地登记，防止历史会话、MCP 配置、脚本或快捷方式断链。
3. **路径缺失不得直接判停用或已删**：工具路径、多端落点或备份路径找不到时，可能是挪了位置或客户端升级换了哈希子目录，必须先本机排查确认。
4. **多端同步禁止擅自备份或覆盖**：调用多端共用 Skill/MCP 前先运行 `sync --check-only`；向用户汇报摘要与备份建议，经用户拍板后再决定是否 `--apply`。
5. **用 `register` / `update` 维护，不手改生成索引、不删已有 ID**：停用或替代统一走 `update --id T0xx --retire "停用|已替代：T0yy"`。

---

## 安装方式

### 方式一：通过 Git 克隆到 Agent Skill 目录（推荐）

```bash
# 通用 / Antigravity / Codex / 多端共享技能目录
git clone https://github.com/1dream1436/agent-tool-registry.git ~/.agents/skills/agent-tool-registry

# Claude Code
git clone https://github.com/1dream1436/agent-tool-registry.git ~/.claude/skills/agent-tool-registry
```

### 方式二：下载 Release 压缩包（含 SHA256 校验）

1. 前往 [GitHub Releases](https://github.com/1dream1436/agent-tool-registry/releases/tag/v2.0.0) 下载 `agent-tool-registry-v2.0.0.zip` 与 `SHA256SUMS.txt`。
2. 校验哈希后解压，将 `agent-tool-registry/` 目录放入你的 Agent 技能目录（如 `~/.agents/skills/agent-tool-registry` 或 `~/.claude/skills/agent-tool-registry`）。

---

## 快速开始

> Windows 下可按需将 `python3` 替换为 `python` 或 `py -3`。

```bash
# 1. 从零初始化本机工具登记表（默认启用 00_通用更新登记 多端同步预检）
python3 scripts/toolreg.py init --target ~/ToolRegistry

# 2. 或将既有登记表无损升级到统一引擎（不动任何用户数据）
python3 scripts/toolreg.py upgrade --root ~/ToolRegistry

# 3. 日常 30ms 查重（省 95%+ 上下文 Token）
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py query ffmpeg --check-path --json

# 4. 并发只读盘点本机未登记工具与 MCP 服务
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py audit

# 5. 结构化检索 Agent 历史会话，挖掘已安装的可复用工具
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py scan-sessions --verified-only

# 6. 登记新工具（支持单条或 --batch 批量）
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py register \
  --path "/path/to/tool" \
  --category "开发工具" \
  --purpose "一句话说明用途" \
  --entry "tool --help" \
  --notes "避坑注意或路径限制"

# 7. 原子修订 / 停用已有条目
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py update --id T001 --set 登记版本=2.0.0
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py update --id T001 --retire "已替代：T002"

# 8. 多端共用 Skill/MCP 只读同步预检
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py sync --check-only

# 9. 全表预检或重建双索引
python3 ~/ToolRegistry/01_工具索引/维护/toolreg.py rebuild --check
```

---

## 子命令速查

| 子命令 | 功能说明 | 是否只读 |
| --- | --- | --- |
| `init` | 从零初始化登记表目录结构（加 `--no-sync` 可关闭多端同步模块） | 创建新目录 |
| `upgrade` | 无损升级既有登记表至 `toolreg.py` v2.0.0 | 仅更新引擎 |
| `query` | 30ms 级别排序查重 + 本机 `PATH` 探查（`--check-path`, `--json`） | ✅ 只读 |
| `register` | 登记单条或 `--batch <items.json\|csv>` 批量入表，支持自动版本探测 | 原子写入 |
| `update` | 原子修改字段（`--set`）、停用（`--retire`）或改名（`--allow-rename`） | 原子写入 |
| `rebuild` | 全表完整性预检（`--check`）或从主表重建人类/Agent 双索引 | `--check` 只读 |
| `audit` | 并发盘点本机未登记工具、包管理器、MCP 服务及缺失路径 | ✅ 只读 |
| `scan-sessions` | 从 7+ 主流 Agent 历史会话中提取真实安装过的工具 | ✅ 只读 |
| `sync` | 多端共用 Skill/MCP 只读预检（`--check-only`）与用户确认后 `--apply` | ✅ 默认只读 |

---

## 接入主动触发全局规则

将 [`references/global-rules-snippet.md`](references/global-rules-snippet.md) 中的 6 行精简规则加入常用 Agent 的全局规则，即可无需手动唤醒，自动查重与登记：

| Agent / 客户端 | 全局规则文件位置 |
| --- | --- |
| **Antigravity** | 用户全局规则（User Rules / `~/.gemini/GEMINI.md`） |
| **Claude Code** | `~/.claude/CLAUDE.md` |
| **Codex** | `~/.codex/AGENTS.md` |
| **Cursor** | Cursor Settings → Rules for AI（或 `.cursor/rules/*.mdc`） |
| **Gemini CLI / Windsurf** | `~/.gemini/GEMINI.md` 或对应 Global Rules / `AGENTS.md` |

---

## 仓库目录结构

```text
agent-tool-registry/
├── SKILL.md                             # 开放标准 Agent Skill 规范文件（agentskills.io）
├── README.md                            # 英文主文档
├── README.zh-CN.md                      # 简体中文文档
├── CHANGELOG.md                         # 英汉双语更新日志
├── CONTRIBUTING.md                      # 英汉双语贡献指南
├── SECURITY.md                          # 英汉双语安全策略
├── LICENSE                              # MIT 开源许可证
├── references/
│   ├── global-rules-snippet.md          # 6 行主动触发全局规则模板
│   └── schema-and-rules.md              # 主表 18 列字段定义、9 种同步检查类型与会话日志源
├── scripts/
│   ├── toolreg.py                       # 单文件零依赖 Python 3.10+ 引擎（v2.0.0）
│   └── test_registry.py                 # 29 项自动化对抗测试套件
└── .github/
    ├── workflows/ci.yml                 # 跨平台 CI（Ubuntu / Windows / macOS × Python 3.10 & 3.12）
    ├── ISSUE_TEMPLATE/                  # 英汉双语 Bug 反馈与功能建议模板
    └── pull_request_template.md         # 英汉双语 PR 模板
```

---

## 运行自动化测试

内置 29 项端到端对抗测试套件（纯 `unittest`，零外部依赖）：

```bash
python3 scripts/test_registry.py
```

---

## 更新日志、贡献、安全与许可证

- **更新日志**：[`CHANGELOG.md`](CHANGELOG.md)
- **贡献指南**：[`CONTRIBUTING.md`](CONTRIBUTING.md)
- **安全策略**：[`SECURITY.md`](SECURITY.md)
- **开源协议**：[MIT License](LICENSE) © 2026 [1dream1436](https://github.com/1dream1436)
