# 主表字段、多端同步清单与会话扫描规范

## 1. 主表字段（18 列，UTF-8 BOM）

- 中文默认布局：`02_登记明细/工具登记主表.csv`
- 英文布局（`init --lang en`）：`02_registry/tools_master.csv`（对应英文 `snake_case` 表头；`update --set` 同时识别中英文列名）

| 中文列名 | 英文列名 (`--lang en`) | 必填 | 说明 |
|---|---|---|---|
| `ID` | `id` | 是 | 固定编号（`T001`, `T002`, ...），永不重编号、永不删除、永不复用 |
| `名称` | `name` | 是 | 工具或环境名称；同一工具改名需用 `--allow-rename` |
| `类别` | `category` | 是 | 用途分类（如 `运行时与基础工具`、`音视频处理` / `Developer Tools`） |
| `用途` | `purpose` | 建议 | 一句话说明这个工具用来做什么 |
| `登记版本` | `version` | 建议 | 登记时探测或确认的版本号 / commit hash（Windows 支持 PE `VS_FIXEDFILEINFO` 只读探测） |
| `安装或下载路径` | `install_path` | 建议 | 实际安装目录、下载路径或包环境说明 |
| `主入口路径` | `path` | 建议 | 面向使用者的主可执行文件、目录或 URL（支持 `%APPDATA%` / `~` 环境变量展开） |
| `调用入口` | `entry` | 建议 | 具体调用命令、工作目录要求或“不要当独立应用启动”等说明 |
| `历史验证状态` | `verified_status` | 建议 | 带日期的验证结论（区分“仅元数据登记”与“已实测跑通”） |
| `检查日期` | `check_date` | 自动 | 路径、名称或状态最近一次发生变化的日期 |
| `详细说明` | `detail` | 是 | 相对登记表根目录的专项说明文件路径（可带 `#章节`），文件必须存在且不可越界 |
| `限制与注意` | `notes` | 建议 | 避坑重点：依赖、已知 Bug、固定路径原因、切勿重装/覆盖提示等 |
| `搜索关键词` | `keywords` | 建议 | 便于 Agent 检索的别名与关键词 |
| `检查路径` | `check_path` | 可选 | 当实际检查路径与 `主入口路径` 不同时填写，否则留空；本地绝对路径检查不会被 `非路径说明` 掩盖 |
| `非路径说明` | `non_path_note` | 可选 | 用于随解释器提供的包等无单一独立路径的对象 |
| `任务` | `task` | 可选 | 用于 MD 索引「按任务快速定位」，留空回退到 `类别` |
| `导航关键词` | `nav_keywords` | 可选 | 任务导航展示词，留空回退到 `名称` |
| `状态` | `status` | 是 | 默认 `在用`（英文 `active`）；停用或替代写 `停用` / `retired` 或 `已替代：T0xx` / `superseded: T0xx` |

---

## 2. 多端同步清单（`00_通用更新登记/同步清单.json` / `00_sync/sync_manifest.json`）支持的检查类型

每条 `item` 包含 `id`、`name`、`kind`、`latest_version`、`update_summary`、`backup_recommended`、`backup_reason`、`targets`（可选 `source_path`）。

| `target.type` | 用途 | 关键字段 |
|---|---|---|
| `regex` | 检查配置文件/源码中的版本号 | `path`, `pattern`, `expected`, 可选 `replace_template` |
| `regex_optional` | 同上，文件不存在或未引用时标为 `skipped` 不报错；支持全量替换 | `path`, `pattern`, `expected`, `replace_template` |
| `json_field` | 检查 JSON 文件里的嵌套字段（如 `version`） | `path`, `field`, `expected` |
| `skill_frontmatter_version` | 检查 `SKILL.md` 前 25 行 frontmatter `version` 与 `required_siblings` | `path`, `expected`, `required_siblings` |
| `file_exists` | 检查标记文件或目录是否存在 | `path` |
| `exe_version` | 运行本地 CLI 获取版本号 | `path`, `args`, `pattern`, `expected` |
| `git_head` | 检查本地 Git 仓库短 commit hash | `path`, `expected` |
| `dir_sync_hash` | 对比 `target.source_path`（或 `item.source_path`）与 `target.path` 哈希；支持 `ignore_files` 与安全镜像同步（跳过 `.git`/`__pycache__`/`.venv`/`node_modules`/`*.pyc`/`.DS_Store`） | `source_path`, `path`, `ignore_files` |
| `manual_ui` | 客户端 UI 内配置，提醒人工核对 | `path`, `verified_version`, `expected`, `manual_hint` |

---

## 3. `scan-sessions` 支持的 Agent 会话日志源

| Agent | 默认扫描位置（含环境变量覆盖） | 解析方式 |
|---|---|---|
| **Antigravity / CLI** | `~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl`、`~/.gemini/antigravity-cli/brain/...` | 结构化解析 `PLANNER_RESPONSE.tool_calls`（仅 `run_command`/`bash`/`shell`） |
| **Codex** | `$CODEX_HOME` 或 `~/.codex/sessions/**/*.jsonl` | 追踪 `session_meta.cwd`，解析 `custom_tool_call(name=exec)` 与 `function_call(exec_command/shell_command)` |
| **Claude Code** | `$CLAUDE_CONFIG_DIR` 或 `~/.claude/projects/**/*.jsonl` | 追踪 `cwd`，解析 `message.content[].type=tool_use (name=Bash)` |
| **Gemini CLI** | `$GEMINI_CLI_HOME` 或 `~/.gemini/tmp/*/chats/session-*.jsonl` / `.json` | 解析 `toolCalls` 中的 shell 调用 |
| **Cursor** | `~/.cursor/chats/**/*.jsonl` 及各系统 `Cursor/User/globalStorage/state.vscdb` | JSONL + 零依赖只读 `sqlite3`（`mode=ro&immutable=1`） |
| **OpenClaw / 自定义** | `~/.openclaw/agents/**/sessions/*.jsonl` 或 `--session-dir` | JSONL 结构化解析（纯 `.md`/`.txt` 按命令行首回退） |
