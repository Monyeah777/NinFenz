"""A-02：DatasetPage 接入 typed DatasetPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁三件事：
1. DatasetPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/GetValue</System.Text.Json）。
2. 读/展示/操作路径全部经 Domain/Dataset 的 typed view model（列表/详情/校验/写操作/换数据/重装配/清单）。
3. XAML 控件名/事件/文案锚点保持不变，core 测试接线存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Dataset"
PAGE = SRC / "NFStudio.App" / "Pages" / "DatasetPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "DatasetPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


_RES_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _zh_copy(page_text: str) -> str:
    """DatasetPage 引用的 zh-CN 资源文案（旧中文锚点改从 resw 读；不放松断言）。"""
    tree = ET.parse(SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}
    keys = sorted(set(_RES_REF.findall(page_text)))
    missing = [k for k in keys if k not in zh]
    assert not missing, f"DatasetPage 引用的 resw key 在 zh-CN 缺失：{missing}"
    assert keys, "DatasetPage 未接入 UxText/resw"
    return "\n".join(zh[k] for k in keys)


def test_dataset_domain_files_exist() -> None:
    for name in (
        "DatasetViews.cs",
        "DatasetText.cs",
        "DatasetDraft.cs",
        "DatasetViewParser.cs",
        "DatasetPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Dataset typed 领域文件 {name}"


def test_dataset_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"DatasetPage.xaml.cs 仍含 {forbidden}"
    # 旧的本地 JSON 解析 helper 不应回潮。
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page


def test_dataset_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "DatasetPageViewModel",
        "DatasetDraftBuilder.Contract",
        "DatasetDraftBuilder.Binding",
        "DatasetContractDraft",
        "DatasetBindingDraft",
        "DatasetDataCheckView",
        "DatasetResolvedView",
        "DatasetIssue",
        "DatasetText.",
        "_vm.",
        "_vm.DatasetVerify(",
        "_vm.Reassemble(",
        "_vm.Manifest(",
    ):
        assert needle in page, f"DatasetPage 未接 typed view model：{needle}"

    vm = _read(DOMAIN / "DatasetPageViewModel.cs")
    for method in (
        "ContractList(", "ContractShow(", "ContractValidate(", "ContractRegister(",
        "ValidateDataWithDraft(", "ValidateData(", "Import(", "DatasetList(", "DatasetShow(",
        "DatasetVerify(", "SlotList(", "SlotShow(", "SlotSave(", "BindingValidate(",
        "BindingSave(", "BindingList(", "BindingShow(", "SwapPreview(", "SwapApply(",
        "Reassemble(", "OutputSave(", "Manifest(",
    ):
        assert "public DatasetCall<" in vm and method in vm, f"DatasetPageViewModel 缺方法 {method}"
    assert "CoreResponse" in vm and "DatasetService" in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_dataset_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Dataset 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
    views = texts["DatasetViews.cs"]
    for name in (
        "DatasetIssue", "DatasetContractListItem", "DatasetContractColumnView",
        "DatasetContractShowView", "DatasetDataCheckView", "DatasetImportView",
        "DatasetShowView", "DatasetVerifyView", "DatasetSlotShowView", "DatasetBindingShowView",
        "DatasetBindingCheckView", "DatasetResolvedView", "DatasetSwapPreviewView",
        "DatasetReassembleView", "DatasetOutputSaveView", "DatasetManifestView",
    ):
        assert name in views, f"DatasetViews 缺 typed view {name}"
    draft = texts["DatasetDraft.cs"]
    assert "JsonSerializer.Deserialize<T>" in draft
    vm_text = texts["DatasetPageViewModel.cs"]
    assert "DatasetJson.ToObject" in vm_text
    parser = texts["DatasetViewParser.cs"]
    for name in ("ContractList(", "DatasetList(", "SlotList(", "BindingList("):
        assert name in parser, f"DatasetViewParser 缺 {name}"
    assert "read_rendered" not in parser.lower()


def test_dataset_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    xaml = _read(XAML)
    copy = _zh_copy(_read(PAGE))
    for handler in (
        "OnBack", "OnContractSelected", "OnContractKeyDown", "OnRefreshContracts",
        "OnNewContract", "OnValidateContract", "OnSaveContract", "OnBrowseData",
        "OnValidateData", "OnImport", "OnRefreshDatasets", "OnVerifyDataset",
        "OnDatasetSelected", "OnDatasetKeyDown", "OnRefreshSlots", "OnSlotSave",
        "OnSlotSelected", "OnSlotKeyDown", "OnBindingSelected", "OnBindingKeyDown",
        "OnRefreshBindings", "OnNewBinding", "OnValidateBinding", "OnSaveBinding",
        "OnSwapPreview", "OnSwapApply", "OnReassemble", "OnSaveOutput", "OnManifest",
    ):
        assert handler in xaml, f"DatasetPage.xaml 缺事件 {handler}"
        assert handler in page, f"DatasetPage 缺处理器 {handler}"
    for anchor in (
        "BuildContractDraft", "BuildBindingDraft", "ShowIssues", "ResolvedText",
        "ConfirmCheck", "AutomationProperties", "LiveSetting", "读屏", "不只颜色",
        "dataset_digest", "rows_digest", "schema_digest", "output_digest", "binding_digest",
        "n/a", "(未就绪)",
    ):
        assert anchor in page or anchor in xaml or anchor in copy, f"DatasetPage 缺旧文案/行为锚点 {anchor}"


def test_dataset_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "DatasetViewTests.Run(Check)" in program
    tests = _read(TESTS / "DatasetViewTests.cs")
    for needle in (
        "DatasetDraftBuilder.Contract", "DatasetDraftBuilder.Binding", "DatasetJson.ToJsonText",
        "DatasetText.IssueLine", "DatasetText.ResolvedText", "DatasetText.ReassembleText",
        "DatasetText.SwapPreviewText", "DatasetText.ManifestText", "DatasetViewParser.ContractList",
    ):
        assert needle in tests, f"DatasetViewTests 未覆盖 {needle}"
