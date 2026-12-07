"""App 功能注册表（38 模块/114 格）的形状、证据与真源一致性守门。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "app/fixtures/app/features.json"
SOURCE = ROOT / "app/fixtures/v4/extensions.json"
sys.path.insert(0, str(ROOT / "app" / "scripts"))

from v4_probes import PROBES  # noqa: E402

LEVELS = ("MVP", "V1", "V2")
STATUSES = {"done", "code", "bounded", "author", "todo", "out", "failed"}
PLATFORM_VALUES = {"yes", "partial", "no", "unknown", "na"}


def _load() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def test_registry_shape() -> None:
    doc = _load()
    assert doc["schema"] == "nf-app-features/1"
    assert doc["source"] == "app/fixtures/v4/extensions.json"
    assert len(doc["modules"]) == 38
    ids = [m["id"] for m in doc["modules"]]
    names = [m["name"] for m in doc["modules"]]
    assert len(ids) == len(set(ids))
    assert len(names) == len(set(names))
    assert doc["summary"]["modules"] == 38
    assert doc["summary"]["cells"] == 114
    for module in doc["modules"]:
        assert set(module["levels"]) == set(LEVELS), module["id"]
        assert module["platforms"], module["id"]
        assert module["mapping_status"] in {"unmapped", "mapped"}
        for level in LEVELS:
            cell = module["levels"][level]
            assert cell["status"] in STATUSES, (module["id"], level)
            assert cell["text"], (module["id"], level)
            assert cell["accept"], (module["id"], level)


def test_registry_matches_v4_source() -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    registry = _load()
    by_id = {m["id"]: m for m in registry["modules"]}
    assert len(source["modules"]) == len(by_id) == 38
    for module in source["modules"]:
        mid = module["id"]
        assert mid in by_id
        for level in LEVELS:
            raw = module["levels"][level]
            cell = by_id[mid]["levels"][level]
            for key in ("status", "text", "accept"):
                assert cell[key] == raw[key], (mid, level, key)
            for key in ("probes", "tests", "missing"):
                assert cell[key] == list(raw.get(key) or []), (mid, level, key)
            if raw.get("author"):
                assert cell.get("author") == raw["author"], (mid, level, "author")


def test_registry_evidence_is_present_and_resolvable() -> None:
    doc = _load()
    problems: list[str] = []
    for module in doc["modules"]:
        for level in LEVELS:
            cell = module["levels"][level]
            status = cell["status"]
            label = f"{module['id']}.{level}"
            if status == "done" and not cell["probes"]:
                problems.append(f"{label}: done 未挂探针")
            if status == "code" and not cell["tests"]:
                problems.append(f"{label}: code 未挂测试")
            if status == "bounded" and not cell["missing"]:
                problems.append(f"{label}: bounded 未列 missing")
            if status == "author" and not cell.get("author"):
                problems.append(f"{label}: author 未写原因")
            for probe in cell["probes"]:
                if probe not in PROBES:
                    problems.append(f"{label}: 未知探针 {probe}")
            for ref in cell["tests"]:
                path_part, _, test_name = ref.partition("::")
                path = ROOT / path_part
                if not path.is_file():
                    problems.append(f"{label}: 测试文件不存在 {path_part}")
                elif test_name and test_name not in path.read_text(encoding="utf-8"):
                    problems.append(f"{label}: 文件里没有 {test_name}")
    assert not problems, "\n".join(problems)


def test_registry_has_no_todo_or_failed() -> None:
    doc = _load()
    assert doc["summary"]["todo"] == 0
    assert doc["summary"]["failed"] == 0


def test_platform_fields_are_known_values() -> None:
    doc = _load()
    for module in doc["modules"]:
        for platform, value in module["platforms"].items():
            assert platform in {"android", "windows", "macos", "cli"}, module["id"]
            assert value in PLATFORM_VALUES, (module["id"], platform, value)


def test_generator_check_is_clean() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/app_features.py"), "--check"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
