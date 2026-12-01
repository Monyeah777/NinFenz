"""英文包里不许漏中文（语言名除外）。

为什么需要这条：`values-en` 与 `values/` 名字一一对应（另有用例管），但"键齐了"不等于"翻译了"——
复制粘贴中文过去，键齐、术语全、UI 上照样露出中文。这条只看内容。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ZH = ROOT / "app" / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml"
EN = ROOT / "app" / "android" / "app" / "src" / "main" / "res" / "values-en" / "strings.xml"

#: 语言选择器里的语言名，本来就该显示中文。
ALLOW = {"me_language_zh"}

CJK = re.compile(r"[\u4e00-\u9fff]")


def _items(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    return {n: v for n, v in re.findall(r'<string name="([^"]+)">(.*?)</string>', text, re.S)}


def test_no_chinese_leaks_into_english_strings() -> None:
    en = _items(EN)
    assert en, "英文 strings.xml 没读到条目"
    leaks = {n: v for n, v in en.items() if CJK.search(v) and n not in ALLOW}
    assert not leaks, "英文包里出现中文（应为英文翻译）：\n" + "\n".join(
        f"  {n} => {v[:60]}" for n, v in sorted(leaks.items())[:20]
    )


def test_key_sets_match() -> None:
    zh, en = _items(ZH), _items(EN)
    assert set(zh) == set(en), "zh/en 键集合不一致：缺 %s；多 %s" % (
        sorted(set(zh) - set(en))[:10], sorted(set(en) - set(zh))[:10]
    )
