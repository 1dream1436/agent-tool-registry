---
name: agent-tool-registry
description: Initialize, query, register, audit, and sync a lightweight local tool registry for AI agents to avoid duplicate downloads, save disk space, and preserve invocation notes and gotchas. Includes zero-to-one bootstrap, fast low-token lookup, structured Agent session history mining, and default-enabled multi-client Skill/MCP sync pre-check. Use when initializing a tool registry, checking if a local tool is already installed before downloading, registering or updating a tool, auditing unregistered tools/MCPs, scanning past Agent sessions for installed tools, or running multi-client sync pre-checks. (初始化工具登记表、下载前查重复用、登记或更新工具、盘点未登记工具、从历史会话捞工具、多端同步预检时使用。)
license: MIT
compatibility: Python 3.10+ standard library only (zero external dependencies); Windows, macOS, and Linux.
metadata:
  version: "2.0.0"
---

# agent-tool-registry

轻量、零侵入、纯文件 + 单文件零依赖 Python 引擎（`toolreg.py`）的本机工具登记体系：
- **不搬动已有工具目录**，用唯一主表 `02_登记明细/工具登记主表.csv` 驱动人类/Agent 双索引；
- **省 95%+ 上下文 Token**：日常查重用 `query` 子命令而非整表读取；
- **默认启用多端同步预检**：`00_通用更新登记/` 只读比对共用 Skill/MCP 并维护备份台账；
- **结构化历史会话挖掘**：只解析真实执行过的 Shell Tool-Call，过滤聊天/文档噪音。

## Python 解释器解析约定（跨平台必读）

不要假设 `python` 一定在当前 Shell 的 `PATH` 中。按以下顺序解析 `<PY>`：
1. 优先尝试 `python3`、`python`、`py -3`（Windows）；
2. 若均不可用，尝试 `uv run python` 或从既有登记表/本机常见安装路径（如 Windows `AppData\Local\Programs\Python\Python3*\python.exe`）定位真实 Python 3.10+ 解释器；禁止为了跑本脚本而新装 Python。

## 5 条不可违背的铁律

1. **下载前先查重**：准备下载/安装任何可复用通用工具前，先运行 `<PY> <toolreg> query <关键词> --check-path --json`；命中「在用」条目则直接按其调用方式与避坑注意复用。
2. **禁止擅自移动已有工具**：已有工具一律原地登记，防止历史会话、MCP 配置、脚本或快捷方式断链。
3. **路径缺失不得直接判停用或已删**：工具路径、多端落点或备份路径找不到时，可能是挪了位置或客户端升级换了哈希子目录，**必须先本机排查确认**。
4. **多端同步禁止擅自备份或覆盖**：调用多端共用 Skill/MCP 前先运行 `sync --check-only`；发现落后、需 UI 人工核对或待清理备份时，先向用户汇报摘要与备份建议，**由用户拍板后再决定是否 `--apply --target <ID> [--backup]`**。
5. **用 `register` / `update` 维护，不手改生成索引、不删已有 ID**：停用/替代统一走 `update --id T0xx --retire "停用|已替代：T0yy"`。

---

## 工作流速查

### 1. 从无到有一键初始化（或无损升级既有登记表）

- **新用户建库**（仅确认存放目录 + 可选扁平便携工具目录；`00_通用更新登记` 默认启用，仅用户明确要求才加 `--no-sync`）：
  ```bash
  <PY> "<skill_dir>/scripts/toolreg.py" init --target "<登记表根目录>" [--portable-dir "<可选扁平目录>"]
  ```
- **已有旧登记表升级到统一引擎**（不动任何用户 CSV/文档）：
  ```bash
  <PY> "<skill_dir>/scripts/toolreg.py" upgrade --root "<既有登记表根目录>"
  ```
- **首轮盘点（只读，展示候选清单由用户确认后再批量登记）**：
  ```bash
  <PY> "<root>/01_工具索引/维护/toolreg.py" audit
  <PY> "<root>/01_工具索引/维护/toolreg.py" scan-sessions --verified-only
  ```
- **接入主动触发全局规则**：按需读取 [global-rules-snippet.md](references/global-rules-snippet.md)，向用户展示适配当前 Agent 的 6 行规则，征得同意后再写入。

### 2. 日常查重（高频首选，30ms）

```bash
<PY> "<root>/01_工具索引/维护/toolreg.py" query <关键词> [--check-path] [--json]
```
同时自动探查本机非沙箱 `PATH`；未命中但仍怀疑已装时运行 `audit`。

### 3. 登记新工具（单条或确认后批量）

```bash
<PY> "<root>/01_工具索引/维护/toolreg.py" register \
  --path "<工具路径/目录/URL>" --category "<类别>" \
  --purpose "<用途>" --entry "<调用入口>" --notes "<避坑注意>" [--dry-run] [--force]
```
多条确认后批量入表（只备份一次、只重建一次索引）：`register --batch <items.json|csv>`。

### 4. 原子修订 / 停用 / 改名（替代手改 18 列 CSV）

```bash
<PY> "<root>/01_工具索引/维护/toolreg.py" update --id T012 --set 登记版本=2.5.0 --set 限制与注意="..."
<PY> "<root>/01_工具索引/维护/toolreg.py" update --id T012 --retire "已替代：T089"
<PY> "<root>/01_工具索引/维护/toolreg.py" update --id T012 --set 名称=新名称 --allow-rename
```

### 5. 盘点本机、挖掘历史会话与多端同步

- **并发盘点未登记工具、MCP 服务与缺失路径**：`toolreg.py audit [--all-dirs] [--include-system-pm] [--export] [--json]`
- **检索 Agent 历史会话**（支持 Antigravity / Antigravity CLI / Codex / Claude Code / Gemini CLI / Cursor / OpenClaw 及 `--session-dir`）：
  `toolreg.py scan-sessions [--days 90] [--verified-only] [--export] [--json]`
- **多端共用物只读预检**：`toolreg.py sync --check-only [--client <名>] [--json]`
- **全表预检与重建**：`toolreg.py rebuild --check` / `toolreg.py rebuild`

主表 18 列字段定义与多端同步清单 Schema 见 [schema-and-rules.md](references/schema-and-rules.md)。
