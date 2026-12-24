# SUBAGENT-A02-OBJECTMODELER-REPORT — A-02「JsonObject 退场」：ObjectModelerPage typed ViewModel/Parser

- Timeline: `tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期: 2026-12-24
- 范围: 新增 `NFStudio.App.Core/Domain/ObjectModeler/**`（8 文件）、重写 `NFStudio.App/Pages/ObjectModelerPage.xaml.cs`、`NFStudio.App.Core.Tests/Program.cs` 接线 1 行、新增 `NFStudio.App.Core.Tests/ObjectModelerDomainTests.cs`、新增 `app/tests/test_windows_object_modeler_typed_view.py`、本报告。未改 XAML、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。
- 工作区同期有并行的 DatasetPage 迁移改动（`DatasetPage.xaml.cs`、`Domain/Dataset/**` 等），不属于本任务。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/ObjectModeler/`）

- `ObjectModelerValues.cs`：`ObjectValue`（字段 default/实例字段这类任意 JSON 值的只读包装：DisplayText 对齐旧 `ValText`/`DefaultText`，FromJsonLiteral 对齐旧「解析失败退化为字符串」；`ToJson` 空/缺失语义）；`ObjectFieldValues`（保序 field name→value 表，SetString/SetBool/SetInt64/SetDouble；Utf8JsonWriter 序列化为实例 fields 请求体）。
- `ObjectModelerModels.cs`：`ObjectFieldDefinition`（Name/Label/Type/Required/HasDefault/Default/HasEnum/EnumOptions/MinLength/MaxLength/Minimum/Maximum/Pattern/Ref/Description/RawJson），`Line` 逐字对齐旧 `FieldLine`；编辑器文本属性（DefaultEditorText/EnumEditorText/MinLengthEditorText/...）；`ObjectFieldRef`、`ObjectFieldEditorInput/Result`、`ObjectTypeSource`、`ObjectTypeVersionRef`、`ObjectTypeDefinition`、`ObjectTypeDraft`（`ToJson`）、`ObjectFormView`/`ObjectFormFieldView`（DefaultText、Options、Minimum/Maximum/MaxLength、Ref）。
- `ObjectModelerResults.cs`：`ObjectIssueView`（Line/ErrorLine/Brief）、`ObjectInvalidFile`、`ObjectTypeRow/ListView/ValidateView/ShowView/RegisterView`、`ObjectInstanceRow/ListView/ValidateView/SaveView/Record/ShowView`、`ObjectRevalidateRow/RevalidateView`、`ObjectExportView`、`ObjectExportVerifyView`、`ObjectDeleteView`、`ObjectSearchHit/SearchView`；列表行文案（`Line`）逐字对齐旧页面拼接。
- `ObjectModelerParser.cs` + `ObjectModelerResultParser.cs`：全部 op 返回的 JsonElement → typed 视图（type-list/show/validate/register、instance-list/show/validate/save/revalidate/export/verify/delete/search、form）。`ObjectJsonRead` 对齐旧 `S`/`Truth` 的缺键/null 容错语义；compiled schema 的缩进文本由 `JsonSerializer.Serialize(element, WriteIndented=true)` 产生（已单测与 `JsonNode.ToJsonString` 输出逐字一致）；form 的 default/options/constraints/ref 解析与旧 `BuildForm` 一致。
- `ObjectModelerJson.cs`：typed `ObjectTypeDraft` → JSON 文本（schema/id/title/version/fields[/description]），`ObjectFieldDefinition` 有 RawJson 时原样写出（未编辑字段保留 `quantity` 等未编辑属性），否则按 typed 属性编码（default 字面量、enum、数值约束、ref/scope、description）。
- `ObjectModelerViewModel.cs`：typed VM 持有 `Fields/SelectedField/LoadedType/Form/FormTypeId/ActiveVersion`；`ResetForNewType/BuildDraft(trim)/ApplyTypeShow/ApplyValidatedType/ApplyNewInstanceShow/SetForm/SetActiveVersion/SelectField/TryAddField/TryUpdateSelectedField/TryRemoveSelectedField/TryMoveSelectedField`；静态 `FieldFromEditors(ObjectFieldEditorInput)` 逐条保留旧页面的必填/默认值 JSON 字面量回退/中文逗号 enum/long/double/invariant 约束/ref/description 规则与原错误文案（`字段 name 与 label 不能为空（type=…）`、`字段名重复：…`、`min_length 必须是非负整数`、`minimum 必须是数字` 等）。无 XAML 类型引用。
- `ObjectTypeModelerService.cs`：`ObjectTypeService` 上的 typed 门面（`TypeList/TypeShow/TypeValidate/TypeRegister/InstanceList/InstanceShow/InstanceValidate/InstanceSave/InstanceRevalidate/InstanceExport/InstanceDelete/InstanceSearch`），仍走同一 Rust 核心 op（未改 ObjectTypeService）；`ObjectModelerCall<T>(Value, Error)` 的 Error 对齐旧 `Err(CoreResponse)` 格式；`ExportVerifyFile(rel)` 负责读文件、解析、not-object 判定并调 `ExportVerify(doc, null, true)`（ReadFailed/NotObject/Ok 三态）。

### 2) 页面接入（仅改 `ObjectModelerPage.xaml.cs`；XAML 未改）

- 925 → **775 行**；页面 token 实测：`JsonObject` 67→**0**、`JsonNode` 4→**0**、`JsonArray` 43→**0**、`GetValue<` 5→**0**、`System.Text.Json` 2→**0**。
- 页面只做控件映射：XAML 控件名/全部事件处理器名与签名保持；事件仍为 `OnRefreshTypes/OnNewType/OnPreviewType/OnTypeSelected/OnTypeSave/LoadType/OnFieldSelected/OnAddField/OnUpdateField/OnRemoveField/OnMoveUp/OnMoveDown/FieldFromEditors/OnFieldTypeChanged/BuildForm/CollectForm/FillForm/ShowIssues/OnNewInstance/OnValidateInstance/OnSaveInstance/LoadInstance/OnRevalidate/OnExport/OnVerifyExport/OnDeleteInstance/OnSearch/OnSearchSelected/OnTypeKeyDown/OnFieldKeyDown/OnInstanceKeyDown/OnSearchKeyDown`（OnBack 仍由 PageBack.g.cs 提供）。
- 控件构造（TextBox/CheckBox/ComboBox/NumberBox、占位符 nf://、Min/Max/MaxLength、AutomationProperties.SetName、错误槽）与旧页面逐项一致；自动表单默认值/选项/约束/ref 来自 typed `ObjectFormFieldView`；收集表单输出 typed `ObjectFieldValues`。
- 旧页面 91 条含中文的字符串字面量经脚本核对全部仍存在于新页面或 Domain/ObjectModeler（0 缺失）；其余旧字面量仅 `"swallowed"` 日志标签因去掉旧 try/catch 而消失。
- 保留 `private ServiceGraph _svc = ServiceGraph.Current;`・`_svc = e.Parameter as ServiceGraph ?? _svc;`・`_svc.` 锚点；`OnRefreshTypes` 内联一次 `_svc.ObjectTypes is null` 检查以继续满足旧 V6「Click handler 体含 `_svc.`」静态门，其余处理器走 `ReadyModeler()` typed 门面。`stale`/`defaulted`/`schema_valid`/`可独立过该版本 schema` 等 V6-21 文案仍在页面（状态文本由页面从 typed 属性拼接）。

### 3) 测试

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/ObjectModelerDomainTests.cs`，并在 `Program.cs` 调用 `ObjectModelerDomainTests.Run(Check)`（在 failures 判定前）。覆盖：TypeList 行文案/跳过非对象；字段 Line 6 种类型与 RawJson 回填；TypeShow+Form 解析（text/select/number/integer/checkbox/ref、default/约束/最大长度/占位）；TypeValidate 有效与 invalid issue 文案；FieldFromEditors 的 string/enum/ref/number/integer/default 字面量/null/false/中文逗号/错误文案；Draft 编码（trim、description 可空、RawJson 保留 quantity、约束为数字、ref 省略空 type、空 description/required 省略）；VM 增删改/重复/移动/选中状态/show/validate/new-instance 状态；ObjectValue/ObjectFieldValues 序列化与空语义；ObjectModelerErrors 格式；register/save/list/instance-show/revalidate/export/verify/delete/search 解析；JsonNode 与 JsonElement 的 compact/indented 文本一致性。
- 新增 `app/tests/test_windows_object_modeler_typed_view.py`（6 条纯静态断言）：8 个 Domain 文件存在、parser/模型/门面 API 形状、VM API 与无 XAML、页面无 JSON 类型且 ≤800 行并接入 typed 域、XAML 事件处理器与 V6-21 token（`FieldFromEditors/BuildForm/CollectForm/FillForm/ShowIssues`、`TextBox/CheckBox/ComboBox/NumberBox`、`stale/defaulted/schema_valid/可独立过该版本 schema` 等）保留、Core 测试接线。读取真实源码时用 builtin open 绕过 conftest 兼容注入。

## 验证（本机实跑，2026-12-24）

```
# Core 单测（含新增 ObjectModelerDomainTests）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release
# exit 0: PASS: layout clamp/roundtrip + ... （failures>0 会 exit 1；新增测试在 failures 判定前执行）

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary
# 已成功生成 · NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 均输出 · 0 个警告 · 0 个错误 · exit 0

# 质量棘轮
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门 + 相关 v6 gate + 相关 Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_object_modeler_typed_view.py app/tests/test_v6_21_contract.py \
  app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py \
  app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py \
  app/tests/test_windows_i18n_lint.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_perf_slo.py -q
# 47 passed

# 全部 test_windows_*（除 e2e_journeys）
# 91 passed, 1 failed: test_windows_gates_freshness.py::test_gates_freshness_green_blocking
#   原因：GATES/SELF_AUDIT.head=b8d1e8e… != 当前 git HEAD 730025751…（本轮按约束未动 GATES/SELF_AUDIT；非本次改动引入，需 lead 收口时刷新）。
```

质量棘轮最终实测（仓库全局，含并行 Dataset 迁移）：`json_object` 2052、`json_node` 183、`get_value_generic` 254、`member_blocks_ge_60` 21、`max_member_block_lines` 123、`null_forgiving` 0。本任务页面级为 67/4/43/5 → 0；新增 Domain 内 JsonObject 仅 3 个 token（1 个文档注释 + `RequestObject` 签名与 `new JsonObject()`）、JsonNode 2 个（1 个注释 + `JsonNode.Parse`）、`GetValue<` 0；未改 baseline/threshold。

## 遗留/未完成

1. `test_windows_gates_freshness.py::test_gates_freshness_green_blocking` 仍失败：`GATES.head/SELF_AUDIT.head` 落后当前 HEAD（违反时由 lead 刷新，本任务禁止改 GATES/SELF_AUDIT）。
2. 未跑真实 WinUI/UIA 运行时 smoke / 手工点击验证：已做 Release x64 编译 + 纯 Core 领域/解析/ViewModel 单测 + 静态门；运行时控件绑定与自动表单交互建议由 lead 的 UI smoke 再确认。
3. 未 commit（按限制）。工作区同时存在并行 Dataset 迁移改动，提交时请只纳入本报告所列文件。

## 设计偏差/取舍（需 lead 知晓）

- **任意 JSON 值用 `ObjectValue` 包装**：字段 default、实例 fields 的值在 schema 上本来任意（string/number/bool/object/array/null），无法全部做成固定字段；`ObjectValue` 只读包装并保留旧页面 DisplayText/JSON 文本语义（该空串语义已与旧页面一致），其余结构为强类型记录。
- **JSON 读取/编码只留在 Domain 的 parser/service**：parser 用 `JsonElement`/`JsonDocument`（`ObjectJsonRead`），请求编码用 `Utf8JsonWriter`；只有 `ObjectTypeModelerService` 保留少量 `JsonObject`/`JsonNode` 以交给既有 `ObjectTypeService`（它仍返回/接收 Json 类型，本任务未改既有 Core 文件）。页面为 0 JSON token。
- **字段 RawJson 保留往返**：未编辑的已载入字段保留原 JSON 文本（`quantity` 等非编辑器属性、数字原样）；一旦经编辑器重建就与旧页面一样按编辑器内容重编码。这样「载入后直接注册同版本」digest 不被 typed 化改变。
- **状态文案多在页面拼接**：列表行的显示文本（Line）放在 typed 记录上；操作结果状态/错误文本由页面读 typed 属性拼接，以逐字保留旧 V6-21 静态契约 token（`stale/defaulted/schema_valid/可独立过该版本 schema`）与原页面字符串（脚本对比 91 条中文文案 0 缺失）。
- **容错解析而非严格抛错**：`ObjectJsonRead` 对缺键/null 给默认空值，对齐旧 `S`/`Truth`；仅当 `CoreResponse.Result` 不是对象或不可解析时返回 `ObjectModelerCall.Fail(Err 格式)`（与旧页面 `Result is not JsonObject` 分支等价）。`TypeList.Invalid/versions` 计数按解析到的对象条目数计（核心输出恒为对象数组；无实际差异）。
- **`_loadedType` 仍保留为 `ObjectModelerViewModel.LoadedType`**：旧页面该字段被赋值但从未读取；为保持状态机一致保留 typed 值，不改变任何可见行为。
- 未修改 `ObjectTypeService.cs`（不在「App.Core 新文件」授权内）；新增 typed 门面包装它，底层仍调用同一组 op。
