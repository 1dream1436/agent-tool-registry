#!/usr/bin/env python3
"""Comprehensive 29-case adversarial & end-to-end test suite for toolreg.py.

Inherits all 15 safeguard tests from the original 验证索引生成器.py plus 14 new tests
covering query, atomic update, batch register, Windows PE version detection,
parallel audit with tool fingerprinting, structured multi-agent session scanning,
sync ignore_files safe mirroring, backup rotation ledger consistency, upgrade, and relocation.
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
