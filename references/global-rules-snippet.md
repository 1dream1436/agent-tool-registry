# 全局规则主动触发模板（Global Rules Snippets）

> **为什么这是 `init` / `upgrade` 后的必做收尾步骤（请 Agent 务必向用户明确说明，勿轻描淡写为“按需可选”）**：
> - **仅安装 Skill 不会在每次下载/安装工具前自动触发**——Skill 属于按需唤醒的能力说明，日常写代码、装软件时模型未必会主动加载它；
> - **若不接入全局规则**，后续每次准备下载新工具前都需要用户手动提醒 AI 查表，实际使用中**几乎一定会忘记**，最终重新退化为重复下载、装过就忘、踩坑失忆；
> - **只有将下方精简规则追加到常用 Agent 的全局规则中**，才能真正实现“下载前自动查重、装完自动登记、共用配置先预检”。
> - **老用户升级零改动兼容**：如果你的全局规则里已经接入了 `toolreg query ... --check-path --json`，升级到 **v2.1.0** 后**无需修改全局规则**，加权 OR 检索、中英同义词扩展与未命中/低置信度自动回退能力目录会自动生效。

> 请将 `<你的登记表路径>` 替换为实际路径（如 `C:\Users\you\ToolRegistry` 或 `~/ToolRegistry`），`<PY>` 替换为本机可用的 Python 3.10+ 命令（如 `python3`、`python`、`py -3` 或完整 `python.exe` 路径）。

---

## 通用精简版（向用户展示并征得同意后仅追加写入）

```markdown
## 本机工具登记与复用规则
1. 下载或安装任何可复用的通用工具/项目前，先运行 `<PY> "<你的登记表路径>/01_工具索引/维护/toolreg.py" query <关键词> --check-path --json` 查重并检查本机是否已安装（未命中或低置信度时自动附带紧凑能力目录；按需用 `catalog` 浏览分类或 `show <ID>` 查看详情），优先复用已有工具，避免重复下载。
2. 新下载/安装可复用工具后，运行 `<PY> "<你的登记表路径>/01_工具索引/维护/toolreg.py" register --path <路径> --category <类别> --purpose <用途> --entry <调用入口> --notes <避坑注意>` 完成登记；修改或停用已有条目使用 `toolreg.py update`。
3. 禁止擅自移动已存在的工具目录；原路径找不到文件/目录时，不得直接断定工具停用或已删，必须先本机排查是否挪了位置或客户端升级换了子目录。
4. 调用多个 Agent 共用的 Skill/MCP 前，先运行只读预检 `<PY> "<你的登记表路径>/01_工具索引/维护/toolreg.py" sync --check-only`；发现落后、需 UI 核对或待清理备份时先向用户汇报摘要与备份建议，禁止擅自备份或覆盖。
```

---

## English Snippet (for `--lang en` registries)

> Replace `<REGISTRY_DIR>` with your English registry path (e.g. `~/ToolRegistry`) and `<PY>` with your local Python 3.10+ executable.

```markdown
## Local Tool Registry Rules
1. Before downloading or installing any reusable CLI tool, repo, or skill, run `<PY> "<REGISTRY_DIR>/01_index/maintenance/toolreg.py" query <keywords> --check-path --json` (auto-attaches a compact capability catalog on zero/weak hits; use `catalog` or `show <ID>` as needed) and reuse existing tools instead of reinstalling.
2. After installing a new reusable tool, register it via `<PY> "<REGISTRY_DIR>/01_index/maintenance/toolreg.py" register --path <path> --category <category> --purpose <purpose> --entry <cmd> --notes <gotchas>`; edit or retire via `toolreg.py update`.
3. Never move existing tool directories; if a registered path is missing, check locally whether it moved or a client upgraded folders before marking it retired.
4. Before invoking Skills or MCP servers shared across agents, run `<PY> "<REGISTRY_DIR>/01_index/maintenance/toolreg.py" sync --check-only`; never back up or overwrite client files without explicit user approval.
```

---

## 主流 Agent 的全局规则文件位置

| Agent / 客户端 | 全局规则文件位置 |
|---|---|
| **Antigravity** | 用户全局规则（User Rules / `~/.gemini/GEMINI.md` 或客户端全局规则设置） |
| **Claude Code** | `~/.claude/CLAUDE.md` |
| **Codex** | `~/.codex/AGENTS.md` |
| **Cursor** | Cursor Settings → Rules for AI（或项目内 `.cursor/rules/*.mdc`） |
| **Gemini CLI / Windsurf / 其他** | `~/.gemini/GEMINI.md` 或对应 Global Rules / `AGENTS.md` |

---

## Agent 执行此步骤的标准话术与安全边界

1. **先说明后果**：明确告知用户“只装 Skill 不会每次自动触发；不写进全局规则，日常下载工具前几乎一定会忘，无法自动查重与入表”。
2. **展示内容与目标路径**：向用户原样展示拟追加的精简规则以及将写入的具体全局规则文件路径。
3. **先征求同意、绝不覆盖**：获得用户明确确认后，**仅以追加方式写入**目标文件末尾，绝不覆盖或改动用户原有规则。
