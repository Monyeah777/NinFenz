# SUBAGENT WINUI/UIA REPORT — 真实 WinUI 窗口 + Windows UIA 实测

- 时间线：tree=tree-fab59704479f3feb；task=winui-uia（系统另报的 tree-1f64f5597aee964a 未当作本次分配）。
- 仓库 D:\NinFenz；HEAD adcf6ec06e1794fe018cfe2e9315355735502fdd；branch v5-meta-capabilities-2026-12-06。
- 未 commit。未改 results/app/GATES.json、SELF_AUDIT.json、conftest、baseline/threshold/tests list。
- 最终实测窗口：2026-12-27T11:09:33Z → 11:09:53Z（北京时间 19:09:33 → 19:09:53，20.4s）。
- 结论：**PASS，63 / 63 checks，0 failed，脚本 exit 0**；不是静态门，是真实进程 + 真 HWND + UIAutomationClient 树 + 前台 SendKeys。

## 1. 做了什么

1. 用 VS2022 Community MSBuild 对当前工作树重新构建 Release x64 WinUI 壳：
   - 命令：& "C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe" app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal
   - **exit 0**；日志 results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/winui-uia-msbuild.log
   - 产物：NFStudio.App.exe sha256 AB6164BFACD3AB499C233544035AAAEAC3C86D1C533664BAA110817026C93867；nf_app_core.dll sha256 F8CEADD1122A7AEBABD12DBD27FEAF16B02F32DD615753E5C1F3C1AFE46C4D1F。
2. 新增唯一 canonical 真窗 UIA 冒烟：**scripts/windows_ui_uia_smoke.ps1**（Windows PowerShell 5.1，UTF-8 BOM）。
   - 用真 nf-app-core.exe 在独立数据根造种子：action-preview + action-apply（slot-edit → drafts/doc.json，applied seq 1）与 iade-import-text（3 个 block）。
   - 以子进程专属 NFSTUDIO_HOME（本次 = D:\NinFenz\.nf-logs\winui-uia-runs\20261227-190933-18740）和 NF_CORE_DLL 启真实 Release exe。
   - FromHandle(HWND) 取 UIA 根，ById/Name/ValuePattern/InvokePattern/SelectionItemPattern/TogglePattern 驱动真实控件；SendKeys + ToFront 注真实键盘。
   - 写结构化结果 winui-uia-smoke.json（checks / a11y / shortcuts / artifacts / provenance）、纯文本 .log、自动生成 .summary.md；一跑一批独立数据根，默认清理，-KeepDataRoot 保留。
   - 退出码：0 = 全部通过；1 = 检查/运行失败；2 = 缺前置（缺 exe/core 等）。
3. 收敛旧脚本：**scripts/windows_ux_p12_uia.ps1** 从 263 行一次性探针改为 27 行兼容 alias，只转发到 canonical（exit $LASTEXITCODE）；原 P12 断言全部由 canonical 承接。
4. **app/tests/test_windows_ux_save_shortcuts.py** 的 test_real_window_uia_keyboard_harness_is_present 改指 canonical，并断言旧探针已是 alias、含焦点/环境变量/JSON 证据 token。
5. 实跑最终 smoke；保留数据根与三件输出物作为可复核证据。

## 2. 最终实跑结果（结果 JSON：results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/winui-uia-smoke.json）

### 2.1 真实窗口 / 进程（非 mock）

- PID 15560；HWND 2556134；Win32 class WinUIDesktopWin32WindowClass；ownerPid = 15560；IsWindow=True；IsWindowVisible=True。
- UIA 根：ControlType.Window，Name="NF Studio"，bounds 1280x800，IsOffscreen=False；进程 MainWindowTitle="NF Studio"；SessionId=1；host userInteractive=True。
- 结束时 session.process_alive_at_end=True；CloseMainWindow 返回 True；WaitForExit 正常退出；killed=false；进程 ExitCode=0（PASS: session.window_closed）。

### 2.2 真实用户旅程（UI 操作 → 磁盘/状态回读）

| 阶段 | UIA/键盘做了什么 | 回读到的真结果 |
|---|---|---|
| 首页 → 我的动作 | 打开专家工作台 → MyActionsNav；ShellContextText = 我的动作 | 页切换被 UIA 证实；SpecBox 可寻址（ControlType.Edit） |
| 输入（我的动作） | ValuePattern 写 SpecBox（app/fixtures/my-action/read-proof.json）、ReasonBox="uia ctrl-s save"；Toggle ConfirmCheck=On | ShellSaveText=未保存的修改；ConfirmCheck ToggleState=On |
| 焦点让位 | SetFocus SpecBox，UIA FocusedElement.AutomationId=SpecBox；SendKeys ^z | drafts/doc.json 仍是 New slot one (uia)；ActionStatusText 仍是 可撤销…；**文本框聚焦时 Ctrl+Z 不回退壳层 journal** |
| Ctrl+S 保存动作 | SpecBox 聚焦下 SendKeys ^s | ShellSaveText=已保存：read-proof；ResultText=保存或更新结果：my-action save action_id=ma_bc27924c685af54a name=read-proof version=1 …；文件 my-actions/actions/ma_bc27924c685af54a.json 801 bytes 落盘 |
| 切页清状态 | 专家工作台 → 工作台 nav button；ShellContextText=工作台 | 上一页的 ShellSaveText 清空（PASS nav.stale_shell_save_cleared），无跨页假保存 |
| 工作台编辑+保存 | DocList / BlockList 各选首项；ValuePattern 写 BlockText="Updated by real Ctrl+S UIA."；Focus BlockText；SendKeys ^s | ShellSaveText=已保存：b_iade-cdf-0；iade/blocks/iade-cdfc8293f324.json 回读含新文本；LeftStatus=已打开：3 块 / 0 标注 |
| Editor 装配 → Share 导出 | Editor TitleBox="Share UIA"、TextBox 写正文；Invoke BuildButton → StatusText=装配完成：Markdown 77 字符；开 Share，Focus CopyButton，SendKeys ^s | Share StatusText=已保存 …\share\share-20261227-190947.md；share/*.md 仅 1 个、81 bytes、含 "real assembled markdown"；ShellSaveText=已保存：share-20261227-190947.md |
| Orders 从目标倒推（只读提案） | FromGoal* 路径/分析/选需求；改 FromGoalEditStatementBox；Focus 它；SendKeys ^s | FromGoalStatusText=已改写 req:1 的 statement；需求行=req:1 · [proposed/observed] · Rewritten requirement for Ctrl+S UIA.；ShellSaveText 始终空 → **不冒充已落盘**（既有 in-memory 语义） |

### 2.3 键盘快捷键（真实 SendKeys + 真字节回读）

- 种子 applied 状态：ActionStatusText=可撤销：编辑槽位 · drafts/doc.json；UndoLink enabled=True / RedoLink enabled=False。
- 先把键盘焦点放到真实 UndoLink（UIA FocusedElement.AutomationId=UndoLink），再 SendKeys ^z：
  - ActionStatusText=已撤销：编辑槽位 · drafts/doc.json（Ctrl+Y 可重做）；drafts/doc.json 回读含 Old slot one；UndoLink enabled=False / RedoLink enabled=True。
- SendKeys ^y → ActionStatusText=已重做：编辑槽位 · drafts/doc.json；doc 回读含 New slot one (uia)；Undo enabled / Redo disabled。
- 再 ^z + ^+z → 已重做：…；doc 回读含 New slot one (uia)。
- 我的动作页 SpecBox 聚焦时 ^z 不触发壳层；^s 走真 my-action-save（上面已列）。
- 工作台 BlockText 聚焦 ^s → iade-update-block 写盘；Share CopyButton 聚焦 ^s → 真 share/*.md；OrdersGoal 焦点 ^s → SaveStatement 仅内存。

### 2.4 可访问名称 / 焦点证据（UIA Current.Name / ControlType / FocusedElement）

- UndoLink: "撤销（Ctrl+Z）：编辑槽位 · drafts/doc.json"，ControlType.Hyperlink，IsKeyboardFocusable=True。
- RedoLink: "重做（Ctrl+Y）· 没有可重做的动作"；NavToggleButton: "打开导航抽屉（Ctrl+B）；Esc 关闭"；HelpLink: "help.shell_link_tip"（见观察项）。
- SpecBox: "动作规格 JSON 输入框：{name,description?,params?,steps}；可由查看步骤回填后修改再更新为新版本"。
- BlockText: "块正文编辑框"；CopyButton: "Copy Markdown"；TitleBox: "标题"；Editor TextBox: "正文"；DocList: "文档列表"；BlockList: "语义块列表"；FromGoalSaveStatementButton: "保存需求陈述修改"。
- FocusedElement.AutomationId 实测：UndoLink → SpecBox → BlockText → CopyButton，分别与注入键盘前一致。

### 2.5 落盘 artifacts（hash 在数据根清理前计算；本次 -KeepDataRoot，目录仍在）

- my-actions/actions/ma_bc27924c685af54a.json — 801 bytes，sha256 20F9EDABD80C8070D44416FFB9E9B3D1C1E9FB7EE091C72BB996971F52CCEE44
- iade/blocks/iade-cdfc8293f324.json — 1074 bytes，sha256 8216C8E1CA942C2F78AED38C984B4EBDB9788F2FB49139103B638EDF36C6A512
- share/share-20261227-190947.md — 81 bytes，sha256 BC0DED849A7FD43CC644804D6DCB5B9B4EC718D469F6DA2FC25B4D710A009DFF
- 数据根 D:\NinFenz\.nf-logs\winui-uia-runs\20261227-190933-18740（.gitignore 第 49 行 .nf-logs/ 命中）保留 journal / settings / blocks / share 等可人工复核。

## 3. 可复核输出 / 复跑命令

    # Release x64 构建（VS2022 MSBuild）
    & "C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe" app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal

    # canonical 真窗 UIA 冒烟（约 21 秒；需要已解锁交互桌面）
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/windows_ui_uia_smoke.ps1 -OutDir results\app\WINDOWS_IADE_AUDIT-2026-12-21\logs -KeepDataRoot

    # 旧 alias（兼容入口；默认 OutDir = .nf-logs\ux-p12-uia-smoke）
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/windows_ux_p12_uia.ps1

    # 相关静态门（只作脚本存在/接线守卫，不是真窗证据）
    python -m pytest app/tests/test_windows_ux_save_shortcuts.py app/tests/test_windows_ux_undo.py -q

证据文件（results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/）：

- winui-uia-smoke.json — 66439 bytes；schema nf-winui-uia-smoke/1；result PASS；summary {total:63, passed:63, failed:0}；含 checks[] 每项 detail、a11y 快照、shortcuts、artifacts、repo/build/isolation/provenance。
- winui-uia-smoke.log — 7318 bytes；63 条 PASS 行 + 头部元数据。
- winui-uia-smoke.summary.md — 9150 bytes；自动生成的人读汇总（含 checks 表、Observations、Limitations）。
- winui-uia-msbuild.log — 441 bytes；VS2022 MSBuild 输出，exit 0。
- winui-uia-static-gates.log — 16 passed in 0.44s，exit 0。

## 4. 验证表

| 项 | 结果 | 证据 |
|---|---|---|
| VS2022 MSBuild Release x64（当前工作树） | exit 0 | winui-uia-msbuild.log |
| 真窗 UIA 冒烟 scripts/windows_ui_uia_smoke.ps1 | exit 0；63/63 PASS，0 FAIL | winui-uia-smoke.json / .log / .summary.md |
| 真窗口（HWND/可见/owner/类/尺寸） | 全 True，PID 15560，HWND 2556134，1280x800 | JSON window / process |
| 优雅退出 | CloseMainWindow=True，WaitForExit 正常，ExitCode=0，killed=false | JSON teardown |
| 相关 Windows 静态门 | 16 passed（0.44s） | winui-uia-static-gates.log |
| 旧探针收敛 | windows_ux_p12_uia.ps1 仅 alias；static test 断言之 | git diff / pytest |

## 5. 限制 / 未覆盖（如实）

- **工作树非洁净**：本次构建/运行记录 HEAD=adcf6ec06，但 repo.dirtyPaths 162 条（含其它并行会话对 app/windows/src、app/windows/tests、app/tests、scripts 的 WIP；也含本任务 3 个文件）。被测二进制来自该 dirty 工作树（exe 时间 11:01:03Z，构建命令再跑为 up-to-date exit 0），不声称「HEAD 干净树构建」；exe sha256 已记录。待并行 WIP 落定后建议 clean-tree 再跑一次同命令。
- **CI 仍未接**：该脚本需要已解锁的交互桌面会话 + Windows App Runtime（WinUI 3）。本机满足（host userInteractive=True，Session 1）；仓库 CI 只有 windows-latest 托管 runner，没有 self-hosted desktop runner，本轮未新增/验证任何 CI job，故不写「CI 全绿」。脚本与 JSON 已可直接给有桌面的 runner 消费；托管 runner 是否会话可交互未验证，未冒险加红门。
- **非 gating 观察（产品 a11y 缺陷，已有）**：启动时 HelpLink 的 UIA Name 是原始资源 key "help.shell_link_tip"（不是本地化文本 "打开帮助与快速说明（F1）"；resw 里该 key 有值）。已写进 JSON observations，不计入 63 项；是否修复由 lead 决定。
- 启动时 FocusedElement 不是可聚焦 XAML 控件（各次为 Pane/View 或 ControlType.Document/RootWebArea），此时直接 SendKeys ^z 不会触发壳层 accelerator；canonical 脚本先 Focus-El 真 UndoLink（并记录 FocusedElement）再测 ^z/^y/^+z，这比旧一次性探针更确定。首轮未 focus 的试验因此只得到 57/62，未保留为最终证据。
- OrdersGoal 的 ^s 仍是既有 in-memory SaveStatement（不 durable），脚本断言 ShellSaveText 始终为空；不声称落盘。
- 未跑全量 Windows pytest / 全量静态门（只跑相关 16 条）；未跑旧 C# NFStudio.UiSmoke 与 audit scripts 里静态源码探针 a11y_nav.py / navreach.py（它们不是真窗自动化，未并入 canonical）；未做可选截图。
- 全量真窗覆盖仅 1 条主旅程（63 checks）；不是 82 页逐页 UIA 测试。

## 6. 设计偏差

- 采用 PowerShell 5.1 + UIAutomationClient 作为唯一 canonical（沿用既有工具链），没有引入新 C# 测试工程；JSON/LOG/summary 由脚本直接产出，无独立 report 程序。
- 旧 windows_ux_p12_uia.ps1 保留为 alias 而非删除（引用/历史报告不断链）；静态测试从断旧脚本 token 改为断 canonical + alias 接线。
- 把 HelpLink 原始 key 记为 observations（非 gating）而不是让整条真实旅程红；如 lead 要把它升级成门，可改成 check。
- 未新增 CI workflow（原因见限制）。

## 7. 改动文件清单（本任务）

| 状态 | 文件 |
|---|---|
| A | scripts/windows_ui_uia_smoke.ps1（canonical 真窗 UIA 冒烟，UTF-8 BOM） |
| M | scripts/windows_ux_p12_uia.ps1（263 行 → 27 行 alias） |
| M | app/tests/test_windows_ux_save_shortcuts.py（harness token 指向 canonical + alias 断言） |
| A | results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-WINUI-UIA-REPORT.md（本报告） |
| A | results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/winui-uia-msbuild.log |
| A | results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/winui-uia-smoke.json |
| A | results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/winui-uia-smoke.log |
| A | results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/winui-uia-smoke.summary.md |
| A | results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/winui-uia-static-gates.log |

未跟踪/ignored 的 fixture 不在提交面：.nf-logs/winui-uia-runs/20261227-190933-18740（本次保留；其它试验数据根已清理）。

## 8. 可标 done 程度

**建议 task=winui-uia 标 done（范围内）**：Release MSBuild exit 0；真进程/真 HWND/真 UIA 树的 63 项旅程检查全过并 exit 0；可访问名称、焦点、^z/^y/^+z/^s 快捷键、输入→落盘→.md 导出均有 JSON+日志+哈希证据；旧探针收敛为 canonical + alias，可在有交互桌面的机器用一条 PowerShell 命令复跑。附条件/遗留：CI 未接（无桌面 runner），工作树含并行 WIP（需 lead 最终提交后按同命令 clean-tree 复跑一次），HelpLink 原始 key 作为非阻塞 a11y 观察待定。
