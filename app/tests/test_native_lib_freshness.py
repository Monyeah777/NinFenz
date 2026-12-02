"""打包进 APK 的原生核心必须比核心源码新（防"改了 Rust、装了旧 .so"）。

2026-12-02 真机实测踩到：`jniLibs` 里的 .so 停在 11-30，而当晚新增的 op（module-recall /
plan-replace / pack-resolve / capability-list / cap-check）都在 12-01 之后——装机后能力闸
fail-closed，整个 App 只报 NF-E-005。这类问题所有 JVM/pytest 都是绿的。

判据：.so 的 mtime 必须不早于 `app/core/src/**/*.rs` 与 `Cargo.toml` 的最新 mtime。
`jniLibs` 是本地构建产物（.gitignore），干净检出没有 .so 时跳过。
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
JNI = ROOT / "app" / "android" / "app" / "src" / "main" / "jniLibs"
CORE = ROOT / "app" / "core"


def _newest_source() -> float:
    newest = 0.0
    for p in list((CORE / "src").rglob("*.rs")) + [CORE / "Cargo.toml"]:
        if p.is_file():
            newest = max(newest, p.stat().st_mtime)
    return newest


def test_bundled_native_lib_is_not_older_than_core_sources() -> None:
    libs = sorted(JNI.glob("*/libnf_app_core.so"))
    if not libs:
        pytest.skip("jniLibs 里没有 .so（干净检出）；构建 APK 前需先交叉编译核心")
    newest_src = _newest_source()
    stale = [str(p.relative_to(ROOT)) for p in libs if p.stat().st_mtime + 1 < newest_src]
    assert not stale, (
        "以下 .so 比核心源码旧，装到手机上会出现「新 op 不存在」：\n  "
        + "\n  ".join(stale)
        + "\n修复指引：cargo build --release --target aarch64-linux-android 后复制到 jniLibs，再重建 APK"
    )
