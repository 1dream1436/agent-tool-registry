# 全局规则主动触发模板（Global Rules Snippets）

为了让 Agent 在**下载/安装通用工具前主动查重、安装后主动登记**（无需每次等用户手动触发 Skill），建议把下面这段精简规则加入你常用 Agent 的全局规则中。

> 请将 `<你的登记表路径>` 替换为实际路径（如 `C:\Users\you\ToolRegistry` 或 `~/ToolRegistry`），`<PY>` 替换为本机可用的 Python 3.10+ 命令（如 `python3`、`python`、`py -3` 或完整 `python.exe` 路径）。

---

## 通用精简版（推荐直接粘贴）

```markdown
## 本机工具登记与复用规则
1. 下载或安装任何可复用的通用工具/项目前，先运行 `<PY> "<你的登记表路径>/01_工具索引/维护/toolreg.py" query <关键词> --check-path --json` 查重并检查本机是否已安装，优先复用已有工具，避免重复下载。
2. 新下载/安装可复用工具后，运行 `<PY> "<你的登记表路径>/01_工具索引/维护/toolreg.py" register --path <路径> --category <类别> --purpose <用途> --entry <调用入口> --notes <避坑注意>` 完成登记；修改或停用已有条目使用 `toolreg.py update`。
3. 禁止擅自移动已存在的工具目录；原路径找不到文件/目录时，不得直接断定工具停用或已删，必须先本机排查是否挪了位置或客户端升级换了子目录。
4. 调用多个 Agent 共用的 Skill/MCP 前，先运行只读预检 `<PY> "<你的登记表路径>/01_工具索引/维护/toolreg.py" sync --check-only`；发现落后、需 UI 核对或待清理备份时先向用户汇报摘要与备份建议，禁止擅自备份或覆盖。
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

> **安全约定**：写入任何全局规则文件前，必须先向用户展示拟追加内容并征得同意，绝不覆盖用户原有规则。
