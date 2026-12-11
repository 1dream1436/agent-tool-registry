#!/usr/bin/env python3
"""Comprehensive 40-case adversarial & end-to-end test suite for toolreg.py.

Inherits all 15 safeguard tests from the original 验证索引生成器.py plus 25 tests
covering query (weighted OR, CN/EN synonyms, auto-fallback), compact catalog
(truncation, expand_limit precedence, folding with inline 1-2 item categories,
repeatable substring --category), show, atomic update, batch register, Windows PE
version detection, parallel audit with tool fingerprinting, structured multi-agent
session scanning, sync ignore_files safe mirroring, backup rotation ledger
consistency, init/upgrade onboarding notices, and whole-folder relocation.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parent
ENGINE_PATH = SCRIPTS_DIR / "toolreg.py"


def load_engine():
    spec = importlib.util.spec_from_file_location("toolreg_under_test", ENGINE_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_cli(script: Path, *args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


class ToolRegAdversarialTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="toolreg_adv_")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.reg = self.base / "Registry"
        self.tools = self.base / "Tools"
        self.tools.mkdir()

        # Init registry with default sync enabled
        res = run_cli(ENGINE_PATH, "init", "--target", str(self.reg), "--portable-dir", str(self.tools))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.script = self.reg / "01_工具索引" / "维护" / "toolreg.py"
        self.master = self.reg / "02_登记明细" / "工具登记主表.csv"
        self.outputs = [self.reg / "01_工具索引" / f"通用工具总索引.{ext}" for ext in ("csv", "md")]
        self.backups = self.reg / "90_历史与维护" / "历史备份"

        # Seed two realistic tools
        self.tool_a = self.tools / "alpha-cli"
        self.tool_a.mkdir()
        (self.tool_a / "package.json").write_text('{"name":"alpha-cli","version":"1.2.3"}', encoding="utf-8")

        self.tool_b = self.tools / "beta-tool"
        self.tool_b.mkdir()
        (self.tool_b / "pyproject.toml").write_text('[project]\nname="beta"\nversion="0.9.1"\n', encoding="utf-8")

        for path, cat, purp in (
            (self.tool_a, "开发工具", "Alpha 测试 CLI"),
            (self.tool_b, "数据处理", "Beta Python 工具"),
        ):
            r = run_cli(self.script, "register", "--path", str(path), "--category", cat, "--purpose", purp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @staticmethod
    def read_csv(path: Path) -> list[dict[str, str]]:
        with path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    @staticmethod
    def write_csv(path: Path, rows: list[dict[str, str]], fieldnames: list[str] | None = None) -> None:
        cols = fieldnames or list(rows[0].keys())
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)

    def expect_rebuild_rejected(self) -> subprocess.CompletedProcess[str]:
        before = [p.read_bytes() for p in self.outputs]
        res = run_cli(self.script, "rebuild")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(before, [p.read_bytes() for p in self.outputs])
        return res

    # ---- 1. Init & Upgrade ----

    def test_01_init_default_sync_and_nosync(self) -> None:
        self.assertTrue((self.reg / "00_通用更新登记" / "sync_check.py").is_file())
        self.assertTrue((self.reg / "90_历史与维护" / "备份台账.csv").is_file())
        nosync = self.base / "NoSync"
        r = run_cli(ENGINE_PATH, "init", "--target", str(nosync), "--no-sync")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((nosync / "00_通用更新登记").exists())

    def test_02_upgrade_non_destructive(self) -> None:
        before_master = self.master.read_bytes()
        r = run_cli(ENGINE_PATH, "upgrade", "--root", str(self.reg))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(before_master, self.master.read_bytes())
        cfg = json.loads((self.reg / "registry.config.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(cfg["engine_version"], load_engine().ENGINE_VERSION)

    # ---- 2. Register (Single, Duplicate, Force, Batch, Windows PE) ----

    def test_03_register_duplicate_block_and_force(self) -> None:
        r_dup = run_cli(self.script, "register", "--path", str(self.tool_a))
        self.assertEqual(r_dup.returncode, 2)
        r_force = run_cli(self.script, "register", "--path", str(self.tool_a), "--name", "alpha-alt", "--force")
        self.assertEqual(r_force.returncode, 0, r_force.stderr)
        self.assertIn("T003", r_force.stdout)

    def test_04_register_batch_single_rebuild(self) -> None:
        t3 = self.tools / "gamma-bin"
        t4 = self.tools / "delta-bin"
        t3.mkdir()
        t4.mkdir()
        batch_file = self.base / "batch.json"
        batch_file.write_text(
            json.dumps(
                [
                    {"path": str(t3), "category": "批处理", "purpose": "Gamma"},
                    {"path": str(t4), "category": "批处理", "purpose": "Delta"},
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        r = run_cli(self.script, "register", "--batch", str(batch_file))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("T003", r.stdout)
        self.assertIn("T004", r.stdout)
        self.assertEqual(len(self.read_csv(self.outputs[0])), 4)

    def test_05_windows_pe_version_detection(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows-only PE version check")
        mod = load_engine()
        ver = mod.detect_windows_pe_version(Path(sys.executable))
        self.assertRegex(ver, r"^\d+\.\d+\.\d+")

    # ---- 3. Fast Query ----

    def test_06_query_scoring_and_path_check(self) -> None:
        r = run_cli(self.script, "query", "alpha", "--check-path", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["matched"], 1)
        self.assertEqual(data["hits"][0]["id"], "T001")
        self.assertEqual(data["hits"][0]["path_check"], "存在")

    # ---- 4. Atomic Update / Retire / Rollback ----

    def test_07_update_atomic_retire_and_allow_rename(self) -> None:
        r = run_cli(self.script, "update", "--id", "T001", "--set", "登记版本=2.0.0", "--set", "限制与注意=需Node20+")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = self.read_csv(self.outputs[0])
        self.assertEqual(rows[0]["登记版本"], "2.0.0")

        r_ren = run_cli(self.script, "update", "--id", "T001", "--set", "名称=alpha-v2", "--allow-rename")
        self.assertEqual(r_ren.returncode, 0, r_ren.stderr)
        self.assertEqual(self.read_csv(self.outputs[0])[0]["名称"], "alpha-v2")

        r_ret = run_cli(self.script, "update", "--id", "T002", "--retire", "已替代：T001")
        self.assertEqual(r_ret.returncode, 0, r_ret.stderr)
        # Default query hides retired items
        q_active = json.loads(run_cli(self.script, "query", "beta", "--json").stdout)
        self.assertEqual(q_active["matched"], 0)
        q_all = json.loads(run_cli(self.script, "query", "beta", "--all", "--json").stdout)
        self.assertEqual(q_all["matched"], 1)

    def test_08_update_rejects_id_mutation_and_rolls_back(self) -> None:
        r_id = run_cli(self.script, "update", "--id", "T001", "--set", "ID=T999")
        self.assertEqual(r_id.returncode, 1)
        # Updating name without --allow-rename must fail AND roll back master CSV
        before = self.master.read_bytes()
        r_bad = run_cli(self.script, "update", "--id", "T001", "--set", "名称=illegal-silent-rename")
        self.assertEqual(r_bad.returncode, 1)
        self.assertEqual(before, self.master.read_bytes())

    # ---- 5. All 15 Inherited Safeguard Tests from 验证索引生成器.py ----

    def test_09_check_is_read_only(self) -> None:
        before = [p.read_bytes() for p in self.outputs]
        bak_before = sorted(p.name for p in self.backups.iterdir()) if self.backups.exists() else []
        r = run_cli(self.script, "rebuild", "--check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(before, [p.read_bytes() for p in self.outputs])
        bak_after = sorted(p.name for p in self.backups.iterdir()) if self.backups.exists() else []
        self.assertEqual(bak_before, bak_after)

    def test_10_fixed_ids_survive_source_sort(self) -> None:
        rows = self.read_csv(self.master)
        self.write_csv(self.master, list(reversed(rows)))
        r = run_cli(self.script, "rebuild")
        self.assertEqual(r.returncode, 0, r.stderr)
        actual = self.read_csv(self.outputs[0])
        self.assertEqual([x["ID"] for x in actual], ["T001", "T002"])

    def test_11_same_count_replacement_rejected(self) -> None:
        rows = self.read_csv(self.master)
        rows[0]["名称"] = "REPLACEMENT_TOOL"
        self.write_csv(self.master, rows)
        self.assertIn("名称发生变化", self.expect_rebuild_rejected().stderr)

    def test_12_explicit_rename(self) -> None:
        rows = self.read_csv(self.master)
        rows[0]["名称"] += "（改名测试）"
        self.write_csv(self.master, rows)
        r = run_cli(self.script, "rebuild", "--allow-rename", "T001")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_csv(self.outputs[0])[0]["名称"], rows[0]["名称"])

    def test_13_delete_rejected(self) -> None:
        rows = self.read_csv(self.master)
        self.write_csv(self.master, rows[:-1])
        self.assertIn("将丢失", self.expect_rebuild_rejected().stderr)

    def test_14_source_duplicate_rejected(self) -> None:
        rows = self.read_csv(self.master)
        self.write_csv(self.master, rows + [rows[0]])
        self.assertIn("ID 重复", self.expect_rebuild_rejected().stderr)

    def test_15_existing_duplicate_rejected(self) -> None:
        existing = self.read_csv(self.outputs[0])
        self.write_csv(self.outputs[0], existing + [existing[0]])
        self.assertIn("ID 重复", self.expect_rebuild_rejected().stderr)

    def test_16_missing_local_path_cannot_be_overridden_by_non_path_note(self) -> None:
        rows = self.read_csv(self.master)
        rows[0]["检查路径"] = str(self.base / "definitely_missing.bin")
        rows[0]["非路径说明"] = "存在；不可覆盖本地绝对路径检查"
        self.write_csv(self.master, rows)
        r = run_cli(self.script, "rebuild")
        self.assertEqual(r.returncode, 0, r.stderr)
        actual = self.read_csv(self.outputs[0])[0]
        self.assertTrue(actual["本次路径检查"].startswith("未找到"))
        self.assertIn("T001", self.outputs[1].read_text(encoding="utf-8").split("## 需要留意的路径")[1])

    def test_17_environment_variable_path_expansion(self) -> None:
        target = self.base / "env_exists.txt"
        target.write_text("ok", encoding="utf-8")
        rows = self.read_csv(self.master)
        rows[0]["检查路径"] = r"%TOOLREG_TEST_ENV%\env_exists.txt" if os.name == "nt" else "$TOOLREG_TEST_ENV/env_exists.txt"
        self.write_csv(self.master, rows)
        r = run_cli(self.script, "rebuild", env_extra={"TOOLREG_TEST_ENV": str(self.base)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_csv(self.outputs[0])[0]["本次路径检查"], "存在")

    def test_18_backup_retention_preserves_manual_and_orphan(self) -> None:
        # Clear auto backups then plant 7 synthetic dated pairs + 1 manual + 1 orphan
        for p in self.backups.glob("*_自动备份_*"):
            p.unlink()
        for day in range(10, 17):
            for ext in ("csv", "md"):
                (self.backups / f"通用工具总索引_自动备份_202610{day}_120000.{ext}").write_text("old", encoding="utf-8")
        manual = self.backups / "通用工具总索引_20261021_manual.csv"
        orphan = self.backups / "通用工具总索引_自动备份_20261001_120000.csv"
        manual.write_text("manual", encoding="utf-8")
        orphan.write_text("orphan", encoding="utf-8")

        rows = self.read_csv(self.master)
        rows[0]["限制与注意"] += "；触发备份轮转"
        self.write_csv(self.master, rows)
        r = run_cli(self.script, "rebuild")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(list(self.backups.glob("通用工具总索引_自动备份_*.md"))), 5)
        self.assertTrue(manual.exists())
        self.assertTrue(orphan.exists())
        self.assertFalse((self.backups / "通用工具总索引_自动备份_20261010_120000.csv").exists())

    def test_19_noop_does_not_back_up_again(self) -> None:
        self.assertEqual(run_cli(self.script, "rebuild").returncode, 0)
        before = sorted((p.name, p.read_bytes()) for p in self.backups.iterdir())
        r = run_cli(self.script, "rebuild")
        self.assertEqual(r.returncode, 0)
        self.assertIn("无变化", r.stdout)
        after = sorted((p.name, p.read_bytes()) for p in self.backups.iterdir())
        self.assertEqual(before, after)

    def test_20_missing_source_rejected(self) -> None:
        self.master.rename(self.master.with_suffix(".hidden"))
        self.expect_rebuild_rejected()

    def test_21_missing_and_escaping_detail_rejected(self) -> None:
        rows = self.read_csv(self.master)
        rows[0]["详细说明"] = "02_登记明细/nonexistent.md"
        self.write_csv(self.master, rows)
        self.assertIn("详细说明路径不存在", self.expect_rebuild_rejected().stderr)

        escape_file = self.base / "outside.md"
        escape_file.write_text("outside", encoding="utf-8")
        rows[0]["详细说明"] = "../outside.md"
        self.write_csv(self.master, rows)
        self.assertIn("超出登记表", self.expect_rebuild_rejected().stderr)

    def test_22_utf8_bom_and_remote_url_preserved(self) -> None:
        r = run_cli(self.script, "register", "--path", "https://example.com/tool", "--name", "remote-api", "--category", "远程")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.outputs[0].read_bytes().startswith(b"\xef\xbb\xbf"))
        rows = self.read_csv(self.outputs[0])
        remote = next(x for x in rows if x["名称"] == "remote-api")
        self.assertEqual(remote["本次路径检查"], "远程资源，本次未联网核验")

    def test_23_publish_failure_rolls_back_and_cleans_temps(self) -> None:
        mod = load_engine()
        real_replace = os.replace
        calls: list[Path] = []

        def flaky_replace(src, dst):
            calls.append(Path(dst))
            if len(calls) == 2:
                raise PermissionError("simulated file lock")
            return real_replace(src, dst)

        before = [p.read_bytes() for p in self.outputs]
        with patch.object(mod.os, "replace", side_effect=flaky_replace):
            with self.assertRaises(PermissionError):
                mod.backup_and_publish(self.outputs, self.backups, [b"new csv", b"new md"])
        self.assertEqual(before, [p.read_bytes() for p in self.outputs])
        self.assertEqual(list(self.outputs[0].parent.glob(".index_*")), [])

    # ---- 6. Audit Fingerprinting & Ignore ----

    def test_24_audit_fingerprinting_and_ignore_list(self) -> None:
        # High-confidence tool dir vs ordinary folder
        real_tool = self.tools / "gamma-repo"
        real_tool.mkdir()
        (real_tool / ".git").mkdir()
        plain_dir = self.tools / "random-photos"
        plain_dir.mkdir()
        ignored_tool = self.tools / "ignored-cli"
        ignored_tool.mkdir()
        (ignored_tool / "package.json").write_text("{}", encoding="utf-8")
        (self.reg / "02_登记明细" / "盘点忽略.txt").write_text("ignored-cli\n", encoding="utf-8")

        r = run_cli(self.script, "audit", "--scan-root", str(self.tools), "--skip-packages", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        names = [u["name"] for u in data["unregistered"]]
        self.assertIn("gamma-repo", names)
        self.assertNotIn("random-photos", names)
        self.assertNotIn("ignored-cli", names)
        self.assertGreaterEqual(data["low_confidence_dir_count"], 1)

    # ---- 7. Structured Multi-Agent Session Scanner (Anti-Noise!) ----

    def test_25_scan_sessions_ignores_prose_and_parses_all_agent_schemas(self) -> None:
        sess_dir = self.base / "Sessions"
        sess_dir.mkdir()
        repo_ag = self.base / "ag-cloned-tool"
        repo_ag.mkdir()
        repo_cx = self.base / "cx-cloned-tool"
        repo_cx.mkdir()

        # Mix real tool calls across Antigravity, Codex (custom_tool_call + session_meta cwd), Claude, Gemini
        # PLUS prose/read_file noise that MUST be completely ignored!
        lines = [
            # Noise 1: Assistant prose mentioning brew install & pip install
            json.dumps({"type": "PLANNER_RESPONSE", "thinking": "Maybe run brew install poppler or pip install fake-prose-pkg"}),
            # Noise 2: read_file output with line numbers
            json.dumps({"type": "TOOL_RESULT", "content": "17: git clone https://github.com/a/fake-readme-repo.git"}),
            # Real 1: Antigravity run_command
            json.dumps({
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "run_command", "args": {"CommandLine": f"\"git clone https://github.com/ex/ag-cloned-tool.git {repo_ag}\""}}
                ],
            }),
            # Real 2: Codex session_meta + custom_tool_call(exec) with relative clone resolved via cwd!
            json.dumps({"type": "session_meta", "payload": {"cwd": str(self.base)}}),
            json.dumps({
                "type": "response_item",
                "payload": {"type": "custom_tool_call", "name": "exec", "input": "git clone https://github.com/ex/cx-cloned-tool.git"},
            }),
            # Real 3: Claude Code Bash tool_use
            json.dumps({
                "message": {
                    "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "uv tool install claude-mined-cli"}}]
                }
            }),
            # Real 4: Gemini CLI toolCalls
            json.dumps({
                "toolCalls": [{"name": "run_shell_command", "args": {"command": "npm install -g @scope/gemini-cli-tool@latest"}}]
            }),
        ]
        (sess_dir / "mixed.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

        r = run_cli(self.script, "scan-sessions", "--agent", "custom", "--session-dir", str(sess_dir), "--days", "0", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        by_name = {c["name"]: c for c in json.loads(r.stdout)["candidates"]}

        # Prose & read_file noise MUST NOT appear
        self.assertNotIn("poppler", by_name)
        self.assertNotIn("fake-prose-pkg", by_name)
        self.assertNotIn("fake-readme-repo", by_name)

        # Real structured calls MUST appear with accurate verification
        self.assertIn("ag-cloned-tool", by_name)
        self.assertTrue(by_name["ag-cloned-tool"]["verified"])
        self.assertIn("cx-cloned-tool", by_name)
        self.assertTrue(by_name["cx-cloned-tool"]["verified"])
        self.assertIn("claude-mined-cli", by_name)
        self.assertIn("@scope/gemini-cli-tool", by_name)

    # ---- 8. Sync Parity Tests (ignore_files, regex_optional, backup rotation ledger) ----

    def test_26_sync_dir_hash_respects_ignore_files_and_safe_mirror(self) -> None:
        src = self.base / "src_skill"
        dst = self.base / "dst_skill"
        src.mkdir()
        dst.mkdir()
        (src / "SKILL.md").write_text("upstream skill", encoding="utf-8")
        (src / "helper.py").write_text("v1", encoding="utf-8")
        (dst / "SKILL.md").write_text("CUSTOM LOCAL SKILL MUST SURVIVE", encoding="utf-8")
        (dst / "helper.py").write_text("v1", encoding="utf-8")
        (dst / "__pycache__").mkdir()
        (dst / "__pycache__" / "helper.cpython-312.pyc").write_bytes(b"bytecode")

        manifest_path = self.reg / "00_通用更新登记" / "同步清单.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        manifest["items"].append({
            "id": "T_SKILL_MIRROR",
            "name": "Test Skill Mirror",
            "kind": "skill",
            "latest_version": "1.0",
            "update_summary": "sync helper.py",
            "backup_recommended": False,
            "backup_reason": "test",
            "targets": [{
                "client": "通用(.agents/skills)",
                "type": "dir_sync_hash",
                "source_path": str(src),
                "path": str(dst),
                "ignore_files": ["SKILL.md"],
            }],
        })
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        # 1. With custom SKILL.md & __pycache__ only, MUST report ok (0 outdated)!
        r1 = run_cli(self.script, "sync", "--check-only", "--json")
        self.assertEqual(r1.returncode, 0, r1.stderr)
        d1 = json.loads(r1.stdout)
        self.assertEqual(len(d1["outdated"]), 0, d1)
        self.assertEqual(d1["ok_count"], 1)

        # 2. Modify helper.py in src and plant stale file in dst -> outdated -> --apply safe mirror
        (src / "helper.py").write_text("v2", encoding="utf-8")
        (dst / "stale_removed.py").write_text("obsolete", encoding="utf-8")
        r2 = json.loads(run_cli(self.script, "sync", "--check-only", "--json").stdout)
        self.assertEqual(len(r2["outdated"]), 1)

        r_apply = run_cli(self.script, "sync", "--apply", "--target", "T_SKILL_MIRROR")
        self.assertEqual(r_apply.returncode, 0, r_apply.stderr)
        self.assertEqual((dst / "helper.py").read_text(encoding="utf-8"), "v2")
        self.assertEqual((dst / "SKILL.md").read_text(encoding="utf-8"), "CUSTOM LOCAL SKILL MUST SURVIVE")
        self.assertFalse((dst / "stale_removed.py").exists())

        r3 = json.loads(run_cli(self.script, "sync", "--check-only", "--json").stdout)
        self.assertEqual(len(r3["outdated"]), 0)

    def test_27_sync_regex_optional_missing_file_is_skipped(self) -> None:
        manifest_path = self.reg / "00_通用更新登记" / "同步清单.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        manifest["items"].append({
            "id": "T_OPT",
            "name": "Optional Client",
            "kind": "mcp",
            "latest_version": "2.0.0",
            "update_summary": "opt",
            "backup_recommended": False,
            "backup_reason": "none",
            "targets": [{
                "client": "UninstalledClient",
                "type": "regex_optional",
                "path": str(self.base / "never_installed_config.toml"),
                "pattern": r"pkg==([0-9.]+)",
                "expected": "2.0.0",
            }],
        })
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        d = json.loads(run_cli(self.script, "sync", "--check-only", "--json").stdout)
        self.assertEqual(d["skipped_count"], 1)
        self.assertEqual(len(d["outdated"]), 0)

    def test_28_sync_backup_rotation_updates_ledger_no_ghost_alarms(self) -> None:
        cfg = self.base / "mcp.json"
        manifest_path = self.reg / "00_通用更新登记" / "同步清单.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        manifest["items"].append({
            "id": "T_ROT",
            "name": "Rotation Test MCP",
            "kind": "mcp",
            "latest_version": "2.0.0",
            "update_summary": "v2",
            "backup_recommended": True,
            "backup_reason": "test",
            "targets": [{
                "client": "TestClient",
                "type": "regex_optional",
                "path": str(cfg),
                "pattern": r"demo-mcp==([0-9.]+)",
                "replace_template": "demo-mcp==2.0.0",
                "expected": "2.0.0",
            }],
        })
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        # Apply 4 times with --backup (distinct timestamps via pre-seeded older run dirs)
        bak_base = self.reg / "90_历史与维护" / "同步备份" / "T_ROT"
        for i in range(4):
            cfg.write_text('{"a":"demo-mcp==1.0.0","b":"demo-mcp==1.0.0"}', encoding="utf-8")
            # Ensure distinct second stamp by sleeping slightly if same second
            if i > 0:
                time.sleep(1.05)
            r = run_cli(self.script, "sync", "--apply", "--target", "T_ROT", "--backup")
            self.assertEqual(r.returncode, 0, r.stderr)
            # Both occurrences must be replaced (not just count=1)
            self.assertEqual(cfg.read_text(encoding="utf-8").count("demo-mcp==2.0.0"), 2)

        runs = [p for p in bak_base.iterdir() if p.is_dir()]
        self.assertEqual(len(runs), 3)

        # Ledger must have marked rotated run as 已自动轮转清理 -> 0 moved_backups ghost alarms!
        d = json.loads(run_cli(self.script, "sync", "--check-only", "--json").stdout)
        self.assertEqual(len(d["moved_backups"]), 0, d)
        self.assertEqual(len(d["pending_backups"]), 3, d)

    # ---- 9. Whole-Folder Relocation ----

    def test_29_whole_folder_relocation(self) -> None:
        moved = self.base / "RelocatedRegistry"
        shutil.move(str(self.reg), str(moved))
        moved_script = moved / "01_工具索引" / "维护" / "toolreg.py"
        r = run_cli(moved_script, "rebuild", "--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("字段变更 0 条", r.stdout)
        # Forwarding shim in 00_通用更新登记/sync_check.py must also still work after move
        r_shim = run_cli(moved / "00_通用更新登记" / "sync_check.py", "--check-only")
        self.assertEqual(r_shim.returncode, 0, r_shim.stdout + r_shim.stderr)

    # ---- 10. v2.1.0 Catalog, Show, High-Recall Query & Onboarding ----

    def _seed_batch_tools(self, items: list[dict[str, str]]) -> None:
        batch_file = self.base / f"batch_{time.time_ns()}.json"
        prepared = []
        for idx, it in enumerate(items):
            p = it.get("path")
            if not p:
                d = self.tools / f"tool_{time.time_ns()}_{idx}"
                d.mkdir(exist_ok=True)
                p = str(d)
            prepared.append({**it, "path": p})
        batch_file.write_text(json.dumps(prepared, ensure_ascii=False), encoding="utf-8")
        r = run_cli(self.script, "register", "--batch", str(batch_file))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_30_catalog_basic_truncation_and_json(self) -> None:
        long_cn = "用于本地音视频剪辑、转码、压制、提取音频、制作动图和滤镜链处理的全能命令行引擎；支持硬件加速。"
        long_en = "Fast Rust-based universal file synchronization and archive inspection utility for power users"
        self._seed_batch_tools(
            [
                {"name": "FFmpeg", "category": "音视频处理", "purpose": long_cn},
                {"name": "rust-sync", "category": "开发工具", "purpose": long_en},
                {"name": "bare-tool", "category": "杂项", "purpose": ""},
                {"name": "old-tool", "category": "杂项", "purpose": "已退役工具", "status": "停用"},
            ]
        )
        r_txt = run_cli(self.script, "catalog")
        self.assertEqual(r_txt.returncode, 0, r_txt.stderr)
        self.assertIn("[音视频处理]", r_txt.stdout)
        self.assertIn("FFmpeg(", r_txt.stdout)
        self.assertIn("bare-tool", r_txt.stdout)
        self.assertNotIn("bare-tool()", r_txt.stdout)
        self.assertNotIn("old-tool", r_txt.stdout)

        r_json = run_cli(self.script, "catalog", "--json")
        self.assertEqual(r_json.returncode, 0, r_json.stderr)
        data = json.loads(r_json.stdout)
        self.assertEqual(data["expand_limit"], 200)
        self.assertFalse(data["folded"])
        self.assertEqual(data["total_shown"], 5)
        mod = load_engine()
        for cat in data["categories"]:
            for it in cat["items"]:
                self.assertLessEqual(mod._visual_units(it["summary"]), 18.0, it)

        r_all = run_cli(self.script, "catalog", "--all", "--json")
        data_all = json.loads(r_all.stdout)
        self.assertEqual(data_all["total_shown"], 6)
        all_names = [it["name"] for c in data_all["categories"] for it in c["items"]]
        self.assertIn("old-tool", all_names)

    def test_31_catalog_expand_limit_priority_and_folding(self) -> None:
        # 4 tools in 大类 (will fold), 1 tool in 单例类 (must inline), 2 tools in 双例类 (must inline)
        self._seed_batch_tools(
            [
                {"name": "big-1", "category": "大型开发套件", "purpose": "开发组件一"},
                {"name": "big-2", "category": "大型开发套件", "purpose": "开发组件二"},
                {"name": "big-3", "category": "大型开发套件", "purpose": "开发组件三"},
                {"name": "big-4", "category": "大型开发套件", "purpose": "开发组件四"},
                {"name": "solo-gem", "category": "冷门单例", "purpose": "唯一工具"},
                {"name": "pair-a", "category": "双工具类", "purpose": "工具A"},
                {"name": "pair-b", "category": "双工具类", "purpose": "工具B"},
            ]
        )
        # 1. Config override triggers folding (total active = 9 > 5)
        cfg_path = self.reg / "registry.config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        cfg["catalog_expand_limit"] = 5
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        r_fold = run_cli(self.script, "catalog")
        self.assertEqual(r_fold.returncode, 0, r_fold.stderr)
        self.assertIn("已折叠", r_fold.stdout)
        # Large category folded (summary only, no individual big-1)
        self.assertIn("[大型开发套件] (4条)", r_fold.stdout)
        self.assertNotIn("big-1", r_fold.stdout)
        # Small 1-2 item categories MUST be printed inline with ID + name on summary line
        self.assertIn("solo-gem", r_fold.stdout)
        self.assertIn("pair-a", r_fold.stdout)
        self.assertIn("pair-b", r_fold.stdout)

        # JSON folding structure
        d_fold = json.loads(run_cli(self.script, "catalog", "--json").stdout)
        self.assertTrue(d_fold["folded"])
        self.assertEqual(d_fold["expand_limit"], 5)
        by_cat = {c["category"]: c for c in d_fold["categories"]}
        self.assertFalse(by_cat["大型开发套件"]["expanded"])
        self.assertEqual(by_cat["大型开发套件"]["items"], [])
        self.assertTrue(by_cat["冷门单例"]["expanded"])
        self.assertEqual(len(by_cat["冷门单例"]["items"]), 1)
        self.assertTrue(by_cat["双工具类"]["expanded"])
        self.assertEqual(len(by_cat["双工具类"]["items"]), 2)

        # 2. CLI --max-expand overrides config (5 -> 50 -> not folded)
        d_cli = json.loads(run_cli(self.script, "catalog", "--max-expand", "50", "--json").stdout)
        self.assertFalse(d_cli["folded"])
        self.assertEqual(d_cli["expand_limit"], 50)

        # 3. --full overrides folding
        d_full = json.loads(run_cli(self.script, "catalog", "--full", "--json").stdout)
        self.assertFalse(d_full["folded"])

        # 4. upgrade must preserve custom catalog_expand_limit=5
        r_up = run_cli(ENGINE_PATH, "upgrade", "--root", str(self.reg))
        self.assertEqual(r_up.returncode, 0, r_up.stderr)
        cfg_after = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        self.assertEqual(cfg_after["catalog_expand_limit"], 5)

    def test_32_catalog_repeatable_substring_category(self) -> None:
        self._seed_batch_tools(
            [
                {"name": "paper-mcp", "category": "MCP 服务与学术检索", "purpose": "论文检索 MCP"},
                {"name": "desktop-mcp", "category": "桌面自动化与mcp", "purpose": "桌面控制"},
                {"name": "vid-tool", "category": "音视频处理", "purpose": "视频剪辑"},
            ]
        )
        # Single substring --category mcp expands BOTH MCP categories even with --max-expand 1
        d_mcp = json.loads(run_cli(self.script, "catalog", "--category", "mcp", "--max-expand", "1", "--json").stdout)
        self.assertFalse(d_mcp["folded"])
        cats = [c["category"] for c in d_mcp["categories"]]
        self.assertEqual(len(cats), 2)
        self.assertIn("MCP 服务与学术检索", cats)
        self.assertIn("桌面自动化与mcp", cats)

        # Repeatable --category MCP --category 视频 expands both groups
        d_multi = json.loads(
            run_cli(self.script, "catalog", "--category", "MCP", "--category", "视频", "--json").stdout
        )
        cats_multi = [c["category"] for c in d_multi["categories"]]
        self.assertEqual(len(cats_multi), 3)
        self.assertIn("音视频处理", cats_multi)

    def test_33_show_single_multi_check_path_and_missing(self) -> None:
        # Case-insensitive multi-ID show with live path check
        r = run_cli(self.script, "show", "t001", "T002", "--check-path", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["found"], 2)
        self.assertEqual(data["not_found"], [])
        self.assertEqual([it["id"] for it in data["items"]], ["T001", "T002"])
        self.assertTrue(data["items"][0]["live_checked"])
        self.assertEqual(data["items"][0]["path_check"], "存在")
        self.assertIn("install_path", data["items"][0])

        # Text mode output
        r_txt = run_cli(self.script, "show", "T001", "--check-path")
        self.assertEqual(r_txt.returncode, 0, r_txt.stderr)
        self.assertIn("[T001] alpha-cli", r_txt.stdout)
        self.assertIn("实时检查：存在", r_txt.stdout)

        # Partial missing returns found item + not_found list (exit 0)
        r_part = run_cli(self.script, "show", "T001", "T999", "--json")
        self.assertEqual(r_part.returncode, 0, r_part.stderr)
        d_part = json.loads(r_part.stdout)
        self.assertEqual(d_part["found"], 1)
        self.assertEqual(d_part["not_found"], ["T999"])

        # All missing returns valid JSON and exit 1
        r_none = run_cli(self.script, "show", "T999", "--json")
        self.assertEqual(r_none.returncode, 1)
        d_none = json.loads(r_none.stdout)
        self.assertEqual(d_none["found"], 0)
        self.assertEqual(d_none["not_found"], ["T999"])

    def test_34_query_weighted_or_and_full_term_priority(self) -> None:
        self._seed_batch_tools(
            [
                {"name": "only-video", "category": "媒体", "purpose": "视频播放器", "keywords": "视频"},
                {"name": "only-sub", "category": "文本", "purpose": "字幕编辑器", "keywords": "字幕"},
                {"name": "video-sub-pro", "category": "媒体", "purpose": "视频字幕自动压制工具", "keywords": "视频 字幕"},
            ]
        )
        # Multi-term query: all-term match MUST rank #1, while partial OR matches also appear
        r = run_cli(self.script, "query", "视频", "字幕", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertGreaterEqual(data["matched"], 3)
        self.assertEqual(data["hits"][0]["name"], "video-sub-pro")
        self.assertFalse(data["fallback_triggered"])

        # Partial OR when second term exists nowhere still surfaces partial matches instead of 0
        r_or = run_cli(self.script, "query", "视频", "不存在关键词xyz", "--json")
        d_or = json.loads(r_or.stdout)
        self.assertGreaterEqual(d_or["matched"], 1)
        self.assertTrue(d_or["fallback_triggered"])
        self.assertEqual(d_or["fallback_reason"], "low_confidence")

    def test_35_query_cn_en_synonym_expansion(self) -> None:
        self._seed_batch_tools(
            [
                {"name": "FFmpeg", "category": "音视频处理", "purpose": "命令行视频转码引擎", "keywords": "ffmpeg video"},
                {"name": "Marker", "category": "文档工具", "purpose": "PDF 学术文档解析转 Markdown", "keywords": "pdf markdown"},
                {"name": "EdgeTTS", "category": "语音合成", "purpose": "高质量文本转语音引擎", "keywords": "tts audio"},
                {"name": "yt-dlp", "category": "网络工具", "purpose": "流媒体下载器", "keywords": "download"},
                {"name": "Blender", "category": "图形软件", "purpose": "开源三维建模与渲染套件", "keywords": "3d blender"},
                {"name": "NotesTrap", "category": "杂项", "purpose": "普通笔记软件", "notes": "不支持视频或动图处理"},
            ]
        )
        # CN -> EN / related capability synonyms
        for q, expected_name in (
            ("动图", "FFmpeg"),
            ("压制", "FFmpeg"),
            ("ocr", "Marker"),
            ("论文", "Marker"),
            ("配音", "EdgeTTS"),
            ("抓取", "yt-dlp"),
            ("threejs", "Blender"),
        ):
            r = run_cli(self.script, "query", q, "--json")
            self.assertEqual(r.returncode, 0, r.stderr)
            d = json.loads(r.stdout)
            hit_names = [h["name"] for h in d["hits"]]
            self.assertIn(expected_name, hit_names, f"query={q!r} hits={hit_names}")

        # Synonym matching MUST NOT match NotesTrap via notes field ("不支持视频或动图处理")
        d_gif = json.loads(run_cli(self.script, "query", "gif", "--json").stdout)
        self.assertNotIn("NotesTrap", [h["name"] for h in d_gif["hits"]])

        # Word-boundary guard: 'gifski' MUST NOT falsely trigger 'gif' synonym -> clean zero_hit + fallback!
        d_gifski = json.loads(run_cli(self.script, "query", "gifski", "--json").stdout)
        self.assertEqual(d_gifski["matched"], 0)
        self.assertTrue(d_gifski["fallback_triggered"])
        self.assertEqual(d_gifski["fallback_reason"], "zero_hit")
        cat_entries = [e for c in d_gifski["fallback_catalog"]["categories"] for e in c.get("entries", [])]
        self.assertTrue(any("FFmpeg" in e for e in cat_entries), cat_entries)

    def test_36_query_auto_fallback_zero_hit_text_and_json(self) -> None:
        # JSON mode: strict valid JSON with fallback_catalog
        r_json = run_cli(self.script, "query", "nonexistent_tool_xyz", "--check-path", "--json")
        self.assertEqual(r_json.returncode, 0, r_json.stderr)
        data = json.loads(r_json.stdout)
        self.assertEqual(data["matched"], 0)
        self.assertTrue(data["fallback_triggered"])
        self.assertEqual(data["fallback_reason"], "zero_hit")
        self.assertIsNotNone(data["fallback_catalog"])
        self.assertFalse(data["fallback_catalog"]["folded"])
        all_entries = [e for c in data["fallback_catalog"]["categories"] for e in c.get("entries", [])]
        self.assertTrue(any("alpha-cli" in e for e in all_entries))

        # Text mode appends compact catalog
        r_txt = run_cli(self.script, "query", "nonexistent_tool_xyz")
        self.assertEqual(r_txt.returncode, 0, r_txt.stderr)
        self.assertIn("自动回退：零命中", r_txt.stdout)
        self.assertIn("alpha-cli", r_txt.stdout)

        # --no-fallback suppresses fallback in both JSON and text modes
        d_nofb = json.loads(run_cli(self.script, "query", "nonexistent_tool_xyz", "--no-fallback", "--json").stdout)
        self.assertFalse(d_nofb["fallback_triggered"])
        self.assertEqual(d_nofb["fallback_reason"], "")
        self.assertIsNone(d_nofb["fallback_catalog"])

        # --max-expand on query controls fallback catalog folding
        self._seed_batch_tools(
            [
                {"name": "k1", "category": "大类", "purpose": "p1"},
                {"name": "k2", "category": "大类", "purpose": "p2"},
                {"name": "k3", "category": "大类", "purpose": "p3"},
            ]
        )
        d_lim = json.loads(
            run_cli(self.script, "query", "nonexistent_tool_xyz", "--max-expand", "2", "--json").stdout
        )
        self.assertTrue(d_lim["fallback_catalog"]["folded"])
        self.assertEqual(d_lim["fallback_catalog"]["expand_limit"], 2)

    def test_37_query_auto_fallback_low_confidence(self) -> None:
        # Plant a note-only keyword on T001
        r_upd = run_cli(self.script, "update", "--id", "T001", "--set", "限制与注意=仅兼容SpecialFlag99")
        self.assertEqual(r_upd.returncode, 0, r_upd.stderr)

        # 1. Single-term matching ONLY notes -> low_confidence fallback
        r_note = run_cli(self.script, "query", "SpecialFlag99", "--json")
        self.assertEqual(r_note.returncode, 0, r_note.stderr)
        d_note = json.loads(r_note.stdout)
        self.assertEqual(d_note["matched"], 1)
        self.assertTrue(d_note["fallback_triggered"])
        self.assertEqual(d_note["fallback_reason"], "low_confidence")
        self.assertIsNotNone(d_note["fallback_catalog"])

        # Text mode also appends compact catalog with low-confidence label
        r_note_txt = run_cli(self.script, "query", "SpecialFlag99")
        self.assertIn("自动回退：低置信度弱命中", r_note_txt.stdout)
        self.assertIn("beta-tool", r_note_txt.stdout)

        # 2. Strong single-term match on name -> NO fallback
        d_strong = json.loads(run_cli(self.script, "query", "alpha", "--json").stdout)
        self.assertEqual(d_strong["matched"], 1)
        self.assertFalse(d_strong["fallback_triggered"])
        self.assertEqual(d_strong["fallback_reason"], "")
        self.assertIsNone(d_strong["fallback_catalog"])

    def test_38_query_empty_terms_no_fallback_and_backward_compat(self) -> None:
        r = run_cli(self.script, "query", "--check-path", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        for key in ("total_indexed", "matched", "returned", "hits", "local_path_hits"):
            self.assertIn(key, data)
        self.assertFalse(data["fallback_triggered"])
        self.assertIsNone(data["fallback_catalog"])
        self.assertEqual(data["matched"], 2)

    def test_39_init_and_upgrade_global_rules_stdout_and_config(self) -> None:
        fresh = self.base / "FreshReg"
        r_init = run_cli(ENGINE_PATH, "init", "--target", str(fresh))
        self.assertEqual(r_init.returncode, 0, r_init.stderr)
        self.assertIn("[下一步必做 · 全局规则接入]", r_init.stdout)
        self.assertIn("仅安装 Skill 不会", r_init.stdout)
        self.assertIn("几乎一定会忘记", r_init.stdout)
        self.assertIn("仅追加、绝不覆盖", r_init.stdout)

        cfg = json.loads((fresh / "registry.config.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(cfg["catalog_expand_limit"], 200)
        self.assertEqual(cfg["engine_version"], load_engine().ENGINE_VERSION)
        self.assertEqual(cfg["lang"], "zh")

        # Remove catalog_expand_limit to simulate v2.0.0 config, then upgrade
        del cfg["catalog_expand_limit"]
        cfg["engine_version"] = "2.0.0"
        (fresh / "registry.config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        r_up = run_cli(ENGINE_PATH, "upgrade", "--root", str(fresh))
        self.assertEqual(r_up.returncode, 0, r_up.stderr)
        self.assertIn("无需修改现有全局规则", r_up.stdout)
        self.assertIn("仅装 Skill 不会每次自动触发", r_up.stdout)
        cfg_up = json.loads((fresh / "registry.config.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(cfg_up["catalog_expand_limit"], 200)
        self.assertEqual(cfg_up["engine_version"], load_engine().ENGINE_VERSION)

    def test_40_catalog_token_budget_100_tools(self) -> None:
        cats = [f"工具类别{i:02d}" for i in range(1, 13)]
        items = [
            {
                "name": f"tool-{i:03d}",
                "category": cats[i % len(cats)],
                "purpose": f"用于执行自动化任务第{i}号模块的文件转换、批处理、压缩优化与本地校验功能（含高级参数）",
            }
            for i in range(1, 99)  # + 2 seeded = 100 active tools
        ]
        self._seed_batch_tools(items)

        r = run_cli(self.script, "catalog")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("共 100 条在用", r.stdout)
        # Compact catalog for 100 verbose tools stays well under ~5,000 chars (~1,200-1,800 tokens)
        self.assertLess(len(r.stdout), 5500, f"catalog too verbose: {len(r.stdout)} chars")
        # Significantly smaller than raw CSV index
        raw_csv_len = len(self.outputs[0].read_text(encoding="utf-8-sig"))
        self.assertLess(len(r.stdout), raw_csv_len * 0.25)

    def test_41_english_layout_end_to_end_and_env_lang(self) -> None:
        en_reg = self.base / "EnRegistry"
        r_init = run_cli(ENGINE_PATH, "init", "--target", str(en_reg), "--lang", "en", "--portable-dir", str(self.tools))
        self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
        self.assertIn("[Mandatory Next Step · Connect Global Rules]", r_init.stdout)
        self.assertIn("Installing a Skill alone does NOT auto-trigger", r_init.stdout)

        en_script = en_reg / "01_index" / "maintenance" / "toolreg.py"
        en_master = en_reg / "02_registry" / "tools_master.csv"
        en_index_csv = en_reg / "01_index" / "tool_index.csv"
        en_index_md = en_reg / "01_index" / "tool_index.md"
        en_shim = en_reg / "00_sync" / "sync_check.py"
        for p in (en_script, en_master, en_index_csv, en_index_md, en_shim, en_reg / "00_START_HERE.md"):
            self.assertTrue(p.is_file(), f"missing English layout file: {p}")

        cfg = json.loads((en_reg / "registry.config.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(cfg["lang"], "en")

        # Register two tools (default status should be 'active')
        r_reg1 = run_cli(
            en_script,
            "register",
            "--path",
            str(self.tool_a),
            "--category",
            "Dev Tools",
            "--purpose",
            "Alpha CLI helper",
            "--entry",
            "alpha --help",
        )
        self.assertEqual(r_reg1.returncode, 0, r_reg1.stdout + r_reg1.stderr)
        self.assertIn("Registered T001", r_reg1.stdout)

        r_reg2 = run_cli(
            en_script,
            "register",
            "--path",
            str(self.tool_b),
            "--category",
            "Data",
            "--purpose",
            "Beta Python utility",
        )
        self.assertEqual(r_reg2.returncode, 0, r_reg2.stdout + r_reg2.stderr)

        # Verify English CSV headers and status values
        master_rows = self.read_csv(en_master)
        self.assertEqual(len(master_rows), 2)
        self.assertIn("name", master_rows[0])
        self.assertIn("status", master_rows[0])
        self.assertNotIn("名称", master_rows[0])
        self.assertEqual(master_rows[0]["status"], "active")

        md_text = en_index_md.read_text(encoding="utf-8")
        self.assertIn("# Tool Index", md_text)
        self.assertIn("## Paths to Review", md_text)

        # Query + zero-hit fallback + show + catalog in English
        r_q = run_cli(en_script, "query", "alpha", "--check-path")
        self.assertEqual(r_q.returncode, 0, r_q.stderr)
        self.assertIn("Matched 1", r_q.stdout)
        self.assertIn("[Exists]", r_q.stdout)

        r_zf = run_cli(en_script, "query", "nonexistent_en_xyz")
        self.assertEqual(r_zf.returncode, 0, r_zf.stderr)
        self.assertIn("[Auto-fallback: zero hits]", r_zf.stdout)
        self.assertIn("Auto-attached compact capability catalog", r_zf.stdout)

        r_cat = run_cli(en_script, "catalog")
        self.assertEqual(r_cat.returncode, 0, r_cat.stderr)
        self.assertIn("Tool capability catalog", r_cat.stdout)

        r_show = run_cli(en_script, "show", "T001", "--check-path")
        self.assertEqual(r_show.returncode, 0, r_show.stderr)
        self.assertIn("Live check: Exists", r_show.stdout)

        # Update using English field name & retire shortcut
        r_upd = run_cli(en_script, "update", "--id", "T001", "--set", "version=3.0.0", "--retire", "retired")
        self.assertEqual(r_upd.returncode, 0, r_upd.stderr)
        self.assertIn("Atomically updated T001", r_upd.stdout)
        d_after = json.loads(run_cli(en_script, "query", "alpha", "--json").stdout)
        self.assertEqual(d_after["matched"], 0)
        d_all = json.loads(run_cli(en_script, "query", "alpha", "--all", "--json").stdout)
        self.assertEqual(d_all["matched"], 1)
        self.assertIn("## Retired or Superseded", en_index_md.read_text(encoding="utf-8"))

        # Audit export uses English headers
        r_aud = run_cli(en_script, "audit", "--scan-root", str(self.tools), "--skip-packages", "--export")
        self.assertEqual(r_aud.returncode, 0, r_aud.stderr)
        reports = list((en_reg / "02_registry").glob("audit_report_*.csv"))
        self.assertEqual(len(reports), 1)
        with reports[0].open(encoding="utf-8-sig", newline="") as fh:
            self.assertEqual(csv.DictReader(fh).fieldnames, ["category", "name", "type", "location", "signal", "last_modified"])

        # Sync via English shim
        r_sync = run_cli(en_shim, "--check-only")
        self.assertEqual(r_sync.returncode, 0, r_sync.stderr)
        self.assertIn("[Sync check OK]", r_sync.stdout)

        # Upgrade preserves English layout
        r_up = run_cli(ENGINE_PATH, "upgrade", "--root", str(en_reg))
        self.assertEqual(r_up.returncode, 0, r_up.stderr)
        self.assertIn("Non-destructively upgraded", r_up.stdout)

        # Whole-folder relocation works for English layout
        moved_en = self.base / "EnRegistryMoved"
        shutil.move(str(en_reg), str(moved_en))
        r_rb = run_cli(moved_en / "01_index" / "maintenance" / "toolreg.py", "rebuild", "--check")
        self.assertEqual(r_rb.returncode, 0, r_rb.stdout + r_rb.stderr)
        self.assertIn("[--check] No files written.", r_rb.stdout)

        # TOOLREG_LANG=en overrides CLI output on Chinese registry without changing disk layout
        r_env = run_cli(self.script, "query", "alpha", "--check-path", env_extra={"TOOLREG_LANG": "en"})
        self.assertEqual(r_env.returncode, 0, r_env.stderr)
        self.assertIn("Matched 1", r_env.stdout)
        self.assertIn("[Exists]", r_env.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
