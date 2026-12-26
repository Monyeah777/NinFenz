# SUBAGENT-I02-I18N1-REPORT — I-02 top1：DomainPackWizard / ObjectModeler / Recipe 页面 i18n 迁移

- 日期：2026-12-26
- timeline：tree=tree-8e24d54d8f5d9ac3 / task=i-02
- 状态：本页组迁移完成；未 commit；未改 GATES/SELF_AUDIT/conftest；未改 lint 阈值与基线文件（未跑 `windows_i18n_lint.py --write`）。

## 做了什么

1. **三个页面的 code-behind 全量迁到 resw（UxText.Get）**：`DomainPackWizardPage.xaml.cs`（96 → 0 个 CJK 字面量）、`ObjectModelerPage.xaml.cs`（87 → 0）、`RecipePage.xaml.cs`（85 → 0）。逐字保留原中文（含前导/尾随空格）作为 zh-CN 值，新增手写 en-US 译文；用 `UxText.Get` 片段拼接（与 Workbench/Combo 先例一致，不新增 Format）。同时把 17 个仅含全角标点的 UI 片段（6/6/5）一并资源化，避免英文界面残留中文标点。新增 256 个 key：`UxCode_DomainPackWizard_*` 90、`UxCode_ObjectModeler_*` 88、`UxCode_Recipe_*` 78。
2. **ObjectModeler Domain typed 文件里的 UI 文案迁到 resw**：`ObjectModelerViewModel.cs`（DuplicateField/字段名重复、必填校验错误、字段顺序提示等）、`ObjectModelerResults.cs`（`ObjectIssueView.ErrorLine` 的 ` · 修复：`）、`ObjectTypeModelerService.cs`（`ObjectModelerErrors.Format` 的默认文案），经 `CoreUxText.Get`（与 top2 共享的 App.Core→resw 桥；`App.xaml.cs` 已装 Lookup）读取。新增 12 个 `UxCode_ObjectModeler_*` key，并复用页面键 `UxCode_ObjectModeler_SelectFieldBeforeUpdate`。三页前缀合计 268 个 key（90+100+78）。
   - 未迁（非 UI 文案）：`ObjectModelerViewModel.cs:147` 的 `"，"` 是 enum 选项解析的**逻辑分隔符**（`Replace("，", ",")`），故意保留，不是展示文案。
   - DomainPackWizard / Recipe 的 Domain 文件扫描后无 CJK/全角 UI 字面量（只有注释）；无需改动。
3. **resw 双语同步**：`Strings/zh-CN/Resources.resw` 与 `Strings/en-US/Resources.resw` 各追加 256 页面键 + 12 Domain 键（我插入前先读当前磁盘并保留他人已追加的 key）。最终 zh/en 各 2736 key、key 集合相等（含 top2 并发追加的 Dataset/Iade/Candidates 键）；我的 268 个 key 的 en 值 0 个含 CJK、0 个与 zh 相同。
4. **受影响测试同步（拷贝锚点改从 zh resw 读取）**：
   - `test_windows_domainpack_wizard_typed_view.py`、`test_windows_recipe_typed_view.py`、`test_windows_object_modeler_typed_view.py` 增加 `_resw_text()`（沿用 Combo typed view 先例），旧中文文案锚点改为 `页面 + zh resw` 拼接文本里找；契约 token 集合同样保留。ObjectModeler VM 测试同时校验 `CoreUxText.`。
   - `test_windows_ux_i18n.py`：`MIGRATED` 加入这三个页面；新增三页键路由断言与 CoreUxText 桥断言（top2 的 refs 扫描逻辑原样保留）。
   - `ObjectModelerDomainTests.Run` 开头调用 top2 提供的 `CoreUxTextTestCatalog.InstallZh()`，使既有 zh 文案断言读真实 resw 值。
5. 并发说明：top2 同时在做 Dataset/Iade/Candidates 及 CoreUxText 桥；两边都只追加 resw（我 256 → top2 192 → 我 12）；最终核对无覆盖。`test_windows_ux_i18n.py` 的 refs 扫描与 CORE 常量来自 top2，我只追加自己的断言。

## 验证证据

| 项 | 结果 |
| --- | --- |
| `python scripts/windows_i18n_lint.py --check` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 1514, "baseline_cjk_code_literals": 2009}`（本任务三页 96/87/85 → 0，共降 268；全局另含 top2 并发页的下降） |
| MSBuild `NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64` | CoreClient / App.Core / App 三项目成功，`MSBUILD_EXIT=0`（0 error） |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release` | PASS，`CORE_TESTS_EXIT=0`（含 ObjectModelerDomainTests 经 resw lookup 的 zh 文案断言） |
| pytest 相关静态门 17 文件 | **115 passed**：i18n_lint / i18n_resources / ux_i18n / ux_design_gates / ux_states / ux_a11y_global / ux_terms / xaml_wellformed / quality_ratchet / internal_quality_ratchet / v6_pages / v6_page_behaviors / a04_blocks_3 / a05_cancellation / 三个 typed view |
| resw 解析与一致性 | zh 2736 = en 2736；key 集合相等；我的 268 key en 无 CJK 且 ≠ zh |

## 残留 / 未做

- i18n 基线文件 `results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json` 仍为 2009（未 `--write`，留给 lead 决定/更新）；lint 现在 1514，继续为棘轮下沿。
- 未跑 WinUI UI smoke / 实机 en-US 界面/reader 验证；未重跑 PRI dump（编译 + 静态门 + 双语 resw 一致性为本次证据）。英文译文为手写，未做母语审校。
- 全局剩余 1514 个 `Pages/*.xaml.cs` CJK 字面量（其他页面组，含并发中的其余页），不在本组范围；`Pages/PageUi.cs` 等非 `*.xaml.cs` 未在 lint 扫描面。
- 未 commit、未提交；未改任何阈值/GATES/SELF_AUDIT/conftest。

## 设计偏差

- Core Domain 文件通过 top2 新建的 `NFStudio.App.Core/CoreUxText` 桥读取同一套 resw（Core 目标为 net8.0，不能直接用 WinAppSDK ResourceLoader）；`Domain` 仍不依赖 XAML。
- 一个 VM 文案复用页面已有 key；其余以页面前缀独立建 key，避免与 x:Uid 页面命名空间（`<PageStem>_`）冲突。
- typed view 测试的旧文案锚点从“页面源码”扩为“页面源码 + zh resw”（不是删除断言）：仍逐字校验旧中文存在，且 `test_windows_ux_i18n` 另要求所有 `UxCode_` key 与代码引用集合严格相等（无死 key、无漏 key）。