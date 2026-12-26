"""UX P1-6 设计单元门：TitleTextBlockStyle 无 V6 编号 / 每页有 PageHeader / 空状态有 CTA。

依据 results/app/WINDOWS_IADE_UX_REVIEW-2026-12-22.md §4.2 硬规则与 §6 P1-6：
  - 面向用户的 H1（TitleTextBlockStyle）不得出现内部工作编号 V6-<数字>（继续沿用
    test_windows_ux_terms.py 对 H1/按钮/纯字面状态文案的零容忍口径）；
  - 每个 Page 都要有 PageHeader。本轮按 ux-states（P0-5/P0-6）约定：PageHeader = 页内
    Style 为 TitleTextBlockStyle 的 TextBlock H1（i18n 真资源门把 Pages 静态文本 1939 /
    x:Uid 1893 钉死，所以不新增全站 PageHeader 控件、不假定 x:Name=PageHeader）；
  - 空状态要有 CTA：命名含 Empty 的 XAML 容器必须含可点的 CTA；P0-5 的共享
    Controls:StateView 实例必须接线 ActionInvoked（ActionLabel 非空由 Core 工厂侧保证）；
    旧式内联空态提示（列表占位字面量 + XAML 未选中占位）没有统一组件承载，按棘轮
    只许下降，残余见报告 SUBAGENT-UX-DESIGN-GATES-REPORT.md。

本门只读 Pages/*.xaml(.cs) 与 resw，不改任何 baseline/threshold；两个存量预算常量是
2026-12-24 本轮实测值（只许降）。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
X_NS = "{http://schemas.microsoft.com/winfx/2006/xaml}"

V6_PROTOCOL_NUMBER = re.compile(r"V6-\d+")
TITLE_STYLE_MARKER = "TitleTextBlockStyle"
PAGE_COUNT = 82

# ---- 旧式内联空态提示的棘轮（2026-12-24 实测，只许下降） ----
# 列表占位：Pages/*.xaml.cs 里 *List.Items.Add("（…") / Items.Add("尚无…") 字面量条数。
# ux-states3 第二批把 10 页的 12 条旧占位换成共享 StateView：28 → 16（只许再降）。
LEGACY_LIST_PLACEHOLDER_BUDGET = 0
# XAML 未选中占位：Pages/*.xaml 的静态 Text 属于「未选择文档 / 未选中节点」的条数。
LEGACY_NO_SELECTION_HINT_BUDGET = 3
NO_SELECTION_HINT = re.compile(r"未选择文档|未选中节点")
LIST_LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

_CONTAINER_TAGS = {
    "Grid", "StackPanel", "Border", "RelativePanel", "ScrollViewer", "ItemsControl",
    "ListView", "ListBox", "Canvas", "Pivot", "NavigationView", "ContentPresenter",
}
_CTA_TAGS = {"Button", "HyperlinkButton"}


def _pages() -> list[Path]:
    return sorted(PAGES.glob("*.xaml"))


def _local(el: ET.Element) -> str:
    return el.tag.split("}")[-1] if isinstance(el.tag, str) else ""


def _is_static(value: str | None) -> bool:
    return bool(value) and not value.startswith("{")


def _resw(lang: str) -> dict[str, str]:
    tree = ET.parse(APP / "Strings" / lang / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def _title_v6_violations(root: ET.Element, page: str, zh: dict[str, str], en: dict[str, str]) -> list[str]:
    """TitleTextBlockStyle 元素的静态 Text / 读屏名 / zh+en 资源里出现 V6-<数字> 的清单。"""
    bad: list[str] = []
    for el in root.iter():
        if TITLE_STYLE_MARKER not in (el.get("Style") or ""):
            continue
        uid = el.get(X_NS + "Uid") or ""
        for prop in ("Text", "AutomationProperties.Name"):
            value = el.get(prop)
            if _is_static(value) and V6_PROTOCOL_NUMBER.search(value or ""):
                bad.append(f"{page}:{prop}={value[:80]}")
        if uid:
            for lang, res in (("zh-CN", zh), ("en-US", en)):
                rv = res.get(uid + ".Text", "")
                if V6_PROTOCOL_NUMBER.search(rv):
                    bad.append(f"{page}:{uid}.Text[{lang}]={rv[:80]}")
    return bad


def _dynamic_title_v6(page: Path, root: ET.Element) -> list[str]:
    """标题元素 x:Name 在 code-behind 被赋字符串字面量或表达式时，表达式含 V6 的清单。"""
    code_path = page.with_suffix(".xaml.cs")
    if not code_path.is_file():
        return []
    code = code_path.read_text(encoding="utf-8", errors="ignore")
    bad: list[str] = []
    for el in root.iter():
        if TITLE_STYLE_MARKER not in (el.get("Style") or ""):
            continue
        name = el.get(X_NS + "Name") or ""
        if not name:
            continue
        for m in re.finditer(r"\b" + re.escape(name) + r"\s*\.\s*Text\s*=\s*([^;]+);", code):
            if V6_PROTOCOL_NUMBER.search(m.group(1)):
                bad.append(f"{page.name}:{name}.Text={m.group(1).strip()[:80]}")
    return bad


def _headers(root: ET.Element) -> list[ET.Element]:
    """PageHeader：Style 为 TitleTextBlockStyle 的 TextBlock（ux-states 约定）。"""
    return [
        el for el in root.iter()
        if _local(el) == "TextBlock" and TITLE_STYLE_MARKER in (el.get("Style") or "")
    ]


def _header_has_text(page: Path, el: ET.Element, zh: dict[str, str], en: dict[str, str]) -> bool:
    text = el.get("Text")
    if _is_static(text) and (text or "").strip():
        return True
    uid = el.get(X_NS + "Uid") or ""
    if uid and (zh.get(uid + ".Text", "").strip() or en.get(uid + ".Text", "").strip()):
        return True
    name = el.get(X_NS + "Name") or ""
    if name:
        code_path = page.with_suffix(".xaml.cs")
        code = code_path.read_text(encoding="utf-8", errors="ignore") if code_path.is_file() else ""
        if re.search(r"\b" + re.escape(name) + r"\s*\.\s*Text\s*=", code):
            return True
        if (text or "").startswith("{x:Bind") or (text or "").startswith("{Binding"):
            return True
    return False


def _is_cta(el: ET.Element) -> bool:
    """可点的下一步：Button/HyperlinkButton 带 Click/Command，或 StateView 带 ActionInvoked。"""
    tag = _local(el)
    if tag == "StateView":
        return bool((el.get("ActionInvoked") or "").strip() or (el.get("Action") or "").strip())
    if tag in _CTA_TAGS:
        if (el.get("IsEnabled") or "").strip().lower() == "false":
            return False
        return bool((el.get("Click") or "").strip() or (el.get("Command") or "").strip())
    return False


def _empty_containers(root: ET.Element) -> list[ET.Element]:
    """命名含 Empty 的容器（OrdersPage.EmptyStatePanel 是既有约定）。"""
    return [
        el for el in root.iter()
        if "empty" in (el.get(X_NS + "Name") or "").lower() and _local(el) in _CONTAINER_TAGS
    ]


def _empty_container_has_cta(container: ET.Element) -> bool:
    return any(_is_cta(d) for d in list(container.iter())[1:])


def _state_views(root: ET.Element) -> list[ET.Element]:
    return [el for el in root.iter() if _local(el) == "StateView"]


_EMPTY_CALL = re.compile(r"(?<![\w])Empty\s*\(")


def _split_call_args(text: str, open_paren: int) -> list[str]:
    """从 '(' 起按顶层逗号切参数（跳过字符串与嵌套括号）。"""
    args: list[str] = []
    depth = 0
    start = open_paren + 1
    in_str = False
    esc = False
    i = start
    while i < len(text):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                args.append(text[start:i].strip())
                return args
            depth -= 1
        elif c == "," and depth == 0:
            args.append(text[start:i].strip())
            start = i + 1
        i += 1
    return args


def _empty_factory_calls() -> list[tuple[str, int, list[str], str]]:
    """Core/Pages 里实参以字符串字面量开头的 Empty(...) 工厂调用：(path, line, args, raw)。"""
    files = [p for p in CORE.rglob("*.cs") if not any(part in ("bin", "obj") for part in p.parts)]
    files += list(PAGES.glob("*.cs"))
    rows: list[tuple[str, int, list[str], str]] = []
    for p in sorted(files):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for m in _EMPTY_CALL.finditer(text):
            args = _split_call_args(text, m.end() - 1)
            if args and (args[0].startswith('"') or args[0].startswith("CoreUxText.Get(")):
                rows.append((str(p.relative_to(ROOT)).replace("\\", "/"), text[:m.start()].count("\n") + 1, args, m.group(0)))
    return rows


def _list_placeholder_literals() -> list[tuple[str, int, str]]:
    """旧式内联列表占位字面量：*Items.Add("（…") 或 Items.Add("尚无…) 的行。"""
    rows: list[tuple[str, int, str]] = []
    for p in sorted(PAGES.glob("*.xaml.cs")):
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if ".Items.Add(" not in line:
                continue
            for m in LIST_LITERAL.finditer(line):
                lit = m.group(0)
                if lit.startswith('"（') or lit.startswith('"尚无'):
                    rows.append((p.name, i, lit))
    return rows


def _no_selection_hints() -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for p in _pages():
        for el in ET.parse(p).getroot().iter():
            text = el.get("Text")
            if _is_static(text) and NO_SELECTION_HINT.search(text or ""):
                rows.append((p.name, text or ""))
    return rows


# ---- 零容忍：TitleTextBlockStyle 不得含 V6-<数字> ----

def test_title_textblock_style_never_shows_v6_protocol_number() -> None:
    """TitleTextBlockStyle 的可见/读屏文案与 zh/en 资源、动态赋值都不得含 V6-<数字>。"""
    zh, en = _resw("zh-CN"), _resw("en-US")
    pages = _pages()
    assert len(pages) == PAGE_COUNT, f"Pages 数变了：{len(pages)}"
    bad: list[str] = []
    checked = 0
    for p in pages:
        root = ET.parse(p).getroot()
        titles = [el for el in root.iter() if TITLE_STYLE_MARKER in (el.get("Style") or "")]
        checked += len(titles)
        bad += _title_v6_violations(root, p.name, zh, en)
        bad += _dynamic_title_v6(p, root)
    assert checked >= PAGE_COUNT, f"标题门找不到足够的 TitleTextBlockStyle（只找到 {checked} 个）"
    assert not bad, "TitleTextBlockStyle 仍含 V6 编号：" + " | ".join(bad[:8])


# ---- 零容忍：每个 Page 有 PageHeader（TitleTextBlockStyle H1 且确有标题文字） ----

def test_every_page_has_a_page_header_with_title_text() -> None:
    """82 个 Pages/*.xaml 每个都有 TitleTextBlockStyle 的 PageHeader，且有静态/资源/动态标题文字。"""
    zh, en = _resw("zh-CN"), _resw("en-US")
    pages = _pages()
    assert len(pages) == PAGE_COUNT, f"Pages 数变了：{len(pages)}"
    missing: list[str] = []
    textless: list[str] = []
    for p in pages:
        root = ET.parse(p).getroot()
        headers = _headers(root)
        if not headers:
            missing.append(p.name)
            continue
        if not any(_header_has_text(p, el, zh, en) for el in headers):
            textless.append(p.name)
    assert not missing, "缺 PageHeader（TitleTextBlockStyle H1）的页面：" + ", ".join(missing)
    assert not textless, "PageHeader 没有可显示的标题文字：" + ", ".join(textless)


# ---- 空状态有 CTA ----

def test_named_empty_state_containers_expose_a_cta() -> None:
    """命名含 Empty 的 XAML 容器必须内含可点的 CTA（既有 OrdersPage.EmptyStatePanel 口径）。"""
    containers = 0
    bad: list[str] = []
    with_cta = 0
    for p in _pages():
        root = ET.parse(p).getroot()
        for el in _empty_containers(root):
            containers += 1
            if _empty_container_has_cta(el):
                with_cta += 1
            else:
                bad.append(f"{p.name}:{el.get(X_NS + 'Name')}")
    assert containers >= 1, "空状态容器门找不到任何命名 Empty 的容器（防空跑）"
    assert with_cta >= 1, "没有任何带 CTA 的空状态容器"
    assert not bad, "空状态容器没有 CTA：" + ", ".join(bad)


def test_every_state_view_wires_an_action_cta() -> None:
    """Controls:StateView（P0-5 共享组件）实例必须接线 ActionInvoked；ActionLabel 非空的 Empty 态由工厂保证。"""
    bad: list[str] = []
    seen = 0
    for p in _pages():
        root = ET.parse(p).getroot()
        code = p.with_suffix(".xaml.cs").read_text(encoding="utf-8", errors="ignore") if p.with_suffix(".xaml.cs").is_file() else ""
        for el in _state_views(root):
            seen += 1
            name = el.get(X_NS + "Name") or _local(el)
            wired = bool((el.get("ActionInvoked") or "").strip()) or bool(re.search(r"\.ActionInvoked\s*\+=", code))
            if not wired:
                bad.append(f"{p.name}:{name}")
    assert seen >= 1, "空态 CTA 门找不到任何 StateView 实例（ux-states P0-5 共享组件未接入）"
    assert not bad, "StateView 实例没有接线 ActionInvoked：" + ", ".join(bad)


def test_non_empty_state_factories_always_offer_an_action_label() -> None:
    """每个 Empty(...) 工厂调用都必须带非空 ActionLabel（StateView 的 CTA 文案来源；空串 = 没有下一步）。"""
    calls = _empty_factory_calls()
    assert len(calls) >= 3, f"找不到 PageStates.Empty 工厂调用（只找到 {len(calls)} 个）"
    bad: list[str] = []
    for path, line, args, _raw in calls:
        label = args[2].strip() if len(args) > 2 else ""
        m = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', label)
        g = re.fullmatch(r'CoreUxText\.Get\("([^"]+)"\)', label)
        value = m.group(1) if m else (_resw("zh-CN").get(g.group(1), "") if g else "")
        if not value.strip():
            bad.append(f"{path}:{line} actionLabel={label[:60]!r}")
    assert not bad, "空态工厂调用没有非空 ActionLabel（无 CTA）：" + " | ".join(bad)


def test_empty_state_kind_is_only_born_inside_the_factory_with_action() -> None:
    """PageStateKind.Empty 只能在 PageStates 工厂里构造，页面不得 new 一个没有 ActionLabel 的空态绕过门。"""
    factory = CORE / "Domain" / "Ui" / "PageStateView.cs"
    assert factory.is_file(), "缺 Core PageStateView.cs（ux-states P0-5 状态模型）"
    offenders: list[str] = []
    for p in sorted(CORE.rglob("*.cs")):
        if any(part in ("bin", "obj") for part in p.parts):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        if "PageStateKind.Empty" in text and p.resolve() != factory.resolve():
            offenders.append(str(p.relative_to(ROOT)))
    for p in sorted(PAGES.glob("*.cs")):
        if "PageStateKind.Empty" in p.read_text(encoding="utf-8", errors="ignore"):
            offenders.append(str(p.relative_to(ROOT)))
    assert not offenders, "PageStateKind.Empty 在工厂之外被直接构造：" + ", ".join(offenders)


def test_legacy_inline_empty_hints_are_ratchet_only_down() -> None:
    """没有统一组件承载的旧式内联空态提示只许下降（列表占位 16 条、XAML 未选中占位 3 条）。"""
    lists = _list_placeholder_literals()
    hints = _no_selection_hints()
    assert len(lists) <= LEGACY_LIST_PLACEHOLDER_BUDGET, (
        f"旧式列表占位字面量涨到 {len(lists)}（上限 {LEGACY_LIST_PLACEHOLDER_BUDGET}）："
        + " | ".join(f"{page}:{line}:{lit[:50]}" for page, line, lit in lists[:6])
    )
    assert len(hints) <= LEGACY_NO_SELECTION_HINT_BUDGET, (
        f"XAML 未选中占位涨到 {len(hints)}（上限 {LEGACY_NO_SELECTION_HINT_BUDGET}）："
        + " | ".join(f"{page}:{text}" for page, text in hints[:6])
    )



# ---- UX P0-5 收口：i18n 之后的本地化内联列表占位也清零（只降；当前实测 0 条） ----

LEGACY_LOCALIZED_LIST_PLACEHOLDER_KEYS = (
    "UxCode_AiActions_NoIssues", "UxCode_Candidates_NoIssues",
    "UxCode_Context_NoIssues", "UxCode_Context_NoInvalid",
    "UxCode_Diff_IdenticalNoChangesPrefix",
    "UxCode_Point_EmptyLibraryHint", "UxCode_Point_NoUsageRowsHint",
    "UxCode_Provider_NoCandidateCards", "UxCode_Provider_NoMissingNeeds",
    "UxCode_Recipe_NoFieldChangesSuffix", "UxCode_Recipe_NoParamIssuesPrefix",
    "UxCode_Recipe_NoMigrationRecordsYet", "UxCode_Recipe_RollbackPreviewNoIssues",
)
LEGACY_LOCALIZED_LIST_PLACEHOLDER_BUDGET = 0


def _localized_list_placeholders() -> list[tuple[str, int, str]]:
    """i18n 迁移后仍以 Items.Add(UxText.Get(...)) 往列表里塞空态文案的行。"""
    rows: list[tuple[str, int, str]] = []
    for p in sorted(PAGES.glob("*.xaml.cs")):
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if not re.search(r"\.Items\.Add\(\s*UxText\.(?:Get|Format)\(", line):
                continue
            for key in LEGACY_LOCALIZED_LIST_PLACEHOLDER_KEYS:
                if f'"{key}"' in line:
                    rows.append((p.name, i, key))
    return rows


def test_localized_inline_list_placeholders_are_gone() -> None:
    """旧内联空态（本地化版本）已由共享 StateView 承载，预算 0 只降不涨。"""
    rows = _localized_list_placeholders()
    assert len(rows) <= LEGACY_LOCALIZED_LIST_PLACEHOLDER_BUDGET, (
        f"旧式本地化列表占位又回来了（{len(rows)} 条）：" + " | ".join(f"{p}:{ln}:{k}" for p, ln, k in rows[:8])
    )


# ---- 门自测：反例必须红、干净样本放行 ----

def _el(markup: str) -> ET.Element:
    return ET.fromstring(markup)


def test_design_gate_counterexamples_are_classified() -> None:
    # Title V6：脏样本（静态 Text / 读屏名 / resw）被抓，干净 H1 放行。
    bad_title = _el('<TextBlock Style="{StaticResource TitleTextBlockStyle}" Text="装配视图（V6-62 · nf-assembly-view/1）" />')
    assert _title_v6_violations(bad_title, "P.xaml", {}, {})
    bad_name = _el('<TextBlock Style="{StaticResource TitleTextBlockStyle}" Text="装配视图" AutomationProperties.Name="V6-62" />')
    assert _title_v6_violations(bad_name, "P.xaml", {}, {})
    bad_res = _el('<TextBlock xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" x:Uid="P_Title" Style="{StaticResource TitleTextBlockStyle}" Text="装配视图" />')
    assert _title_v6_violations(bad_res, "P.xaml", {"P_Title.Text": "装配视图（V6-62）"}, {"P_Title.Text": "V6-62 Assembly"})
    clean_title = _el('<TextBlock Style="{StaticResource TitleTextBlockStyle}" Text="装配视图：一屏看全输入、做法、运行、产物与交付" />')
    assert not _title_v6_violations(clean_title, "P.xaml", {"P_Title.Text": "装配视图"}, {"P_Title.Text": "Assembly View"})

    # PageHeader：非 TitleTextBlockStyle 的正文不算页头。
    assert not _headers(_el('<TextBlock Text="装配视图" />'))
    assert len(_headers(clean_title)) == 1

    # 空状态 CTA：只有说明文字 → 红；带 Click 的按钮/链接 → 通过；带 ActionInvoked 的 StateView → 通过。
    no_cta = _el('<StackPanel xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" x:Name="EmptyStatePanel"><TextBlock Text="还没有生产单" /></StackPanel>')
    assert not _empty_container_has_cta(no_cta)
    with_button = _el('<StackPanel xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" x:Name="EmptyStatePanel"><Button Content="新建生产单" Click="OnCreate" /></StackPanel>')
    assert _empty_container_has_cta(with_button)
    with_link = _el('<StackPanel xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" x:Name="EmptyStatePanel"><HyperlinkButton x:Name="EmptyStateCta" Content="新建生产单" Click="OnEmptyStateCta" /></StackPanel>')
    assert _empty_container_has_cta(with_link)
    with_state = _el('<StackPanel xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" x:Name="EmptyStatePanel"><StateView ActionInvoked="OnEmptyAction" /></StackPanel>')
    assert _empty_container_has_cta(with_state)
    dead_cta = _el('<StackPanel xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" x:Name="EmptyStatePanel"><Button Content="新建" IsEnabled="False" Click="OnCreate" /></StackPanel>')
    assert not _empty_container_has_cta(dead_cta)
    assert len(_empty_containers(no_cta)) == 1


# ---- UX P0-6 收口：82 页每页恰好 1 个 Accent 主 CTA（必须可点、有文案、有真实处理器） ----

PRIMARY_STYLE = "AccentButtonStyle"
# 主色候选不能改名绕过：Workbench 的 WbPrimaryButton 已收口为唯一 AccentButtonStyle。
_OTHER_PRIMARY_STYLE = re.compile(r"(Accent|Primary|DefaultButton)", re.I)


def _page_code(page: Path) -> str:
    return "\n".join(
        c.read_text(encoding="utf-8", errors="ignore")
        for c in sorted(PAGES.glob(page.stem + "*.cs"))
    )


def _accent_ctas(root: ET.Element) -> list[ET.Element]:
    return [el for el in root.iter() if PRIMARY_STYLE in (el.get("Style") or "")]


def _has_accent_label(page: Path, el: ET.Element, zh: dict[str, str], en: dict[str, str]) -> bool:
    content = (el.get("Content") or "").strip()
    if _is_static(content) and content:
        return True
    uid = el.get(X_NS + "Uid") or ""
    if uid and (zh.get(uid + ".Content", "").strip() or en.get(uid + ".Content", "").strip()):
        return True
    name = el.get(X_NS + "Name") or ""
    return bool(name) and bool(re.search(re.escape(name) + r"\s*\??\.\s*Content\s*=\s*[^;]+;", _page_code(page)))


def _accent_cta_problems(page: Path, el: ET.Element, zh: dict[str, str], en: dict[str, str]) -> list[str]:
    name = el.get(X_NS + "Name") or el.get(X_NS + "Uid") or "?"
    problems: list[str] = []
    if _local(el) != "Button":
        problems.append(f"{page.name}:{name}=不是 Button（{_local(el)}）")
    if (el.get("IsEnabled") or "").strip().lower() == "false":
        problems.append(f"{page.name}:{name}=主 CTA 被禁用")
    if not _has_accent_label(page, el, zh, en):
        problems.append(f"{page.name}:{name}=主 CTA 没有用户可见文案")
    click = (el.get("Click") or "").strip()
    command = (el.get("Command") or "").strip()
    if not click and not command:
        problems.append(f"{page.name}:{name}=主 CTA 没有 Click/Command")
    elif click and not re.search(r"\b" + re.escape(click) + r"\s*\(", _page_code(page)):
        problems.append(f"{page.name}:{name}=Click {click} 在 code-behind 没有定义")
    return problems


def test_every_page_has_exactly_one_real_primary_accent_cta() -> None:
    """82 页每页恰好 1 个 AccentButtonStyle 的 Button：可点、未被禁用、有可见文案、Click 有真实处理器。

    这是 UX P0-6「每页一个主 CTA」的全站收口门；第一批 7 页的 BATCH_CTA 仍保留在 ux_states 里。
    另禁止其它带 Primary/Accent/DefaultButton 的样式另起一个主 CTA（Workbench 的 WbPrimaryButton 已收口）。
    """
    zh, en = _resw("zh-CN"), _resw("en-US")
    pages = _pages()
    assert len(pages) == PAGE_COUNT, f"Pages 数变了：{len(pages)}"
    missing: list[str] = []
    duplicates: list[str] = []
    bad: list[str] = []
    checked = 0
    for p in pages:
        root = ET.parse(p).getroot()
        ctas = _accent_ctas(root)
        if not ctas:
            missing.append(p.name)
            continue
        if len(ctas) != 1:
            duplicates.append(f"{p.name}:{len(ctas)}")
            continue
        checked += 1
        bad += _accent_cta_problems(p, ctas[0], zh, en)
        for el in root.iter():
            style = el.get("Style") or ""
            if not style or PRIMARY_STYLE in style:
                continue
            if _OTHER_PRIMARY_STYLE.search(style):
                bad.append(f"{p.name}:{el.get(X_NS + 'Name') or _local(el)} 另用主 CTA 样式 {style}")
    assert not missing, "没有 Accent 主 CTA 的页面：" + ", ".join(missing)
    assert not duplicates, "Accent 主 CTA 不唯一的页面：" + ", ".join(duplicates)
    assert not bad, "主 CTA 不是真实可点的主操作：" + " | ".join(bad[:12])
    assert checked == PAGE_COUNT == 82, f"已核对的主 CTA 页面数异常：{checked}"


def test_primary_cta_gate_counterexamples_are_red() -> None:
    clean = _el('<Button Style="{StaticResource AccentButtonStyle}" Content="Go" Click="OnNewOrder" />')
    assert len(_accent_ctas(_el('<Button Click="OnNewOrder" Content="Go" />'))) == 0
    assert len(_accent_ctas(clean)) == 1
    assert len(_accent_ctas(_el('<StackPanel><Button Style="{StaticResource AccentButtonStyle}" Content="A" /><Button Style="{StaticResource AccentButtonStyle}" Content="B" /></StackPanel>'))) == 2
    zh, en = _resw("zh-CN"), _resw("en-US")
    assert _accent_cta_problems(PAGES / "OrdersPage.xaml", clean, zh, en) == []
    dead = _el('<Button Style="{StaticResource AccentButtonStyle}" Content="Go" IsEnabled="False" Click="OnNewOrder" />')
    assert _accent_cta_problems(PAGES / "OrdersPage.xaml", dead, zh, en), "禁用按钮不能冒充主 CTA"
    nolabel = _el('<Button Style="{StaticResource AccentButtonStyle}" Click="OnNewOrder" />')
    assert _accent_cta_problems(PAGES / "OrdersPage.xaml", nolabel, zh, en), "无文案按钮不能冒充主 CTA"
    nolink = _el('<Button Style="{StaticResource AccentButtonStyle}" Content="Go" Click="OnNotDefinedAnywhere" />')
    assert _accent_cta_problems(PAGES / "OrdersPage.xaml", nolink, zh, en), "无处理器按钮不能冒充主 CTA"
    link = _el('<HyperlinkButton Style="{StaticResource AccentButtonStyle}" Content="Go" Click="OnNewOrder" />')
    assert _accent_cta_problems(PAGES / "OrdersPage.xaml", link, zh, en), "主 CTA 必须是 Button"
