"""i18n 真资源化门：.resw 双语存在、x:Uid 有对应资源、PRI 生成已启用；MainWindow 45 个中文导航走 <uid>.Content。"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
XAML_NS = "http://schemas.microsoft.com/winfx/2006/xaml/presentation"
X_NS = "http://schemas.microsoft.com/winfx/2006/xaml"
CJK = re.compile(r"[\u4e00-\u9fff]")
NAV_BUTTON_TOTAL = 77
NAV_CHINESE_TOTAL = 45
PAGES = APP / "Pages"
PAGE_XAML_TOTAL = 83
PAGE_XUID_TOTAL = 1897
PAGE_TEXT_PROP_TOTAL = 1943
PAGE_LOCALIZED_A11Y_TOTAL = 15
PAGE_DYNAMIC_BINDING_TOTAL = 2
TEXT_PROPS = ("Text", "Content", "Header", "PlaceholderText", "ToolTipService.ToolTip")


def _resw(lang: str) -> dict[str, str]:
    path = APP / "Strings" / lang / "Resources.resw"
    tree = ET.parse(path)
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def _mainwindow_buttons() -> list[ET.Element]:
    tree = ET.parse(APP / "MainWindow.xaml")
    return tree.getroot().findall(f".//{{{XAML_NS}}}Button")


def _mainwindow_chinese_nav_buttons() -> list[ET.Element]:
    return [b for b in _mainwindow_buttons() if CJK.search(b.get("Content", ""))]


def test_resw_bilingual_exists_and_keys_match() -> None:
    zh = _resw("zh-CN")
    en = _resw("en-US")
    assert zh and en
    assert set(zh) == set(en), "zh/en resw key 集合不一致"
    assert zh["ModeBox.Header"] == "模式" and en["ModeBox.Header"] == "Mode"


def test_every_x_uid_has_resource() -> None:
    zh = _resw("zh-CN")
    en = _resw("en-US")
    skip = ("\\bin\\", "\\obj\\", "/bin/", "/obj/")
    xs = [p for p in APP.rglob("*.xaml") if p.is_file() and not any(s in str(p) for s in skip)]
    uids: list[str] = []
    for p in xs:
        text = p.read_text(encoding="utf-8", errors="ignore")
        uids += re.findall(r'x:Uid="([^"]+)"', text)
    assert uids, "没有 x:Uid"
    for lang, res in (("zh-CN", zh), ("en-US", en)):
        missing = [u for u in uids if not any(k.startswith(u + ".") for k in res)]
        assert not missing, f"{lang} x:Uid 缺资源：{missing}"


def test_mainwindow_chinese_nav_buttons_use_xuid_content_resources() -> None:
    """45 个中文导航 Button：x:Uid 资源 key = <uid>.Content；zh-CN 文案与 XAML 基线逐字一致。"""
    zh = _resw("zh-CN")
    buttons = _mainwindow_chinese_nav_buttons()
    assert len(buttons) == NAV_CHINESE_TOTAL, f"中文导航 Button 数变了：{len(buttons)}"
    names: list[str] = []
    for b in buttons:
        name = b.get(f"{{{X_NS}}}Name")
        uid = b.get(f"{{{X_NS}}}Uid")
        assert name, "中文导航 Button 缺 x:Name"
        assert uid, f"{name} 缺 x:Uid"
        assert uid == name, f"{name} 的 x:Uid 应与 x:Name 同名（资源可追溯）"
        key = f"{uid}.Content"
        assert zh.get(key) == b.get("Content"), f"{key} 的 zh-CN 文案必须与 XAML 基线逐字一致"
        names.append(uid)
    assert len(set(names)) == len(names) == NAV_CHINESE_TOTAL, "x:Uid 重复"


def test_mainwindow_en_nav_resources_are_translated_from_en_resw() -> None:
    """en-US 的 <uid>.Content 由 resw 直接拥有：非空、无汉字、与 zh-CN 不同且互不重复。

    旧的 zh→en NavEn 词典已从 Core 的 Localization.cs 移除；导航标题唯一来源是 x:Uid + resw。
    """
    zh = _resw("zh-CN")
    en = _resw("en-US")
    chinese = _mainwindow_chinese_nav_buttons()
    assert len(chinese) == NAV_CHINESE_TOTAL
    assert all(b.get(f"{{{X_NS}}}Name") for b in chinese), "中文导航 Button 缺 x:Name"
    buttons = {b.get(f"{{{X_NS}}}Name"): b.get("Content", "") for b in chinese}
    assert len(buttons) == NAV_CHINESE_TOTAL
    english: dict[str, str] = {}
    for name, content in buttons.items():
        key = f"{name}.Content"
        assert zh.get(key) == content
        assert en.get(key), f"{key} 缺 en-US 译文"
        assert not CJK.search(en[key]), f"{key} 的 en-US 仍含中文"
        assert en[key] != content, f"{key} 的 en-US 文案没有翻译"
        english[name] = en[key]
    assert len(set(english.values())) == NAV_CHINESE_TOTAL, "en-US 导航译文出现重复"
    assert not (set(english.values()) & set(buttons.values())), "英文译文与中文导航文案冲突（x:Uid 已本地化后不得再被改写）"
    loc = (CORE / "Localization.cs").read_text(encoding="utf-8")
    mainwindow = (APP / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "NavEn" not in loc and "Localization.Nav" not in mainwindow, "导航标题只由 resw 拥有，Core 不再保留 zh→en 词典"


def test_mainwindow_nav_structure_preserved() -> None:
    """加 x:Uid 不得丢 x:Name / AutomationProperties.Name / AccessKey / Click。"""
    buttons = _mainwindow_buttons()
    assert len(buttons) == NAV_BUTTON_TOTAL
    assert sum(1 for b in buttons if b.get(f"{{{X_NS}}}Name")) == 68
    assert sum(1 for b in buttons if b.get("AutomationProperties.Name")) == 44
    assert sum(1 for b in buttons if b.get("AccessKey")) == 19
    assert sum(1 for b in buttons if b.get("Click")) == 77, "有 Button 丢了 Click 处理器"
    assert all(b.get("Content") for b in buttons), "有 Button 的 Content 被清空"
    chinese = _mainwindow_chinese_nav_buttons()
    assert all(b.get(f"{{{X_NS}}}Name") for b in chinese), "中文导航 Button 丢了 x:Name"
    assert all(b.get("AutomationProperties.Name") for b in chinese if b.get(f"{{{X_NS}}}Name") != "WorkbenchNav")
    assert all(b.get("AutomationProperties.Name") is None for b in buttons if b.get(f"{{{X_NS}}}Name") == "WorkbenchNav")


def test_pri_generation_enabled() -> None:
    csproj = (APP / "NFStudio.App.csproj").read_text(encoding="utf-8")
    assert "<AppxGeneratePriEnabled>true</AppxGeneratePriEnabled>" in csproj
    assert "<DefaultLanguage>zh-CN</DefaultLanguage>" in csproj
    assert (APP / "Strings" / "zh-CN" / "Resources.resw").is_file()
    assert (APP / "Strings" / "en-US" / "Resources.resw").is_file()


# ---- Page 级 i18n 真资源化（2026-12-23） ----
def _pages() -> list[Path]:
    return sorted(PAGES.glob("*.xaml"))


def _is_markup_extension(value: str | None) -> bool:
    return value is not None and value.startswith("{") and value.endswith("}")


def _static_text_props(el: ET.Element) -> dict[str, str]:
    return {p: el.get(p) for p in TEXT_PROPS if el.get(p) is not None and not _is_markup_extension(el.get(p))}


def _dynamic_text_props(el: ET.Element) -> dict[str, str]:
    return {p: el.get(p) for p in TEXT_PROPS if el.get(p) is not None and _is_markup_extension(el.get(p))}


def test_pages_all_have_page_scoped_x_uid() -> None:
    """83 个 Pages/*.xaml 全有页内唯一的页面级 x:Uid；命名 = <PageStem>_<x:Name|Tag_NN>。"""
    pages = _pages()
    assert len(pages) == PAGE_XAML_TOTAL, f"Pages 数变了：{len(pages)}"
    uids: list[str] = []
    empty: list[str] = []
    for p in pages:
        root = ET.parse(p).getroot()
        page_uids = [e.get(f"{{{X_NS}}}Uid") for e in root.iter() if e.get(f"{{{X_NS}}}Uid")]
        if not page_uids:
            empty.append(p.name)
        for uid in page_uids:
            assert uid.startswith(p.stem + "_"), f"{p.name} x:Uid 未按页前缀命名（跨页资源冲突风险）：{uid}"
        uids += page_uids
    assert not empty, f"页面级 x:Uid 为空：{empty}"
    assert len(uids) == PAGE_XUID_TOTAL, f"页面级 x:Uid 总数变了：{len(uids)}"
    assert len(set(uids)) == len(uids), "页面级 x:Uid 有重复"


def test_pages_static_text_attrs_are_all_xuid_and_bindings_untouched() -> None:
    """Pages 的 1941 个静态文本属性（1943 个目标属性去掉 2 个 x:Bind）全部挂 x:Uid；动态绑定不生成资源。"""
    total_elements = 0
    total_attrs = 0
    dynamic_attrs = 0
    missing: list[tuple[str, str, list[str]]] = []
    for p in _pages():
        for el in ET.parse(p).getroot().iter():
            static = _static_text_props(el)
            dynamic = _dynamic_text_props(el)
            dynamic_attrs += len(dynamic)
            if static:
                total_elements += 1
                total_attrs += len(static)
                if not el.get(f"{{{X_NS}}}Uid"):
                    missing.append((p.name, el.tag.split("}")[-1], sorted(static)))
    assert not missing, f"仍有静态文本元素缺 x:Uid（前 5 个）：{missing[:5]}"
    assert total_attrs == PAGE_TEXT_PROP_TOTAL, f"静态文本属性总数变了：{total_attrs}"
    assert total_elements == PAGE_XUID_TOTAL == 1897
    assert dynamic_attrs == PAGE_DYNAMIC_BINDING_TOTAL, "动态绑定属性数量变了"
    zh = _resw("zh-CN")
    en = _resw("en-US")
    for p in _pages():
        for el in ET.parse(p).getroot().iter():
            dynamic = _dynamic_text_props(el)
            if not dynamic:
                continue
            uid = el.get(f"{{{X_NS}}}Uid")
            for prop, val in dynamic.items():
                assert val == "{x:Bind DefaultRoot}", f"{p.name} 出现新的动态文本：{prop}={val}"
                assert f"{uid}.{prop}" not in zh and f"{uid}.{prop}" not in en, (
                    f"{p.name} 的 {uid}.{prop} 是 x:Bind 动态值，不得生成资源覆盖绑定"
                )


def test_pages_zh_matches_xaml_verbatim_and_en_is_translated() -> None:
    """页面 uid 的 <uid>.<Prop> 资源：zh-CN 逐字等于 XAML 解码后的字面量、en-US 非空且中文条不带 CJK；无多余页面前缀条目。"""
    zh = _resw("zh-CN")
    en = _resw("en-US")
    expected: set[str] = set()
    mismatches: list[tuple[str, str, str, str]] = []
    cjk_keys = 0
    for p in _pages():
        for el in ET.parse(p).getroot().iter():
            uid = el.get(f"{{{X_NS}}}Uid")
            if not uid:
                continue
            for prop, literal in _static_text_props(el).items():
                key = f"{uid}.{prop}"
                expected.add(key)
                if zh.get(key) != literal:
                    mismatches.append((key, zh.get(key, "<missing>"), literal, p.name))
                enval = en.get(key, "")
                assert enval, f"en-US 缺译文或为空：{key}"
                if CJK.search(literal):
                    cjk_keys += 1
                    assert enval != literal and not CJK.search(enval), f"en-US 未翻译/仍含中文：{key}"
            for prop in ("AutomationProperties.Name", "AutomationProperties.HelpText"):
                key = f"{uid}.{prop}"
                if key not in zh and key not in en:
                    continue
                expected.add(key)
                assert zh.get(key) and en.get(key), f"本地化可访问属性缺一种语言：{key}"
                assert zh[key] != en[key], f"可访问属性译文与中文相同：{key}"
    assert not mismatches, f"zh-CN 与 XAML 字面量不一致（前 5 个）：{mismatches[:5]}"
    assert len(expected) == PAGE_TEXT_PROP_TOTAL + PAGE_LOCALIZED_A11Y_TOTAL == 1958
    assert cjk_keys == 1520, f"中文静态文本属性计数变了：{cjk_keys}"
    stems = {p.stem for p in _pages()}
    old_nav = {"ModeBox.Header", "StatusHeader.Text"}
    actual_page_keys = {k for k in zh if any(k.startswith(stem + "_") for stem in stems)}
    assert actual_page_keys == expected, "resw 里有不对应任何页面 x:Uid 的多余/陈旧页面条目"
    assert old_nav <= set(zh), "既有 MainWindow 资源被改动"
