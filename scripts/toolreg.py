#!/usr/bin/env python3
"""toolreg.py — Unified, zero-dependency local tool registry engine for AI Agents.

Pure Python 3.10+ standard library only. Cross-platform (Windows / macOS / Linux).
Subcommands:
  init          Initialize a new self-contained registry from scratch (sync enabled by default)
  upgrade       Upgrade an existing registry's embedded toolreg.py engine without touching data
  query         High-recall low-token lookup (+ PATH check + auto-fallback capability catalog)
  catalog       Compact category-grouped capability index with configurable expansion & folding
  show          Show full tool metadata and optional live path check for one or more IDs
  register      Register one tool (or --batch JSON/CSV) with metadata probing & rollback
  update        Atomically update/retire/rename an existing entry without hand-editing CSV
  rebuild       Validate master CSV and rebuild CSV/Markdown indexes (with 5-group rolling backup)
  audit         Parallel read-only scan for unregistered tools, MCP configs, and missing paths
  scan-sessions Structured read-only parser for Agent session transcripts to mine installed tools
  sync          Multi-client shared Skill/MCP read-only pre-check & user-confirmed single apply
"""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import csv
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

ENGINE_VERSION = "2.2.0"
DEFAULT_CATALOG_EXPAND_LIMIT = 200
SUPPORTED_LANGS = ("zh", "en")

FIELDS = [
    "ID",
    "名称",
    "类别",
    "用途",
    "登记版本",
    "安装或下载路径",
    "主入口路径",
    "调用入口",
    "历史验证状态",
    "本次路径检查",
    "检查日期",
    "详细说明",
    "限制与注意",
    "搜索关键词",
    "状态",
]

SOURCE_FIELDS = [
    "ID",
    "名称",
    "类别",
    "用途",
    "登记版本",
    "安装或下载路径",
    "主入口路径",
    "调用入口",
    "历史验证状态",
    "检查日期",
    "详细说明",
    "限制与注意",
    "搜索关键词",
    "检查路径",
    "非路径说明",
    "任务",
    "导航关键词",
    "状态",
]

UPDATE_CSV_FIELDS = [
    "更新日期",
    "对象名称",
    "类别",
    "旧版本",
    "新版本",
    "协议/接口版本",
    "影响的客户端",
    "变化要点",
    "各客户端动作",
    "验证状态",
    "信息来源",
    "关联登记",
    "登记agent",
]

LEDGER_FIELDS = [
    "备份日期",
    "所属工具",
    "客户端",
    "备份路径",
    "原路径",
    "大小KB",
    "清理条件",
    "状态",
    "备注",
]

ACTIVE_STATUSES = ("", "在用", "active")
RETIRED_STATUSES = ("停用", "retired")
PENDING_BACKUP_STATUSES = ("待清理", "待实测后清理", "留存", "pending_cleanup", "pending_verify", "retained")

# ---------------------------------------------------------------------------
# Language & On-Disk Layout (zh = original Chinese layout, en = English layout)
# ---------------------------------------------------------------------------
# Internally every row dict is keyed by the canonical Chinese column names above.
# English registries store English snake_case headers on disk; they are translated
# at the CSV I/O boundary so all engine logic stays identical for both layouts.

EN_HEADERS: dict[str, str] = {
    # Master / index columns (aligned with `show --json` keys)
    "ID": "id",
    "名称": "name",
    "类别": "category",
    "用途": "purpose",
    "登记版本": "version",
    "安装或下载路径": "install_path",
    "主入口路径": "path",
    "调用入口": "entry",
    "历史验证状态": "verified_status",
    "本次路径检查": "path_check",
    "检查日期": "check_date",
    "详细说明": "detail",
    "限制与注意": "notes",
    "搜索关键词": "keywords",
    "检查路径": "check_path",
    "非路径说明": "non_path_note",
    "任务": "task",
    "导航关键词": "nav_keywords",
    "状态": "status",
    # Sync update log
    "更新日期": "date",
    "对象名称": "object",
    "旧版本": "old_version",
    "新版本": "new_version",
    "协议/接口版本": "protocol_version",
    "影响的客户端": "affected_clients",
    "变化要点": "changes",
    "各客户端动作": "client_actions",
    "验证状态": "verification",
    "信息来源": "source",
    "关联登记": "related_ids",
    "登记agent": "registered_by",
    # Backup ledger
    "备份日期": "backup_date",
    "所属工具": "tool",
    "客户端": "client",
    "备份路径": "backup_path",
    "原路径": "original_path",
    "大小KB": "size_kb",
    "清理条件": "cleanup_rule",
    "备注": "note",
    # Audit / scan-sessions export reports
    "类型": "type",
    "位置": "location",
    "特征": "signal",
    "最后修改": "last_modified",
    "安装方式": "install_method",
    "本机存在": "present_locally",
    "探测路径": "detected_path",
    "来源URL": "source_url",
    "来源Agent": "agents",
    "会话数": "session_count",
    "最近日期": "last_seen",
    "命令片段": "evidence",
}
ZH_FROM_EN: dict[str, str] = {en: zh for zh, en in EN_HEADERS.items()}

LAYOUTS: dict[str, dict[str, str]] = {
    "zh": {
        "master": "02_登记明细/工具登记主表.csv",
        "detail_dir": "02_登记明细/专项登记",
        "ignore": "02_登记明细/盘点忽略.txt",
        "reports_dir": "02_登记明细",
        "index_dir": "01_工具索引",
        "index_stem": "通用工具总索引",
        "maint_dir": "01_工具索引/维护",
        "hist_dir": "90_历史与维护",
        "backups": "90_历史与维护/历史备份",
        "sync_backups": "90_历史与维护/同步备份",
        "ledger": "90_历史与维护/备份台账.csv",
        "sync_dir": "00_通用更新登记",
        "manifest": "00_通用更新登记/同步清单.json",
        "update_csv": "00_通用更新登记/通用更新记录.csv",
        "start_here": "00_从这里开始.md",
        "master_backup_prefix": "工具登记主表_脚本登记前_",
        "index_backup_tag": "_自动备份_",
        "audit_report_prefix": "盘点报告_",
        "sessions_report_prefix": "会话挖掘候选_",
    },
    "en": {
        "master": "02_registry/tools_master.csv",
        "detail_dir": "02_registry/details",
        "ignore": "02_registry/audit_ignore.txt",
        "reports_dir": "02_registry",
        "index_dir": "01_index",
        "index_stem": "tool_index",
        "maint_dir": "01_index/maintenance",
        "hist_dir": "90_history",
        "backups": "90_history/backups",
        "sync_backups": "90_history/sync_backups",
        "ledger": "90_history/backup_ledger.csv",
        "sync_dir": "00_sync",
        "manifest": "00_sync/sync_manifest.json",
        "update_csv": "00_sync/update_log.csv",
        "start_here": "00_START_HERE.md",
        "master_backup_prefix": "tools_master_pre_write_",
        "index_backup_tag": "_autobackup_",
        "audit_report_prefix": "audit_report_",
        "sessions_report_prefix": "session_candidates_",
    },
}

LAYOUT = "zh"  # on-disk layout of the active registry (folder names, CSV headers, generated docs)
LANG = "zh"  # CLI message language (TOOLREG_LANG env > registry.config.json "lang" > layout)


def T(zh: str, en: str) -> str:
    """Pick a CLI message by the active UI language."""
    return en if LANG == "en" else zh


def TL(zh: str, en: str) -> str:
    """Pick on-disk content (CSV values, generated docs) by the active registry layout."""
    return en if LAYOUT == "en" else zh


def SEP() -> str:
    return ", " if LANG == "en" else "、"


def rel(key: str) -> str:
    return LAYOUTS[LAYOUT][key]


def P(root: Path, key: str) -> Path:
    """Resolve a layout-relative registry path for the active layout."""
    return root.joinpath(*LAYOUTS[LAYOUT][key].split("/"))


def _env_lang() -> str:
    val = os.environ.get("TOOLREG_LANG", "").strip().lower()
    return val if val in SUPPORTED_LANGS else ""


def detect_layout(root: Path) -> str | None:
    for name in ("en", "zh"):
        lay = LAYOUTS[name]
        if root.joinpath(*lay["master"].split("/")).is_file() or root.joinpath(*lay["manifest"].split("/")).is_file():
            return name
    return None


def activate_registry(root: Path, layout: str | None = None) -> None:
    """Switch the active layout + UI language to match a registry root."""
    global LAYOUT, LANG
    LAYOUT = layout or detect_layout(root) or "zh"
    cfg_lang = ""
    cfg_path = root / "registry.config.json"
    if cfg_path.is_file():
        with contextlib.suppress(OSError, json.JSONDecodeError, AttributeError):
            cfg_lang = str(json.loads(cfg_path.read_text(encoding="utf-8-sig")).get("lang", "")).strip().lower()
    LANG = _env_lang() or (cfg_lang if cfg_lang in SUPPORTED_LANGS else "") or LAYOUT


def to_disk_header(fields: list[str]) -> list[str]:
    return [EN_HEADERS.get(f, f) for f in fields] if LAYOUT == "en" else list(fields)


def canonical_field(name: str) -> str:
    """Map an English or Chinese column name to the canonical internal (Chinese) key."""
    key = name.strip()
    if key in EN_HEADERS:
        return key
    return ZH_FROM_EN.get(key, ZH_FROM_EN.get(key.lower(), key))


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a UTF-8(-BOM) CSV and translate English headers to canonical internal keys."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        raw_header = list(reader.fieldnames or [])
        rows = list(reader)
    if not any(h in ZH_FROM_EN for h in raw_header):
        return raw_header, rows
    mapping = {h: (ZH_FROM_EN.get(h, h) if h is not None else h) for h in raw_header}
    header = [mapping[h] for h in raw_header]
    out: list[dict[str, str]] = []
    for row in rows:
        out.append({(mapping.get(k, k) if k is not None else None): v for k, v in row.items()})  # type: ignore[misc]
    return header, out


def csv_bytes(fieldnames: list[str], rows: list[dict[str, str]]) -> bytes:
    buf = io.StringIO(newline="")
    if LAYOUT == "en":
        disk_fields = to_disk_header(fieldnames)
        writer = csv.DictWriter(buf, fieldnames=disk_fields)
        writer.writeheader()
        writer.writerows({EN_HEADERS.get(k, k): v for k, v in row.items() if k in fieldnames} for row in rows)
    else:
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")
DIR_SYNC_EXCLUDE_DIRS = {"__pycache__", ".git", ".venv", "node_modules"}
DIR_SYNC_EXCLUDE_EXTS = {".pyc"}
DIR_SYNC_EXCLUDE_NAMES = {".DS_Store"}

TOOL_DIR_MARKERS = {
    "package.json",
    "pyproject.toml",
    "Cargo.toml",
    "go.mod",
    "SKILL.md",
    "plugin.json",
    "setup.py",
    "Makefile",
    "CMakeLists.txt",
    "docker-compose.yml",
}
TOOL_FILE_EXTS = {".exe", ".cmd", ".bat", ".ps1", ".sh", ".appimage", ".dmg", ".msi"}

COMMON_LIB_NOISE = {
    "pip",
    "setuptools",
    "wheel",
    "pytest",
    "requests",
    "numpy",
    "pandas",
    "typing-extensions",
    "pydantic",
    "black",
    "ruff",
    "mypy",
    "eslint",
    "prettier",
    "typescript",
    "ts-node",
    "nodemon",
    "httpx",
    "cython",
    "torch",
    "reportlab",
    "defusedxml",
}


# ---------------------------------------------------------------------------
# Common Utilities & Locking
# ---------------------------------------------------------------------------


def today_iso() -> str:
    return datetime.now().astimezone().date().isoformat()


def stamp_sec() -> str:
    return datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")


def stamp_micro() -> str:
    return datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")


def fail(message: str) -> None:
    raise ValueError(message)


def expand_path_str(raw: str) -> str:
    return os.path.expanduser(os.path.expandvars(raw.strip()))


def normalize_path_cmp(raw: str) -> str:
    expanded = expand_path_str(raw)
    norm = os.path.normpath(expanded).rstrip("\\/")
    return norm.lower() if os.name == "nt" else norm


def normalize_key(value: str) -> str:
    if not value:
        return ""
    text = value.lower()
    text = re.sub(r"[（(].*?[）)]", "", text)
    text = re.sub(r"[\s\-_.·]+", "", text)
    text = re.sub(r"v?\d+(?:\.\d+){1,3}$", "", text)
    return text.strip()


def safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", name).strip()
    return cleaned or "tool"


def safe_slug(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fa5-]", "_", text).strip("_")
    return cleaned or "target"


def is_sandbox_path(path_str: str) -> bool:
    low = path_str.lower()
    return "sandbox_runtime" in low or ".doubaowork" in low


def resolve_root(root_arg: str | None = None, require_master: bool = True) -> Path:
    candidates: list[Path] = []
    if root_arg:
        candidates.append(Path(expand_path_str(root_arg)).resolve())
    else:
        env_root = os.environ.get("TOOL_REGISTRY_ROOT", "").strip()
        if env_root:
            candidates.append(Path(expand_path_str(env_root)).resolve())
        here = Path(__file__).resolve()
        for idx in (2, 1, 0):
            if len(here.parents) > idx:
                candidates.append(here.parents[idx])
        candidates.append(Path.cwd().resolve())

    for cand in candidates:
        for name in ("en", "zh"):
            lay = LAYOUTS[name]
            has_master = cand.joinpath(*lay["master"].split("/")).is_file()
            has_manifest = cand.joinpath(*lay["manifest"].split("/")).is_file()
            if has_master or (not require_master and has_manifest):
                activate_registry(cand, name)
                return cand
    fail(
        T(
            "未找到登记表根目录，请通过 --root 指定包含 02_登记明细/工具登记主表.csv（或英文版 02_registry/tools_master.csv）的目录（或设置 TOOL_REGISTRY_ROOT）。",
            "Registry root not found. Pass --root pointing to a folder containing 02_registry/tools_master.csv "
            "(or the Chinese layout 02_登记明细/工具登记主表.csv), or set TOOL_REGISTRY_ROOT.",
        )
    )
    raise AssertionError("unreachable")


@contextlib.contextmanager
def registry_lock(root: Path, timeout_sec: float = 10.0) -> Iterator[None]:
    """Cross-platform atomic lockfile with stale-lock recovery (>60s)."""
    lock_dir = P(root, "hist_dir")
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / ".registry.lock"
    deadline = time.monotonic() + timeout_sec
    fd: int | None = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}|{time.time():.3f}\n".encode("ascii"))
            os.close(fd)
            fd = None
            break
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > 60.0:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                fail(T(f"获取登记表写入锁超时（{lock_path}），请确认无其他进程占用后重试。", f"Timed out acquiring the registry write lock ({lock_path}); make sure no other process holds it, then retry."))
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)
        lock_path.unlink(missing_ok=True)


def write_utf8_bom_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = csv_bytes(fieldnames, rows)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".csv_", delete=False) as handle:
            tmp_path = Path(handle.name)
            handle.write(data)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Engine 1: Rebuild Index (Single Source of Truth + Full Protections)
# ---------------------------------------------------------------------------


def read_registry_csv(
    path: Path,
    fields: list[str],
    allow_missing: bool = False,
    allow_empty: bool = False,
) -> list[dict[str, str]]:
    header, raw_records = read_csv_rows(path)
    if header != fields:
        if not (allow_missing and set(header).issubset(set(fields))):
            fail(T(f"{path.name} 表头不符。应为：", f"{path.name} header mismatch. Expected: ") + SEP().join(to_disk_header(fields)))
    records: list[dict[str, str]] = []
    for row in raw_records:
        if allow_missing:
            for key in fields:
                row.setdefault(key, "")
        records.append(row)

    for number, row in enumerate(records, 2):
        if None in row or any(value is None for value in row.values()):
            fail(T(f"{path.name} 第 {number} 行列数不符，请检查 CSV 引号。", f"{path.name} row {number}: column count mismatch, check CSV quoting."))
        for key in ("ID", "名称", "类别", "详细说明"):
            if not row[key].strip():
                fail(T(f"{path.name} 第 {number} 行缺少 {key}。", f"{path.name} row {number}: missing {EN_HEADERS.get(key, key)}."))
        if not re.fullmatch(r"T\d{3,}", row["ID"]):
            fail(T(f"{path.name} 第 {number} 行 ID 格式错误：{row['ID']}", f"{path.name} row {number}: invalid ID format: {row['ID']}"))

    duplicates = [key for key, n in Counter(row["ID"] for row in records).items() if n > 1]
    if duplicates:
        fail(T(f"{path.name} ID 重复：", f"{path.name} duplicate IDs: ") + SEP().join(duplicates))
    if not records and not allow_empty:
        fail(T(f"{path.name} 没有记录。", f"{path.name} has no records."))
    return records


def probe_entry_path(source: dict[str, str]) -> str:
    non_path = TL("非独立路径；状态见历史验证记录", "Not a standalone path; see verification history")
    no_abs = TL("原记录未提供可直接检查的绝对路径", "No absolute path recorded to check")
    target = expand_path_str(source["检查路径"] or source["主入口路径"])
    if not target:
        return non_path if source["非路径说明"] else no_abs
    if target.startswith(("https://", "http://")):
        return TL("远程资源，本次未联网核验", "Remote resource, not verified online")
    if Path(target).is_absolute():
        try:
            return TL("存在", "Exists") if Path(target).exists() else TL("未找到（不等于全机未安装）", "Not found (does not mean uninstalled)")
        except OSError as exc:
            return TL(f"无法检查：{type(exc).__name__}", f"Cannot check: {type(exc).__name__}")
    return non_path if source["非路径说明"] else no_abs


PATH_ISSUE_PREFIXES = ("未找到", "无法检查", "原记录未提供", "Not found", "Cannot check", "No absolute path")


def md_cell(value: str) -> str:
    return str(value).replace("|", "\\|").replace("\n", "<br>").replace("\r", "")


def default_active_status() -> str:
    return TL("在用", "active")


def status_of(row: dict[str, str]) -> str:
    return row.get("状态", "").strip() or default_active_status()


def is_active(row: dict[str, str]) -> bool:
    return status_of(row).lower() in ACTIVE_STATUSES


def render_markdown(rows: list[dict[str, str]], sources: list[dict[str, str]], today: str) -> str:
    if LAYOUT == "en":
        return render_markdown_en(rows, sources, today)
    lines = [
        "# 通用工具总索引",
        "",
        f"生成日期：{today}。共 {len(rows)} 条，按用途分类。",
        "",
        "路径检查只确认文件或目录存在，不代表启动、MCP 连接或功能验证。远程访问及包环境的既有核验见历史验证状态；本次不联网、不启动工具。检查日期记录路径或状态说明最近发生变化的日期，状态未变沿用原值。",
        "",
        "## 查询与维护",
        "",
        "- 快速检索（省 Token）：`python 01_工具索引/维护/toolreg.py query <关键词>`；完整表格：[通用工具总索引.csv](通用工具总索引.csv)（UTF-8 BOM）。",
        "- 新增和修改工具只维护 [工具登记主表](../02_登记明细/工具登记主表.csv)，专项文档继续保存完整依据。",
        "- 新增工具优先用 `toolreg.py register --path <路径>`；修订/停用优先用 `toolreg.py update --id T0xx --set 字段=值`。",
        "- 操作步骤统一见 [维护说明](维护/README.md)；本页与索引 CSV 自动生成，请勿手改。",
        "- “未找到”只针对登记路径，不代表工具已删或失效；先排查迁移位置或客户端升级新目录，再决定是否更新路径或下载。",
        "- `状态` 为“在用”的条目才推荐复用；“停用”“已替代”保留登记依据，不提示路径缺失。",
        "",
        "## 按任务快速定位",
        "",
        "| 任务 | 搜索名称或关键词 |",
        "|---|---|",
    ]

    if not rows:
        lines.append("| （尚未登记工具） | 运行 `toolreg.py register`、`audit` 或 `scan-sessions` 开始登记 |")
    else:
        tasks: dict[str, list[str]] = {}
        for source in sources:
            task = source["任务"].strip() or source["类别"]
            tasks.setdefault(task, []).append(source["导航关键词"] or source["名称"])
        lines.extend(
            f"| {md_cell(task)} | {md_cell('、'.join(dict.fromkeys(names)))} |"
            for task, names in tasks.items()
        )

    for category in dict.fromkeys(row["类别"] for row in rows):
        lines += [
            "",
            f"## {category}",
            "",
            "| 名称 / ID | 登记版本 | 用途 | 主入口路径 | 调用入口 | 路径检查 / 历史状态 | 详细说明 |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in rows:
            if row["类别"] != category:
                continue
            source_path = row["详细说明"].split("#")[0]
            status = status_of(row)
            label = row["名称"] + " / " + row["ID"] + ("" if status == "在用" else f"（{status}）")
            lines.append(
                "| "
                + " | ".join(
                    md_cell(value)
                    for value in (
                        label,
                        row["登记版本"],
                        row["用途"],
                        "`" + row["主入口路径"] + "`",
                        row["调用入口"],
                        row["本次路径检查"] + "；" + row["历史验证状态"],
                        f"[原登记](<../{source_path}>)",
                    )
                )
                + " |"
            )

    retired = [row for row in rows if not is_active(row)]
    if retired:
        lines += [
            "",
            "## 已停用或已替代",
            "",
            "以下条目保留登记与历史依据，不再作为当前工具推荐；它们的路径缺失不计入“需要留意的路径”。",
            "",
            "| 名称 / ID | 状态 | 登记版本 | 用途 | 主入口路径 | 详细说明 |",
            "|---|---|---|---|---|---|",
        ]
        for row in retired:
            source_path = row["详细说明"].split("#")[0]
            lines.append(
                "| "
                + " | ".join(
                    md_cell(value)
                    for value in (
                        row["名称"] + " / " + row["ID"],
                        status_of(row),
                        row["登记版本"],
                        row["用途"],
                        "`" + row["主入口路径"] + "`",
                        f"[原登记](<../{source_path}>)",
                    )
                )
                + " |"
            )

    issues = [
        row
        for row in rows
        if is_active(row) and row["本次路径检查"].startswith(PATH_ISSUE_PREFIXES)
    ]
    lines += ["", "## 需要留意的路径", ""]
    lines += (
        [f'- {row["ID"]} {row["名称"]}：{row["本次路径检查"]}；`{row["主入口路径"]}`。' for row in issues]
        or ["在用条目中本次没有发现缺失或无法检查的本地登记路径。"]
    )
    return "\n".join(lines) + "\n"


def render_markdown_en(rows: list[dict[str, str]], sources: list[dict[str, str]], today: str) -> str:
    lines = [
        "# Tool Index",
        "",
        f"Generated: {today}. {len(rows)} entries, grouped by category.",
        "",
        "Path checks only confirm that a file or folder exists; they do not launch tools, connect MCP servers, or test features. "
        "Remote resources and package environments keep their previous verification in `verified_status`. "
        "`check_date` records when the path or status last changed.",
        "",
        "## Lookup & Maintenance",
        "",
        "- Fast, token-cheap lookup: `python 01_index/maintenance/toolreg.py query <keywords>`; full table: [tool_index.csv](tool_index.csv) (UTF-8 BOM).",
        "- Only edit the [master registry](../02_registry/tools_master.csv); per-tool detail docs keep the full evidence.",
        "- Add tools with `toolreg.py register --path <path>`; edit/retire with `toolreg.py update --id T0xx --set field=value`.",
        "- Procedures: [maintenance guide](maintenance/README.md). This page and the index CSV are generated — do not hand-edit.",
        "- \"Not found\" only refers to the registered path. It does not mean the tool was deleted: first check whether it moved "
        "or a client upgrade switched to a new folder, then update the path or reinstall.",
        "- Only entries with status `active` are recommended for reuse; `retired` / `superseded` entries are kept as history and excluded from path warnings.",
        "",
        "## Find by Task",
        "",
        "| Task | Search names or keywords |",
        "|---|---|",
    ]

    if not rows:
        lines.append("| (no tools registered yet) | Run `toolreg.py register`, `audit` or `scan-sessions` to start |")
    else:
        tasks: dict[str, list[str]] = {}
        for source in sources:
            task = source["任务"].strip() or source["类别"]
            tasks.setdefault(task, []).append(source["导航关键词"] or source["名称"])
        lines.extend(
            f"| {md_cell(task)} | {md_cell(', '.join(dict.fromkeys(names)))} |"
            for task, names in tasks.items()
        )

    for category in dict.fromkeys(row["类别"] for row in rows):
        lines += [
            "",
            f"## {category}",
            "",
            "| Name / ID | Version | Purpose | Entry path | Invocation | Path check / history | Detail |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in rows:
            if row["类别"] != category:
                continue
            source_path = row["详细说明"].split("#")[0]
            status = status_of(row)
            label = row["名称"] + " / " + row["ID"] + ("" if is_active(row) else f" ({status})")
            lines.append(
                "| "
                + " | ".join(
                    md_cell(value)
                    for value in (
                        label,
                        row["登记版本"],
                        row["用途"],
                        "`" + row["主入口路径"] + "`",
                        row["调用入口"],
                        row["本次路径检查"] + "; " + row["历史验证状态"],
                        f"[detail](<../{source_path}>)",
                    )
                )
                + " |"
            )

    retired = [row for row in rows if not is_active(row)]
    if retired:
        lines += [
            "",
            "## Retired or Superseded",
            "",
            "Kept for history only and no longer recommended; their missing paths are not listed under \"Paths to Review\".",
            "",
            "| Name / ID | Status | Version | Purpose | Entry path | Detail |",
            "|---|---|---|---|---|---|",
        ]
        for row in retired:
            source_path = row["详细说明"].split("#")[0]
            lines.append(
                "| "
                + " | ".join(
                    md_cell(value)
                    for value in (
                        row["名称"] + " / " + row["ID"],
                        status_of(row),
                        row["登记版本"],
                        row["用途"],
                        "`" + row["主入口路径"] + "`",
                        f"[detail](<../{source_path}>)",
                    )
                )
                + " |"
            )

    issues = [row for row in rows if is_active(row) and row["本次路径检查"].startswith(PATH_ISSUE_PREFIXES)]
    lines += ["", "## Paths to Review", ""]
    lines += (
        [f'- {row["ID"]} {row["名称"]}: {row["本次路径检查"]}; `{row["主入口路径"]}`.' for row in issues]
        or ["No missing or uncheckable local paths among active entries."]
    )
    return "\n".join(lines) + "\n"


def backup_and_publish(outputs: list[Path], backups_dir: Path, payloads: list[bytes]) -> None:
    staged: list[Path] = []
    snapshots: dict[Path, Path] = {}
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp_micro()
    try:
        for target, data in zip(outputs, payloads):
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".index_", delete=False) as handle:
                staged.append(Path(handle.name))
                handle.write(data)
            if target.exists():
                snapshot = backups_dir / f"{target.stem}{rel('index_backup_tag')}{stamp}{target.suffix}"
                shutil.copy2(target, snapshot)
                snapshots[target] = snapshot
        replaced: list[Path] = []
        try:
            for target, temporary in zip(outputs, staged):
                os.replace(temporary, target)
                replaced.append(target)
        except OSError:
            for target in reversed(replaced):
                if target in snapshots:
                    shutil.copy2(snapshots[target], target)
                else:
                    target.unlink(missing_ok=True)
            raise
    finally:
        for temporary in staged:
            temporary.unlink(missing_ok=True)

    groups: dict[str, dict[str, Path]] = {}
    pattern = re.compile(
        r"^" + re.escape(rel("index_stem") + rel("index_backup_tag")) + r"(\d{8}_\d{6}(?:_\d{6})?)\.(csv|md)$"
    )
    for path in backups_dir.iterdir():
        match = pattern.fullmatch(path.name)
        if match and path.is_file():
            groups.setdefault(match[1], {})[match[2]] = path
    complete = sorted(key for key, pair in groups.items() if set(pair) == {"csv", "md"})
    for old in complete[:-5]:
        for path in groups[old].values():
            try:
                path.unlink()
            except OSError as exc:
                print(T(f"备份清理未完成：{path.name}：{exc}", f"Backup cleanup incomplete: {path.name}: {exc}"), file=sys.stderr)


def rebuild_registry(
    root: Path,
    check_only: bool = False,
    allow_rename: list[str] | None = None,
    allow_empty: bool = False,
    quiet: bool = False,
) -> dict[str, Any]:
    allow_rename = allow_rename or []
    master = P(root, "master")
    outputs = [P(root, "index_dir") / f"{rel('index_stem')}.{ext}" for ext in ("csv", "md")]
    backups_dir = P(root, "backups")
    today = today_iso()

    if not master.is_file():
        fail(T(f"未找到主表：{master}", f"Master registry not found: {master}"))

    sources = sorted(
        read_registry_csv(master, SOURCE_FIELDS, allow_empty=allow_empty),
        key=lambda row: int(row["ID"][1:]),
    )
    existing = (
        {
            row["ID"]: row
            for row in read_registry_csv(outputs[0], FIELDS, allow_missing=True, allow_empty=True)
        }
        if outputs[0].exists()
        else {}
    )
    current = {row["ID"]: row for row in sources}

    lost = sorted(set(existing) - set(current))
    if lost:
        fail(T("将丢失已登记工具，已中止：", "Aborted: registered tools would be lost: ") + SEP().join(f"{key} {existing[key]['名称']}" for key in lost))

    for key in allow_rename:
        if key not in existing or key not in current:
            fail(T(f"允许改名的 ID 不存在于新旧两份记录：{key}", f"--allow-rename ID is not present in both old and new records: {key}"))

    renamed = [
        key
        for key in existing
        if existing[key]["名称"] != current[key]["名称"] and key not in allow_rename
    ]
    if renamed:
        fail(
            T(
                "编号对应的名称发生变化，已中止。确为同一工具改名时使用 --allow-rename ID：",
                "Aborted: the name bound to an ID changed. If it is really the same tool being renamed, use --allow-rename ID: ",
            )
            + SEP().join(renamed)
        )

    rows: list[dict[str, str]] = []
    for source in sources:
        detail = source["详细说明"].split("#")[0]
        detail_path = (root / detail).resolve()
        if not detail_path.is_relative_to(root) or not detail_path.is_file():
            fail(T(f"{source['ID']} 详细说明路径不存在或超出登记表：{detail}", f"{source['ID']} detail doc missing or outside the registry: {detail}"))
        row = {field: source.get(field, "") for field in FIELDS}
        row["本次路径检查"] = probe_entry_path(source)
        old = existing.get(row["ID"])
        if old is not None and not old.get("状态"):
            old["状态"] = row["状态"]
        state_fields = ("名称", "主入口路径", "本次路径检查", "历史验证状态", "状态")
        unchanged = old is not None and all(old[field] == row[field] for field in state_fields)
        row["检查日期"] = (
            old["检查日期"]
            if unchanged and old and old["检查日期"]
            else (source["检查日期"] or today)
            if not old
            else today
        )
        rows.append(row)

    changes = [
        (row["ID"], [field for field in FIELDS if row[field] != existing.get(row["ID"], {}).get(field, "")])
        for row in rows
        if row["ID"] in existing and row != existing[row["ID"]]
    ]
    added = sorted(set(current) - set(existing))
    path_stats = dict(Counter(row["本次路径检查"] for row in rows))

    if not quiet:
        print(
            T(
                f"条目：现有 {len(existing)} -> 本次 {len(rows)}；新增：{added or '无'}；字段变更 {len(changes)} 条",
                f"Entries: {len(existing)} -> {len(rows)}; added: {added or 'none'}; changed rows: {len(changes)}",
            )
        )
        for key, changed_fields in changes:
            shown = changed_fields if LANG != "en" else [EN_HEADERS.get(f, f) for f in changed_fields]
            print(f"  {key}：" + SEP().join(shown) if LANG != "en" else f"  {key}: " + SEP().join(shown))
        print(T("路径统计：", "Path stats: ") + str(path_stats))

    payloads = [csv_bytes(FIELDS, rows), render_markdown(rows, sources, today).encode("utf-8")]

    written = False
    if check_only:
        if not quiet:
            print(T("[--check] 未写入任何文件。", "[--check] No files written."))
    elif all(target.exists() and target.read_bytes() == data for target, data in zip(outputs, payloads)):
        if not quiet:
            print(T("两份索引均无变化，无需写入或备份。", "Both indexes unchanged; nothing to write or back up."))
    else:
        backup_and_publish(outputs, backups_dir, payloads)
        written = True
        if not quiet:
            print(T("已生成两份索引；完整自动备份保留最近 5 组。", "Both indexes generated; the latest 5 full backup sets are kept."))

    return {
        "existing_count": len(existing),
        "new_count": len(rows),
        "added": added,
        "changes": changes,
        "path_stats": path_stats,
        "written": written,
    }


# ---------------------------------------------------------------------------
# Engine 2: High-Recall Query, Compact Capability Catalog & Show
# ---------------------------------------------------------------------------

CAPABILITY_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    # Video / GIF / Transcoding / Editing
    ("ffmpeg", "video", "gif", "mp4", "mkv", "webm", "视频", "动图", "压制", "转码", "剪辑", "录屏", "音视频", "字幕", "截帧"),
    # Audio / Speech / TTS / ASR / SFX
    ("audio", "tts", "asr", "stt", "whisper", "voice", "speech", "sfx", "mp3", "wav", "音频", "配音", "语音", "人声", "音效", "朗读", "转写"),
    # PDF / OCR / Document / Paper
    ("pdf", "ocr", "doc", "docx", "markdown", "pandoc", "latex", "paper", "epub", "文档", "论文", "扫描", "识别", "电子书", "排版"),
    # Download / Crawl / Scrape / Fetch
    ("download", "yt-dlp", "ytdlp", "crawl", "scrape", "scraper", "spider", "fetch", "wget", "curl", "下载", "抓取", "爬虫", "采集"),
    # 3D / Modeling / Rendering
    ("3d", "blender", "three", "threejs", "webgl", "mesh", "gltf", "glb", "render", "建模", "渲染", "三维", "模型"),
    # Image / Design / Screenshot / Upscale
    ("image", "img", "png", "jpg", "webp", "svg", "pillow", "imagemagick", "upscale", "图片", "图像", "修图", "抠图", "超分", "绘图", "截图"),
    # Browser / Automation / Web Testing
    ("browser", "playwright", "puppeteer", "selenium", "chrome", "cdp", "headless", "浏览器", "自动化", "网页", "无头"),
    # Office / Spreadsheet / Slides
    ("excel", "xlsx", "csv", "ppt", "pptx", "word", "office", "表格", "幻灯片", "演示"),
    # Compression / Archive
    ("zip", "7z", "7zip", "rar", "tar", "unzip", "archive", "解压", "压缩", "归档"),
    # Database / SQL
    ("sql", "sqlite", "postgres", "mysql", "database", "数据库", "查询"),
    # Git / VCS / GitHub
    ("git", "github", "gh", "repo", "仓库", "版本控制"),
    # Container / Virtualization
    ("docker", "podman", "container", "k8s", "容器", "镜像"),
    # Proxy / Network / Tunnel
    ("proxy", "vpn", "tunnel", "frp", "ngrok", "clash", "代理", "穿透", "抓包"),
    # Package / Python / Node Runtime
    ("uv", "pip", "python", "conda", "venv", "node", "npm", "pnpm", "bun", "包管理", "运行时"),
    # Search / Files / Grep
    ("ripgrep", "rg", "fd", "fzf", "everything", "search", "grep", "搜索", "全文检索", "查找"),
    # MCP / Skill / Agent / Plugin
    ("mcp", "skill", "agent", "plugin", "技能", "插件", "协议"),
    # Local AI / LLM / Image Gen
    ("ollama", "llm", "vllm", "llama", "comfyui", "推理", "生图", "大模型"),
)


def _is_ascii_token(token: str) -> bool:
    return all(ord(ch) < 128 for ch in token)


def _build_synonym_index() -> dict[str, set[str]]:
    index: dict[str, set[str]] = {}
    for group in CAPABILITY_SYNONYM_GROUPS:
        gset = set(group)
        for token in group:
            index.setdefault(token, set()).update(gset - {token})
    return index


SYNONYM_INDEX: dict[str, set[str]] = _build_synonym_index()


def expand_term_synonyms(term: str) -> set[str]:
    """Expand a single lowercase query term via zero-dep CN/EN capability synonyms."""
    syns: set[str] = set()
    if term in SYNONYM_INDEX:
        syns.update(SYNONYM_INDEX[term])
    # For compound Chinese phrases (or hyphen/slash combos), also expand embedded tokens safely
    for token, related in SYNONYM_INDEX.items():
        if token == term or len(token) < 2:
            continue
        if _is_ascii_token(token):
            # Strict word boundary for ASCII so 'gif' does not match inside 'gifski', 'git' not in 'digital'
            if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", term):
                syns.add(token)
                syns.update(related)
        else:
            if token in term:
                syns.add(token)
                syns.update(related)
    syns.discard(term)
    return syns


def _token_in_blob(token: str, blob: str) -> bool:
    if not token or not blob:
        return False
    if _is_ascii_token(token) and len(token) <= 3:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", blob))
    return token in blob


def load_index_or_master_rows(root: Path) -> list[dict[str, str]]:
    idx_path = P(root, "index_dir") / f"{rel('index_stem')}.csv"
    src_path = idx_path if idx_path.is_file() else P(root, "master")
    _, rows = read_csv_rows(src_path)
    return rows


def id_sort_key(row: dict[str, str]) -> tuple[int, str]:
    rid = row.get("ID", "")
    return (int(rid[1:]) if re.fullmatch(r"T\d+", rid) else 999999, rid)


def live_check_row_path(row: dict[str, str]) -> str:
    raw = expand_path_str(row.get("检查路径", "") or row.get("主入口路径", ""))
    if raw.startswith(("http://", "https://")):
        return T("远程资源", "Remote resource")
    if raw and Path(raw).is_absolute():
        try:
            return T("存在", "Exists") if Path(raw).exists() else T(
                "未找到（先排查是否挪位置或升级换目录）",
                "Not found (check if moved or upgraded to a new folder)",
            )
        except OSError as exc:
            return T(f"无法检查：{type(exc).__name__}", f"Cannot check: {type(exc).__name__}")
    return T("非独立路径", "Not a standalone path")


def _visual_units(text: str) -> float:
    return sum(1.0 if ord(ch) > 127 else 0.5 for ch in text)


def summarize_purpose(purpose: str, max_units: float = 18.0) -> str:
    """Deterministically compress a tool purpose into <=18 CJK-equivalent units."""
    cleaned = re.sub(r"\s+", " ", (purpose or "")).strip().replace("|", "/")
    if not cleaned:
        return ""
    # Strip weak Chinese leading filler if plenty of substance remains
    stripped = re.sub(r"^(?:主要)?(?:用于|用来)\s*", "", cleaned)
    if _visual_units(stripped) >= 4.0:
        cleaned = stripped
    # Prefer the first sentence/clause when multi-sentence
    first_clause = re.split(r"[。；;]", cleaned, maxsplit=1)[0].strip()
    if first_clause and _visual_units(first_clause) >= 4.0:
        cleaned = first_clause
    if _visual_units(cleaned) <= max_units:
        return cleaned.rstrip("，,、：: ")

    # Drop trailing parenthetical note if prefix alone is descriptive
    no_paren = re.sub(r"\s*[（(][^（）()]*[）)]\s*$", "", cleaned).strip()
    if no_paren and _visual_units(no_paren) >= 6.0 and _visual_units(no_paren) <= max_units:
        return no_paren.rstrip("，,、：: ")

    budget = max_units - 1.0  # reserve 1 unit for ellipsis '…'
    units = 0.0
    cut = 0
    for idx, ch in enumerate(cleaned):
        w = 1.0 if ord(ch) > 127 else 0.5
        if units + w > budget:
            break
        units += w
        cut = idx + 1

    snippet = cleaned[:cut]
    # Avoid cutting mid-ASCII-word
    if cut < len(cleaned) and cleaned[cut - 1 : cut].isascii() and cleaned[cut - 1 : cut].isalnum() and cleaned[cut].isalnum():
        last_sep = max(snippet.rfind(" "), snippet.rfind("/"), snippet.rfind("-"), snippet.rfind("、"), snippet.rfind("，"))
        if last_sep >= 0 and _visual_units(snippet[:last_sep]) >= 6.0:
            snippet = snippet[:last_sep]

    # Avoid dangling unclosed bracket
    for open_b, close_b in (("（", "）"), ("(", ")")):
        if snippet.count(open_b) > snippet.count(close_b):
            pos = snippet.rfind(open_b)
            if pos > 0 and _visual_units(snippet[:pos]) >= 6.0:
                snippet = snippet[:pos]

    snippet = snippet.rstrip("，,、：: /(-（与和及")
    if not snippet:
        snippet = cleaned[: max(1, cut)]
    return snippet + "…"


def resolve_catalog_expand_limit(root: Path, cli_override: int | None) -> int:
    """Resolve catalog expand limit: CLI --max-expand > registry.config.json > default 200."""
    if cli_override is not None:
        return max(0, int(cli_override))
    cfg = load_config(root)
    raw = cfg.get("catalog_expand_limit")
    if raw is not None:
        try:
            val = int(raw)
            if val >= 0:
                return val
        except (TypeError, ValueError):
            pass
    return DEFAULT_CATALOG_EXPAND_LIMIT


def format_catalog_entry(row: dict[str, str], include_status: bool = False) -> str:
    rid = row.get("ID", "").strip()
    name = row.get("名称", "").strip().replace("|", "/")
    status = status_of(row)
    status_tag = f"[{status}]" if include_status and not is_active(row) else ""
    summary = summarize_purpose(row.get("用途", ""))
    if summary:
        return f"{rid} {name}{status_tag}({summary})"
    return f"{rid} {name}{status_tag}"


def build_catalog_data(
    root: Path,
    rows: list[dict[str, str]],
    *,
    category_filters: list[str] | None = None,
    max_expand: int | None = None,
    full: bool = False,
    include_all: bool = False,
) -> dict[str, Any]:
    filters = [c.strip() for c in (category_filters or []) if c and c.strip()]
    filters_low = [c.lower() for c in filters]
    expand_limit = resolve_catalog_expand_limit(root, max_expand)

    uncategorized = T("未分类", "Uncategorized")
    filtered: list[dict[str, str]] = []
    for row in sorted(rows, key=id_sort_key):
        if not include_all and not is_active(row):
            continue
        cat = row.get("类别", "").strip() or uncategorized
        if filters_low and not any(f in cat.lower() for f in filters_low):
            continue
        filtered.append(row)

    grouped: dict[str, list[dict[str, str]]] = {}
    for row in filtered:
        cat = row.get("类别", "").strip() or uncategorized
        grouped.setdefault(cat, []).append(row)

    folded = (not full) and (not filters_low) and (len(filtered) > expand_limit)
    categories_out: list[dict[str, Any]] = []
    for cat, items in grouped.items():
        count = len(items)
        # When folded, inline small/fragmented categories (1-2 tools) so singleton categories never become blind spots
        expanded = (not folded) or (count <= 2)
        item_dicts: list[dict[str, str]] = []
        entries: list[str] = []
        if expanded:
            for row in items:
                summary = summarize_purpose(row.get("用途", ""))
                entry_obj = {
                    "id": row["ID"],
                    "name": row["名称"],
                    "summary": summary,
                }
                if include_all:
                    entry_obj["status"] = status_of(row)
                item_dicts.append(entry_obj)
                entries.append(format_catalog_entry(row, include_status=include_all))
        cat_rec: dict[str, Any] = {
            "category": cat,
            "count": count,
            "expanded": expanded,
            "items": item_dicts,
            "entries": entries,
        }
        if not expanded:
            cat_rec["expand_cmd"] = f'toolreg catalog --category "{cat}"'
        categories_out.append(cat_rec)

    return {
        "total_indexed": len(rows),
        "total_shown": len(filtered),
        "active_only": not include_all,
        "expand_limit": expand_limit,
        "folded": folded,
        "category_filters": filters,
        "categories": categories_out,
    }


def compact_fallback_catalog(catalog_data: dict[str, Any]) -> dict[str, Any]:
    """Return a token-compact structured catalog for query --json fallback."""
    cats = []
    for c in catalog_data["categories"]:
        rec: dict[str, Any] = {
            "category": c["category"],
            "count": c["count"],
            "expanded": c["expanded"],
        }
        if c["expanded"]:
            rec["entries"] = c["entries"]
        else:
            rec["expand_cmd"] = c.get("expand_cmd", f'toolreg catalog --category "{c["category"]}"')
        cats.append(rec)
    return {
        "total_shown": catalog_data["total_shown"],
        "expand_limit": catalog_data["expand_limit"],
        "folded": catalog_data["folded"],
        "hint": "Use `toolreg show <ID...>` for full details or `toolreg catalog --category <kw>` to expand a folded category.",
        "categories": cats,
    }


def render_catalog_text(catalog_data: dict[str, Any], *, is_fallback: bool = False) -> str:
    total = catalog_data["total_shown"]
    cats = catalog_data["categories"]
    filters = catalog_data["category_filters"]
    folded = catalog_data["folded"]
    expand_limit = catalog_data["expand_limit"]
    scope_note = T("在用", "active") if catalog_data["active_only"] else T("全部", "total")

    if total == 0:
        if filters:
            return T(
                f"工具能力目录：无匹配条目（类别筛选：{' / '.join(filters)}）。",
                f"Tool capability catalog: no matching entries (category filter: {' / '.join(filters)}).",
            )
        return T("工具能力目录：暂无已登记工具。", "Tool capability catalog: no registered tools yet.")

    lines: list[str] = []
    prefix = T("自动附带紧凑能力目录", "Auto-attached compact capability catalog") if is_fallback else T("工具能力目录", "Tool capability catalog")
    if folded:
        lines.append(
            T(
                f"{prefix}（已折叠：共 {total} 条{scope_note} > 展开上限 {expand_limit}，共 {len(cats)} 类；"
                f"展开某类用 `catalog --category <关键词>`，全展开加 `--full`）：",
                f"{prefix} (folded: {total} {scope_note} > expand limit {expand_limit} across {len(cats)} categories; "
                f"expand with `catalog --category <kw>` or `--full`):",
            )
        )
    else:
        filter_note = T(f"，筛选：{' / '.join(filters)}", f", filter: {' / '.join(filters)}") if filters else ""
        lines.append(
            T(
                f"{prefix}（共 {total} 条{scope_note}，{len(cats)} 类{filter_note}；查看详情用 `toolreg show <ID>`）：",
                f"{prefix} ({total} {scope_note}, {len(cats)} categories{filter_note}; inspect with `toolreg show <ID>`):",
            )
        )

    for c in cats:
        cat_name = c["category"]
        count = c["count"]
        unit = f"{count}条" if LANG != "en" else f"{count} items"
        if not folded:
            lines.append(f"[{cat_name}] " + " | ".join(c["entries"]))
        elif c["expanded"]:
            # 1-2 tool fragmented category printed inline on the summary line
            lines.append(f"[{cat_name}] ({unit}) " + " | ".join(c["entries"]))
        else:
            lines.append(f"[{cat_name}] ({unit}) -> toolreg catalog --category {cat_name}")
    return "\n".join(lines)


def cmd_catalog(args: argparse.Namespace) -> int:
    root = resolve_root(args.root)
    rows = load_index_or_master_rows(root)
    data = build_catalog_data(
        root,
        rows,
        category_filters=args.category,
        max_expand=args.max_expand,
        full=args.full,
        include_all=args.all,
    )
    if args.json:
        json_out = {
            "total_indexed": data["total_indexed"],
            "total_shown": data["total_shown"],
            "active_only": data["active_only"],
            "expand_limit": data["expand_limit"],
            "folded": data["folded"],
            "category_filters": data["category_filters"],
            "categories": [
                {
                    "category": c["category"],
                    "count": c["count"],
                    "expanded": c["expanded"],
                    "items": c["items"],
                    **({"expand_cmd": c["expand_cmd"]} if not c["expanded"] else {}),
                }
                for c in data["categories"]
            ],
        }
        print(json.dumps(json_out, ensure_ascii=False, indent=2))
        return 0

    print(render_catalog_text(data))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    root = resolve_root(args.root)
    master_path = P(root, "master")
    idx_path = P(root, "index_dir") / f"{rel('index_stem')}.csv"

    idx_checks: dict[str, str] = {}
    if idx_path.is_file():
        _, idx_rows = read_csv_rows(idx_path)
        for r in idx_rows:
            idx_checks[r.get("ID", "").strip().upper()] = r.get("本次路径检查", "")

    src_path = master_path if master_path.is_file() else idx_path
    _, rows = read_csv_rows(src_path)

    by_id = {r.get("ID", "").strip().upper(): r for r in rows}

    requested: list[str] = []
    for raw in args.ids:
        for part in re.split(r"[\s,]+", raw.strip()):
            if part:
                norm = part.upper()
                if norm not in requested:
                    requested.append(norm)

    found_items: list[dict[str, Any]] = []
    not_found: list[str] = []
    for rid in requested:
        row = by_id.get(rid)
        if row is None:
            not_found.append(rid)
            continue
        pchk = live_check_row_path(row) if args.check_path else (idx_checks.get(rid) or row.get("本次路径检查", "") or live_check_row_path(row))
        found_items.append(
            {
                "id": row.get("ID", ""),
                "name": row.get("名称", ""),
                "category": row.get("类别", ""),
                "version": row.get("登记版本", ""),
                "status": status_of(row),
                "purpose": row.get("用途", ""),
                "install_path": row.get("安装或下载路径", ""),
                "path": row.get("主入口路径", ""),
                "entry": row.get("调用入口", ""),
                "verified_status": row.get("历史验证状态", ""),
                "check_date": row.get("检查日期", ""),
                "detail": row.get("详细说明", ""),
                "notes": row.get("限制与注意", ""),
                "keywords": row.get("搜索关键词", ""),
                "check_path": row.get("检查路径", ""),
                "non_path_note": row.get("非路径说明", ""),
                "task": row.get("任务", ""),
                "nav_keywords": row.get("导航关键词", ""),
                "path_check": pchk,
                "live_checked": bool(args.check_path),
            }
        )

    if args.json:
        print(
            json.dumps(
                {
                    "requested": requested,
                    "found": len(found_items),
                    "items": found_items,
                    "not_found": not_found,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if found_items else 1

    for item in found_items:
        chk_label = T("实时检查", "Live check") if item["live_checked"] else T("索引记录", "Indexed")
        print(f"=== [{item['id']}] {item['name']} (v{item['version']} | {item['category']} | {item['status']}) ===")
        if item["purpose"]:
            print(T(f"  用途：{item['purpose']}", f"  Purpose: {item['purpose']}"))
        print(T(f"  主入口路径：{item['path']}  [{chk_label}：{item['path_check']}]", f"  Path: {item['path']}  [{chk_label}: {item['path_check']}]"))
        if item["install_path"] and item["install_path"] != item["path"]:
            print(T(f"  安装路径：{item['install_path']}", f"  Install path: {item['install_path']}"))
        if item["check_path"]:
            print(T(f"  检查路径：{item['check_path']}", f"  Check path: {item['check_path']}"))
        if item["non_path_note"]:
            print(T(f"  非路径说明：{item['non_path_note']}", f"  Non-path note: {item['non_path_note']}"))
        if item["entry"]:
            print(T(f"  调用入口：{item['entry']}", f"  Invocation: {item['entry']}"))
        if item["notes"]:
            print(T(f"  限制与注意：{item['notes']}", f"  Notes/Gotchas: {item['notes']}"))
        if item["verified_status"]:
            print(T(f"  历史验证：{item['verified_status']}", f"  Verified: {item['verified_status']}"))
        if item["check_date"]:
            print(T(f"  检查日期：{item['check_date']}", f"  Check date: {item['check_date']}"))
        if item["keywords"]:
            print(T(f"  搜索关键词：{item['keywords']}", f"  Keywords: {item['keywords']}"))
        print(T(f"  详细说明：{item['detail']}", f"  Detail: {item['detail']}"))

    if not_found:
        print(T(f"未找到编号：{', '.join(not_found)}", f"IDs not found: {', '.join(not_found)}"), file=sys.stderr if not found_items else sys.stdout)
    return 0 if found_items else 1


def _score_query_row(row: dict[str, str], terms: list[str], term_syns: list[set[str]]) -> tuple[int, int, int, bool]:
    """Return (score, direct_matched_terms, any_matched_terms, strong_direct_hit)."""
    id_low = row.get("ID", "").lower()
    name_low = row.get("名称", "").lower()
    kw_low = row.get("搜索关键词", "").lower()
    cat_low = row.get("类别", "").lower()
    purpose_low = row.get("用途", "").lower()
    entry_low = row.get("调用入口", "").lower()
    notes_low = row.get("限制与注意", "").lower()
    path_low = row.get("主入口路径", "").lower()

    score = 0
    direct_matched = 0
    any_matched = 0
    strong_direct = False

    for term, syns in zip(terms, term_syns):
        term_direct_score = 0
        if term == id_low or term == name_low:
            term_direct_score += 120
            strong_direct = True
        elif term in name_low:
            term_direct_score += 50
            strong_direct = True
        if term in kw_low:
            term_direct_score += 30
            strong_direct = True
        if term in cat_low:
            term_direct_score += 18
            strong_direct = True
        if term in purpose_low:
            term_direct_score += 16
            strong_direct = True
        if term in entry_low:
            term_direct_score += 8
        if term in notes_low or term in path_low:
            term_direct_score += 5

        if term_direct_score > 0:
            direct_matched += 1
            any_matched += 1
            score += term_direct_score
            continue

        # Lightweight synonym expansion (strictly lower weight than direct hits; never match notes/path)
        syn_best = 0
        syn_hits = 0
        for syn in syns:
            s_val = 0
            if _token_in_blob(syn, name_low) or _token_in_blob(syn, kw_low):
                s_val = 10
            elif _token_in_blob(syn, cat_low) or _token_in_blob(syn, purpose_low):
                s_val = 8
            elif _token_in_blob(syn, entry_low):
                s_val = 4
            if s_val > 0:
                syn_hits += 1
                if s_val > syn_best:
                    syn_best = s_val
        if syn_best > 0:
            any_matched += 1
            score += min(14, syn_best + min(2, syn_hits - 1) * 2)

    if any_matched == 0:
        return 0, 0, 0, False

    n_terms = len(terms)
    if n_terms > 1:
        if direct_matched == n_terms:
            score += 200
        elif any_matched == n_terms:
            score += 80
        else:
            score += direct_matched * 15

    return score, direct_matched, any_matched, strong_direct


def cmd_query(args: argparse.Namespace) -> int:
    root = resolve_root(args.root)
    rows = load_index_or_master_rows(root)

    terms: list[str] = []
    for raw in args.terms:
        for tok in raw.split():
            tok_low = tok.strip().lower()
            if tok_low:
                terms.append(tok_low)
    category_filter = (args.category or "").strip().lower()
    active_only = not args.all

    term_syns = [expand_term_synonyms(t) for t in terms]
    scored: list[tuple[int, int, int, bool, dict[str, str]]] = []
    for row in rows:
        if active_only and not is_active(row):
            continue
        if category_filter and category_filter not in row.get("类别", "").lower():
            continue
        if not terms:
            scored.append((1, 0, 0, True, row))
            continue

        score, direct_matched, any_matched, strong_direct = _score_query_row(row, terms, term_syns)
        if score > 0:
            scored.append((score, direct_matched, any_matched, strong_direct, row))

    scored.sort(key=lambda item: (-item[0], -item[1], -item[2], id_sort_key(item[4])))
    hits = [item[4] for item in scored[: max(1, args.limit)]]

    # Determine auto-fallback to compact capability catalog
    fallback_triggered = False
    fallback_reason = ""
    fallback_cat_data: dict[str, Any] | None = None
    if terms and not args.no_fallback:
        if not scored:
            fallback_triggered = True
            fallback_reason = "zero_hit"
        else:
            top_score, top_direct, top_any, top_strong, _ = scored[0]
            if len(terms) == 1:
                if not top_strong:
                    fallback_triggered = True
                    fallback_reason = "low_confidence"
            else:
                if (not top_strong) or (top_any < len(terms) and top_score < 120):
                    fallback_triggered = True
                    fallback_reason = "low_confidence"

    if fallback_triggered:
        fallback_cat_data = build_catalog_data(
            root,
            rows,
            category_filters=[],
            max_expand=args.max_expand,
            full=False,
            include_all=args.all,
        )

    live_checks: dict[str, str] = {}
    if args.check_path:
        for row in hits:
            live_checks[row["ID"]] = live_check_row_path(row)

    # Also check local PATH for direct command hits when searching specific terms
    path_hits: list[dict[str, str]] = []
    for term in terms:
        if re.fullmatch(r"[a-zA-Z0-9._\-]+", term):
            found = shutil.which(term)
            if found and not is_sandbox_path(found):
                path_hits.append({"command": term, "path": found})

    if args.json:
        out_hits = []
        for row in hits:
            compact = {
                "id": row["ID"],
                "name": row["名称"],
                "category": row["类别"],
                "version": row["登记版本"],
                "purpose": row["用途"],
                "path": row["主入口路径"],
                "entry": row["调用入口"],
                "notes": row["限制与注意"],
                "detail": row["详细说明"],
                "status": status_of(row),
                "path_check": live_checks.get(row["ID"], row.get("本次路径检查", "")),
            }
            out_hits.append(compact)
        print(
            json.dumps(
                {
                    "total_indexed": len(rows),
                    "matched": len(scored),
                    "returned": len(out_hits),
                    "hits": out_hits,
                    "local_path_hits": path_hits,
                    "fallback_triggered": fallback_triggered,
                    "fallback_reason": fallback_reason,
                    "fallback_catalog": compact_fallback_catalog(fallback_cat_data) if fallback_cat_data else None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not hits:
        print(
            T(
                f"未在登记表中命中：{' '.join(terms) or '(空查询)'}（总计 {len(rows)} 条）。",
                f"No hits in registry for: {' '.join(terms) or '(empty query)'} ({len(rows)} indexed).",
            )
        )
    else:
        print(
            T(
                f"命中 {len(scored)} 条（展示前 {len(hits)} 条 / 总计 {len(rows)} 条）：",
                f"Matched {len(scored)} (showing top {len(hits)} / {len(rows)} indexed):",
            )
        )
        for row in hits:
            pchk = live_checks.get(row["ID"], row.get("本次路径检查", ""))
            print(f"- [{row['ID']}] {row['名称']} (v{row['登记版本']} | {row['类别']} | {status_of(row)})")
            print(T(f"  用途：{row['用途']}", f"  Purpose: {row['用途']}"))
            print(T(f"  路径：{row['主入口路径']}  [{pchk}]", f"  Path: {row['主入口路径']}  [{pchk}]"))
            if row.get("调用入口"):
                print(T(f"  调用：{row['调用入口']}", f"  Entry: {row['调用入口']}"))
            if row.get("限制与注意"):
                print(T(f"  注意：{row['限制与注意']}", f"  Notes: {row['限制与注意']}"))
            print(T(f"  详情：{row['详细说明']}", f"  Detail: {row['详细说明']}"))

    if path_hits:
        print(T("\n本机 PATH 探测命中：", "\nLocal PATH hits:"))
        for ph in path_hits:
            print(f"  - {ph['command']} -> {ph['path']}")

    if fallback_cat_data is not None:
        reason_label = (
            T("零命中", "zero hits") if fallback_reason == "zero_hit" else T("低置信度弱命中", "low-confidence match")
        )
        print(T(f"\n[自动回退：{reason_label}]", f"\n[Auto-fallback: {reason_label}]"))
        print(render_catalog_text(fallback_cat_data, is_fallback=True))
    return 0


# ---------------------------------------------------------------------------
# Engine 3: Register Tool (Single & Batch + Windows PE VersionInfo)
# ---------------------------------------------------------------------------


def version_from_name(text: str) -> str:
    if not text:
        return ""
    match = re.search(r"(?<![0-9.])v?(\d+(?:\.\d+){1,3})(?![\d.])", text)
    return match.group(1) if match else ""


def detect_windows_pe_version(path: Path) -> str:
    """Read PE VS_FIXEDFILEINFO via Win32 version.dll without executing the binary."""
    if os.name != "nt" or path.suffix.lower() not in (".exe", ".dll"):
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        version_dll = ctypes.windll.version
        size = version_dll.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not version_dll.GetFileVersionInfoW(str(path), 0, size, buf):
            return ""

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", wintypes.DWORD),
                ("dwStrucVersion", wintypes.DWORD),
                ("dwFileVersionMS", wintypes.DWORD),
                ("dwFileVersionLS", wintypes.DWORD),
                ("dwProductVersionMS", wintypes.DWORD),
                ("dwProductVersionLS", wintypes.DWORD),
            ]

        ptr = ctypes.c_void_p()
        length = wintypes.UINT()
        if not version_dll.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return ""
        if length.value < ctypes.sizeof(VS_FIXEDFILEINFO):
            return ""
        info = ctypes.cast(ptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        if info.dwSignature != 0xFEEF04BD:
            return ""
        parts = (
            (info.dwFileVersionMS >> 16) & 0xFFFF,
            info.dwFileVersionMS & 0xFFFF,
            (info.dwFileVersionLS >> 16) & 0xFFFF,
            info.dwFileVersionLS & 0xFFFF,
        )
        if parts == (0, 0, 0, 0):
            return ""
        return f"{parts[0]}.{parts[1]}.{parts[2]}" if parts[3] == 0 else ".".join(str(p) for p in parts)
    except Exception:
        return ""


def detect_version(target: Path, is_dir: bool) -> str:
    if is_dir:
        pkg_json = target / "package.json"
        if pkg_json.is_file():
            try:
                data = json.loads(pkg_json.read_text(encoding="utf-8-sig"))
                if data.get("version"):
                    return str(data["version"]).strip()
            except (OSError, json.JSONDecodeError):
                pass
        for manifest in ("pyproject.toml", "Cargo.toml"):
            mfile = target / manifest
            if mfile.is_file():
                try:
                    text = mfile.read_text(encoding="utf-8-sig")
                    match = re.search(r'(?m)^\s*version\s*=\s*["\']([^"\']+)["\']', text)
                    if match:
                        return match.group(1).strip()
                except OSError:
                    pass
        if (target / ".git").exists():
            try:
                proc = subprocess.run(
                    ["git", "-C", str(target), "rev-parse", "--short", "HEAD"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                pass
        return version_from_name(target.name)

    pe_ver = detect_windows_pe_version(target)
    if pe_ver:
        return pe_ver
    return version_from_name(target.stem)


def human_size(path: Path) -> str:
    size = path.stat().st_size
    if size > 1024**3:
        return f"{size / (1024**3):.2f} GB"
    if size > 1024**2:
        return f"{size / (1024**2):.2f} MB"
    return f"{max(1, round(size / 1024))} KB"


def register_items(
    root: Path,
    specs: list[dict[str, Any]],
    force: bool = False,
    dry_run: bool = False,
    allow_missing: bool = False,
) -> int:
    master = P(root, "master")
    detail_dir = P(root, "detail_dir")
    backup_dir = P(root, "backups")
    today = today_iso()
    stamp = stamp_sec()

    if not master.is_file():
        print(T(f"未找到主表：{master}", f"Master registry not found: {master}"), file=sys.stderr)
        return 1

    with registry_lock(root):
        columns, existing_rows = read_csv_rows(master)

        if columns != SOURCE_FIELDS:
            for req in ("ID", "名称", "详细说明", "状态"):
                if req not in columns:
                    print(T(f"主表缺少列：{req}", f"Master CSV missing column: {EN_HEADERS.get(req, req)}"), file=sys.stderr)
                    return 1

        numbers = [int(m.group(1)) for r in existing_rows if (m := re.fullmatch(r"T(\d+)", r["ID"]))]
        next_num = (max(numbers) if numbers else 0) + 1

        planned: list[tuple[dict[str, str], Path, str, str]] = []
        working_rows = list(existing_rows)

        for idx, spec in enumerate(specs, 1):
            raw_path = str(spec.get("path", "") or "").strip()
            if not raw_path:
                print(T(f"第 {idx} 项缺少 path，已中止。", f"Item {idx} is missing `path`; aborted."), file=sys.stderr)
                return 1
            is_url = raw_path.startswith(("http://", "https://"))
            non_path_note = str(spec.get("non_path_note", "") or "").strip()
            if is_url:
                target_str = raw_path
                target_path: Path | None = None
                exists = False
            else:
                target_path = Path(expand_path_str(raw_path)).resolve()
                target_str = str(target_path)
                exists = target_path.exists()
                if not exists and not (allow_missing or spec.get("allow_missing")) and not non_path_note:
                    print(
                        T(
                            f"路径不存在：{target_str}\n如确认要登记尚未安装的位置，请加 --allow-missing。",
                            f"Path does not exist: {target_str}\nPass --allow-missing to register a not-yet-installed target.",
                        ),
                        file=sys.stderr,
                    )
                    return 1

            is_dir = False
            size_text = TL("远程资源", "Remote resource") if is_url else TL("缺失", "Missing")
            child_hint = ""
            if target_path and exists:
                is_dir = target_path.is_dir()
                if is_dir:
                    size_text = TL("目录", "Directory")
                    with contextlib.suppress(OSError):
                        child_hint = (", " if LAYOUT == "en" else "、").join(sorted(p.name for p in target_path.iterdir())[:6])
                else:
                    size_text = human_size(target_path)

            name = str(spec.get("name", "") or "").strip()
            if not name:
                if is_url:
                    name = raw_path.rstrip("/").split("/")[-1]
                elif target_path:
                    name = target_path.name if (is_dir or not exists) else target_path.stem

            version = str(spec.get("version", "") or "").strip()
            if not version and target_path and exists:
                version = detect_version(target_path, is_dir)
            if not version:
                version = TL("未探测", "unprobed")

            target_cmp = target_str.lower() if is_url else normalize_path_cmp(target_str)
            same_name = [
                r
                for r in working_rows
                if r["名称"].strip().lower() == name.lower() and r["状态"].strip().lower() not in RETIRED_STATUSES
            ]
            same_path = [
                r
                for r in working_rows
                if any(
                    k.strip()
                    and (k.strip().lower() == target_cmp if is_url else normalize_path_cmp(k) == target_cmp)
                    for k in (r.get("主入口路径", ""), r.get("安装或下载路径", ""), r.get("检查路径", ""))
                )
            ]
            if (same_name or same_path) and not (force or spec.get("force")):
                print(T("已有相似登记，未写入：", "Similar entry already registered; not written:"))
                seen_ids: set[str] = set()
                for hit in same_name + same_path:
                    if hit["ID"] not in seen_ids:
                        seen_ids.add(hit["ID"])
                        print(f"  {hit['ID']}  {hit['名称']}  [{hit['状态'] or default_active_status()}]  {hit['主入口路径']}")
                print(T("确认要新增一条独立记录时请加 --force。", "Pass --force to add a separate entry anyway."))
                return 2

            next_id = f"T{next_num:03d}"
            next_num += 1
            suffix = f"_{idx}" if len(specs) > 1 else ""
            detail_name = f"{safe_filename(name)}_{stamp}{suffix}.md"
            detail_path = detail_dir / detail_name
            detail_ref = f"{rel('detail_dir')}/{detail_name}"

            category = str(spec.get("category") or "").strip() or TL("待分类", "Uncategorized")
            purpose = str(spec.get("purpose") or "").strip()
            entry = str(spec.get("entry") or "").strip()
            notes = str(spec.get("notes") or "").strip()
            keywords = str(spec.get("keywords") or "").strip() or name
            source_desc = str(spec.get("source") or "").strip() or TL("本机下载/安装", "Local install/download")
            status = str(spec.get("status") or "").strip() or default_active_status()

            new_row = {col: "" for col in columns}
            new_row.update(
                {
                    "ID": next_id,
                    "名称": name,
                    "类别": category,
                    "用途": purpose,
                    "登记版本": version,
                    "安装或下载路径": target_str,
                    "主入口路径": target_str,
                    "调用入口": entry,
                    "历史验证状态": TL(
                        f"脚本登记；仅探测元数据，未启动或运行功能测试（{today}）",
                        f"Registered via CLI; metadata probed only, not launched or functionally tested ({today})",
                    ),
                    "检查日期": today,
                    "详细说明": detail_ref,
                    "限制与注意": notes,
                    "搜索关键词": keywords,
                    "检查路径": str(spec.get("check_path") or "").strip(),
                    "非路径说明": non_path_note,
                    "任务": str(spec.get("task") or "").strip(),
                    "导航关键词": str(spec.get("nav_keywords") or "").strip(),
                    "状态": status,
                }
            )

            if LAYOUT == "en":
                child_line = f"\n- Sample directory contents: {child_hint}\n" if child_hint else ""
                exists_label = "Yes" if exists else ("Remote resource" if is_url else "No (registered via --allow-missing)")
                type_label = "Remote URL" if is_url else ("Directory" if is_dir else "File")
                detail_body = f"""# {name}

- Registered: {today}
- Method: `toolreg.py register` (auto-probed metadata + user/agent notes)
- Status: {status}
- Version: {version}
- Path: `{target_str}`
- Source: {source_desc}

## Purpose

{purpose or 'TBD'}

## Invocation

{entry or 'TBD: document working directory, command/flags, or calling agent.'}

## Probe Results

| Item | Value |
|---|---|
| Path exists | {exists_label} |
| Type | {type_label} |
| Size | {size_text} |
| Probed version | {version} |
{child_line}
## Notes & Gotchas

{notes or 'TBD: version pins, dependencies, fixed path constraints, known issues, or why not to re-download.'}

## Maintenance

- Edit fields or retire with `toolreg.py update --id {next_id} --set field=value`.
- When replaced or unused, update `status` to `retired` or `superseded: T0xx` — never delete rows.
"""
            else:
                child_line = f"\n- 目录内容示例：{child_hint}\n" if child_hint else ""
                exists_label = "是" if exists else ("远程资源" if is_url else "否（按 --allow-missing 登记）")
                type_label = "远程 URL" if is_url else ("目录" if is_dir else "文件")
                detail_body = f"""# {name}

- 登记日期：{today}
- 登记方式：toolreg.py register（自动探测 + 人工/Agent 补充）
- 状态：{status}
- 版本：{version}
- 路径：`{target_str}`
- 来源：{source_desc}

## 用途

{purpose or '待补充'}

## 调用方式

{entry or '待补充：写清在哪个目录、用什么命令或由哪个 agent 调用；不要当独立应用启动的程序在这里说明。'}

## 探测结果

| 项 | 值 |
|---|---|
| 路径存在 | {exists_label} |
| 类型 | {type_label} |
| 体积 | {size_text} |
| 探测版本 | {version} |
{child_line}
## 限制与注意

{notes or '待补充：版本限制、依赖、固定路径原因、已知故障、不要重复下载的原因等。'}

## 后续动作

- 如需修订或停用，优先使用 `toolreg.py update --id {next_id} --set 字段=值`。
- 该工具被替代或不再使用：将「状态」改为「停用」或「已替代：T0xx」，不要删除记录。
"""
            planned.append((new_row, detail_path, detail_body, size_text))
            working_rows.append(new_row)

        if dry_run:
            print(T(f"=== 预演（共 {len(planned)} 条，不写文件）===", f"=== Dry run ({len(planned)} entries, nothing written) ==="))
            for row, _, _, sz in planned:
                print(f"  {row['ID']} | {row['名称']} | {row['类别']} | v{row['登记版本']} | {row['主入口路径']} ({sz})")
            return 0

        backup_dir.mkdir(parents=True, exist_ok=True)
        detail_dir.mkdir(parents=True, exist_ok=True)
        master_bytes = master.read_bytes()
        bak_prefix = rel("master_backup_prefix")
        backup_file = backup_dir / f"{bak_prefix}{stamp}.csv"
        shutil.copy2(master, backup_file)

        created_details: list[Path] = []
        try:
            for _, dpath, dbody, _ in planned:
                dpath.write_text(dbody, encoding="utf-8")
                created_details.append(dpath)
            write_utf8_bom_csv(master, columns, working_rows)
            # Single-pass validate + publish (no duplicate rebuild!)
            rebuild_registry(root, check_only=False)
        except Exception as exc:
            master.write_bytes(master_bytes)
            for dpath in created_details:
                dpath.unlink(missing_ok=True)
            print(T(f"校验或重建失败，已完整回滚本次登记：{exc}", f"Validation or rebuild failed; rolled back registration: {exc}"), file=sys.stderr)
            return 1

        auto_baks = sorted(backup_dir.glob(f"{bak_prefix}*.csv"), reverse=True)
        for old_bak in auto_baks[5:]:
            old_bak.unlink(missing_ok=True)

        for row, _, _, _ in planned:
            print(T(f"已登记 {row['ID']}  {row['名称']}  版本 {row['登记版本']}", f"Registered {row['ID']}  {row['名称']}  v{row['登记版本']}"))
            print(T(f"  路径：{row['主入口路径']}", f"  Path: {row['主入口路径']}"))
            print(T(f"  依据：{row['详细说明']}", f"  Detail: {row['详细说明']}"))
        print(T(f"  主表备份：{backup_file}（自动保留最近 5 份）", f"  Master backup: {backup_file} (latest 5 kept)"))
        return 0


def cmd_register(args: argparse.Namespace) -> int:
    root = resolve_root(args.root)
    specs: list[dict[str, Any]] = []
    if args.batch:
        bpath = Path(expand_path_str(args.batch)).resolve()
        if not bpath.is_file():
            print(T(f"批量文件不存在：{bpath}", f"Batch file not found: {bpath}"), file=sys.stderr)
            return 1
        if bpath.suffix.lower() == ".json":
            data = json.loads(bpath.read_text(encoding="utf-8-sig"))
            specs = data if isinstance(data, list) else data.get("items", [])
        else:
            with bpath.open(encoding="utf-8-sig", newline="") as handle:
                specs = [{EN_HEADERS.get(k, k): v for k, v in row.items()} for row in csv.DictReader(handle)]
    else:
        if not args.path:
            print(T("请提供 --path 或 --batch。", "Provide --path or --batch."), file=sys.stderr)
            return 1
        specs = [
            {
                "path": args.path,
                "name": args.name or "",
                "category": args.category,
                "purpose": args.purpose,
                "version": args.version,
                "entry": args.entry,
                "keywords": args.keywords,
                "notes": args.notes,
                "source": args.source,
                "status": args.status,
                "check_path": args.check_path,
                "non_path_note": args.non_path_note,
                "task": args.task,
                "nav_keywords": args.nav_keywords,
            }
        ]
    return register_items(root, specs, force=args.force, dry_run=args.dry_run, allow_missing=args.allow_missing)


# ---------------------------------------------------------------------------
# Engine 4: Atomic Update / Retire (No Hand-Editing 18-Column CSV)
# ---------------------------------------------------------------------------


def cmd_update(args: argparse.Namespace) -> int:
    root = resolve_root(args.root)
    master = P(root, "master")
    backup_dir = P(root, "backups")
    stamp = stamp_sec()

    updates: dict[str, str] = {}
    for pair in args.set or []:
        if "=" not in pair:
            print(T(f"无效的 --set 参数（应为 字段=值）：{pair}", f"Invalid --set argument (expected field=value): {pair}"), file=sys.stderr)
            return 1
        raw_k, v = pair.split("=", 1)
        k = canonical_field(raw_k)
        if k == "ID":
            print(T("禁止修改 ID；如需停用或替代，请改「状态」列。", "Modifying `id` is forbidden; update `status` to retire or supersede instead."), file=sys.stderr)
            return 1
        if k not in SOURCE_FIELDS:
            allowed = to_disk_header(SOURCE_FIELDS) if LANG == "en" else SOURCE_FIELDS
            print(T(f"未知主表字段：{raw_k.strip()}。允许字段：", f"Unknown field: {raw_k.strip()}. Allowed fields: ") + SEP().join(allowed), file=sys.stderr)
            return 1
        updates[k] = v
    if args.retire:
        updates["状态"] = args.retire.strip()
    if not updates:
        print(T("请至少指定一个 --set 字段=值 或 --retire 状态。", "Specify at least one --set field=value or --retire status."), file=sys.stderr)
        return 1

    with registry_lock(root):
        rows = read_registry_csv(master, SOURCE_FIELDS)
        target_row = next((r for r in rows if r["ID"] == args.id), None)
        if target_row is None:
            print(T(f"未找到 ID：{args.id}", f"ID not found: {args.id}"), file=sys.stderr)
            return 1

        if args.dry_run:
            print(T(f"=== 预演修改 {args.id} ({target_row['名称']}) ===", f"=== Dry-run update {args.id} ({target_row['名称']}) ==="))
            for k, v in updates.items():
                disp_k = EN_HEADERS.get(k, k) if LANG == "en" else k
                print(f"  {disp_k}: {target_row[k]!r} -> {v!r}")
            return 0

        backup_dir.mkdir(parents=True, exist_ok=True)
        master_bytes = master.read_bytes()
        bak_prefix = rel("master_backup_prefix")
        backup_file = backup_dir / f"{bak_prefix}{stamp}.csv"
        shutil.copy2(master, backup_file)

        allow_rename = [args.id] if args.allow_rename else []
        try:
            for k, v in updates.items():
                target_row[k] = v
            write_utf8_bom_csv(master, SOURCE_FIELDS, rows)
            rebuild_registry(root, check_only=False, allow_rename=allow_rename)
        except Exception as exc:
            master.write_bytes(master_bytes)
            print(T(f"更新失败，已回滚主表：{exc}", f"Update failed; rolled back master CSV: {exc}"), file=sys.stderr)
            return 1

        auto_baks = sorted(backup_dir.glob(f"{bak_prefix}*.csv"), reverse=True)
        for old_bak in auto_baks[5:]:
            old_bak.unlink(missing_ok=True)
        print(T(f"已原子更新 {args.id}（主表备份：{backup_file}）", f"Atomically updated {args.id} (backup: {backup_file})"))
        return 0


# ---------------------------------------------------------------------------
# Engine 5: Parallel Audit + Tool Fingerprinting + MCP Discovery
# ---------------------------------------------------------------------------


def is_covered_path(candidate: str, known_paths: list[str]) -> bool:
    c = normalize_path_cmp(candidate)
    sep = os.sep
    for k in known_paths:
        if not k:
            continue
        if c == k or c.startswith(k + sep) or k.startswith(c + sep):
            return True
    return False


def find_registered_sibling(rows: list[dict[str, str]], name_prefix: str, binary_names: tuple[str, ...]) -> str | None:
    for row in rows:
        name = row.get("名称", "")
        entry = row.get("主入口路径", "")
        if name.lower().startswith(name_prefix.lower()) and entry and not is_sandbox_path(entry):
            parent = Path(expand_path_str(entry)).parent
            for bname in binary_names:
                cand = parent / bname
                if cand.is_file():
                    return str(cand)
    return None


def find_non_sandbox_cmd(names: tuple[str, ...]) -> str | None:
    for name in names:
        found = shutil.which(name)
        if found and not is_sandbox_path(found):
            return found
    return None


def run_cmd_capture(cmd: list[str], timeout: int = 12) -> str | None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode == 0:
            return proc.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def classify_tool_dir(path: Path) -> tuple[bool, str]:
    """Return (is_high_confidence_tool, reason) using shallow read-only markers."""
    try:
        entries = list(path.iterdir())
    except OSError:
        return False, ""
    names = {e.name for e in entries}
    if ".git" in names:
        return True, T(".git 仓库", ".git repo")
    for marker in TOOL_DIR_MARKERS:
        if marker in names:
            return True, T(f"含 {marker}", f"has {marker}")
    if "bin" in names and (path / "bin").is_dir():
        return True, T("含 bin/", "has bin/")
    for e in entries[:40]:
        if e.is_file() and e.suffix.lower() in TOOL_FILE_EXTS:
            return True, T(f"含可执行/安装包 ({e.suffix.lower()})", f"executable/installer ({e.suffix.lower()})")
    return False, ""


def probe_npm_global(rows: list[dict[str, str]]) -> tuple[list[dict[str, str]], str]:
    kind_npm = T("npm 全局包", "npm global")
    # Fast-path on Windows: read %APPDATA%\npm\node_modules directly without spawning 1.2s Node process
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        npm_global = Path(appdata) / "npm" if appdata else None
        if npm_global is not None and not npm_global.exists():
            return [], T("npm：全局目录未创建（跳过冷启动）", "npm: global dir not created (skipped)")
        nm = (npm_global / "node_modules") if npm_global else None
        if nm and nm.is_dir():
            found: list[dict[str, str]] = []
            for p in nm.iterdir():
                if not p.is_dir() or p.name.startswith("."):
                    continue
                if p.name.startswith("@"):
                    for sub in p.iterdir():
                        if sub.is_dir():
                            found.append(
                                {"name": f"{p.name}/{sub.name}", "path": str(sub), "kind": kind_npm, "changed": "", "hint": "npm -g"}
                            )
                else:
                    found.append({"name": p.name, "path": str(p), "kind": kind_npm, "changed": "", "hint": "npm -g"})
            return found, T(f"npm：快速目录扫描（{nm}）", f"npm: fast directory scan ({nm})")

    npm_cmd = find_registered_sibling(rows, "Node.js", ("npm.cmd", "npm")) or find_non_sandbox_cmd(("npm.cmd", "npm"))
    if not npm_cmd:
        return [], T("npm：未找到非沙箱 npm，已跳过", "npm: non-sandbox npm not found, skipped")
    out = run_cmd_capture([npm_cmd, "ls", "-g", "--depth=0", "--json", "--silent"])
    if not out:
        return [], T("npm：扫描失败或无全局包", "npm: scan failed or no global packages")
    try:
        deps = json.loads(out).get("dependencies", {})
        items = [{"name": k, "path": "npm -g", "kind": kind_npm, "changed": "", "hint": npm_cmd} for k in deps]
        return items, T(f"npm：已扫描（{npm_cmd}）", f"npm: scanned ({npm_cmd})")
    except json.JSONDecodeError:
        return [], T("npm：输出解析失败", "npm: failed to parse output")


def probe_uv_tools(rows: list[dict[str, str]]) -> tuple[list[dict[str, str]], str]:
    uv_cmd = find_registered_sibling(rows, "uv", ("uv.exe", "uv")) or find_non_sandbox_cmd(("uv.exe", "uv"))
    if not uv_cmd:
        return [], T("uv：未找到，已跳过", "uv: not found, skipped")
    out = run_cmd_capture([uv_cmd, "tool", "list"])
    if out is None:
        return [], T("uv：扫描失败", "uv: scan failed")
    items: list[dict[str, str]] = []
    for line in out.splitlines():
        m = re.match(r"^\s*([\w.\-]+)\s+v?([\w.\-]+)", line)
        if m:
            items.append({"name": m.group(1), "path": "uv tool", "kind": T("uv 工具", "uv tool"), "changed": "", "hint": f"v{m.group(2)}"})
    return items, T(f"uv：已扫描（{uv_cmd}）", f"uv: scanned ({uv_cmd})")


def probe_pip_top(rows: list[dict[str, str]]) -> tuple[list[dict[str, str]], str]:
    py_cmd = find_registered_sibling(rows, "Python", ("python.exe", "python3", "python")) or find_non_sandbox_cmd(
        ("python3", "python")
    )
    if not py_cmd:
        return [], T("pip：未找到非沙箱 Python，已跳过", "pip: non-sandbox Python not found, skipped")
    out = run_cmd_capture([py_cmd, "-m", "pip", "list", "--not-required", "--format=json", "--disable-pip-version-check"])
    if not out:
        return [], T("pip：扫描失败", "pip: scan failed")
    try:
        items = [
            {"name": pkg["name"], "path": "pip", "kind": T("pip 顶层包", "pip top-level"), "changed": "", "hint": pkg.get("version", "")}
            for pkg in json.loads(out)
        ]
        return items, T(f"pip：已扫描（仅顶层包，{py_cmd}）", f"pip: scanned top-level packages ({py_cmd})")
    except (json.JSONDecodeError, KeyError):
        return [], T("pip：输出解析失败", "pip: failed to parse output")


def probe_mcp_configs() -> tuple[list[dict[str, str]], str]:
    home = Path.home()
    found: list[dict[str, str]] = []
    json_configs = [
        ("Antigravity", home / ".gemini" / "config" / "mcp_config.json"),
        ("Antigravity", home / ".gemini" / "antigravity" / "mcp_config.json"),
        ("Claude", home / ".claude.json"),
        ("Claude Desktop", home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"),
        ("Cursor", home / ".cursor" / "mcp.json"),
    ]
    checked = 0
    for client, path in json_configs:
        if not path.is_file():
            continue
        checked += 1
        with contextlib.suppress(OSError, json.JSONDecodeError):
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            servers = data.get("mcpServers") or data.get("mcp_servers") or {}
            if isinstance(servers, dict):
                for name in servers:
                    found.append(
                        {
                            "name": name,
                            "path": str(path),
                            "kind": T(f"MCP服务({client})", f"MCP ({client})"),
                            "changed": "",
                            "hint": T("MCP 配置", "MCP config"),
                        }
                    )

    codex_toml = Path(os.environ.get("CODEX_HOME", str(home / ".codex"))) / "config.toml"
    if codex_toml.is_file():
        checked += 1
        with contextlib.suppress(OSError):
            text = codex_toml.read_text(encoding="utf-8-sig", errors="ignore")
            for m in re.finditer(r"(?m)^\[mcp_servers\.([\"']?)([^\s\"'\].]+)\1\]", text):
                found.append(
                    {
                        "name": m.group(2),
                        "path": str(codex_toml),
                        "kind": T("MCP服务(Codex)", "MCP (Codex)"),
                        "changed": "",
                        "hint": T("MCP 配置", "MCP config"),
                    }
                )
    return found, T(f"MCP配置：已扫描 {checked} 处，发现 {len(found)} 项", f"MCP configs: scanned {checked} files, found {len(found)}")


def probe_system_pm() -> tuple[list[dict[str, str]], str]:
    items: list[dict[str, str]] = []
    notes: list[str] = []
    brew_cmd = find_non_sandbox_cmd(("brew",))
    if brew_cmd:
        out = run_cmd_capture([brew_cmd, "leaves"])
        if out is not None:
            for line in out.splitlines():
                if line.strip():
                    items.append({"name": line.strip(), "path": "brew", "kind": T("Homebrew 包", "Homebrew"), "changed": "", "hint": ""})
            notes.append(T("brew：已扫描", "brew: scanned"))
    winget_cmd = find_non_sandbox_cmd(("winget.exe", "winget"))
    if winget_cmd:
        out = run_cmd_capture([winget_cmd, "list"], timeout=20)
        if out:
            for line in out.splitlines()[2:]:
                m = re.match(r"^(.+?)\s{2,}([\w.\-+]+)\s+([\w\-]+)\s*$", line)
                if m:
                    items.append({"name": m.group(1).strip(), "path": "winget", "kind": T("winget 包", "winget"), "changed": "", "hint": ""})
            notes.append(T("winget：已扫描", "winget: scanned"))
    return items, ("；" if LANG != "en" else "; ").join(notes) or T("系统包管理器：未找到", "System package managers: none found")


def load_config(root: Path) -> dict[str, Any]:
    cfg = root / "registry.config.json"
    if not cfg.is_file():
        return {}
    try:
        return json.loads(cfg.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}


def cmd_audit(args: argparse.Namespace) -> int:
    root = resolve_root(args.root)
    master = P(root, "master")
    ignore_file = P(root, "ignore")

    _, rows = read_csv_rows(master)

    ignore: set[str] = set()
    if ignore_file.is_file():
        for line in ignore_file.read_text(encoding="utf-8-sig").splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                ignore.add(s)

    cfg = load_config(root)
    scan_roots: list[Path] = []
    if args.scan_root:
        scan_roots = [Path(expand_path_str(p)).resolve() for p in args.scan_root]
    else:
        for default_dir in (
            Path.home() / "Downloads",
            Path.home() / ".local" / "bin",
            Path.home() / ".cargo" / "bin",
            Path.home() / "scoop" / "apps",
        ):
            if default_dir.is_dir():
                scan_roots.append(default_dir.resolve())
        portable = str(cfg.get("default_portable_dir", "")).strip()
        if portable and Path(expand_path_str(portable)).is_dir():
            p = Path(expand_path_str(portable)).resolve()
            if p not in scan_roots:
                scan_roots.append(p)
        for extra in cfg.get("extra_scan_roots", []):
            p = Path(expand_path_str(str(extra))).resolve()
            if p.is_dir() and p not in scan_roots:
                scan_roots.append(p)

    known_paths: list[str] = [normalize_path_cmp(str(root))]
    known_names: set[str] = set()
    for row in rows:
        for field in ("主入口路径", "安装或下载路径", "检查路径"):
            val = row.get(field, "").strip()
            if val and not val.startswith(("http://", "https://")):
                exp = expand_path_str(val)
                if Path(exp).is_absolute():
                    known_paths.append(normalize_path_cmp(exp))
        k = normalize_key(row.get("名称", ""))
        if k:
            known_names.add(k)

    def walk_dirs() -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        max_depth = max(1, args.depth)
        for base in scan_roots:
            if not base.is_dir():
                continue
            for current, dirs, _ in os.walk(base):
                rel = Path(current).relative_to(base)
                depth_now = 0 if str(rel) == "." else len(rel.parts)
                dirs[:] = [d for d in dirs if not d.startswith((".", "$"))]
                for d in list(dirs):
                    full = Path(current) / d
                    high_conf, reason = classify_tool_dir(full)
                    try:
                        mtime = datetime.fromtimestamp(full.stat().st_mtime).strftime("%Y-%m-%d")
                    except OSError:
                        mtime = ""
                    found.append(
                        {
                            "name": d,
                            "path": str(full),
                            "kind": T("目录(高置信工具)", "Directory (tool)") if high_conf else T("目录(普通)", "Directory (plain)"),
                            "changed": mtime,
                            "hint": reason,
                        }
                    )
                if depth_now + 1 >= max_depth:
                    dirs[:] = []
        return found

    candidates: list[dict[str, str]] = []
    package_notes: list[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        f_walk = pool.submit(walk_dirs)
        f_mcp = pool.submit(probe_mcp_configs)
        pm_futures = []
        if not args.skip_packages:
            pm_futures.append(pool.submit(probe_npm_global, rows))
            pm_futures.append(pool.submit(probe_uv_tools, rows))
            pm_futures.append(pool.submit(probe_pip_top, rows))
            if args.include_system_pm:
                pm_futures.append(pool.submit(probe_system_pm))
        else:
            package_notes.append(T("包管理器：按 --skip-packages 跳过", "Package managers: skipped via --skip-packages"))

        candidates.extend(f_walk.result())
        mcp_items, mcp_note = f_mcp.result()
        candidates.extend(mcp_items)
        package_notes.append(mcp_note)
        for fut in pm_futures:
            items, note = fut.result()
            candidates.extend(items)
            package_notes.append(note)

    base_noise = {"pip", "setuptools", "wheel"}
    unregistered_high: list[dict[str, str]] = []
    unregistered_low: list[dict[str, str]] = []
    seen: set[str] = set()

    for item in candidates:
        name = item["name"]
        kind = item["kind"]
        if name in ignore:
            continue
        if kind.startswith("pip") and name.lower() in base_noise:
            continue
        key = normalize_key(name)
        if kind.startswith(("目录", "Directory")):
            if is_covered_path(item["path"], known_paths) or (key and key in known_names):
                continue
        else:
            if not key or key in known_names:
                continue
            if any(len(k) >= 4 and (k in key or key in k) for k in known_names):
                continue
        dedupe = f"{kind}|{name.lower()}"
        if dedupe in seen:
            continue
        seen.add(dedupe)
        if kind in ("目录(普通)", "Directory (plain)"):
            unregistered_low.append(item)
        else:
            unregistered_high.append(item)

    missing: list[dict[str, str]] = []
    for row in rows:
        if not is_active(row):
            continue
        raw = row.get("检查路径", "").strip() or row.get("主入口路径", "").strip()
        if not raw or raw.startswith(("http://", "https://")):
            continue
        exp = expand_path_str(raw)
        if Path(exp).is_absolute() and not Path(exp).exists():
            missing.append({"id": row["ID"], "name": row["名称"], "path": raw})

    shown_unregistered = unregistered_high + (unregistered_low if args.all_dirs else [])
    if args.json:
        print(
            json.dumps(
                {
                    "master_count": len(rows),
                    "scan_roots": [str(p) for p in scan_roots],
                    "unregistered": shown_unregistered,
                    "low_confidence_dir_count": len(unregistered_low),
                    "missing": missing,
                    "package_notes": package_notes,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(
            T(
                f"\n=== 已安装、但主表未登记（高置信工具与包）[{len(unregistered_high)} 项] ===",
                f"\n=== Installed but unregistered (high-confidence tools & packages) [{len(unregistered_high)}] ===",
            )
        )
        if not unregistered_high:
            print(T("  没有发现。", "  None found."))
        else:
            for item in sorted(unregistered_high, key=lambda x: (x["kind"], x["name"].lower())):
                extra = f" ({item['hint']})" if item.get("hint") else ""
                dt = f"  [{item['changed']}]" if item["changed"] else ""
                print(f"  - [{item['kind']}] {item['name']}{extra}  ->  {item['path']}{dt}")

        if unregistered_low:
            if args.all_dirs:
                print(
                    T(
                        f"\n=== 普通目录（未检测到工具特征，按 --all-dirs 展示）[{len(unregistered_low)} 项] ===",
                        f"\n=== Plain directories (no tool markers, shown via --all-dirs) [{len(unregistered_low)}] ===",
                    )
                )
                for item in sorted(unregistered_low, key=lambda x: x["name"].lower()):
                    print(f"  - {item['name']}  ->  {item['path']}  [{item['changed']}]")
            else:
                print(
                    T(
                        f"\n  （已折叠 {len(unregistered_low)} 个未检测到可执行/项目特征的普通目录，加 --all-dirs 可展开）",
                        f"\n  ({len(unregistered_low)} plain directories folded; pass --all-dirs to expand)",
                    )
                )

        print(
            T(
                f"\n=== 主表登记了、但现在找不到（先本机排查是否挪位置或升级换目录，勿直接判停用）[{len(missing)} 项] ===",
                f"\n=== Registered paths currently missing (verify locally before retiring; may have moved or upgraded) [{len(missing)}] ===",
            )
        )
        if not missing:
            print(T("  没有发现。", "  None found."))
        else:
            for m in missing:
                print(f"  - {m['id']}  {m['name']}  ->  {m['path']}")

        print(T("\n=== 统计 ===", "\n=== Summary ==="))
        print(
            T(
                f"  主表条目：{len(rows)}；扫描根：{len(scan_roots)} 个；高置信未登记：{len(unregistered_high)}；"
                f"普通目录折叠：{len(unregistered_low)}；登记后缺失：{len(missing)}",
                f"  Registered: {len(rows)}; scan roots: {len(scan_roots)}; unregistered (high-conf): {len(unregistered_high)}; "
                f"folded plain dirs: {len(unregistered_low)}; missing paths: {len(missing)}",
            )
        )
        for note in package_notes:
            print(f"  {note}")

    if args.export:
        target = P(root, "reports_dir") / f"{rel('audit_report_prefix')}{stamp_sec()}.csv"
        report_rows = [
            {
                "类别": TL("未登记", "unregistered"),
                "名称": item["name"],
                "类型": item["kind"],
                "位置": item["path"],
                "特征": item.get("hint", ""),
                "最后修改": item["changed"],
            }
            for item in shown_unregistered
        ] + [
            {
                "类别": TL("登记后缺失", "missing"),
                "名称": f"{m['id']} {m['name']}",
                "类型": TL("登记项", "registered"),
                "位置": m["path"],
                "特征": TL("先核查是否迁移或客户端升级换子目录", "Verify whether moved or client upgraded to a new folder"),
                "最后修改": "",
            }
            for m in missing
        ]
        write_utf8_bom_csv(target, ["类别", "名称", "类型", "位置", "特征", "最后修改"], report_rows)
        print(T(f"  已导出：{target}", f"  Exported: {target}"))
    return 0


# ---------------------------------------------------------------------------
# Engine 6: Structured Session History Scanner (Multi-Agent)
# ---------------------------------------------------------------------------

SHELL_INSTALL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "git clone",
        re.compile(
            r"""(?:^|[;&|\n])\s*git\s+clone\s+(?:-[^\s"'`]+\s+)*(?:--[^\s"'`]+\s+)*["']?(https?://[^\s"'`;&|\r\n]+|git@[^\s"'`;&|\r\n]+)["']?(?:\s+["']?([^\s"'`;&|\r\n]+)["']?)?""",
            re.IGNORECASE,
        ),
    ),
    (
        "npm global",
        re.compile(r"""(?:^|[;&|\n])\s*(?:npm|pnpm|bun)(?:\.cmd)?\s+(?:i|install|add)\s+(?:-g|--global)\s+([@a-zA-Z0-9._/\-]+)"""),
    ),
    (
        "uv tool",
        re.compile(r"""(?:^|[;&|\n])\s*(?:&\s*['"][^'"]*uv(?:\.exe)?['"]|uv(?:\.exe)?)\s+tool\s+install\s+(?:--[^\s]+\s+)*([a-zA-Z0-9._\-]+)"""),
    ),
    (
        "pipx",
        re.compile(r"""(?:^|[;&|\n])\s*pipx\s+install\s+(?:--[^\s]+\s+)*([a-zA-Z0-9._\-]+)"""),
    ),
    (
        "pip",
        re.compile(r"""(?:^|[;&|\n])\s*(?:pip3?|python3?(?:\.exe)?\s+-m\s+pip)\s+install\s+(?:-[a-zA-Z]+\s+|--[^\s]+\s+)*([a-zA-Z0-9._\-]+)"""),
    ),
    (
        "winget",
        re.compile(r"""(?:^|[;&|\n])\s*winget(?:\.exe)?\s+install\s+(?:--id\s+|-e\s+|--exact\s+)*["']?([a-zA-Z0-9._\-]+)["']?""", re.IGNORECASE),
    ),
    (
        "scoop",
        re.compile(r"""(?:^|[;&|\n])\s*scoop\s+install\s+([a-zA-Z0-9._/\-]+)""", re.IGNORECASE),
    ),
    (
        "choco",
        re.compile(r"""(?:^|[;&|\n])\s*choco\s+install\s+([a-zA-Z0-9._\-]+)""", re.IGNORECASE),
    ),
    (
        "brew",
        re.compile(r"""(?:^|[;&|\n])\s*brew\s+install\s+(?:--cask\s+)?([a-zA-Z0-9._/\-@]+)"""),
    ),
    (
        "cargo",
        re.compile(r"""(?:^|[;&|\n])\s*cargo\s+install\s+(?:--locked\s+)?([a-zA-Z0-9._\-]+)"""),
    ),
    (
        "go install",
        re.compile(r"""(?:^|[;&|\n])\s*go\s+install\s+([a-zA-Z0-9._/\-@]+)"""),
    ),
    (
        "installer script",
        re.compile(r"""(?:irm|Invoke-RestMethod|curl\s+-[a-zA-Z]*)\s+["']?(https?://[^\s"'`|;&]+(?:\.ps1|\.sh|install[^\s"'`|;&]*))["']?\s*\|\s*(?:iex|Invoke-Expression|sh|bash)""", re.IGNORECASE),
    ),
    (
        "download",
        re.compile(
            r"""(?:Invoke-WebRequest|curl|wget)\b[^\r\n;|&]{0,220}?(?:-OutFile|-o|-O)\s+["']?([^\s"'`;&|\r\n]+\.(?:zip|exe|msi|tar\.gz|tgz|dmg|AppImage|7z))["']?""",
            re.IGNORECASE,
        ),
    ),
]


def discover_session_sources(agents: list[str], extra_dirs: list[str], max_days: int) -> list[tuple[str, Path]]:
    home = Path.home()
    candidates: list[tuple[str, Path]] = []
    want_all = "all" in agents

    def add_glob(agent_name: str, base: Path, pattern: str) -> None:
        if not base.is_dir():
            return
        for path in base.glob(pattern):
            if path.is_file():
                candidates.append((agent_name, path))

    if want_all or "antigravity" in agents:
        for base in (home / ".gemini" / "antigravity" / "brain", home / ".gemini" / "antigravity-cli" / "brain"):
            add_glob("Antigravity", base, "*/.system_generated/logs/transcript.jsonl")
            add_glob("Antigravity", base, "*/transcript.jsonl")

    if want_all or "claude" in agents:
        claude_dir = Path(expand_path_str(os.environ.get("CLAUDE_CONFIG_DIR", str(home / ".claude"))))
        add_glob("Claude Code", claude_dir / "projects", "**/*.jsonl")

    if want_all or "codex" in agents:
        codex_dir = Path(expand_path_str(os.environ.get("CODEX_HOME", str(home / ".codex"))))
        add_glob("Codex", codex_dir / "sessions", "**/*.jsonl")

    if want_all or "gemini" in agents:
        gemini_dir = Path(expand_path_str(os.environ.get("GEMINI_CLI_HOME", str(home / ".gemini"))))
        add_glob("Gemini CLI", gemini_dir / "tmp", "*/chats/session-*.jsonl")
        add_glob("Gemini CLI", gemini_dir / "tmp", "*/chats/session-*.json")

    if want_all or "openclaw" in agents:
        add_glob("OpenClaw", home / ".openclaw" / "agents", "**/sessions/*.jsonl")

    if want_all or "cursor" in agents:
        add_glob("Cursor", home / ".cursor" / "chats", "**/*.jsonl")
        for vscdb in (
            home / "AppData" / "Roaming" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
            home / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
            home / ".config" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
        ):
            if vscdb.is_file():
                candidates.append(("Cursor", vscdb))

    for custom in extra_dirs:
        base = Path(expand_path_str(custom)).resolve()
        if base.is_file():
            candidates.append(("Custom", base))
        elif base.is_dir():
            for ext in ("*.jsonl", "*.json", "*.md", "*.txt"):
                for path in base.rglob(ext):
                    if path.is_file():
                        candidates.append(("Custom", path))

    cutoff = datetime.now().timestamp() - max_days * 86400 if max_days > 0 else 0
    filtered: list[tuple[str, Path]] = []
    seen_paths: set[str] = set()
    for agent_name, path in candidates:
        key = normalize_path_cmp(str(path))
        if key in seen_paths:
            continue
        seen_paths.add(key)
        try:
            if cutoff and path.stat().st_mtime < cutoff:
                continue
        except OSError:
            continue
        filtered.append((agent_name, path))
    return filtered


def unquote_cmd(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        try:
            parsed = json.loads(s)
            if isinstance(parsed, str):
                return parsed
        except json.JSONDecodeError:
            return s[1:-1]
    return s


def extract_commands_from_jsonl_obj(obj: dict[str, Any], cwd_state: list[str]) -> list[tuple[str, str]]:
    """Extract ONLY real executed shell commands (command_text, cwd) from structured JSON records."""
    cmds: list[tuple[str, str]] = []
    if not isinstance(obj, dict):
        return cmds

    # Track cwd updates (Codex session_meta / Claude Code records)
    if isinstance(obj.get("cwd"), str) and obj["cwd"]:
        cwd_state[0] = obj["cwd"]
    payload = obj.get("payload")
    if obj.get("type") == "session_meta" and isinstance(payload, dict) and isinstance(payload.get("cwd"), str):
        cwd_state[0] = payload["cwd"]

    # 1. Antigravity: PLANNER_RESPONSE -> tool_calls[{name: run_command, args: {CommandLine: ...}}]
    if isinstance(obj.get("tool_calls"), list):
        for tc in obj["tool_calls"]:
            if not isinstance(tc, dict):
                continue
            tname = str(tc.get("name", "")).lower()
            if tname in ("run_command", "bash", "shell", "exec_command", "run_shell_command"):
                targs = tc.get("args") or tc.get("arguments") or tc.get("input") or {}
                if isinstance(targs, str):
                    with contextlib.suppress(json.JSONDecodeError):
                        targs = json.loads(targs)
                if isinstance(targs, dict):
                    cmd_cwd = str(targs.get("Cwd") or targs.get("cwd") or cwd_state[0])
                    cmd = targs.get("CommandLine") or targs.get("command") or targs.get("cmd") or ""
                    if isinstance(cmd, str) and cmd.strip():
                        cmds.append((unquote_cmd(cmd), cmd_cwd))

    # 2. Codex: response_item -> custom_tool_call(name=exec, input=...) OR function_call(exec_command/shell_command)
    if obj.get("type") == "response_item" and isinstance(payload, dict):
        ptype = payload.get("type")
        pname = str(payload.get("name", "")).lower()
        if ptype == "custom_tool_call" and pname in ("exec", "shell", "bash"):
            inp = payload.get("input")
            if isinstance(inp, str) and inp.strip():
                cmds.append((unquote_cmd(inp), cwd_state[0]))
        elif ptype == "function_call" and pname in ("exec_command", "shell_command", "shell", "bash", "run_command"):
            raw_args = payload.get("arguments")
            if isinstance(raw_args, str):
                with contextlib.suppress(json.JSONDecodeError):
                    raw_args = json.loads(raw_args)
            if isinstance(raw_args, dict):
                cmd = raw_args.get("cmd") or raw_args.get("command") or raw_args.get("CommandLine") or ""
                if isinstance(cmd, list):
                    cmd = " ".join(str(x) for x in cmd)
                cmd_cwd = str(raw_args.get("workdir") or raw_args.get("cwd") or cwd_state[0])
                if isinstance(cmd, str) and cmd.strip():
                    cmds.append((unquote_cmd(cmd), cmd_cwd))

    # 3. Claude Code: message.content[] -> type=tool_use, name=Bash, input.command
    msg = obj.get("message")
    if isinstance(msg, dict) and isinstance(msg.get("content"), list):
        for block in msg["content"]:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                bname = str(block.get("name", "")).lower()
                if bname in ("bash", "shell", "run_command", "execute_command"):
                    inp = block.get("input") or {}
                    if isinstance(inp, dict):
                        cmd = inp.get("command") or inp.get("cmd") or ""
                        if isinstance(cmd, str) and cmd.strip():
                            cmds.append((unquote_cmd(cmd), cwd_state[0]))

    # 4. Gemini CLI: toolCalls[] -> name=run_shell_command
    if isinstance(obj.get("toolCalls"), list):
        for tc in obj["toolCalls"]:
            if isinstance(tc, dict) and "shell" in str(tc.get("name", "")).lower():
                targs = tc.get("args") or {}
                if isinstance(targs, dict):
                    cmd = targs.get("command") or targs.get("cmd") or ""
                    if isinstance(cmd, str) and cmd.strip():
                        cmds.append((unquote_cmd(cmd), cwd_state[0]))

    # 5. Simple custom test/export JSONL format: {"cmd": "..."} or {"command": "..."}
    for key in ("cmd", "command"):
        if isinstance(obj.get(key), str) and obj[key].strip():
            cmds.append((unquote_cmd(obj[key]), cwd_state[0]))

    return cmds


def clean_pkg_name(raw: str) -> str:
    val = raw.strip().strip("\"'`,;")
    if val.startswith("@"):
        parts = val.split("@")
        if len(parts) >= 3:
            val = "@" + parts[1]
    else:
        val = re.split(r"[=<>!~@\[]", val, maxsplit=1)[0]
    val = val.strip()
    if (
        not val
        or val.isdigit()
        or val.startswith("-")
        or val.endswith((".txt", ".toml", ".json", ".lock", ".cfg"))
        or val.lower() in ("git", "http", "https", "requirements", "none", "true", "false")
        or val.lower() in COMMON_LIB_NOISE
    ):
        return ""
    return val


def repo_name_from_url(url: str) -> str:
    part = url.rstrip("/\\").split("/")[-1]
    return part[:-4] if part.endswith(".git") else part


_HAS_BREW_CACHE: bool | None = None


def has_brew() -> bool:
    global _HAS_BREW_CACHE
    if _HAS_BREW_CACHE is None:
        _HAS_BREW_CACHE = bool(shutil.which("brew"))
    return _HAS_BREW_CACHE


def parse_install_hits_from_cmd(cmd: str, cwd: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    # Skip self-tests or python -c inline probes that aren't real installs
    if "test_registry.py" in cmd or "nonexistent-ghost-pkg" in cmd:
        return hits

    has_brew_here = has_brew()
    for kind, pattern in SHELL_INSTALL_PATTERNS:
        if kind == "brew" and os.name == "nt" and not has_brew_here:
            continue
        for match in pattern.finditer(cmd):
            if kind == "git clone":
                url = match.group(1).strip().rstrip("\\")
                target = (match.group(2) or "").strip()
                shell_noise = {"cd", "&&", "||", "ln", "echo", "pip", "npm", "uv", "python", "pwsh", "powershell"}
                if not target or target.startswith("-") or target.lower() in shell_noise or target.startswith(("http://", "https://")):
                    target = ""
                name = Path(target).name if target else repo_name_from_url(url)
                resolved_hint = target
                if target and not Path(expand_path_str(target)).is_absolute() and cwd:
                    resolved_hint = str((Path(cwd) / target).resolve())
                elif not target and cwd:
                    cand = Path(cwd) / name
                    if cand.is_dir():
                        resolved_hint = str(cand)
                hits.append(
                    {
                        "name": name,
                        "kind": kind,
                        "hint_path": resolved_hint,
                        "source_url": url,
                        "evidence": match.group(0).strip()[:160],
                    }
                )
            elif kind == "installer script":
                url = match.group(1).strip()
                name = repo_name_from_url(url).replace("install.ps1", "").replace("install.sh", "").strip("._-")
                if not name:
                    # Fallback to repo/domain segment
                    segs = [s for s in re.split(r"[/.]+", url) if s and s not in ("https:", "http:", "raw", "github", "githubusercontent", "com", "main", "master", "install", "ps1", "sh")]
                    name = segs[-1] if segs else "script-installer"
                hits.append(
                    {
                        "name": name,
                        "kind": kind,
                        "hint_path": "",
                        "source_url": url,
                        "evidence": match.group(0).strip()[:160],
                    }
                )
            elif kind == "download":
                target = match.group(1).strip()
                if not Path(expand_path_str(target)).is_absolute() and cwd:
                    target = str((Path(cwd) / target).resolve())
                name = re.sub(
                    r"\.(zip|tar\.gz|tgz|7z|exe|msi|dmg|AppImage)$",
                    "",
                    Path(target).name,
                    flags=re.IGNORECASE,
                )
                hits.append(
                    {
                        "name": name,
                        "kind": kind,
                        "hint_path": target,
                        "source_url": "",
                        "evidence": match.group(0).strip()[:160],
                    }
                )
            else:
                pkg = clean_pkg_name(match.group(1))
                if not pkg:
                    continue
                hits.append(
                    {
                        "name": pkg,
                        "kind": kind,
                        "hint_path": "",
                        "source_url": "",
                        "evidence": match.group(0).strip()[:160],
                    }
                )
    return hits


def scan_session_source(path: Path, max_bytes: int = 12 * 1024 * 1024) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    suffix = path.suffix.lower()

    if suffix == ".vscdb":
        # Zero-dep read-only SQLite probe for Cursor state.vscdb
        try:
            uri = f"file:{path.as_posix()}?mode=ro&immutable=1"
            with sqlite3.connect(uri, uri=True, timeout=2.0) as conn:
                cur = conn.execute(
                    "SELECT value FROM cursorDiskKV WHERE value LIKE '%install%' OR value LIKE '%git clone%' LIMIT 200"
                )
                for (val,) in cur:
                    if isinstance(val, bytes):
                        val = val.decode("utf-8", errors="ignore")
                    if isinstance(val, str):
                        with contextlib.suppress(json.JSONDecodeError):
                            obj = json.loads(val)
                            for cmd, cwd in extract_commands_from_jsonl_obj(obj, [""]):
                                hits.extend(parse_install_hits_from_cmd(cmd, cwd))
        except (sqlite3.Error, OSError):
            return []
        return hits

    if suffix == ".json":
        try:
            if path.stat().st_size > max_bytes:
                return []
            data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            cwd_state = [""]
            items = data if isinstance(data, list) else data.get("messages", [data])
            for obj in items:
                if isinstance(obj, dict):
                    for cmd, cwd in extract_commands_from_jsonl_obj(obj, cwd_state):
                        hits.extend(parse_install_hits_from_cmd(cmd, cwd))
        except (OSError, json.JSONDecodeError):
            return []
        return hits

    if suffix == ".jsonl":
        read_bytes = 0
        cwd_state = [""]
        try:
            with path.open("r", encoding="utf-8", errors="ignore") as handle:
                for line in handle:
                    read_bytes += len(line)
                    if read_bytes > max_bytes:
                        break
                    # Fast pre-filter: keep session_meta for cwd, otherwise require BOTH tool-call marker & install keyword
                    is_meta = "session_meta" in line
                    if not is_meta:
                        if (
                            "tool_calls" not in line
                            and "custom_tool_call" not in line
                            and "function_call" not in line
                            and "tool_use" not in line
                            and "toolCalls" not in line
                            and '"cmd"' not in line
                            and '"command"' not in line
                        ):
                            continue
                        low = line.lower()
                        if not any(
                            kw in low
                            for kw in (
                                "clone",
                                "install",
                                "invoke-webrequest",
                                "invoke-restmethod",
                                "irm ",
                                "curl ",
                                "wget ",
                            )
                        ):
                            continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    for cmd, cwd in extract_commands_from_jsonl_obj(obj, cwd_state):
                        hits.extend(parse_install_hits_from_cmd(cmd, cwd))
        except OSError:
            return []
        return hits

    # Plain .md/.txt custom session log fallback (only scan lines starting with shell commands)
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")[:max_bytes]
        hits.extend(parse_install_hits_from_cmd(text, ""))
    except OSError:
        return []
    return hits


def verify_local_presence(name: str, kind: str, hint_path: str) -> tuple[bool, str]:
    if hint_path:
        expanded = expand_path_str(hint_path)
        p = Path(expanded)
        if p.is_absolute() and p.exists():
            return True, str(p)
        dl_cand = Path.home() / "Downloads" / p.name
        if dl_cand.exists():
            return True, str(dl_cand)

    if kind == "git clone":
        for base in (Path.home() / "Downloads", Path.home() / "project", Path.home() / "projects"):
            cand = base / name
            if cand.is_dir():
                return True, str(cand)

    if kind == "download" and hint_path:
        p = Path(expand_path_str(hint_path))
        if p.exists():
            return True, str(p.resolve())
        stem = re.sub(r"\.(zip|tar\.gz|tgz|7z|exe|msi|dmg|AppImage)$", "", p.name, flags=re.IGNORECASE)
        dl = Path.home() / "Downloads"
        if (dl / p.name).exists():
            return True, str(dl / p.name)
        if stem and (dl / stem).is_dir():
            return True, str(dl / stem)

    cmd_name = name.split("/")[-1]
    found = shutil.which(cmd_name)
    if found and not is_sandbox_path(found):
        return True, found
    return False, hint_path or ""


def cmd_scan_sessions(args: argparse.Namespace) -> int:
    root: Path | None = None
    try:
        root = resolve_root(args.root)
    except ValueError:
        if args.root or args.export:
            print(T("未找到登记表根目录，请通过 --root 指定。", "Registry root not found; pass --root."), file=sys.stderr)
            return 1

    known_names: set[str] = set()
    known_paths: list[str] = []
    ignore: set[str] = set()
    if root:
        master = P(root, "master")
        if master.is_file():
            _, master_rows = read_csv_rows(master)
            for row in master_rows:
                k = normalize_key(row.get("名称", ""))
                if k:
                    known_names.add(k)
                for field in ("主入口路径", "安装或下载路径", "检查路径"):
                    val = row.get(field, "").strip()
                    if val and not val.startswith(("http://", "https://")):
                        exp = expand_path_str(val)
                        if Path(exp).is_absolute():
                            known_paths.append(normalize_path_cmp(exp))
        ignore_file = P(root, "ignore")
        if ignore_file.is_file():
            for line in ignore_file.read_text(encoding="utf-8-sig").splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    ignore.add(s.lower())

    agents = args.agent or ["all"]
    sources = discover_session_sources(agents, args.session_dir, args.days)

    aggregated: dict[str, dict[str, Any]] = {}
    for agent_name, sfile in sources:
        file_hits = scan_session_source(sfile)
        if not file_hits:
            continue
        try:
            mtime = datetime.fromtimestamp(sfile.stat().st_mtime).strftime("%Y-%m-%d")
        except OSError:
            mtime = ""
        for hit in file_hits:
            name = hit["name"].strip()
            key = normalize_key(name)
            if not key or name.lower() in ignore or key in known_names:
                continue
            verified, detected_path = verify_local_presence(name, hit["kind"], hit["hint_path"])
            if detected_path and is_covered_path(detected_path, known_paths):
                continue
            entry = aggregated.get(key)
            if entry is None:
                aggregated[key] = {
                    "name": name,
                    "kind": hit["kind"],
                    "verified": verified,
                    "detected_path": detected_path,
                    "source_url": hit["source_url"],
                    "evidence": hit["evidence"],
                    "agents": {agent_name},
                    "sessions": {str(sfile)},
                    "last_seen": mtime,
                }
            else:
                entry["agents"].add(agent_name)
                entry["sessions"].add(str(sfile))
                if verified and not entry["verified"]:
                    entry["verified"] = True
                    entry["detected_path"] = detected_path
                if hit["source_url"] and not entry["source_url"]:
                    entry["source_url"] = hit["source_url"]
                if mtime > str(entry["last_seen"]):
                    entry["last_seen"] = mtime

    results = []
    for item in aggregated.values():
        if args.verified_only and not item["verified"]:
            continue
        results.append(
            {
                "name": str(item["name"]),
                "kind": str(item["kind"]),
                "verified": bool(item["verified"]),
                "detected_path": str(item["detected_path"]),
                "source_url": str(item["source_url"]),
                "evidence": str(item["evidence"]),
                "agents": sorted(item["agents"]),
                "session_count": len(item["sessions"]),
                "last_seen": str(item["last_seen"]),
            }
        )

    results.sort(key=lambda x: (not x["verified"], -x["session_count"], x["name"].lower()))

    if args.json:
        print(json.dumps({"scanned_session_files": len(sources), "candidates": results}, ensure_ascii=False, indent=2))
    else:
        verified_items = [r for r in results if r["verified"]]
        unverified_items = [r for r in results if not r["verified"]]

        print(
            T(
                f"\n=== 已核验本机存在、且未登记（推荐与用户确认后登记）[{len(verified_items)} 项] ===",
                f"\n=== Verified on disk & unregistered (confirm with user before registering) [{len(verified_items)}] ===",
            )
        )
        if not verified_items:
            print(T("  没有发现。", "  None found."))
        else:
            for r in verified_items:
                ag = "/".join(r["agents"])
                print(
                    T(
                        f"  - {r['name']}  [{r['kind']}]  路径：{r['detected_path']}  "
                        f"(来源：{ag}，{r['session_count']} 个会话，最近 {r['last_seen']})",
                        f"  - {r['name']}  [{r['kind']}]  path: {r['detected_path']}  "
                        f"(via {ag}, {r['session_count']} sessions, last {r['last_seen']})",
                    )
                )

        if not args.verified_only:
            print(
                T(
                    f"\n=== 历史执行过安装命令、但未自动定位到本机路径 [{len(unverified_items)} 项] ===",
                    f"\n=== Install commands seen in sessions, path not auto-resolved [{len(unverified_items)}] ===",
                )
            )
            if not unverified_items:
                print(T("  没有发现。", "  None found."))
            else:
                for r in unverified_items:
                    ag = "/".join(r["agents"])
                    extra = f"  URL: {r['source_url']}" if r["source_url"] else ""
                    print(
                        T(
                            f"  - {r['name']}  [{r['kind']}]{extra}  (来源：{ag}，最近 {r['last_seen']})",
                            f"  - {r['name']}  [{r['kind']}]{extra}  (via {ag}, last {r['last_seen']})",
                        )
                    )

        print(
            T(
                f"\n=== 统计 ===\n  已扫描会话源：{len(sources)} 个；"
                f"结构化提取去重候选：{len(results)} 项（本机存在 {len(verified_items)} 项）",
                f"\n=== Summary ===\n  Session sources scanned: {len(sources)}; "
                f"deduplicated candidates: {len(results)} ({len(verified_items)} verified locally)",
            )
        )

    if args.export and root:
        target = P(root, "reports_dir") / f"{rel('sessions_report_prefix')}{stamp_sec()}.csv"
        export_rows = [
            {
                "名称": r["name"],
                "安装方式": r["kind"],
                "本机存在": TL("是", "yes") if r["verified"] else TL("否", "no"),
                "探测路径": r["detected_path"],
                "来源URL": r["source_url"],
                "来源Agent": "/".join(r["agents"]),
                "会话数": str(r["session_count"]),
                "最近日期": r["last_seen"],
                "命令片段": r["evidence"],
            }
            for r in results
        ]
        write_utf8_bom_csv(
            target,
            ["名称", "安装方式", "本机存在", "探测路径", "来源URL", "来源Agent", "会话数", "最近日期", "命令片段"],
            export_rows,
        )
        print(T(f"  已导出：{target}", f"  Exported: {target}"))
    return 0


# ---------------------------------------------------------------------------
# Engine 7: Multi-Client Sync Pre-Check & User-Confirmed Apply (100% Parity)
# ---------------------------------------------------------------------------


def client_matches(client_value: str, client_filter: str | None) -> bool:
    if not client_filter:
        return True
    low = client_value.lower()
    return client_filter.lower() in low or "通用" in client_value or "shared" in low or "all" in low


def normalize_rel_ignore(ignore_files: list[str] | None) -> set[str]:
    out: set[str] = set()
    for item in ignore_files or []:
        if item:
            out.add(item.replace("\\", "/").strip("/").lower())
    return out


def _path_included(rel_low: str, include_set: set[str]) -> bool:
    if not include_set:
        return True
    return rel_low in include_set or any(rel_low.startswith(inc + "/") for inc in include_set)


def collect_dir_hashes(
    directory: Path,
    ignore_files: list[str] | None = None,
    include_paths: list[str] | None = None,
) -> dict[str, str]:
    ignore_set = normalize_rel_ignore(ignore_files)
    include_set = normalize_rel_ignore(include_paths)
    result: dict[str, str] = {}
    if not directory.is_dir():
        return result
    for current, dirs, files in os.walk(directory):
        dirs[:] = [d for d in dirs if d not in DIR_SYNC_EXCLUDE_DIRS]
        for fname in files:
            if fname in DIR_SYNC_EXCLUDE_NAMES or Path(fname).suffix.lower() in DIR_SYNC_EXCLUDE_EXTS:
                continue
            full = Path(current) / fname
            rel = full.relative_to(directory).as_posix()
            rel_low = rel.lower()
            if not _path_included(rel_low, include_set) or rel_low in ignore_set:
                continue
            h = hashlib.sha256(full.read_bytes()).hexdigest()
            result[rel_low] = h
    return result


def compare_dir_sync(
    src_dir: Path,
    dst_dir: Path,
    ignore_files: list[str] | None = None,
    include_paths: list[str] | None = None,
) -> dict[str, Any]:
    expected_msg = T("与真源一致", "matches source")
    if not src_dir.is_dir():
        return {"status": "outdated", "current": T("真源原路径未找到（请先核查是否挪位置）", "Source path not found (check if moved)"), "expected": expected_msg, "missing": True}
    if not dst_dir.is_dir():
        return {"status": "outdated", "current": T("目标原路径未找到（请先核查是否挪位置）", "Target path not found (check if moved)"), "expected": expected_msg, "missing": True}

    src_map = collect_dir_hashes(src_dir, ignore_files, include_paths)
    dst_map = collect_dir_hashes(dst_dir, ignore_files, include_paths)
    missing = sum(1 for k in src_map if k not in dst_map)
    diff = sum(1 for k, v in src_map.items() if k in dst_map and dst_map[k] != v)
    extra = sum(1 for k in dst_map if k not in src_map)
    if missing == 0 and diff == 0 and extra == 0:
        return {"status": "ok", "current": T(f"哈希一致({len(src_map)}文件)", f"hash match ({len(src_map)} files)"), "expected": expected_msg, "missing": False}
    return {
        "status": "outdated",
        "current": T(
            f"与真源存在差异(缺{missing}/改{diff}/多{extra})",
            f"differs from source (missing {missing}/changed {diff}/extra {extra})",
        ),
        "expected": T(f"与真源一致({len(src_map)}文件)", f"matches source ({len(src_map)} files)"),
        "missing": False,
    }


def safe_mirror_dir(
    src_dir: Path,
    dst_dir: Path,
    ignore_files: list[str] | None = None,
    include_paths: list[str] | None = None,
) -> None:
    """Mirror src_dir -> dst_dir while strictly preserving ignore_files and honoring include_paths."""
    ignore_set = normalize_rel_ignore(ignore_files)
    include_set = normalize_rel_ignore(include_paths)
    dst_dir.mkdir(parents=True, exist_ok=True)
    src_rels: set[str] = set()

    for current, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d not in DIR_SYNC_EXCLUDE_DIRS]
        for fname in files:
            if fname in DIR_SYNC_EXCLUDE_NAMES or Path(fname).suffix.lower() in DIR_SYNC_EXCLUDE_EXTS:
                continue
            sfile = Path(current) / fname
            rel = sfile.relative_to(src_dir).as_posix()
            rel_low = rel.lower()
            if not _path_included(rel_low, include_set) or rel_low in ignore_set:
                continue
            src_rels.add(rel_low)
            dfile = dst_dir / rel
            dfile.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sfile, dfile)

    # Remove stale files in dst_dir that are no longer in src_dir (never touching ignore_files or outside include_paths)
    for current, dirs, files in os.walk(dst_dir, topdown=False):
        rel_dir = Path(current).relative_to(dst_dir)
        if any(part in DIR_SYNC_EXCLUDE_DIRS for part in rel_dir.parts):
            continue
        for fname in files:
            if fname in DIR_SYNC_EXCLUDE_NAMES or Path(fname).suffix.lower() in DIR_SYNC_EXCLUDE_EXTS:
                continue
            dfile = Path(current) / fname
            rel = dfile.relative_to(dst_dir).as_posix()
            rel_low = rel.lower()
            if not _path_included(rel_low, include_set) or rel_low in ignore_set:
                continue
            if rel_low not in src_rels:
                dfile.unlink(missing_ok=True)
        for d in dirs:
            if d in DIR_SYNC_EXCLUDE_DIRS:
                continue
            ddir = Path(current) / d
            with contextlib.suppress(OSError):
                if not any(ddir.iterdir()):
                    ddir.rmdir()


def check_sync_target(item: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    ttype = str(target.get("type", ""))
    raw_path = str(target.get("path", ""))
    expected = str(target.get("expected", ""))
    expanded = expand_path_str(raw_path) if raw_path else ""
    path_obj = Path(expanded) if expanded else None

    if ttype == "manual_ui":
        ver = str(target.get("verified_version", "")) or T("未核对", "unverified")
        if expected and ver == expected:
            return {"status": "ok", "current": T(f"已人工确认({ver})", f"UI verified ({ver})"), "expected": expected, "missing": False}
        return {"status": "manual", "current": T(f"上次记录={ver}(需在UI确认)", f"last recorded={ver} (verify in UI)"), "expected": expected, "missing": False}

    if ttype == "regex_optional":
        if not path_obj or not path_obj.is_file():
            return {"status": "skipped", "current": T("未配置(文件不存在)", "not configured (file missing)"), "expected": expected, "missing": False}
        txt = path_obj.read_text(encoding="utf-8-sig", errors="ignore")
        m = re.search(target["pattern"], txt)
        if not m:
            return {"status": "skipped", "current": T("未引用此项", "not referenced"), "expected": expected, "missing": False}
        cur = m.group(1)
        return {"status": "ok" if cur == expected else "outdated", "current": cur, "expected": expected, "missing": False}

    if ttype == "dir_sync_hash":
        src_raw = str(target.get("source_path") or item.get("source_path") or "")
        if not src_raw:
            return {"status": "outdated", "current": T("未配置 source_path", "missing source_path"), "expected": T("与真源一致", "matches source"), "missing": True}
        return compare_dir_sync(
            Path(expand_path_str(src_raw)),
            Path(expanded),
            target.get("ignore_files"),
            target.get("include_paths"),
        )

    if ttype == "file_exists":
        exists = bool(path_obj and path_obj.exists())
        return {
            "status": "ok" if exists else "outdated",
            "current": T("存在", "Exists") if exists else T("原路径未找到（请先核查是否挪位置）", "Path not found (check if moved)"),
            "expected": T("存在", "Exists"),
            "missing": not exists,
        }

    if not path_obj or not path_obj.exists():
        return {"status": "outdated", "current": T("原路径未找到（请先核查是否挪位置）", "Path not found (check if moved)"), "expected": expected, "missing": True}

    if ttype == "regex":
        txt = path_obj.read_text(encoding="utf-8-sig", errors="ignore")
        m = re.search(target["pattern"], txt)
        if not m:
            return {"status": "outdated", "current": T("未匹配到版本", "version pattern not matched"), "expected": expected, "missing": False}
        cur = m.group(1)
        return {"status": "ok" if cur == expected else "outdated", "current": cur, "expected": expected, "missing": False}

    if ttype == "json_field":
        try:
            obj = json.loads(path_obj.read_text(encoding="utf-8-sig"))
            val = obj
            for part in str(target["field"]).split("."):
                val = val[part]
            cur = str(val)
            return {"status": "ok" if cur == expected else "outdated", "current": cur, "expected": expected, "missing": False}
        except Exception:
            return {"status": "outdated", "current": T("JSON解析失败", "JSON parse failed"), "expected": expected, "missing": False}

    if ttype == "skill_frontmatter_version":
        head = "\n".join(path_obj.read_text(encoding="utf-8-sig", errors="ignore").splitlines()[:25])
        m = re.search(r'(?m)^\s*version:\s*["\']?([^\s"\']+)["\']?', head)
        cur = m.group(1) if m else T("未标明version", "version missing")
        ver_ok = cur == expected
        missing_sibs = [s for s in target.get("required_siblings", []) if not (path_obj.parent / s).exists()]
        if ver_ok and not missing_sibs:
            return {"status": "ok", "current": cur, "expected": expected, "missing": False}
        if missing_sibs:
            return {
                "status": "outdated",
                "current": T(f"{cur} (缺失关键文件: {', '.join(missing_sibs)})", f"{cur} (missing files: {', '.join(missing_sibs)})"),
                "expected": T(f"{expected} + 完整依赖文件", f"{expected} + required files"),
                "missing": False,
            }
        return {"status": "outdated", "current": cur, "expected": expected, "missing": False}

    if ttype == "git_head":
        if not (path_obj / ".git").exists():
            return {"status": "outdated", "current": T("原路径未找到Git目录（请先核查是否挪位置）", "Git directory not found (check if moved)"), "expected": expected, "missing": True}
        out = run_cmd_capture(["git", "-C", str(path_obj), "rev-parse", "--short", "HEAD"], timeout=5)
        cur = (out or "").strip() or T("git失败", "git failed")
        return {"status": "ok" if cur == expected else "outdated", "current": cur, "expected": expected, "missing": False}

    if ttype == "exe_version":
        args_list = str(target.get("args", "--version")).split()
        try:
            proc = subprocess.run([str(path_obj), *args_list], capture_output=True, text=True, timeout=6, check=False)
            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            m = re.search(target.get("pattern", r"([0-9]+\.[0-9]+\.[0-9]+)"), combined)
            cur = m.group(1) if m else combined[:60]
        except Exception:
            cur = T("执行失败", "exec failed")
        return {"status": "ok" if cur == expected else "outdated", "current": cur, "expected": expected, "missing": False}

    return {"status": "outdated", "current": T(f"未知检查类型({ttype})", f"unknown check type ({ttype})"), "expected": expected, "missing": False}


def path_size_kb(path: Path) -> float:
    if not path.exists():
        return 0.0
    if path.is_file():
        return round(path.stat().st_size / 1024.0, 2)
    return round(sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) / 1024.0, 2)


def load_backup_ledger(root: Path) -> list[dict[str, str]]:
    ledger = P(root, "ledger")
    if not ledger.is_file():
        return []
    _, rows = read_csv_rows(ledger)
    return rows


def cmd_sync(args: argparse.Namespace) -> int:
    root = resolve_root(args.root, require_master=False)
    manifest_path = P(root, "manifest")
    csv_path = P(root, "update_csv")
    if not manifest_path.is_file():
        print(T(f"未找到同步清单：{manifest_path}", f"Sync manifest not found: {manifest_path}"), file=sys.stderr)
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    items = manifest.get("items", [])

    if args.apply:
        if not args.target:
            print(T("[拒绝执行] --apply 必须显式指定 --target <清单ID>，且必须先由用户决定是否加 --backup。", "[Refused] --apply requires --target <item_id>, and user consent for --backup."), file=sys.stderr)
            return 1
        item = next((it for it in items if it.get("id") == args.target), None)
        if item is None:
            print(T(f"[错误] 未找到目标 ID：{args.target}", f"[Error] Target ID not found: {args.target}"), file=sys.stderr)
            return 1

        with registry_lock(root):
            max_keep = 3
            if args.backup:
                bak_base = P(root, "sync_backups") / safe_slug(item["id"])
                bak_run = bak_base / stamp_sec()
                ledger_rows = load_backup_ledger(root)
                idx = 0
                for t in item.get("targets", []):
                    if t.get("type") == "manual_ui" or not client_matches(t.get("client", ""), args.client):
                        continue
                    tpath = Path(expand_path_str(str(t.get("path", ""))))
                    if not tpath.exists():
                        continue
                    idx += 1
                    sub_dir = bak_run / f"{idx:02d}_{safe_slug(t.get('client', 'client'))}"
                    sub_dir.mkdir(parents=True, exist_ok=True)
                    dest = sub_dir / tpath.name
                    if tpath.is_dir():
                        shutil.copytree(tpath, dest)
                    else:
                        shutil.copy2(tpath, dest)
                    sz_kb = path_size_kb(dest)
                    print(T(f"  [已备份] {t.get('client')}: {tpath} -> {dest} ({sz_kb:.2f} KB)", f"  [Backed up] {t.get('client')}: {tpath} -> {dest} ({sz_kb:.2f} KB)"))
                    ledger_rows.append(
                        {
                            "备份日期": today_iso(),
                            "所属工具": f"{item['id']} {item['name']}",
                            "客户端": t.get("client", ""),
                            "备份路径": str(dest),
                            "原路径": str(tpath),
                            "大小KB": f"{sz_kb:.2f}",
                            "清理条件": TL(
                                f"同步后实测新版正常即可删除（同工具最多自动留 {max_keep} 份）",
                                f"Safe to delete after verifying the synced update (keeps up to {max_keep} per item)",
                            ),
                            "状态": TL("待实测后清理", "pending_verify"),
                            "备注": TL("toolreg.py sync --apply --backup 自动登记", "Recorded by toolreg.py sync --apply --backup"),
                        }
                    )
                if idx > 0:
                    existing_runs = sorted((p for p in bak_base.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
                    for old_dir in existing_runs[max_keep:]:
                        old_prefix = normalize_path_cmp(str(old_dir))
                        shutil.rmtree(old_dir, ignore_errors=True)
                        print(T(f"  [自动轮转] 超出单工具上限({max_keep} 份)，已清理最旧备份：{old_dir}", f"  [Rotated] Exceeded max {max_keep} backups per item; removed oldest: {old_dir}"))
                        for lr in ledger_rows:
                            if normalize_path_cmp(lr.get("备份路径", "")).startswith(old_prefix):
                                lr["状态"] = TL("已自动轮转清理", "auto_rotated")
                    write_utf8_bom_csv(P(root, "ledger"), LEDGER_FIELDS, ledger_rows)

            applied = 0
            manual_notes: list[str] = []
            for t in item.get("targets", []):
                if not client_matches(t.get("client", ""), args.client):
                    continue
                st = check_sync_target(item, t)
                if st["status"] in ("ok", "skipped"):
                    print(T(f"  [无需改动] {t.get('client')}: {st['current']}", f"  [Up to date] {t.get('client')}: {st['current']}"))
                    continue
                ttype = t.get("type", "")
                if ttype == "dir_sync_hash":
                    src_raw = str(t.get("source_path") or item.get("source_path") or "")
                    src_dir = Path(expand_path_str(src_raw))
                    dst_dir = Path(expand_path_str(str(t.get("path", ""))))
                    if not src_dir.is_dir():
                        print(T(f"  [失败] 真源原路径未找到：{src_dir}（请先核查是否挪位置）", f"  [Failed] Source path not found: {src_dir} (check if moved)"), file=sys.stderr)
                        continue
                    safe_mirror_dir(src_dir, dst_dir, t.get("ignore_files"), t.get("include_paths"))
                    print(T(f"  [已安全镜像同步] {src_dir} -> {dst_dir}", f"  [Mirrored safely] {src_dir} -> {dst_dir}"))
                    applied += 1
                elif ttype in ("regex", "regex_optional") and t.get("replace_template"):
                    tpath = Path(expand_path_str(str(t.get("path", ""))))
                    if tpath.is_file():
                        orig = tpath.read_text(encoding="utf-8-sig")
                        new_txt = re.sub(t["pattern"], t["replace_template"], orig)
                        if new_txt != orig:
                            tpath.write_text(new_txt, encoding="utf-8")
                            print(T(f"  [已替换配置] {t.get('client')}: {tpath} -> {t['replace_template']}", f"  [Updated config] {t.get('client')}: {tpath} -> {t['replace_template']}"))
                            applied += 1
                else:
                    hint = t.get("manual_hint") or T(f"请按《{csv_path.name}》说明手动处理", f"Follow instructions in {csv_path.name}")
                    manual_notes.append(T(f"  [需按指引执行] {t.get('client')} ({t.get('path')}): {hint}", f"  [Manual step] {t.get('client')} ({t.get('path')}): {hint}"))

            for note in manual_notes:
                print(note)
            print(T(
                f"单点同步结束（自动更新 {applied} 项，待人工/命令处理 {len(manual_notes)} 项）。请重新运行 --check-only 复核。",
                f"Sync finished ({applied} auto-updated, {len(manual_notes)} manual). Re-run --check-only to verify.",
            ))
            return 0

    # Read-only pre-check mode (default)
    csv_warning = ""
    if csv_path.is_file():
        _, csv_rows = read_csv_rows(csv_path)
        latest_date = max((r.get("更新日期", "") for r in csv_rows), default="")
        expected_rows = manifest.get("last_csv_rows")
        manifest_date = str(manifest.get("updated_at", ""))
        if (latest_date and manifest_date and latest_date > manifest_date) or (
            expected_rows is not None and len(csv_rows) != int(expected_rows)
        ):
            csv_warning = T(
                f"《{csv_path.name}》最新日期={latest_date}（共{len(csv_rows)}条），"
                f"而《{manifest_path.name}》停留在 {manifest_date}（记录{expected_rows}条），清单可能已滞后！",
                f"{csv_path.name} latest date={latest_date} ({len(csv_rows)} rows), "
                f"but {manifest_path.name} is at {manifest_date} ({expected_rows} rows) — manifest may be stale!",
            )

    ok_count = 0
    skipped_count = 0
    outdated: list[dict[str, Any]] = []
    manual: list[dict[str, Any]] = []

    for item in items:
        advice = (
            T(f"建议备份：{item.get('backup_reason', '')}", f"Backup recommended: {item.get('backup_reason', '')}")
            if item.get("backup_recommended")
            else T(f"可不额外备份：{item.get('backup_reason', '')}", f"Backup optional: {item.get('backup_reason', '')}")
        )
        for t in item.get("targets", []):
            if not client_matches(t.get("client", ""), args.client):
                continue
            st = check_sync_target(item, t)
            if st["status"] == "ok":
                ok_count += 1
            elif st["status"] == "skipped":
                skipped_count += 1
            elif st["status"] == "manual":
                manual.append(
                    {
                        "id": item["id"],
                        "name": item["name"],
                        "client": t.get("client", ""),
                        "path": t.get("path", ""),
                        "current": st["current"],
                        "latest": st["expected"],
                        "summary": item.get("update_summary", ""),
                        "backup_advice": advice,
                        "hint": t.get("manual_hint", ""),
                    }
                )
            else:
                outdated.append(
                    {
                        "id": item["id"],
                        "name": item["name"],
                        "client": t.get("client", ""),
                        "path": t.get("path", ""),
                        "current": st["current"],
                        "latest": st["expected"],
                        "summary": item.get("update_summary", ""),
                        "backup_advice": advice,
                        "hint": t.get("manual_hint", ""),
                        "missing_path": bool(st.get("missing")),
                    }
                )

    pending_backups: list[dict[str, Any]] = []
    moved_backups: list[dict[str, Any]] = []
    for b in load_backup_ledger(root):
        if b.get("状态", "").strip().lower() not in PENDING_BACKUP_STATUSES:
            continue
        if not client_matches(b.get("客户端", ""), args.client):
            continue
        bp = Path(expand_path_str(b.get("备份路径", "")))
        if bp.exists():
            pending_backups.append(
                {
                    "date": b.get("备份日期", ""),
                    "tool": b.get("所属工具", ""),
                    "client": b.get("客户端", ""),
                    "path": str(bp),
                    "size_kb": path_size_kb(bp),
                    "rule": b.get("清理条件", ""),
                }
            )
        else:
            moved_backups.append({"date": b.get("备份日期", ""), "tool": b.get("所属工具", ""), "path": str(bp)})

    if args.json:
        print(
            json.dumps(
                {
                    "csv_warning": csv_warning,
                    "ok_count": ok_count,
                    "skipped_count": skipped_count,
                    "outdated": outdated,
                    "manual": manual,
                    "pending_backups": pending_backups,
                    "moved_backups": moved_backups,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        if csv_warning:
            print(T(f"[清单滞后警告] {csv_warning}", f"[Manifest stale warning] {csv_warning}"))
        summary = T(
            f"核对统计：一致 {ok_count} 处 | 跳过(未配置) {skipped_count} 处 | "
            f"落后 {len(outdated)} 处 | 需UI人工核对 {len(manual)} 处 | 台账待清理备份 {len(pending_backups)} 份",
            f"Summary: {ok_count} in sync | {skipped_count} skipped | "
            f"{len(outdated)} outdated | {len(manual)} UI-manual | {len(pending_backups)} pending backups",
        )
        actionable = bool(outdated or manual or pending_backups or moved_backups)
        if not actionable and not csv_warning:
            print(T(f"[预检通过] {summary}，全部与《通用更新登记》一致，无需更新。", f"[Sync check OK] {summary}; all targets match the manifest."))
            return 0
        if not actionable:
            print(T(f"[本端版本一致，但总表可能有未同步记录] {summary}（只读检查，未修改或备份任何文件）。", f"[Local targets OK, manifest may lag log] {summary} (read-only)."))
        else:
            header_tag = (
                T("[版本预检通过，另有备份台账提醒]", "[Versions OK, backup ledger notice]")
                if (not outdated and not manual and not csv_warning)
                else T("[预检发现待关注项]", "[Sync pre-check found items needing attention]")
            )
            print(T(f"{header_tag} {summary}（只读检查，未修改或备份任何文件）：", f"{header_tag} {summary} (read-only; nothing modified or backed up):"))

        if outdated:
            print(T(f"\n=== 一、本机文件/版本落后项（{len(outdated)} 处） ===", f"\n=== 1. Outdated local targets ({len(outdated)}) ==="))
            for o in outdated:
                print(T(f"  - [{o['id']}] {o['name']} | 客户端: {o['client']}", f"  - [{o['id']}] {o['name']} | Client: {o['client']}"))
                print(T(f"    路径: {o['path']}", f"    Path: {o['path']}"))
                print(T(f"    版本: 当前={o['current']} -> 最新={o['latest']}", f"    Version: current={o['current']} -> expected={o['latest']}"))
                print(T(f"    更新内容: {o['summary']}", f"    Summary: {o['summary']}"))
                print(T(f"    备份建议: {o['backup_advice']}", f"    Backup advice: {o['backup_advice']}"))
                if o["hint"]:
                    print(T(f"    操作说明: {o['hint']}", f"    Hint: {o['hint']}"))
                if o["missing_path"]:
                    print(T("    路径提示: 原路径未找到不等于工具失效停用，也可能是文件挪了位置或升级换了子目录，请先本机排查。", "    Note: A missing path does not mean retired — check locally if it moved or upgraded folders."))

        if manual:
            print(T(f"\n=== 二、GUI连接器需人工核对项（{len(manual)} 处） ===", f"\n=== 2. GUI connectors requiring manual check ({len(manual)}) ==="))
            for m in manual:
                print(T(f"  - [{m['id']}] {m['name']} | 客户端: {m['client']}", f"  - [{m['id']}] {m['name']} | Client: {m['client']}"))
                print(T(f"    位置: {m['path']}", f"    Location: {m['path']}"))
                print(T(f"    状态: {m['current']} -> 最新={m['latest']}", f"    Status: {m['current']} -> expected={m['latest']}"))
                print(T(f"    更新内容: {m['summary']}", f"    Summary: {m['summary']}"))
                print(T(f"    备份建议: {m['backup_advice']}", f"    Backup advice: {m['backup_advice']}"))
                if m["hint"]:
                    print(T(f"    操作说明: {m['hint']}", f"    Hint: {m['hint']}"))

        if pending_backups or moved_backups:
            total_kb = sum(pb["size_kb"] for pb in pending_backups)
            print(
                T(
                    f"\n=== 三、备份台账提醒（{rel('ledger')} | 留存 {len(pending_backups)} 份，合计 {total_kb:.2f} KB） ===",
                    f"\n=== 3. Backup ledger notice ({rel('ledger')} | {len(pending_backups)} kept, {total_kb:.2f} KB) ===",
                )
            )
            for pb in pending_backups:
                print(f"  - [{pb['date']}] {pb['tool']} ({pb['size_kb']:.2f} KB) -> {pb['path']}")
                print(T(f"    清理条件: {pb['rule']}", f"    Cleanup rule: {pb['rule']}"))
            for mb in moved_backups:
                print(T(f"  - [原路径未找到] [{mb['date']}] {mb['tool']} -> {mb['path']}", f"  - [Backup path missing] [{mb['date']}] {mb['tool']} -> {mb['path']}"))
                print(T("    提示: 原路径未找到不等于已删除/失效，也可能是文件挪了位置；请核实后再更新《备份台账》状态。", "    Note: Missing backup path may mean it moved; verify before updating the backup ledger."))

        if actionable:
            print(T("请先向用户汇报以上更新内容、备份建议与待清理备份提醒，由用户决定是否备份、是否更新或清理后再执行。", "Report this summary and backup advice to the user and wait for explicit approval before applying or cleaning up."))

    if args.fail_on_outdated and (outdated or csv_warning):
        return 2
    return 0


# ---------------------------------------------------------------------------
# Engine 8: Init & Upgrade
# ---------------------------------------------------------------------------


def build_start_here_md(sync_enabled: bool, portable_dir: str) -> str:
    if LAYOUT == "en":
        sync_row = (
            f"| **[{rel('sync_dir')}]({rel('sync_dir')}/)** | **Pre-flight**: Shared Skills, MCP servers, plugins, CLIs, and configs used by 2+ agents/clients — run the read-only sync check before calling |\n"
            if sync_enabled
            else ""
        )
        sync_step = (
            f"1. When a task touches tools shared across multiple agents/clients, run the 1-second read-only check first: `python {rel('maint_dir')}/toolreg.py sync --check-only`. If anything is outdated or needs UI confirmation, **never back up or overwrite silently** — summarize for the user and wait for approval.\n"
            if sync_enabled
            else ""
        )
        offset = 1 if sync_enabled else 0
        portable_note = (
            f"\n## Default Portable Tools Directory (Optional)\n\nPlace newly downloaded standalone/portable tools flat in `{portable_dir}` (avoid nested category folders). Keep system apps and package-manager tools in their official locations and register them in place.\n"
            if portable_dir
            else ""
        )
        return f"""# Local Tool Registry

**Before downloading or installing a tool, run `toolreg.py query <keywords>` or open [{rel('index_stem')}.md]({rel('index_dir')}/{rel('index_stem')}.md).**

| Folder | When to open |
|---|---|
{sync_row}| **[{rel('index_dir')}]({rel('index_dir')}/)** | Look up tools by task or category; holds the generated CSV/Markdown indexes and the unified engine `{rel('maint_dir')}/toolreg.py` |
| **[{rel('reports_dir')}]({rel('reports_dir')}/)** | Master CSV, versions, install paths, invocation notes, per-tool detail docs, and gotchas |
| **[{rel('hist_dir')}]({rel('hist_dir')}/)** | Automatic index/master backups, sync backups, and backup ledger |

## Agent Lookup Workflow

{sync_step}{1 + offset}. Run `toolreg.py query <keywords> --check-path --json` (~30ms weighted OR + CN/EN synonyms; auto-attaches a compact capability catalog on zero/weak hits). Use `toolreg.py catalog` to browse by category and `toolreg.py show <ID>` for full details.
{2 + offset}. Open the per-tool markdown file referenced by `detail` to verify flags, dependencies, and gotchas.
{3 + offset}. Verify local paths and reuse. **A missing registered path does not mean the tool was deleted or retired — check locally first in case it moved or a client upgraded to a new folder.**
{4 + offset}. Only reuse `active` entries; `retired` / `superseded` entries stay as history.

Check before downloading; audit unregistered local tools with `toolreg.py audit`, mine past sessions with `toolreg.py scan-sessions --verified-only`, add entries with `toolreg.py register`, and edit/retire with `toolreg.py update`.
{portable_note}
## Relocating the Registry

You can move this entire registry folder anywhere at any time: `toolreg.py` resolves the root relative to itself, and `detail` paths are relative. Run `toolreg.py rebuild --check` after moving to verify.

Initialized: {today_iso()} (engine v{ENGINE_VERSION}).
"""

    sync_row = (
        "| **[00_通用更新登记](00_通用更新登记/)** | **前提项目**：多个 agent / 客户端共用的东西（插件、工具、协议、MCP、技能包、配置、约定等）有更新时先看这里；调用共用物前先跑只读预检 |\n"
        if sync_enabled
        else ""
    )
    sync_step = (
        "1. 涉及多个 agent / 客户端共用的东西时，先运行 1 秒只读预检：`python 01_工具索引/维护/toolreg.py sync --check-only`；发现落后项或需 UI 人工核对项时，**禁止擅自备份或覆盖**，必须先向用户汇报更新内容摘要与备份建议，由用户拍板后再执行。\n"
        if sync_enabled
        else ""
    )
    offset = 1 if sync_enabled else 0
    portable_note = (
        f"\n## 新下载便携工具默认目录（可选约定）\n\n新下载的独立绿色/便携工具可统一放至：`{portable_dir}`（扁平放置，不建复杂分类目录）；有固定安装路径的系统软件或包管理器工具保持官方路径不变，只登记不搬动。\n"
        if portable_dir
        else ""
    )
    return f"""# 工具登记表

**找工具，先运行 `toolreg.py query <关键词>` 或打开 [通用工具总索引](01_工具索引/通用工具总索引.md)。**

| 文件夹 | 什么时候打开 |
|---|---|
{sync_row}| **[01_工具索引](01_工具索引/)** | 找工具、按用途选工具；含便于 agent 筛选的 CSV 与统一引擎 `维护/toolreg.py` |
| **[02_登记明细](02_登记明细/)** | 查主表、版本、安装路径、调用方法、专项登记与避坑说明 |
| **[90_历史与维护](90_历史与维护/)** | 查自动备份、同步备份与备份台账 |

## 给 agent 的查询顺序

{sync_step}{1 + offset}. 优先运行 `toolreg.py query <关键词> --check-path --json` 毫秒级检索（支持加权 OR、中英同义词，未命中或低置信度时自动附带紧凑能力目录）；需按类浏览时用 `toolreg.py catalog`，查看完整详情用 `toolreg.py show <ID>`。
{2 + offset}. 依据 `详细说明` 字段打开专项登记，确认调用方式、依赖与限制。
{3 + offset}. 核对本机路径、环境与调用方式后复用。**原路径找不到文件/目录不一定是工具失效停用或已删除，也可能是文件挪了位置或客户端升级换了子目录，必须先本机排查确认，禁止直接断定停用。**
{4 + offset}. 只复用 `状态` 为「在用」的条目；「停用」「已替代」保留为历史依据，不作为当前工具推荐。

下载前先查重；盘点本机未登记工具运行 `toolreg.py audit`，挖掘历史会话运行 `toolreg.py scan-sessions --verified-only`，新增用 `toolreg.py register`，修订/停用用 `toolreg.py update`。
{portable_note}
## 位置与搬家

整个登记表文件夹可整体移动：`toolreg.py` 按自身位置反推根目录，`详细说明` 使用相对路径，会跟着走。搬运后运行 `toolreg.py rebuild --check` 验证即可。

初始化日期：{today_iso()}（引擎 v{ENGINE_VERSION}）。
"""


def build_maint_readme_md() -> str:
    if LAYOUT == "en":
        m = rel("maint_dir")
        return f"""# Registry Maintenance Guide (engine v{ENGINE_VERSION})

All routine maintenance runs through the single-file, zero-dependency Python 3.10+ engine `toolreg.py`:

- **Fast duplicate check (agent default)**: `python {m}/toolreg.py query <keywords...> [--check-path] [--no-fallback] [--json]`
- **Compact capability catalog**: `python {m}/toolreg.py catalog [--category <substr>] [--max-expand 200] [--full] [--json]`
- **Full tool details & live path check**: `python {m}/toolreg.py show <ID...> [--check-path] [--json]`
- **Register a tool**: `python {m}/toolreg.py register --path <path> --category <cat> --purpose <purpose> --entry <cmd> --notes <gotchas>` (supports `--dry-run`, `--force`, `--batch <json/csv>`)
- **Atomic update / retire**: `python {m}/toolreg.py update --id T0xx --set version=2.0` or `--retire "superseded: T0yy"`
- **Validate & rebuild indexes**: `python {m}/toolreg.py rebuild --check` / `rebuild` (`--allow-rename T0xx` for renames)
- **Audit unregistered tools & missing paths**: `python {m}/toolreg.py audit [--all-dirs] [--include-system-pm] [--export]`
- **Mine past Agent sessions**: `python {m}/toolreg.py scan-sessions [--verified-only] [--days 90]`
- **Multi-client sync pre-check**: `python {m}/toolreg.py sync --check-only`

Safeguards: atomic file lock, blocks ID deletions and silent renames, retains latest 5 index backup sets and 5 master backups, auto-rollback on error, no-op when unchanged.
"""
    return f"""# 登记表维护说明（引擎 v{ENGINE_VERSION}）

所有日常维护统一通过单文件零依赖引擎 `toolreg.py` 完成（纯 Python 3.10+ 标准库，跨平台）：

- **快速查重（推荐 Agent 默认用）**：`python 01_工具索引/维护/toolreg.py query <关键词...> [--check-path] [--no-fallback] [--json]`
- **紧凑能力目录（按类扫盲）**：`python 01_工具索引/维护/toolreg.py catalog [--category <子串>] [--max-expand 200] [--full] [--json]`
- **查看完整详情与实时路径**：`python 01_工具索引/维护/toolreg.py show <ID...> [--check-path] [--json]`
- **登记新工具**：`python 01_工具索引/维护/toolreg.py register --path <路径> --category <类别> --purpose <用途> --entry <调用命令> --notes <避坑注意>`（支持 `--dry-run`、`--force`、`--batch <json/csv>`）
- **原子修订 / 停用**：`python 01_工具索引/维护/toolreg.py update --id T0xx --set 登记版本=2.0` 或 `--retire "已替代：T0yy"`
- **预检与重建索引**：`python 01_工具索引/维护/toolreg.py rebuild --check` / `rebuild`（改名需加 `--allow-rename T0xx`）
- **盘点未登记与缺失路径**：`python 01_工具索引/维护/toolreg.py audit [--all-dirs] [--include-system-pm] [--export]`
- **检索 Agent 历史会话捞工具**：`python 01_工具索引/维护/toolreg.py scan-sessions [--verified-only] [--days 90]`
- **多端共用物只读预检**：`python 01_工具索引/维护/toolreg.py sync --check-only`

保护机制：原子写入锁、防删 ID、防静默改名、自动保留 5 组完整索引备份与 5 份主表备份、失败自动回滚、无变更不写入。
"""


def build_sync_readme_md() -> str:
    if LAYOUT == "en":
        return f"""# {rel('sync_dir')} (Shared Skills, MCP & Config Pre-Check)

Track any Skill, MCP server, plugin, CLI, or shared config used by **two or more AI agents/clients** here so updates stay aligned across tools.

1. **1-second read-only pre-check**: Run `python {rel('sync_dir')}/sync_check.py --check-only` (or `toolreg.py sync --check-only`) before invoking shared items.
2. **Never back up or overwrite silently**: When items are outdated, require UI verification, or have pending backups, report the summary and backup advice to the user and wait for explicit approval before `--apply --target <ID> [--backup]`.
3. **Missing path does not mean deleted**: First check whether the file moved or a client upgraded to a new subdirectory.
4. **Backup ledger**: `--apply --backup` stores snapshots under `{rel('sync_backups')}/<ID>/` (retains up to 3 per item with rotation synced to `{Path(rel('ledger')).name}`).
"""
    return """# 00_通用更新登记（前提项目 · 多端共用必读）

凡是被**两个及以上 Agent / 客户端共用**的 Skill、MCP、插件、CLI、协议或共享配置，一旦更新且其他端不同步就会出错或走弯路时，统一在这里登记。

1. **1 秒只读预检**：调用共用 Skill / MCP 前运行 `python 00_通用更新登记/sync_check.py --check-only`（或 `toolreg.py sync --check-only`）。
2. **禁止擅自备份或覆盖**：发现落后项、需 UI 人工核对项或待清理备份时，先向用户汇报更新内容摘要与备份建议，由用户拍板后再执行 `--apply --target <ID> [--backup]`。
3. **路径缺失不直接断定停用/已删**：先排查是否挪了位置或客户端升级换了子目录。
4. **备份台账**：经用户确认后执行 `--apply --backup` 时，备份统一存至 `90_历史与维护/同步备份/<ID>/`（同工具最多留 3 份，超限轮转并同步回写 `备份台账.csv`）。
"""


def build_sync_shim() -> str:
    parts = ", ".join(repr(p) for p in rel("maint_dir").split("/"))
    return f"""#!/usr/bin/env python3
\"\"\"Thin forwarding shim to {rel('maint_dir')}/toolreg.py sync.\"\"\"
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1].joinpath({parts})))
import toolreg

raise SystemExit(toolreg.main(["sync", *sys.argv[1:]]))
"""


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(expand_path_str(args.target)).resolve()
    layout = getattr(args, "lang", "zh") or "zh"
    activate_registry(root, layout)
    enable_sync = not args.no_sync
    portable_dir = args.portable_dir.strip()
    self_script = Path(__file__).resolve()

    maint_dir = P(root, "maint_dir")
    maint_dir.mkdir(parents=True, exist_ok=True)
    P(root, "detail_dir").mkdir(parents=True, exist_ok=True)
    P(root, "backups").mkdir(parents=True, exist_ok=True)

    dst_engine = maint_dir / "toolreg.py"
    if self_script != dst_engine.resolve():
        shutil.copy2(self_script, dst_engine)

    P(root, "start_here").write_text(build_start_here_md(enable_sync, portable_dir), encoding="utf-8")
    (maint_dir / "README.md").write_text(build_maint_readme_md(), encoding="utf-8")

    master = P(root, "master")
    if not master.exists():
        write_utf8_bom_csv(master, SOURCE_FIELDS, [])

    ignore_file = P(root, "ignore")
    if not ignore_file.exists():
        ignore_file.write_text(
            TL(
                "# 不需要登记的目录或包名称，一行一个；以 # 开头的行为注释。\n",
                "# Directory or package names to ignore during audit/scan-sessions (one per line; # for comments).\n",
            ),
            encoding="utf-8",
        )

    if enable_sync:
        sync_dir = P(root, "sync_dir")
        sync_dir.mkdir(parents=True, exist_ok=True)
        P(root, "sync_backups").mkdir(parents=True, exist_ok=True)
        (sync_dir / "sync_check.py").write_text(build_sync_shim(), encoding="utf-8")
        (sync_dir / "README.md").write_text(build_sync_readme_md(), encoding="utf-8")
        u_csv = P(root, "update_csv")
        if not u_csv.exists():
            write_utf8_bom_csv(u_csv, UPDATE_CSV_FIELDS, [])
        manifest_path = P(root, "manifest")
        if not manifest_path.exists():
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": 2,
                        "updated_at": today_iso(),
                        "last_csv_rows": 0,
                        "description": TL(
                            "共用 Skill 与 MCP 多端落点与版本比对清单。默认只读检查；发现落后时先向用户汇报并由用户决定是否备份、是否更新。",
                            "Shared Skill and MCP multi-client target manifest. Read-only pre-check by default; report outdated items and wait for user approval before backing up or applying updates.",
                        ),
                        "items": [],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        ledger = P(root, "ledger")
        if not ledger.exists():
            write_utf8_bom_csv(ledger, LEDGER_FIELDS, [])

    cfg_path = root / "registry.config.json"
    if not cfg_path.exists():
        cfg_path.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "engine_version": ENGINE_VERSION,
                    "lang": layout,
                    "created_at": today_iso(),
                    "sync_enabled": enable_sync,
                    "catalog_expand_limit": DEFAULT_CATALOG_EXPAND_LIMIT,
                    "default_portable_dir": portable_dir,
                    "extra_scan_roots": [],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    rebuild_registry(root, check_only=False, allow_empty=True)
    engine_path_str = str(dst_engine)
    print(T(f"\n初始化完成：{root}（引擎 v{ENGINE_VERSION}）", f"\nInitialized registry: {root} (engine v{ENGINE_VERSION}, layout={layout})"))
    print(
        T(
            f"  多端同步预检模块：{'已启用（00_通用更新登记/）' if enable_sync else '已跳过'}",
            f"  Multi-client sync pre-check: {'enabled (' + rel('sync_dir') + '/)' if enable_sync else 'skipped'}",
        )
    )
    if portable_dir:
        print(T(f"  便携工具默认目录：{portable_dir}", f"  Default portable directory: {portable_dir}"))
    print("\n============================================================")
    print(
        T(
            "[下一步必做 · 全局规则接入]（请 Agent 向用户明确说明后果并征得同意后再追加写入）",
            "[Mandatory Next Step · Connect Global Rules] (Explain consequences and ask user consent before appending)",
        )
    )
    print("============================================================")
    if LANG == "en":
        print("Tell the user explicitly (do not treat this as optional):")
        print("  1. Installing a Skill alone does NOT auto-trigger before every tool download/install;")
        print("  2. Without global rules, you must manually remind the AI every time and will almost certainly forget;")
        print("  3. Appending the compact rules below to your Agents' global rules enables automatic pre-install checks and post-install registration.")
        print("Show the snippet below and the target rules file (e.g. ~/.gemini/GEMINI.md, ~/.claude/CLAUDE.md, ~/.codex/AGENTS.md),")
        print("then APPEND only (never overwrite) after explicit user consent:")
        print("  --- Snippet to append ---")
        print(f'  1. Before downloading/installing a reusable tool, run: `python "{engine_path_str}" query <keywords> --check-path --json` (auto-attaches capability catalog on zero/weak hits; use `catalog` / `show <ID>` as needed) and reuse existing tools.')
        print(f'  2. After installing a reusable tool, run `python "{engine_path_str}" register --path <path> --category <cat> --purpose <purpose> --entry <cmd> --notes <gotchas>`; edit/retire via `update`.')
        print("  3. Never move existing tool directories; verify missing paths locally before retiring.")
        print(f'  4. Before calling shared Skills/MCPs, run `python "{engine_path_str}" sync --check-only`; never back up or overwrite without user confirmation.')
        print("  Full templates and client rule paths: `references/global-rules-snippet.md` inside the Skill.")
    else:
        print("必须明确告知用户（切勿轻描淡写为“可选”）：")
        print("  1. 仅安装 Skill 不会在每次下载/安装工具前自动触发；")
        print("  2. 若不接入全局规则，之后每次装工具前都需要你手动提醒 AI 查表，实际使用中几乎一定会忘记；")
        print("  3. 只有把精简规则追加到常用 Agent 的全局规则中，才能真正实现“下载前自动查重、装完自动登记”。")
        print("请向用户展示下方精简规则及目标全局规则文件（如 ~/.gemini/GEMINI.md、~/.claude/CLAUDE.md、~/.codex/AGENTS.md），")
        print("征得用户明确同意后再【仅追加、绝不覆盖】写入：")
        print("  --- 拟追加精简规则 ---")
        print(f'  1. 下载/安装可复用工具前先运行：`python "{engine_path_str}" query <关键词> --check-path --json`（未命中或低置信度时自动附带能力目录；按需用 `catalog` / `show <ID>`），能复用则直接复用。')
        print(f'  2. 新装可复用工具后运行 `python "{engine_path_str}" register --path <路径> --category <类别> --purpose <用途> --entry <调用入口> --notes <避坑注意>` 入表；修订/停用用 `update`。')
        print("  3. 严禁擅自移动已有工具目录；原路径缺失须先本机排查，禁止直接判停用。")
        print(f'  4. 调用多端共用 Skill/MCP 前先运行 `python "{engine_path_str}" sync --check-only`，未经用户确认严禁备份或覆盖。')
        print("  完整模板与各客户端路径见 Skill 内 `references/global-rules-snippet.md`。")
    return 0


def cmd_upgrade(args: argparse.Namespace) -> int:
    root = resolve_root(args.root)
    self_script = Path(__file__).resolve()
    maint_dir = P(root, "maint_dir")
    maint_dir.mkdir(parents=True, exist_ok=True)
    dst_engine = maint_dir / "toolreg.py"
    if self_script != dst_engine.resolve():
        shutil.copy2(self_script, dst_engine)

    sync_dir = P(root, "sync_dir")
    sync_enabled = sync_dir.is_dir()
    if sync_enabled:
        (sync_dir / "sync_check.py").write_text(build_sync_shim(), encoding="utf-8")

    cfg_path = root / "registry.config.json"
    cfg = load_config(root)
    old_ver = cfg.get("engine_version", "legacy")
    cfg.update(
        {
            "schema_version": 2,
            "engine_version": ENGINE_VERSION,
            "upgraded_at": today_iso(),
            "sync_enabled": sync_enabled,
        }
    )
    cfg.setdefault("lang", LAYOUT)
    cfg.setdefault("catalog_expand_limit", DEFAULT_CATALOG_EXPAND_LIMIT)
    cfg.setdefault("default_portable_dir", "")
    cfg.setdefault("extra_scan_roots", [])
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        T(
            f"已无损升级登记表引擎：{root}（{old_ver} -> {ENGINE_VERSION}；未改动任何用户数据文件）",
            f"Non-destructively upgraded registry engine: {root} ({old_ver} -> {ENGINE_VERSION}; user data untouched)",
        )
    )
    print(T("\n[全局规则提示]", "\n[Global Rules Note]"))
    if LANG == "en":
        print(f"  - If your Agents' global rules already call `toolreg query`, no rule edits are needed — v{ENGINE_VERSION} improvements are active immediately.")
        print("  - If global rules are not connected yet, explain that installing the Skill alone will not auto-trigger before downloads, show `references/global-rules-snippet.md`, and append only with user consent.")
    else:
        print(f"  - 若你的 Agent 全局规则已调用 `toolreg query`，无需修改现有全局规则——本次 v{ENGINE_VERSION} 的加权 OR 检索、中英同义词与自动回退能力目录已自动生效。")
        print("  - 若尚未接入全局规则，请务必告知用户“仅装 Skill 不会每次自动触发，不接入全局规则日常几乎一定会忘记提醒 AI 查重”，展示 `references/global-rules-snippet.md` 中的精简规则与目标文件路径，征得同意后仅追加写入（绝不覆盖）。")
    return 0


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="toolreg",
        description=T(
            f"agent-tool-registry 统一零依赖引擎 v{ENGINE_VERSION}",
            f"agent-tool-registry unified zero-dependency engine v{ENGINE_VERSION}",
        ),
    )
    parser.add_argument("--version", action="version", version=f"toolreg {ENGINE_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help=T("从零初始化一套完整的本地工具登记表（默认启用多端同步预检）", "Initialize a new local tool registry (sync pre-check enabled by default)"))
    p_init.add_argument("--target", required=True, help=T("新建登记表根目录路径", "Target directory for the new registry"))
    p_init.add_argument("--lang", choices=("zh", "en"), default="zh", help=T("登记表语言与目录/表头布局：zh（默认中文）或 en（英文）", "Registry layout & language: zh (default) or en (English directories & CSV headers)"))
    p_init.add_argument("--no-sync", action="store_true", help=T("跳过多端同步预检模块（默认启用）", "Skip multi-client sync pre-check scaffold (enabled by default)"))
    p_init.add_argument("--portable-dir", default="", help=T("可选：新下载独立便携工具的扁平默认目录", "Optional default flat directory for standalone portable tools"))
    p_init.set_defaults(func=cmd_init)

    # upgrade
    p_up = sub.add_parser("upgrade", help=T("将最新 toolreg.py 引擎无损安装/升级到既有登记表（不动用户数据）", "Non-destructively upgrade an existing registry engine without touching data"))
    p_up.add_argument("--root", help=T("既有登记表根目录", "Existing registry root directory"))
    p_up.set_defaults(func=cmd_upgrade)

    # query
    p_q = sub.add_parser("query", help=T("高召回毫秒级检索已登记工具（加权 OR + 同义词 + 自动回退能力目录），并探查本机 PATH", "High-recall lookup (+ CN/EN synonyms + auto-fallback catalog + live PATH probe)"))
    p_q.add_argument("terms", nargs="*", help=T("检索关键词（加权 OR，全词命中优先；留空按序展示）", "Search terms (weighted OR; omit to list)"))
    p_q.add_argument("--root", help=T("登记表根目录", "Registry root directory"))
    p_q.add_argument("--category", help=T("按类别过滤", "Filter by category"))
    p_q.add_argument("--all", action="store_true", help=T("包含停用与已替代条目（默认仅查在用）", "Include retired/superseded entries"))
    p_q.add_argument("--limit", type=int, default=10, help=T("最多返回条数（默认 10）", "Max hits to return (default: 10)"))
    p_q.add_argument("--check-path", action="store_true", help=T("实时检查命中条目的本地路径是否存在", "Live-check registered local paths"))
    p_q.add_argument("--no-fallback", action="store_true", help=T("关闭零命中/低置信度时的自动回退紧凑能力目录", "Disable auto-fallback capability catalog on zero/low-confidence hits"))
    p_q.add_argument("--max-expand", type=int, default=None, help=T("自动回退能力目录时的展开上限（覆盖配置与默认值 200）", "Max active entries before folding fallback catalog (default: 200)"))
    p_q.add_argument("--json", action="store_true", help=T("JSON 输出（含 fallback 字段，始终为合法 JSON）", "Output valid JSON"))
    p_q.set_defaults(func=cmd_query)

    # catalog
    p_cat = sub.add_parser("catalog", help=T("输出按类别分组的紧凑能力目录（默认展开上限 200，超限自动折叠并内联 1-2 条小类）", "Print a compact category-grouped capability catalog"))
    p_cat.add_argument("--root", help=T("登记表根目录", "Registry root directory"))
    p_cat.add_argument("--category", action="append", default=[], help=T("按类别子串过滤（大小写不敏感，可重复传入）", "Case-insensitive category substring filter (repeatable)"))
    p_cat.add_argument("--max-expand", type=int, default=None, help=T("展开上限（优先级：CLI > registry.config.json > 默认 200）", "Expand limit (CLI > registry.config.json > default 200)"))
    p_cat.add_argument("--full", action="store_true", help=T("强制全展开，忽略展开上限", "Force full expansion"))
    p_cat.add_argument("--all", action="store_true", help=T("包含停用与已替代条目（默认仅在用）", "Include retired/superseded entries"))
    p_cat.add_argument("--json", action="store_true", help=T("JSON 输出", "Output JSON"))
    p_cat.set_defaults(func=cmd_catalog)

    # show
    p_show = sub.add_parser("show", help=T("按一个或多个工具 ID 查看完整详情与可选实时路径检查", "Inspect full metadata and live path check for one or more IDs"))
    p_show.add_argument("ids", nargs="+", help=T("工具编号（如 T003 T011，大小写不敏感）", "Tool IDs (e.g. T003 T011)"))
    p_show.add_argument("--root", help=T("登记表根目录", "Registry root directory"))
    p_show.add_argument("--check-path", action="store_true", help=T("实时检查本地路径是否存在", "Live-check local paths"))
    p_show.add_argument("--json", action="store_true", help=T("JSON 输出", "Output JSON"))
    p_show.set_defaults(func=cmd_show)

    # register
    p_reg = sub.add_parser("register", help=T("登记单个工具或 --batch 批量登记，自动探测版本、生成专项说明并重建索引", "Register one tool or --batch JSON/CSV with version probing and index rebuild"))
    p_reg.add_argument("--root", help=T("登记表根目录", "Registry root directory"))
    p_reg.add_argument("--path", help=T("工具路径、目录或 URL", "Tool file path, directory, or URL"))
    p_reg.add_argument("--batch", help=T("批量登记 JSON 或 CSV 文件路径", "Batch JSON or CSV file path"))
    p_reg.add_argument("--name", help=T("工具名称", "Tool display name"))
    p_reg.add_argument("--category", default=None, help=T("类别", "Category"))
    p_reg.add_argument("--purpose", default="", help=T("用途", "One-line purpose"))
    p_reg.add_argument("--version", default="", help=T("手动指定版本", "Explicit version override"))
    p_reg.add_argument("--entry", default="", help=T("调用入口", "Invocation command / entry point"))
    p_reg.add_argument("--keywords", default="", help=T("搜索关键词", "Search keywords"))
    p_reg.add_argument("--notes", default="", help=T("限制与注意", "Gotchas, version pins, or constraints"))
    p_reg.add_argument("--source", default=None, help=T("来源", "Install source"))
    p_reg.add_argument("--status", default=None, choices=("在用", "停用", "active", "retired"), help=T("状态", "Entry status"))
    p_reg.add_argument("--check-path", default="", help=T("另行指定检查路径", "Alternative path to verify"))
    p_reg.add_argument("--non-path-note", default="", help=T("非独立路径说明", "Note when entry has no standalone path"))
    p_reg.add_argument("--task", default="", help=T("任务导航分组", "Task group for Markdown quick navigation"))
    p_reg.add_argument("--nav-keywords", default="", help=T("任务导航关键词", "Navigation keywords"))
    p_reg.add_argument("--allow-missing", action="store_true", help=T("允许登记尚不存在的路径", "Allow registering a path that does not exist yet"))
    p_reg.add_argument("--force", action="store_true", help=T("强制新增（跳过重名/同路径拦截）", "Force add even if a similar name/path exists"))
    p_reg.add_argument("--dry-run", action="store_true", help=T("预演，不写文件", "Preview without writing files"))
    p_reg.set_defaults(func=cmd_register)

    # update
    p_upd = sub.add_parser("update", help=T("原子修改既有条目的字段或标记停用/替代，避免手改 CSV 损坏", "Atomically edit fields or retire/supersede an entry"))
    p_upd.add_argument("--root", help=T("登记表根目录", "Registry root directory"))
    p_upd.add_argument("--id", required=True, help=T("工具编号（如 T012）", "Tool ID (e.g. T012)"))
    p_upd.add_argument("--set", action="append", default=[], metavar=T("字段=值", "FIELD=VALUE"), help=T("设置指定字段值（支持中英文列名，可重复）", "Set field=value (accepts EN or ZH field names, repeatable)"))
    p_upd.add_argument("--retire", help=T("快捷停用/替代（如 停用 / retired 或 已替代：T088 / superseded: T088）", "Retire/supersede shortcut (e.g. retired or \"superseded: T088\")"))
    p_upd.add_argument("--allow-rename", action="store_true", help=T("当修改名称时显式允许该 ID 改名", "Explicitly allow renaming this ID"))
    p_upd.add_argument("--dry-run", action="store_true", help=T("预演，不写文件", "Preview without writing files"))
    p_upd.set_defaults(func=cmd_update)

    # rebuild
    p_rb = sub.add_parser("rebuild", help=T("预检并重建 CSV/Markdown 总索引", "Validate master CSV and rebuild CSV/Markdown indexes"))
    p_rb.add_argument("--root", help=T("登记表根目录", "Registry root directory"))
    p_rb.add_argument("--check", action="store_true", help=T("仅预检，不写文件", "Check only, do not write"))
    p_rb.add_argument("--allow-rename", action="append", default=[], metavar="ID", help=T("显式允许指定 ID 改名", "Allow renaming the given ID"))
    p_rb.add_argument("--allow-empty", action="store_true", help=T("允许空主表", "Allow an empty master CSV"))
    p_rb.set_defaults(
        func=lambda a: (
            rebuild_registry(
                resolve_root(a.root),
                check_only=a.check,
                allow_rename=a.allow_rename,
                allow_empty=a.allow_empty,
            ),
            0,
        )[1]
    )

    # audit
    p_aud = sub.add_parser("audit", help=T("并发只读盘点本机未登记工具、MCP 服务与缺失路径", "Concurrently discover unregistered tools, MCP configs, and missing paths"))
    p_aud.add_argument("--root", help=T("登记表根目录", "Registry root directory"))
    p_aud.add_argument("--scan-root", action="append", default=[], help=T("指定扫描目录（可重复）", "Directory to scan (repeatable)"))
    p_aud.add_argument("--depth", type=int, default=1, help=T("目录扫描深度（默认 1）", "Directory walk depth (default: 1)"))
    p_aud.add_argument("--all-dirs", action="store_true", help=T("同时展示未检测到工具特征的普通目录", "Include plain directories without tool markers"))
    p_aud.add_argument("--skip-packages", action="store_true", help=T("跳过包管理器扫描", "Skip package manager probes"))
    p_aud.add_argument("--include-system-pm", action="store_true", help=T("额外扫描 winget/brew", "Also probe winget/brew"))
    p_aud.add_argument("--export", action="store_true", help=T("导出盘点报告 CSV", "Export audit CSV"))
    p_aud.add_argument("--json", action="store_true", help=T("JSON 输出", "Output JSON"))
    p_aud.set_defaults(func=cmd_audit)

    # scan-sessions
    p_sc = sub.add_parser("scan-sessions", help=T("结构化只读检索 Agent 历史会话中的真实安装命令", "Mine real executed install commands from Agent session logs"))
    p_sc.add_argument("--root", help=T("登记表根目录（可选；提供时自动去重）", "Registry root (optional; deduplicates against master)"))
    p_sc.add_argument(
        "--agent",
        action="append",
        default=[],
        choices=("all", "antigravity", "claude", "codex", "gemini", "cursor", "openclaw", "custom"),
        help=T("检索哪些 Agent（默认 all；custom 仅扫 --session-dir）", "Agents to scan (default: all)"),
    )
    p_sc.add_argument("--session-dir", action="append", default=[], help=T("额外会话目录或文件", "Extra session directory or file"))
    p_sc.add_argument("--days", type=int, default=90, help=T("最近 N 天（0 表示全部，默认 90）", "Look back N days (0 for all, default: 90)"))
    p_sc.add_argument("--verified-only", action="store_true", help=T("仅展示已核验本机存在的候选", "Show only locally verified candidates"))
    p_sc.add_argument("--export", action="store_true", help=T("导出候选 CSV", "Export candidates CSV"))
    p_sc.add_argument("--json", action="store_true", help=T("JSON 输出", "Output JSON"))
    p_sc.set_defaults(func=cmd_scan_sessions)

    # sync
    p_sy = sub.add_parser("sync", help=T("共用 Skill/MCP 多端同步预检（默认严格只读）与用户确认后的单点同步", "Read-only multi-client Skill/MCP sync pre-check and opt-in single-target apply"))
    p_sy.add_argument("--root", help=T("登记表根目录", "Registry root directory"))
    p_sy.add_argument("--check-only", action="store_true", help=T("只读预检模式（默认行为）", "Read-only pre-check mode (default)"))
    p_sy.add_argument("--client", help=T("按客户端过滤（始终包含通用条目）", "Filter by client (always includes shared entries)"))
    p_sy.add_argument("--fail-on-outdated", action="store_true", help=T("存在落后项或清单滞后时返回退出码 2", "Exit 2 if outdated items or stale manifest detected"))
    p_sy.add_argument("--apply", action="store_true", help=T("经用户确认后执行单点同步（需配合 --target）", "Apply single-target sync after user confirmation (requires --target)"))
    p_sy.add_argument("--target", help=T("同步清单 item id", "Sync manifest item id"))
    p_sy.add_argument("--backup", action="store_true", help=T("执行 --apply 前先备份并登记到备份台账", "Back up targets to backup ledger before applying"))
    p_sy.add_argument("--json", action="store_true", help=T("JSON 输出（仅预检模式）", "Output JSON (check-only mode)"))
    p_sy.set_defaults(func=cmd_sync)

    return parser


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def main(argv: list[str] | None = None) -> int:
    global LANG
    _configure_stdio_utf8()
    LANG = _env_lang() or "zh"
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    _configure_stdio_utf8()
    try:
        raise SystemExit(main())
    except (OSError, ValueError, csv.Error, json.JSONDecodeError) as exc:
        print(T(f"执行失败：{exc}", f"Failed: {exc}"), file=sys.stderr)
        raise SystemExit(1)
