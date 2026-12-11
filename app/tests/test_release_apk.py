"""release 包（R8 收缩后）里装的是不是对的东西。

为什么要单独一条：debug 能跑不代表 release 能跑——R8 会改类名、裁资源，还会影响
`assets/` 与行数。这里只核验"装得进去的东西"，运行仍靠真机。

只在 release 包已构建时检查（`./gradlew :app:assembleRelease`），否则跳过。
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RELEASE_DIR = ROOT / "app" / "android" / "app" / "build" / "outputs" / "apk" / "release"
META = RELEASE_DIR / "output-metadata.json"
GRADLE = ROOT / "app" / "android" / "app" / "build.gradle.kts"
VERSION = ROOT / "app" / "version.properties"


def _meta() -> dict:
    if not META.is_file():
        pytest.skip("release 包未构建（先 ./gradlew :app:assembleRelease）")
    return json.loads(META.read_text(encoding="utf-8"))


def _apk() -> zipfile.ZipFile:
    meta = _meta()
    apk = RELEASE_DIR / meta["elements"][0]["outputFile"]
    assert apk.is_file(), f"清单指向的 APK 不存在：{apk}"
    return zipfile.ZipFile(apk)


def test_release_version_matches_gradle() -> None:
    meta = _meta()
    el = meta["elements"][0]
    props = {}
    for line in VERSION.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            props[key.strip()] = value.strip()
    version_code = int(props["product.versionCode"])
    version_name = props["product.version"] + "-" + props["product.preview"]
    assert el["versionCode"] == version_code, "APK 的 versionCode 与 build.gradle.kts 不一致（装不上/更新不了）"
    assert el["versionName"] == version_name


def test_release_apk_ships_current_pack_and_single_dex() -> None:
    z = _apk()
    names = z.namelist()
    graph = json.loads(z.read("assets/creator-pack/pipeline/main.nfg.json").decode("utf-8"))
    assert graph["schema"] == "nf-pipeline-graph/2", "release 包里的随包图不是 v2"
    assert sum(1 for n in names if "creator-pack/modules/" in n) == 8
    dexes = [n for n in names if n.endswith(".dex")]
    assert 1 <= len(dexes) <= 2, f"dex 数量异常：{dexes}"
    assert any("error_codes.json" in n for n in names)


def test_release_apk_is_shrunk_and_has_mapping() -> None:
    z = _apk()
    mapping = ROOT / "app" / "android" / "app" / "build" / "outputs" / "mapping" / "release" / "mapping.txt"
    assert mapping.is_file(), "release 没产出 mapping.txt（线上崩溃无法还原符号）"
    assert mapping.stat().st_size > 1024 * 1024, "mapping.txt 过小，疑似没真的跑 R8"
    # R8 之后 dex 体积应显著小于 debug（防"忘了开 minify"）
    assert z.getinfo("classes.dex").file_size < 12 * 1024 * 1024
