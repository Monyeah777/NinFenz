"""APK 里装的是不是「当前这份」产物（防止把旧 APK 发出去）。

只在 APK 已构建时检查（`./gradlew :app:assembleDebug`），否则跳过——不伪造"验证过"。
判据：
1. 随包 creator-pack 的图必须是 v2 且 gate 节点带 prompt；
2. APK 内 `nf-pack.json` 的 tree 必须与源码 assets 的完全一致（同源）；
3. 原生核心 .so 至少在（ABI 缺失会装上去就崩）。
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APK = ROOT / "app" / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
ASSETS = ROOT / "app" / "android" / "app" / "src" / "main" / "assets" / "creator-pack"


def _need_apk() -> zipfile.ZipFile:
    if not APK.is_file():
        pytest.skip("debug APK 未构建（先 cd app/android && ./gradlew :app:assembleDebug --offline）")
    return zipfile.ZipFile(APK)


def test_apk_ships_v2_pipeline_with_gate() -> None:
    z = _need_apk()
    graph = json.loads(z.read("assets/creator-pack/pipeline/main.nfg.json").decode("utf-8"))
    assert graph["schema"] == "nf-pipeline-graph/2", "APK 里的随包图不是 v2（执行器链路会不可用）"
    gates = [n for n in graph["nodes"] if n.get("kind") == "gate"]
    assert gates and gates[0].get("gate", {}).get("prompt"), "gate 节点缺确认提示"


def test_apk_pack_tree_matches_source_assets() -> None:
    z = _need_apk()
    in_apk = json.loads(z.read("assets/creator-pack/nf-pack.json").decode("utf-8"))
    in_src = json.loads((ASSETS / "nf-pack.json").read_text(encoding="utf-8"))
    assert in_apk["version"] == in_src["version"]
    assert in_apk["hashes"]["tree"] == in_src["hashes"]["tree"], (
        "APK 里的 Pack 与源码 assets 不同源——说明 APK 是旧的，重新 assembleDebug"
    )


def test_apk_ships_native_core_and_error_catalog() -> None:
    z = _need_apk()
    names = z.namelist()
    abis = {n.split("/")[1] for n in names if n.startswith("lib/")}
    assert abis, "APK 里没有任何 .so（装上去会 NF-E-005）"
    assert "arm64-v8a" in abis, f"缺 arm64-v8a：{sorted(abis)}"
    assert any("error_codes.json" in n for n in names), "缺错误码目录（诊断页会空）"
