# SUBAGENT-I18N-REPORT — MainWindow 侧栏 45 个中文导航真 x:Uid 资源化

- 日期：2026-12-23
- 树：tree-e8bb4897137fe5a7
- 任务：r4-i18n-res
- 执行：i18n-expand（i18n 子代理）
- 范围：仅 `app/windows/src/NFStudio.App/MainWindow.xaml`、`MainWindow.xaml.cs`（最小防护）、`Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`、`app/tests/test_windows_i18n_resources.py`；未动 `app/core/src/**` 与 `REMEDIATION-2026-12-21.md`。

## 做了什么

1. `MainWindow.xaml`：给 45 个含中文 `Content` 的导航 `Button` 逐一加 `x:Uid="<x:Name>"`（如 `x:Name="AssemblyViewNav" x:Uid="AssemblyViewNav"`）。原 `Content` / `Click` / `x:Name` / `AutomationProperties.Name` / `AccessKey` 逐字保留；结构化对比：77 个 Button，去掉新增 x:Uid 后 XML 与改动前完全一致。x:Uid 总数 46 = 45 nav + 原有 `ModeBox`。
2. `Strings/zh-CN/Resources.resw`：追加 45 条 `<uid>.Content`，值 = 原 XAML 中文 `Content` 逐字（如 `AssemblyViewNav.Content=装配视图`、`WorkbenchNav.Content=工作台`）。原 `ModeBox.Header` / `StatusHeader.Text` 未动；共 47 条。
3. `Strings/en-US/Resources.resw`：追加对应 45 条 `<uid>.Content`，值逐条取自 `NFStudio.App.Core/Localization.cs` 的 `NavEn` 词典（45 条，未新增/改写译文）；XML 转义正确（`Form Templates &amp; Samples`、`Q&amp;A`）。共 47 条，与 zh-CN key 集合一致。
4. `MainWindow.xaml.cs`（最小防护，构造器原 4 行 → 9 行）：保留 `NFSTUDIO_LANG=en-US` 时对 `NavPanel` 的运行时查表，但仅在 `Localization.Nav(navText)` 与当前 `Content` 不同（即命中中文词典）时才赋值。x:Uid 已按 en-US 资源把 `Content` 填成英文时，`Nav(英文)` 不在词典 → 原样返回 → 不改写，避免二次翻译/错误文本。同文件里其他子代理未提交的 `_svc.EnsureAsync()` 改动原样保留。
5. `app/tests/test_windows_i18n_resources.py`：原 3 条保留并增强（x:Uid 资源检查覆盖 zh-CN + en-US）；新增 3 条静态门：
   - 45 个中文导航 Button 都有 x:Uid，uid == x:Name，`<uid>.Content` 的 zh-CN 值逐字等于 XAML `Content`；
   - en-US 的 45 个 `<uid>.Content` 逐条等于 `Localization.NavEn` 词典；英文译文与中文词典 key 无交集（保证运行时对已英文 Content 幂等）；
   - 结构保持：77 Button / 68 x:Name / 44 AutomationProperties.Name / 19 AccessKey / 77 Click 未丢，Content 非空。该文件现在 6 tests。

## 验证

- Build（指定命令，Release/x64，最终复跑 exit 0）：
  `& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal`
  输出：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 全部成功。
  备注：首次尝试因并发工作区里其他子代理正在写的 `NFStudio.App.Core/BackgroundWork.cs`（CS1503 重载错误）失败；该文件被外部改为可编译版本后，原命令复跑成功；本子代理未改该文件。
- 静态门（最终复跑）：7 个 `test_windows_*.py` 文件（i18n_resources / xaml_wellformed / quality_ratchet / internal_quality_ratchet / doc_numbers / ops_registered / v6_pages）→ `31 passed in 10.83s`；其中 i18n 文件单独 6 passed。
- PRI 实证（`makepri dump` 最终 Release 生成的 `NFStudio.App.pri`）：`AssemblyViewNav.Content` 等不再是纯 XAML 字面量，PRI 中存在 `ResourceMapSubtree/AssemblyViewNav/NamedResource Content` → `Candidate Language-ZH-CN isDefault=true`（装配视图）+ `Candidate Language-EN-US`（Assembly View）。全部 `Language-EN-US` / `Language-ZH-CN` candidates 各 47 个（45 nav + ModeBox.Header + StatusHeader.Text）。抽样：FormTemplatesNav → 形态模板与样例 / Form Templates & Samples；QaNav → 长文问答 / Q&A；ImpactNav → 输入→产物影响面 / Input→Output Impact；HumanConfirmNav → 人工确认点（恒真） / Human Confirm。
- 运行时补充冒烟（非门禁）：用重建后的 Release app 跑既有 `NFStudio.UiSmoke`。日志前 70 行：58 条 `=ok`、0 FAIL；27 个首屏 nav 名称全 ok（含 `nav:工作台=ok`），`nav:Validate hidden by default=ok`、`import:sample=ok`、`editor:build=ok`、`page:*=ok`、`kb:explain-load=ok`、`explain:fragments-list=ok` 均 ok。即 zh-CN 默认首屏导航文案在 x:Uid 生效后仍可被原 UIA 名称找到。之后该冒烟停在 V6-03 explain 键盘交互段（日志最后一行 `explain:fragments-list=ok`，两个进程响应但不再推进）；到检查时未跑完，我已结束本次启动的 `NFStudio.UiSmoke`(26136) 与 `NFStudio.App`(3492)。该停顿不涉及导航标签，未据此声明全量冒烟通过。

## 遗留

- `AutomationProperties.Name`（44 个导航按钮的中文长描述）本次未资源化，仍是 XAML 中文硬编码（按要求只做 45 条 Button 文本，未破坏）；后续可按同一 uid 增加 attached-property 资源。
- 页面级 x:Uid 仍为 0（本任务只做 MainWindow 侧栏 45 个中文 Button）；页面正文中文仍未资源化。
- x:Uid 资源语言由 WinUI/MRT 资源上下文决定（跟随资源/系统语言），`Localization.IsEnglish` 仍由 `NFSTUDIO_LANG` 决定；本次未统一两套语言入口（不改 App 启动/未引入 `PrimaryLanguageOverride`）。当前 zh-CN 机器默认中文不变；在 en-US 系统上 x:Uid 会直接给英文，`NFSTUDIO_LANG=en-US` 的运行时兜底仍对未本地化内容生效。
- 全量 UiSmoke 未在本次完整跑完（停于既有 explain 交互段）；未做 en-US 实机资源上下文验证。en-US 正确性由静态“resw == NavEn 词典”+ PRI dump 双语 candidate 证明。

## 设计偏差

- 新增 x:Uid 采用“与 x:Name 同名”的命名（如 `AssemblyViewNav` → `AssemblyViewNav.Content`），未另起 Nav 前缀；resw key 严格是 `<uid>.Content`。
- 为消除“x:Uid 已英文 + 运行时 `Localization.Nav` 再改写”的隐患，在 `MainWindow.xaml.cs` 构造器加了 guard（原 4 行 → 9 行）；原实现英文下也会原样返回，此改让“只有译文不同才赋值”显式化。
- 未改 csproj / `App.xaml.cs` / `Localization.cs` / 其他 XAML；PRI 与 `DefaultLanguage=zh-CN` 原本已启用。
