# Security Policy / 安全策略

## Supported Versions / 支持版本

| Version / 版本 | Supported / 是否维护 |
| --- | --- |
| `2.0.x` | ✅ Yes / 支持 |
| `< 2.0.0` | ❌ No / 不再维护 |

## Security Design / 安全设计说明

- `agent-tool-registry` operates **100% locally** with zero network requests and zero telemetry.  
  本工具 **100% 本地运行**，不发起任何网络请求，不含任何遥测数据采集。
- `audit`, `query`, `scan-sessions`, `rebuild --check`, and `sync --check-only` are strictly **read-only**.  
  盘点、查重、历史会话扫描、索引预检与多端同步预检均为严格**只读操作**。
- `scan-sessions` opens Cursor SQLite databases in read-only immutable mode (`mode=ro&immutable=1`).  
  会话扫描以只读不可变模式读取数据库，不会锁库或改写客户端状态。
- `sync` never backs up or overwrites multi-client Skill/MCP files unless explicitly invoked with `--apply`.  
  多端同步默认仅预检，绝不在未经用户明确确认的情况下擅自备份或覆盖任何客户端文件。

## Reporting a Vulnerability / 漏洞反馈

If you discover a security vulnerability (such as path traversal, unsafe file overwrite, or unintended command execution), please **do not** open a public issue with exploit details. Instead, report it privately via GitHub Security Advisories (`Security` → `Advisories` → `Report a vulnerability`) or contact the maintainer directly.

如发现路径穿越、非预期覆盖或命令执行等安全漏洞，请勿在公开 Issue 中直接披露利用细节，请通过 GitHub Security Advisories 私密提交或直接联系维护者。
