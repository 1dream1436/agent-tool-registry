---
name: agent-tool-registry
description: Initialize, query, browse catalog, inspect details, register, audit, and sync a lightweight local tool registry for AI agents to avoid duplicate downloads, save disk space, and preserve invocation notes and gotchas. Includes zero-to-one bootstrap, high-recall low-token lookup with auto-fallback capability catalog, structured Agent session history mining, and default-enabled multi-client Skill/MCP sync pre-check. Use when initializing a tool registry, checking if a local tool is already installed before downloading, browsing available local tools, registering or updating a tool, auditing unregistered tools/MCPs, scanning past Agent sessions for installed tools, or running multi-client sync pre-checks. (初始化工具登记表、下载前查重复用、浏览能力目录、登记或更新工具、盘点未登记工具、从历史会话捞工具、多端同步预检时使用。)
license: MIT
compatibility: Python 3.10+ standard library only (zero external dependencies); Windows, macOS, and Linux.
metadata:
  version: "2.2.0"
---

# agent-tool-registry

轻量、零侵入、纯文件 + 单文件零依赖 Python 引擎（`toolreg.py` v2.2.0）的本机工具登记体系（注：本 Skill 与 PyPI 同名运行时框架 `atr` 无关，为本机纯文件工具账本）：
- **不搬动已有工具目录**，支持中文默认布局（`02_登记明细/工具登记主表.csv`）与英文布局（`init --lang en`：`02_registry/tools_master.csv`），驱动人类/Agent 双索引；
- **高召回 + 省 95%+ 上下文 Token**：`query` 支持加权 OR 排序、全词命中强加权、轻量中英同义词扩展，以及未命中/低置信度时**自动回退紧凑能力目录**（零盲区、不漏已有工具）；搭配 `catalog` 与 `show <ID>` 精准浏览与查看详情；
- **默认启用多端同步预检**：`00_通用更新登记/`（或英文版 `00_sync/`）只读比对共用 Skill/MCP 并维护备份台账；
- **结构化历史会话挖掘**：只解析真实执行过的 Shell Tool-Call，过滤聊天/文档噪音。

## Python 解释器解析约定（跨平台必读）

不要假设 `python` 一定在当前 Shell 的 `PATH` 中。按以下顺序解析 `<PY>`：
1. 优先尝试 `python3`、`python`、`py -3`（Windows）；
2. 若均不可用，尝试 `uv run python` 或从既有登记表/本机常见安装路径（如 Windows `AppData\Local\Programs\Python\Python3*\python.exe`）定位真实 Python 3.10+ 解释器；禁止为了跑本脚本而新装 Python。

## 5 条不可违背的铁律

1. **下载前先查重**：准备下载/安装任何可复用通用工具前，先运行 `<PY> <toolreg> query <关键词> --check-path --json`；命中「在用」条目则直接按其调用方式与避坑注意复用；未命中或低置信度时查看自动附带的紧凑能力目录，必要时用 `show <ID>` 查看完整详情。
2. **禁止擅自移动已有工具**：已有工具一律原地登记，防止历史会话、MCP 配置、脚本或快捷方式断链。
3. **路径缺失不得直接判停用或已删**：工具路径、多端落点或备份路径找不到时，可能是挪了位置或客户端升级换了哈希子目录，**必须先本机排查确认**。
4. **多端同步禁止擅自备份或覆盖**：调用多端共用 Skill/MCP 前先运行 `sync --check-only`；发现落后、需 UI 人工核对或待清理备份时，先向用户汇报摘要与备份建议，**由用户拍板后再决定是否 `--apply --target <ID> [--backup]`**。
5. **用 `register` / `update` 维护，不手改生成索引、不删已有 ID**：停用/替代统一走 `update --id T0xx --retire "停用|已替代：T0yy"`（英文库可用 `"retired"` / `"superseded: T0yy"`）。

---

## 工作流速查

### 1. 从无到有一键初始化（或无损升级既有登记表）

- **新用户建库**（确认存放目录、语言布局 `--lang zh|en` 及可选扁平便携工具目录；多端同步预检默认启用，仅用户明确要求才加 `--no-sync`）：
  ```bash
  <PY> "<skill_dir>/scripts/toolreg.py" init --target "<登记表根目录>" [--lang en|zh] [--portable-dir "<可选扁平目录>"]
  ```
- **已有旧登记表升级到统一引擎**（自动识别既有中文或英文布局，不动任何用户 CSV/文档，保留 `catalog_expand_limit` 等配置）：
  ```bash
  <PY> "<skill_dir>/scripts/toolreg.py" upgrade --root "<既有登记表根目录>"
  ```
- **首轮盘点（只读，展示候选清单由用户确认后再批量登记）**（英文库路径为 `01_index/maintenance/toolreg.py`）：
  ```bash
  <PY> "<root>/01_工具索引/维护/toolreg.py" audit
  <PY> "<root>/01_工具索引/维护/toolreg.py" scan-sessions --verified-only
  ```
- **【收尾必做 · 不可跳过】接入主动触发全局规则**：
  `init` 或 `upgrade` 完成后，**必须**读取 [global-rules-snippet.md](references/global-rules-snippet.md) 完成以下告知与确认流程（绝不要当成“按需可选”顺口略过）：
  1. **若为 `upgrade` 且用户全局规则已接入 `toolreg query`**：明确告知用户**无需修改现有全局规则**，加权 OR 检索、同义词扩展与自动回退能力目录已自动生效。
  2. **若为新初始化（`init`）或尚未接入全局规则**：必须明确向用户说明后果——**仅安装 Skill 不会在每次下载工具前自动触发；不接入全局规则，之后每次装工具都要手动提醒 AI 查表，实际使用中几乎一定会忘记；只有接入全局规则才能真正做到下载前自动查重、装完自动登记**。随后展示拟追加的精简规则与对应全局规则文件路径，**征得用户明确同意后仅追加写入（绝不覆盖原有规则）**。

### 2. 日常查重、浏览能力目录与查看详情（高频首选，30ms）

- **高召回查重（带自动回退能力目录）**：
  ```bash
  <PY> "<root>/01_工具索引/维护/toolreg.py" query <关键词...> [--check-path] [--max-expand <N>] [--no-fallback] [--json]
  ```
  - 采用加权 OR 排序 + 全词命中强加权 + 轻量中英能力同义词扩展（如 `动图/压制/转码 <-> ffmpeg/video`、`论文/ocr <-> pdf/doc`、`配音/语音 <-> audio/tts`、`抓取/爬虫 <-> download/crawl`、`建模/渲染 <-> blender/three`），并顺带探查本机非沙箱 `PATH`。
  - 当检索词非空且出现**零命中（`zero_hit`）**或**低置信度弱命中（`low_confidence`）**时，自动附带紧凑能力目录（`--json` 模式下仍保持 100% 合法 JSON，返回 `fallback_triggered`、`fallback_reason`、`fallback_catalog`）；可用 `--no-fallback` 关闭。
- **紧凑能力目录（全局扫盲，~100 条仅 ~1,200–1,800 tokens）**：
  ```bash
  <PY> "<root>/01_工具索引/维护/toolreg.py" catalog [--category <子串> ...] [--max-expand <N>] [--full] [--all] [--json]
  ```
  - 输出格式：`[类别] T003 FFmpeg(剪辑/转码/动图) | T011 yt-dlp(视频下载)`，单条用途确定性压缩至 <=18 汉字等宽。
  - `--category` 支持重复传入与大小写不敏感子串匹配（如 `--category MCP` 一次展开多个含 MCP 的类别）。
  - 展开上限优先级：CLI `--max-expand` > `registry.config.json["catalog_expand_limit"]` > 默认 `200`。当在用条目数超过上限且未指定 `--full` / `--category` 时，自动折叠为类别汇总表，同时将 **1–2 条小类别的工具 ID 与名称直接内联在同一行**，彻底消除碎片类别盲区。
- **按 ID 查看完整详情 + 实时路径核验**：
  ```bash
  <PY> "<root>/01_工具索引/维护/toolreg.py" show <ID...> [--check-path] [--json]
  ```
  从 `catalog` 或 `query` 锁定候选编号后，用 `show T003 T011 --check-path` 一次拉取完整调用入口、避坑注意与实时路径状态。

### 3. 登记新工具（单条或确认后批量）

```bash
<PY> "<root>/01_工具索引/维护/toolreg.py" register \
  --path "<工具路径/目录/URL>" --category "<类别>" \
  --purpose "<用途>" --entry "<调用入口>" --notes "<避坑注意>" [--dry-run] [--force]
```
多条确认后批量入表（只备份一次、只重建一次索引）：`register --batch <items.json|csv>`。

### 4. 原子修订 / 停用 / 改名（替代手改 18 列 CSV，同时支持中英文列名）

```bash
<PY> "<root>/01_工具索引/维护/toolreg.py" update --id T012 --set version=2.5.0 --set notes="..."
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
