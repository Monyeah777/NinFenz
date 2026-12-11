"""release 变体不得带 INTERNET 权限（"离线"必须能被机器验，而不是只写在文案里）。

debug 变体故意放开 INTERNET（本机自动化桥）；main 用 `tools:node="remove"` 钉死 release。
这条用例守的是"钉死"这件事——它一旦被删掉或被人改成 debug 才 remove，release 就会悄悄带上网络权限。

只在 release 合并清单已生成时检查（`./gradlew :app:processReleaseMainManifest`）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RELEASE = (
    ROOT / "app" / "android" / "app" / "build" / "intermediates" / "merged_manifest"
    / "release" / "processReleaseMainManifest" / "AndroidManifest.xml"
)
MAIN = ROOT / "app" / "android" / "app" / "src" / "main" / "AndroidManifest.xml"


def test_main_manifest_pins_internet_out_of_release() -> None:
    text = MAIN.read_text(encoding="utf-8")
    assert 'android:name="android.permission.INTERNET"' in text
    assert 'tools:node="remove"' in text, "main 清单必须显式移除 INTERNET（否则 release 会继承）"


def test_release_merged_manifest_has_no_internet() -> None:
    if not RELEASE.is_file():
        pytest.skip("release 合并清单未生成（先 ./gradlew :app:processReleaseMainManifest）")
    text = RELEASE.read_text(encoding="utf-8")
    assert "android.permission.INTERNET" not in text, "release 带上了 INTERNET——离线承诺不成立"
