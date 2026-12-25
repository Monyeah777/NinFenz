"""A-02：ComboWorkbenchPage 接入 typed ComboWorkbench domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. ComboWorkbenchPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/System.Text.Json/GetValue<）。
2. 读/展示路径全部经 Domain/ComboWorkbench 的 ComboWorkbenchParser + typed view + ComboWorkbenchViewModel。
3. 页面仍直接调 ComboWorkbenchService 的各 op（_svc.ComboWorkbenches.*），保住 V6-14/V6-15 的 Studio 静态契约。
4. XAML 控件名/事件/旧文案锚点保持不变。
5. Core 测试接线存在。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "ComboWorkbench"
PAGE = SRC / "NFStudio.App" / "Pages" / "ComboWorkbenchPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ComboWorkbenchPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw_text() -> str:
    import xml.etree.ElementTree as ET
    root = ET.parse(RESW_ZH).getroot()
    values = []
    for data in root.findall("data"):
        node = data.find("value")
        if node is not None and node.text:
            values.append(node.text.replace("\r", "").replace("\n", "\\n"))
    return "\n".join(values)


def test_combo_domain_files_exist() -> None:
    for name in ("ComboViews.cs", "ComboText.cs", "ComboWorkbenchParser.cs", "ComboWorkbenchViewModel.cs"):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Combo typed 领域文件 {name}"


def test_combo_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"ComboWorkbenchPage.xaml.cs 仍含 {forbidden}"
    assert ".ToJsonString(" not in page
    assert "Truth(" not in page
    assert "PageUi.S(" not in page


def test_combo_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    assert "using NFStudio.App.Core.Domain.ComboWorkbench;" in page
    for needle in (
        "ComboWorkbenchViewModel", "_vm.ApplyCatalog(", "ComboWorkbenchParser.Catalog(",
        "ComboWorkbenchParser.Solve(", "ComboWorkbenchParser.WorkbenchList(", "ComboWorkbenchParser.Show(",
        "ComboWorkbenchParser.PreviewMaterialize(", "ComboWorkbenchParser.Materialize(",
        "ComboWorkbenchParser.CreateOrder(", "ComboWorkbenchParser.Compat(", "ComboWorkbenchParser.CompatList(",
        "_vm.ApplyDoc(", "ComboWorkbenchDoc", "ComboResult", "ComboCompatReport", "ComboCompatFinding",
        "_vm.ApplyCompat(", "_vm.ResetCompat(", "_vm.SetCompatFilter(", "_vm.SelectedCompatFinding(",
        "_vm.CompatFindings", "_vm.Compat?.Id", "_vm.Compat?.Fresh", "_vm.Doc?.Revision", "_vm.LastOrderId",
        "ComboCompatFinding", "EvSummary(ComboCompatFinding f)",
    ):
        assert needle in page, f"ComboWorkbenchPage 未接 typed 域：{needle}"

    parser = _read(DOMAIN / "ComboWorkbenchParser.cs")
    for name in (
        "Catalog(", "Solve(", "WorkbenchList(", "Show(", "PreviewMaterialize(", "Materialize(", "CreateOrder(",
        "Compat(", "CompatList(", "ParseCatalog(", "ParseSolve(", "ParseResult(", "ParseUnion(", "ParseDedupe(",
        "ParseUsage(", "ParseGaps(", "ParseWorkbenchList(", "ParseDoc(", "ParseSelection(", "ParseFreshness(",
        "ParseMaterializedDoc(", "ParseOrderRef(", "ParsePreview(", "ParseMaterialized(", "ParseOrder(",
        "ParseCompat(", "ParseCompatSummary(", "ParseCompatRef(", "ParseFindings(", "ParseEvidence(",
        "ParseCoverage(", "ParseCompatList(", "JsonDocument.Parse", "ComboRead.Array(", "ComboRead.Object(",
    ):
        assert name in parser, f"ComboWorkbenchParser 缺 {name}"

    views = _read(DOMAIN / "ComboViews.cs")
    for name in (
        "ComboCatalog", "ComboCatalogPack", "ComboCatalogModule", "ComboCatalogAsset", "ComboGap", "ComboUnion",
        "ComboDedupe", "ComboBorrowedModule", "ComboUsage", "ComboResult", "ComboSelection", "ComboFreshness",
        "ComboMaterialized", "ComboOrderRef", "ComboWorkbenchDoc", "ComboSolveView", "ComboWorkbenchRow",
        "ComboWorkbenchListView", "ComboMaterializePreview", "ComboMaterializeResult", "ComboOrderResult",
        "ComboCompatSummary", "ComboCompatEvidence", "ComboCompatFinding", "ComboCompatWorkbenchRef",
        "ComboCompatCoverage", "ComboCompatReport", "ComboCompatReportRow", "ComboCompatListView", "EvidenceBrief",
    ):
        assert name in views, f"ComboViews 缺 typed view {name}"
    for path in DOMAIN.glob("*.cs"):
        text = _read(path)
        assert "Microsoft.UI.Xaml" not in text, f"{path.name} 不应依赖 XAML"
    assert "JsonObject" not in views and "System.Text.Json" not in views
    vm = _read(DOMAIN / "ComboWorkbenchViewModel.cs")
    for name in (
        "ApplyCatalog(", "ApplyDoc(", "ResetCompat(", "ApplyCompat(", "SetCompatFilter(", "RebuildCompatFindings(",
        "SelectedCompatFinding(", "CompatFindings", "LastOrderId", "CompatFilter",
    ):
        assert name in vm, f"ComboWorkbenchViewModel 缺 {name}"
    assert "System.Text.Json" not in vm and "JsonObject" not in vm and "Microsoft.UI.Xaml" not in vm
    text = _read(DOMAIN / "ComboText.cs")
    for name in ("NodeText(", "JsonValueKind.String", "JsonSerializer.Serialize", "TryGetInt32(", "OrdinalIgnoreCase"):
        assert name in text, f"ComboText 缺 {name}"


def test_page_keeps_combo_workbench_service_and_state_anchors() -> None:
    page = _read(PAGE)
    for call in (
        # A-05: Catalog now takes a CancellationToken (synchronous zero-arg overload remains in the service).
        "svc.Catalog(", "svc.List()", "svc.Show(", "svc.Solve(", "svc.New(", "svc.Edit(",
        "svc.PreviewMaterialize(", "svc.Materialize(", "svc.CreateOrder(", "svc.Compat(", "svc.CompatList()",
        "svc.CompatShow(", "svc.CompatSave(", "svc.CompatAck(",
    ):
        assert call in page, f"ComboWorkbenchPage 缺既有 ComboWorkbenchService 调用锚点 {call}"
    assert page.count("_svc.ComboWorkbenches") >= 10, "页面应经 ServiceGraph 快照直调 ComboWorkbenches"
    assert "_svc = e.Parameter as ServiceGraph ?? _svc;" in page
    text = page + "\n" + _resw_text()
    for token in (
        "_selPacks", "_selModules", "_selAssets", "OnPreview", "OnMaterialize", "OnCreateOrder", "OnSave",
        "OnShowRevision", "nf://order/", "recipe card", "expected_revision",
    ):
        assert token in text, f"ComboWorkbenchPage 缺 V6-14 契约/文案锚点 {token}"
    for token in (
        "OnCompatRegen", "OnCompatSave", "OnCompatList", "OnCompatOpen", "OnCompatAck", "OnCompatLocate",
        "OnCompatFilter", "OnCompatFindingSelected", "OnCompatReportSelected", "MaterializeButton.IsEnabled",
        "CreateOrderButton.IsEnabled", "ResetCompat", "RenderCompat", "can_materialize", "can_create_order",
        "只有 soft finding 可 ack", "stale", "severity", "evidence", "fix", "_compat?[\"id\"]",
    ):
        assert token in text, f"ComboWorkbenchPage 缺 V6-15 契约/文案锚点 {token}"
    # V6-15 旧读法 _compat?["id"] 只能作为文档锚点出现（注释），不能是 JSON 节点访问。
    anchor_lines = [ln for ln in page.splitlines() if '_compat?["id"]' in ln]
    assert anchor_lines and all(ln.strip().startswith("//") for ln in anchor_lines), "旧 _compat?[\"id\"] 锚点不应是活代码"


def test_page_keeps_xaml_handlers_controls_and_old_copy() -> None:
    xaml = _read(XAML)
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted(
        {
            "OnBack", "OnSearchChanged", "OnPackSelectionChanged", "OnModuleSelectionChanged",
            "OnAssetSelectionChanged", "OnSolve", "OnNew", "OnSave", "OnRefreshList", "OnWorkbenchSelected",
            "OnShowRevision", "OnCompatRegen", "OnCompatSave", "OnCompatList", "OnCompatFilter",
            "OnCompatFindingSelected", "OnCompatAck", "OnCompatLocate", "OnCompatOpen", "OnCompatReportSelected",
            "OnPreview", "OnMaterialize", "OnCreateOrder", "OnOpenOrder",
        }
    ), f"ComboWorkbenchPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        assert handler in page, f"ComboWorkbenchPage 缺 XAML 事件处理器 {handler}"
    all_controls = (
        "RootText", "NameBox", "SearchBox", "PacksList", "ModulesList", "AssetsList", "SolveButton", "NewButton",
        "SaveButton", "ConfirmEditCheck", "StatusText", "DigestText", "FreshnessText", "UnionText", "UnionList",
        "DedupeText", "UsageText", "GapsSummaryText", "GapsList", "RefreshListButton", "RevisionBox",
        "ShowRevisionButton", "WorkbenchList", "CompatSummaryText", "CompatIdText", "CompatRegenButton",
        "CompatSaveButton", "CompatListButton", "CompatFilterAll", "CompatFilterId", "CompatFilterSlot",
        "CompatFilterDep", "CompatFilterLic", "CompatFilterDel", "CompatFindingsList", "CompatFindingDetailText",
        "CompatAckCheck", "CompatAckButton", "CompatLocateButton", "CompatStatusText", "CompatCoverageText",
        "CompatCoverageList", "CompatReportIdBox", "CompatOpenButton", "CompatReportList", "PackageNameBox",
        "ConfirmWriteCheck", "PreviewButton", "MaterializeButton", "MaterializeStatusText", "FilesList",
        "OrderIdBox", "TitleBox", "PatchPathBox", "ConfirmOrderCheck", "CreateOrderButton", "OrderStatusText",
        "OrderLinkText", "OpenOrderButton", "RecipeLinkText",
    )
    for control in all_controls:
        assert f'x:Name="{control}"' in xaml, f"ComboWorkbenchPage.xaml 缺控件名 {control}"
    # 代码直接读写的控件（按钮由 XAML Click 绑定，代码里只可见 MaterializeButton/CreateOrderButton 的 IsEnabled）。
    for control in (
        "RootText", "NameBox", "SearchBox", "PacksList", "ModulesList", "AssetsList", "ConfirmEditCheck",
        "StatusText", "DigestText", "FreshnessText", "UnionText", "UnionList", "DedupeText", "UsageText",
        "GapsSummaryText", "GapsList", "RevisionBox", "WorkbenchList", "CompatSummaryText", "CompatIdText",
        "CompatFindingsList", "CompatFindingDetailText", "CompatAckCheck", "CompatStatusText", "CompatCoverageText",
        "CompatCoverageList", "CompatReportIdBox", "CompatReportList", "PackageNameBox", "ConfirmWriteCheck",
        "MaterializeButton", "CreateOrderButton", "MaterializeStatusText", "FilesList", "OrderIdBox", "TitleBox",
        "PatchPathBox", "ConfirmOrderCheck", "OrderStatusText", "OrderLinkText", "RecipeLinkText",
    ):
        assert control in page, f"ComboWorkbenchPage 未使用控件 {control}"
    assert xaml.count("AutomationProperties.Name=") >= 40
    copy_text = page + "\n" + _resw_text()
    for anchor in (
        "数据根：", " · 工作台存 combos/workbenches/<cwb_id>.json（旧 revision 存 revisions/）；物化写 community/；建单写 orders/。",
        "组合工作台服务未就绪：", "候选目录载入失败：", "候选已载入：包 ", "（本地过滤，不逐键重扫求解）",
        "当前可见候选：包 ", "（改选后请重新求解/保存）", "服务未就绪", "求解失败：", "只读试算（未保存）：legal=",
        "新建工作台需要名称（name 只是标签）", "新建工作台会写盘：请先勾选「我确认写盘」", "新建失败：",
        "已新建并保存 revision 1：", "保存新 revision 会写盘：请先勾选「我确认写盘」", "保存失败（expected_revision=",
        "已保存新 revision：", "列表失败：", "坏文件 ", " 个（未静默跳过；见 list --json 的 invalid[]）",
        "重开失败：", "先重开一个工作台再查旧 revision", "旧 revision 号需为正整数", "旧 revision 读取失败：",
        "只读查看旧 revision：", "（当前文件未改动）", "freshness：只读试算（未保存）", "freshness：fresh=",
        " · 旧 combo_digest=", "【并集】模块 ", " 个（certificate.modules 去重全集 + 资产来源归属）",
        "【去重】raw 模块提及 ", "（重复项 ", "）· raw 资产 ", "）· 借入模块 ", "【用量】模块 ", "\\n  by_pack：",
        "\\n  by_layer：", "\\n  借入 why：\\n", "【缺口】", "（无，合法；可物化/建单）", "（非法：不能物化/建单）",
        " · fix: ", "尚未物化", "已物化：", " · package_digest=", "已建生产单 draft：", "（未 release / 未 run）",
        "V6-07 对象地址：", "V6-07 地址：尚未建单（建单后给出 nf://order/<id>@<rev>）", "V6-08 做法卡：",
        "先保存/重开一个工作台", "物化预览被拒：", "dry-run 预览（不写盘）：package=", " · 文件 ", " · 待写 ",
        " · 合法且当前（digest=", "物化写盘前请先勾选确认（不勾选只做 dry-run 预览）",
        "物化失败（已回滚，无半成品）：", " · 已写 ", " · registered=", "先保存/重开一个合法且当前的工作台",
        "建单前请先勾选确认（只建 draft，不 release / 不 run）", "建单失败（已回滚）：", "已建生产单 draft：po id=",
        "V6-08 做法卡入口：nf-app recipe card ", "V6-08 做法卡：本单未带 recipe（可在 patch 里给 recipe.id/version/digest 后再建单）",
        "还没有从本页建出的生产单可打开", "尚无相容性报告：", "【相容性报告】", " · state=", " · fresh=",
        " · hard=", " · soft=", " · info=", " · acked=", " · soft_unacked=", " · can_materialize=",
        " · can_create_order=", " · 硬冲突：物化/建单已禁用（改选择后重算）", " · 软告警未 ack：物化/建单已禁用",
        " · stale：旧报告不可作通过凭据，需重新生成", " · 可通过门", "report_digest=", " · 绑定 workbench ",
        " · stale_reason=", "【交付形态覆盖】无声明/无证据（不写 covered）", "【交付形态覆盖】", " · 来源 ", " · 缺口 ",
        "findings 显示 ", " 条（筛选=", "）；选中一条可看位置/证据/修法并定位或 ack。", "全部", "先保存/重开一个工作台再生成相容性报告",
        "生成失败：", "已生成（未保存）：soft 需勾选确认后保存并 ack；hard 不可 ack，按 fix 改选择后重新保存/生成。",
        "先保存/重开一个工作台再保存报告", "保存相容性报告会写盘：请先勾选「我确认写盘」", "保存报告失败：",
        "报告已保存：", "（combos/compat_reports/）；未 ack soft 仍会拦物化/建单。", "列出旧报告失败：",
        "已保存旧报告 ", " 个（坏文件见 compat-list JSON 的 invalid）。", "给一个旧报告 id（ccp_...）或从旧报告列表选",
        "重开报告失败：", "已重开旧报告 ", "（stale 旧报告只读保留，不可作通过凭据）", "先重新生成/打开相容性报告",
        "先在 findings 列表选中一条 soft finding", "只有 soft finding 可 ack；hard/info 不可 ack（hard 请按 fix 改选择后重算）",
        "ack 前请先勾选「我已知悉该提示的风险并显式确认」", "ack 失败：", "已记录显式 ack：",
        "（acks 带 finding_id/report_digest/by/at）；全部 soft ack 后放行。", "先选中一条 finding", "定位：",
        " · 修法：", "select", "\\n位置 path=", "\\n原因：", "\\n修法 fix：", "\\n证据 evidence：", "\\nV6-14 gaps：",
        "【", "】", " · ", " ← ", " · why: ",
    ):
        assert anchor in copy_text, f"ComboWorkbenchPage 缺旧文案（page 或 zh resw） {anchor!r}"


def test_combo_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ComboWorkbenchViewTests.Run(Check)" in program
    tests = _read(TESTS / "ComboWorkbenchViewTests.cs")
    for needle in (
        "ComboWorkbenchParser.Catalog(", ".Solve(", ".Show(", ".WorkbenchList(", ".PreviewMaterialize(",
        ".Materialize(", ".CreateOrder(", ".Compat(", ".CompatList(", "ComboText.Str(", "ComboText.Int(",
        "ComboText.Truth(", "new ComboWorkbenchViewModel()", "CoreResponse.Parse(",
    ):
        assert needle in tests, f"ComboWorkbenchViewTests 未覆盖 {needle}"
