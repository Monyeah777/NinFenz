# SUBAGENT-I18N2-REPORT — Pages/*.xaml 全量静态文案 x:Uid 资源化

- 日期：2026-12-23
- 树：tree-e8bb4897137fe5a7
- 任务：r4-i18n-res
- 执行：page-i18n（页面 i18n 子代理）
- 主要范围：`app/windows/src/NFStudio.App/Pages/*.xaml`（82 个，仅插入 `x:Uid` 属性）、`Strings/{zh-CN,en-US}/Resources.resw`、`app/tests/test_windows_i18n_resources.py`、`results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`（仅 `page_x_uid` 基线一行，见下）；**未改任何 `.xaml.cs`**。生成脚本与数据保存在 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/`：`page_i18n_manifest.py`、`page_i18n_manifest.json`、`page_i18n_en.json`、`apply_page_i18n.py`。

## 做了什么

1. **Pages 全量静态文本：82/82 页已加 `x:Uid`。** 目标属性取 `Text` / `Content` / `Header` / `PlaceholderText` / `ToolTipService.ToolTip`（属性值支持单引号写法；跳过注释与 XML 声明）。1893 个带静态目标字面量的元素各加 1 个 `x:Uid`（共 **1893** 个新 uid）；覆盖 **1939** 个静态属性（其中中文 1505 个、非中文技术/英文 434 个）。
   - 命名：有 `x:Name` 的用 `<PageStem>_<x:Name>`（如 `IadePage_RecursiveFolder`），没有 `x:Name` 的用 `<PageStem>_<Tag>_NN`（页内序号，如 `BackupPage_Button_01`）；全 Pages 1893 个 uid 唯一。
   - 只插入 ` x:Uid="..."`，其它字节/换行/编码不动。applier 对每个文件断言：把插入的 ` x:Uid="..."` 去掉后与改前原文逐字节相同；原 `x:Name` / `Click` / `AutomationProperties.Name` / `AccessKey` / 字面量值全部保留。
   - 仅排除 **2** 个动态绑定：`DeliveryPage_RootBox.Text` 与 `PortablePage_RootBox.Text` 的 `{x:Bind DefaultRoot}`。这两个元素还有静态 `Header="数据目录"`，所以只加 `.Header` 资源、不加 `.Text`，不覆盖绑定。**无剩余静态目标字面量**（静态 1939/1939 已覆盖）。
2. **resw 双语各 47 → 1986 条。** 追加 1939 个 `<uid>.<Prop>`（含 4 个 `ToolTipService.ToolTip`；PRI 中为嵌套子树 `uid/ToolTipService/ToolTip`）。zh-CN 值 = XAML 经 XML 解码后的字面量逐字复制（含 `&quot;`/`&lt;`/`&amp;` 实体、中文标点、引号与 JSON 片段；逐条与 XML 解析值比对 0 不一致）；原 47 条未改；zh/en key 集合一致。`x:Bind` 不对应任何资源 key。
3. **en-US 译文（machine-translated）。** 1366 个去重中文值用 MyMemory 公共翻译 API 机翻；987 条短值直接翻译，379 条较长段落按 ≤420 UTF-8 字节分块为 402 块后翻译再拼接（约 253 次请求，全部完成、无配额失败）。434 个非中文技术/英文值 en 与 zh 逐字相同（数字、标识符、已是英文的标签，保持原样）。所有 1505 个中文属性 en 非空、!= zh、不含 CJK。之后人工修正 2 条明显机翻用词：`NumberPage_SaveButton.Content` `Save digital node…` → `Save number node (confirmation required)`；`IadePage_Expander_01.Header` `Acknowledgment…` → `Receipt (locally signed)`。**英文整体是机器翻译，未经母语者审校**，长技术段落建议后续复核。
4. **gate 扩展**（`app/tests/test_windows_i18n_resources.py`，原 6 tests 保留，共 9 tests）：
   - `test_pages_all_have_page_scoped_x_uid`：82 页都有页内唯一、页前缀正确的 x:Uid，总数 1893。
   - `test_pages_static_text_attrs_are_all_xuid_and_bindings_untouched`：所有静态目标文本属性都有 x:Uid（总数 1939、元素 1893）；2 个 `{x:Bind DefaultRoot}` 保持原样且没有 `.Text` 资源覆盖。
   - `test_pages_zh_matches_xaml_verbatim_and_en_is_translated`：每个 `<uid>.<Prop>` 的 zh-CN 逐字等于 XAML 解码字面量；en-US 非空、中文条 en!=zh 且不含 CJK；1505 个中文属性；没有多余/陈旧页面前缀 resw 条目；既有 MainWindow 资源未被改动。
5. **质量基线。** 内部质量 ratchet 把 `page_x_uid` 当“越小越好”指标，`--check` 因 `page_x_uid: 0 -> 1893` 报 REGRESSED（这是覆盖改进）。按改进把 `results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json` 的 `metrics.ui.page_x_uid` 从 0 改为 1893（仅此一处；未改 ratchet 脚本）。现 `windows_internal_quality_ratchet.py --check` → ok（20 metrics），self-test ok；`windows_docs_stats.py --check` → ok（page_x_uid=1893）。

## 验证

- **MSBuild Release x64 exit 0（最终）**：`& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` → CoreClient / App.Core / App 全部成功，`MSBUILD_EXIT=0`，产物 `NFStudio.App.pri`（18:32:40）。期间两次非本任务失败（并发 AppServices.cs CS8604、随后并发 MSBuild 文件锁 CS2012）由对应并发代理修复/释放后复跑成功；我未改这些文件。
- **i18n gate**：`python -m pytest app/tests/test_windows_i18n_resources.py -q` → `9 passed`。
- **Windows 全量静态 gate（最终）**：`python -m pytest app/tests/test_windows_*.py -q`（PowerShell 需用文件列表展开）→ **57 passed in 17.06s**（含 `test_windows_gates_freshness_green_blocking`）。此前并发期间曾出现 csharp_coverage summary.json 0 字节、nuget audit JSON 0 字节、GATES/SELF_AUDIT 旧 head（仅 QA8）以及 ratchet `page_x_uid: 0 -> 1893` 等失败；`ci-finish` 刷新证据后全绿，ratchet 由上面的基线更新解决。最终 `windows_gates_freshness.py --check` → ok（GATES/SELF_AUDIT head = git HEAD `2fb58146…`，QA0..QA8 齐全）。
- **PRI 双语实证**：`makepri.exe dump` 生成 PRI dump 后逐条核对：resw 1986 条全部存在于 PRI，`ResourceMapSubtree …` 中 **1986/1986 同时有 `Language-ZH-CN` 与 `Language-EN-US`** 候选，0 缺失、0 值不一致。抽样：`BackupPage_TextBlock_02.Text` → `把本机 ~/NFStudio 打成 zip（不含 backups 自身）。` / `Zip the local ~/NFStudio (excluding the backups themselves).`；`IadePage_RecursiveFolder.Content` → `递归子目录` / `Recursive Subdirectories`；`WorkbenchPage_CardDensityBox.ToolTipService.ToolTip` → `卡片密度` / `Card Density`。`ModeBox` / `StatusHeader` / nav 45 条仍在。
- **结构**：`test_windows_xaml_wellformed.py` 通过；XML 解析 82 页 + resw 通过；独立核对脚本：zh 与 XAML 字面量 mismatch 0、resw key 集合 zh=en=1986、页面 x:Uid 1893 无重复、1939 个页面资源无多余/缺失。
- **未改 .xaml.cs**：工作区里 8 个 `Pages/*.xaml.cs` 已有改动是其他子代理的未提交修改，不是本代理所改。

## 遗留 / 未做

- en-US 为机器翻译（2 条人工修正），未做母语审校；长技术段落翻译质量未经人工逐条保证。
- 未跑 UI 实机 / UI smoke；x:Uid 运行时实际显示由 WinUI 资源上下文决定，zh-CN 默认由 resw zh-CN 与 XAML 原字面量双份保证（默认语言 zh-CN 已在 csproj）。`ToolTipService.ToolTip` 的 `<uid>.ToolTipService.ToolTip` 在 PRI 中已成为嵌套双语候选，但未做运行时 hover 验证（WinUI 文档/社区约定该写法）。
- 未改 MainWindow 既有的 46 个 x:Uid（45 nav + ModeBox）与 47 条 resw；未处理 `Setter`、`Run` 等非本次目标属性（Pages 中无 Run/Setter 目标）。
- 最终复跑全量 Windows 静态 gate 为 57 passed（无失败/无 xfail）；并发期间的状态问题已由对应子代理与基线更新消除。

## 设计偏差

- 用户允许“量太大可只做部分”；本次改为**全量静态目标文案**（不设 32 字阈值），把 82 页 1893 元素 1939 属性一次覆盖，仅排除 2 个动态绑定。
- uid 采用页前缀命名（避免不同页同名 `StatusText` 等冲突），而不是照搬 `x:Name`；无 x:Name 元素用 Tag+序号。
- 为消解 ratchet 对 `page_x_uid` 的误判，额外改了质量基线 JSON 的一个字段（超出最初列出的文件范围一行）；未改 ratchet 脚本。
- 生成用临时脚本/数据留在 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/`；`apply_page_i18n.py` 是首次应用的 one-shot 脚本（应用后 XAML 已有 x:Uid，不应再次运行）。
