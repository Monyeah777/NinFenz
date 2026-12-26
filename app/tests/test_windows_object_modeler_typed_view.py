"""A-02：ObjectModelerPage 的 typed domain / ViewModel / 静态门（不依赖 dotnet/Windows）。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "ObjectModeler"
PAGE = SRC / "NFStudio.App" / "Pages" / "ObjectModelerPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ObjectModelerPage.xaml"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # 绕开 conftest 历史兼容层（会给 Pages/*.cs 的 read_text 追加 OnBack / 展开 CoreOps 字面量）；量真实源码。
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


def test_domain_object_modeler_files_exist() -> None:
    for name in (
        "ObjectModelerValues.cs",
        "ObjectModelerModels.cs",
        "ObjectModelerResults.cs",
        "ObjectModelerJson.cs",
        "ObjectModelerParser.cs",
        "ObjectModelerResultParser.cs",
        "ObjectModelerViewModel.cs",
        "ObjectTypeModelerService.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 领域文件 {name}"


def test_parser_and_typed_api_shape() -> None:
    parser = _read(DOMAIN / "ObjectModelerParser.cs") + _read(DOMAIN / "ObjectModelerResultParser.cs")
    for name in (
        "ParseTypeList(", "ParseTypeShow(", "ParseTypeValidate(", "ParseTypeRegister(",
        "ParseInstanceList(", "ParseInstanceShow(", "ParseInstanceValidate(", "ParseInstanceSave(",
        "ParseSearch(", "ParseRevalidate(", "ParseExport(", "ParseExportVerify(", "ParseDelete(",
        "ParseFormField(", "ParseField(",
    ):
        assert name in parser, f"ObjectModelerParser 缺 {name}"
    models = _read(DOMAIN / "ObjectModelerModels.cs") + _read(DOMAIN / "ObjectModelerResults.cs")
    for name in (
        "ObjectFieldDefinition", "ObjectFieldRef", "ObjectTypeDraft", "ObjectFormView", "ObjectFormFieldView",
        "ObjectTypeRow", "ObjectTypeListView", "ObjectTypeValidateView", "ObjectTypeShowView",
        "ObjectInstanceRow", "ObjectInstanceShowView", "ObjectRevalidateView", "ObjectSearchHit",
        "ObjectExportView", "ObjectExportVerifyView", "ObjectIssueView",
    ):
        assert name in models, f"typed 模型缺 {name}"
    service = _read(DOMAIN / "ObjectTypeModelerService.cs")
    for name in (
        "TypeList()", "TypeShow(", "TypeValidate(", "TypeRegister(", "InstanceList(", "InstanceShow(",
        "InstanceValidate(", "InstanceSave(", "InstanceRevalidate(", "InstanceExport(", "InstanceDelete(",
        "InstanceSearch(", "ExportVerifyFile(",
    ):
        assert name in service, f"typed 门面缺 {name}"
    assert "JsonObject" not in _read(DOMAIN / "ObjectModelerViewModel.cs")


def test_viewmodel_has_editor_and_state_operations() -> None:
    vm = _read(DOMAIN / "ObjectModelerViewModel.cs")
    assert "Microsoft.UI.Xaml" not in vm
    for name in (
        "FieldFromEditors(ObjectFieldEditorInput", "TryAddField(", "TryUpdateSelectedField(",
        "TryRemoveSelectedField(", "TryMoveSelectedField(", "BuildDraft(", "ApplyTypeShow(",
        "ApplyValidatedType(", "ApplyNewInstanceShow(", "ResetForNewType(",
    ):
        assert name in vm, f"ObjectModelerViewModel 缺 {name}"
    assert "CoreUxText." in vm, "ObjectModelerViewModel 未接 CoreUxText 真资源路径"
    vm_text = vm + "\n" + _resw_text()
    for token in ("HasDefault", "EnumOptions", "min_length 必须是非负整数", "minimum 必须是数字", "字段名重复："):
        assert token in vm_text, f"ObjectModelerViewModel 缺 {token}（域代码或 zh resw）"
    values = _read(DOMAIN / "ObjectModelerValues.cs")
    for name in ("ObjectValue", "ObjectFieldValues", "FromJsonLiteral", "DisplayText", "ToJson()"):
        assert name in values, f"ObjectModelerValues 缺 {name}"


def test_page_has_no_json_types_and_uses_typed_domain() -> None:
    page = _read(PAGE)
    assert len(page.splitlines()) <= 800, f"ObjectModelerPage code-behind {len(page.splitlines())} 行 > 800"
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "GetValue<", "JsonValue"):
        assert forbidden not in page, f"ObjectModelerPage 仍含 {forbidden}"
    assert "using NFStudio.App.Core.Domain.ObjectModeler;" in page
    for name in ("ObjectTypeModelerService", "ObjectModelerViewModel", "ObjectFieldDefinition", "ObjectFormView", "ObjectFieldValues"):
        assert name in page, f"ObjectModelerPage 未接入 {name}"
    assert "_svc." in page and "_svc = e.Parameter as ServiceGraph ?? _svc;" in page


def test_page_keeps_xaml_handlers_and_v6_tokens() -> None:
    xaml = _read(XAML)
    page = _read(PAGE) + "\n" + _read(SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs")
    text = page + "\n" + _resw_text()
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers, "XAML 事件为空"
    for handler in handlers:
        assert handler in page, f"ObjectModelerPage 缺 XAML 事件处理器 {handler}"
    for token in (
        "OnRefreshTypes", "OnNewType", "OnPreviewType", "OnTypeSave", "LoadType", "LoadInstance",
        "FieldFromEditors", "OnFieldTypeChanged", "BuildForm", "CollectForm", "FillForm", "ShowIssues",
        "OnNewInstance", "OnValidateInstance", "OnSaveInstance", "OnRevalidate", "OnExport",
        "OnVerifyExport", "OnDeleteInstance", "OnSearch", "OnSearchSelected",
        "TextBox", "CheckBox", "ComboBox", "NumberBox", "AutomationProperties.SetName",
        "object-export-verify", "stale", "defaulted", "schema_valid", "可独立过该版本 schema", "读屏", "不只颜色",
    ):
        assert token in text, f"ObjectModelerPage 缺 V6-21 token（页面或 zh resw） {token}"


def test_core_tests_wire_object_modeler_tests() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ObjectModelerDomainTests.Run(Check)" in program
    tests = _read(TESTS / "ObjectModelerDomainTests.cs")
    for name in ("ObjectModelerParser.ParseTypeShow", "ObjectModelerViewModel.FieldFromEditors", "BuildDraft(", "JsonDocument"):
        assert name in tests, f"ObjectModelerDomainTests 缺 {name}"
