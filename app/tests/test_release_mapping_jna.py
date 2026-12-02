"""release 混淆不得改掉 JNA 接口的类名/方法名（否则只在 release 上崩，且报 NF-E-005）。

为什么必须单独测：核心桥是 JNA 绑定，函数按名字从 .so 找；R8 若把 `CoreNativeLib` 或它的方法
改名，JNA 就绑不上——debug 全绿、release 一调核心就失败。这种"只在发布包出现"的问题，
必须在 mapping.txt 上做静态判据（真机跑不了的时候，这是唯一能查的方式）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MAPPING = ROOT / "app" / "android" / "app" / "build" / "outputs" / "mapping" / "release" / "mapping.txt"

JNA_IFACE = "dev.ninfenz.mobile.core.CoreNativeLib"
BRIDGE = "dev.ninfenz.mobile.core.CoreBridgeNative"


def _mapping() -> str:
    if not MAPPING.is_file():
        pytest.skip("release mapping.txt 未生成（先 ./gradlew :app:assembleRelease）")
    return MAPPING.read_text(encoding="utf-8", errors="replace")


def test_jna_interface_keeps_its_name() -> None:
    text = _mapping()
    # 行形如：dev.ninfenz.mobile.core.CoreNativeLib -> dev.ninfenz.mobile.core.CoreNativeLib:
    line = next((l for l in text.splitlines() if l.startswith(JNA_IFACE + " -> ")), None)
    assert line is not None, "mapping 里找不到 JNA 接口——keep 规则是不是被删了？"
    target = line.split(" -> ")[1].rstrip(":")
    assert target == JNA_IFACE, f"JNA 接口被改名：{JNA_IFACE} -> {target}（release 会绑不上核心）"


def test_bridge_class_is_kept() -> None:
    text = _mapping()
    assert any(l.startswith(BRIDGE + " -> ") for l in text.splitlines()), (
        "mapping 里找不到 CoreBridgeNative（类被整体裁掉或改名）"
    )

PROGUARD = ROOT / "app" / "android" / "app" / "proguard-rules.pro"


def test_keep_rules_survive_in_source() -> None:
    """mapping 要 release 构建才有；这条只看源码里的 keep 规则，随时可跑。

    0.3.7 的教训：规则写错类名 → 接口被改名、方法被裁 → 所有核心 op 报 NF-E-005。
    所以规则本身也要有判据，不能只在"下次构建 release 时"才发现。
    """
    text = PROGUARD.read_text(encoding="utf-8")
    for rule in (
        "-keep class dev.ninfenz.mobile.core.CoreNativeLib",
        "-keep interface dev.ninfenz.mobile.core.CoreNativeLib",
        "-keep class com.sun.jna.** { *; }",
        "-keep class com.tom_roush.** { *; }",
    ):
        assert rule in text, f"keep 规则缺失：{rule}（release 会静默坏掉）"
