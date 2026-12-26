from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def props() -> dict[str, str]:
    data: dict[str, str] = {}
    for line in (ROOT / "version.properties").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            data[key.strip()] = value.strip()
    return data


def test_product_version_source() -> None:
    p = props()
    assert p["product.version"] == "0.4.0"
    assert p["product.preview"] == "preview.2"
    assert p["product.versionCode"] == "13"
    assert p["windows.studioDisplay"] == "0.1-preview"
    win = (ROOT / "windows/src/NFStudio.App/BuildInfo.cs").read_text(encoding="utf-8")
    assert 'Properties.GetValueOrDefault("windows.studioDisplay"' in win


def test_android_version_is_not_hardcoded() -> None:
    text = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "versionCode = productVersionCode" in text
    assert "versionName = productVersion" in text
    assert "0.4.0-preview.1" not in text


def test_desktop_version_is_single_source() -> None:
    text = (ROOT / "desktop/build.gradle.kts").read_text(encoding="utf-8")
    assert 'packageVersion = if (osName.contains("mac")) "1.0.0" else productVersion' in text
    assert 'packageVersion = "0.1.0"' not in text
    # 1.0.0 只允许作为旧 Compose macOS 参考包，不是发布版本；原生 macOS 用 0.4.0。


def test_release_paths_match_version() -> None:
    workflow = (ROOT.parent / ".github/workflows/app-desktop.yml").read_text(encoding="utf-8")
    assert "NFStudio-0.4.0.msi" in workflow
    assert "legacy Compose Dmg" in workflow
    assert "NFStudio-1.0.0.dmg" not in workflow
    assert "NFStudio-0.1.0.msi" not in workflow
    assert "NFStudio-1.0.0.dmg" not in workflow


def test_no_stale_preview_in_app_docs() -> None:
    hits = []
    for path in (ROOT / "docs").glob("*.md"):
        if "0.4.0-preview.1" in path.read_text(encoding="utf-8"):
            hits.append(path.name)
    assert not hits, hits
