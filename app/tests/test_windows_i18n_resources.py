"""i18n 真资源化门：.resw 双语存在、x:Uid 有对应资源、PRI 生成已启用。"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"


def _resw(lang: str) -> dict[str, str]:
    path = APP / "Strings" / lang / "Resources.resw"
    tree = ET.parse(path)
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def test_resw_bilingual_exists_and_keys_match() -> None:
    zh = _resw("zh-CN")
    en = _resw("en-US")
    assert zh and en
    assert set(zh) == set(en), "zh/en resw key 集合不一致"
    assert zh["ModeBox.Header"] == "模式" and en["ModeBox.Header"] == "Mode"


def test_every_x_uid_has_resource() -> None:
    zh = _resw("zh-CN")
    skip = ("\\bin\\", "\\obj\\", "/bin/", "/obj/")
    xs = [p for p in APP.rglob("*.xaml") if p.is_file() and not any(s in str(p) for s in skip)]
    uids: list[str] = []
    for p in xs:
        text = p.read_text(encoding="utf-8", errors="ignore")
        uids += re.findall(r'x:Uid="([^"]+)"', text)
    assert uids, "没有 x:Uid"
    missing = [u for u in uids if not any(k.startswith(u + ".") for k in zh)]
    assert not missing, f"x:Uid 缺资源：{missing}"


def test_pri_generation_enabled() -> None:
    csproj = (APP / "NFStudio.App.csproj").read_text(encoding="utf-8")
    assert "<AppxGeneratePriEnabled>true</AppxGeneratePriEnabled>" in csproj
    assert "<DefaultLanguage>zh-CN</DefaultLanguage>" in csproj
    assert (APP / "Strings" / "zh-CN" / "Resources.resw").is_file()
    assert (APP / "Strings" / "en-US" / "Resources.resw").is_file()

