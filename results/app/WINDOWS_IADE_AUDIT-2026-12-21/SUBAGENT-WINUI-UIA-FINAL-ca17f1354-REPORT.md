# SUBAGENT WINUI/UIA FINAL REPORT — 干净树 63 项复测 + WorkbenchSession 冲突对话框真 UIA 点击

- 时间线：沿用 lead 分配 tree=tree-fab59704479f3feb；task=winui-uia（本轮消息未另给 ID；系统另报 tree-b7203ba04c2ddfe4 未当作分配）。
- 仓库 D:\NinFenz；HEAD ca17f135416d7e2d2eacf69f298847aa53a2a7da；branch v5-meta-capabilities-2026-12-06。
- 未 commit；未改 GATES.json / SELF_AUDIT.json / conftest；旧报告与旧证据未动，本报告与证据全部是新文件。
- 结果：**A) 63/63 PASS（exit 0，干净源码树）；B) 冲突对话框 32/32 PASS（exit 0，预置冲突）**。

## A. 干净树 UIA 复测（HEAD ca17f1354）

1. 用 VS2022 Community MSBuild 重新构建 Release x64（exit 0）：
   - 命令：& "C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe" app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal
   - 新 exe：sha256 649B4828B2DE9847B1A21AEDCAC589E5D1C3F7BB9249F77F9D60A5E1970D37BC（上次 HEAD adcf6ec06 构建为 AB6164…8C67，已变，说明新构建确实包含 ca17f1354 的 App.Core 改动）；App.dll sha256 CD0B20A4…69A160；nf_app_core.dll（未变）F8CEADD1122A7AEBABD12DBD27FEAF16B02F32DD615753E5C1F3C1AFE46C4D1F。
   - 构建日志：results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/winui-uia-final-ca17f1354/msbuild.log（441 bytes）。
2. 实跑 canonical 脚本 scripts/windows_ui_uia_smoke.ps1 -OutDir results\app\WINDOWS_IADE_AUDIT-2026-12-21\logs\winui-uia-final-ca17f1354 -KeepDataRoot：
   - **exit 0；63 checks / 63 passed / 0 failed**；started 2026-12-27T12:53:10Z → finished 12:53:31Z（20.8s）。
   - repo.head = ca17f135416d7e2d2eacf69f298847aa53a2a7da；**repo.dirtyPaths = 0**（脚本记录路径集 app/windows/src、app/windows/tests、app/tests、scripts、.github/workflows 为空）。
   - 真窗口：PID 23588，HWND 14616680，class WinUIDesktopWin32WindowClass，ownerPid 匹配，IsWindow/可见=True，UIA 根 Window "NF Studio" 1280x800；CloseMainWindow 优雅退出 ExitCode=0、killed=false。
   - 与前一轮同一脚本、同一 63 个 check id 全过：Ctrl+Z/Y/Shift+Z 真字节回退/重做；SpecBox 聚焦 Ctrl+Z 不回退壳层；MyActions Ctrl+S 写 my-actions/actions/ma_ba8bf4ec9e6cf3fe.json（801B）；Workbench Ctrl+S 写 blocks JSON；Editor Build→Share Ctrl+S 写 share-20261227-205325.md（81B）；OrdersGoal Ctrl+S 只是内存 SaveStatement 不冒充落盘；首页/我的动作/工作台/Editor/Share/Orders 切页、a11y 名称、FocusedElement 检查全部照旧通过。
   - 新数据根（保留）：D:\NinFenz\.nf-logs\winui-uia-runs\20261227-205311-13600。
   - 仍存在的非 gating 观察：启动时 HelpLink 的 UIA Name = 原始 key "help.shell_link_tip"（已写 JSON observations，不计 63 项）。
   - 说明：整个 git status 仍有其它并行遗留（M results/app/perf.json、?? .ptc-scan-tmp.py、?? .ptc-tmp/、?? SUBAGENT-A05-REPORT.md、?? ux-p2-share-out/），不在脚本记录路径集内、非本任务、未动；脚本记录的源码路径集 dirty=0 才称「干净源码树复测」。

## B. WorkbenchSession 冲突对话框 — 真实 UIA 点击（预置冲突，非两窗口）

新增 scripts/windows_ui_uia_session_conflict.ps1（canonical 冲突旅程冒烟；写 winui-uia-session-conflict.json/.log/.summary.md；退出码 0/1/2）。

### 方法与诚实边界

- **没有启动两个真实窗口**。用单窗口 + 外部写入 workbench-session.json 模拟「另一窗口已写过」的预置冲突（prompt 允许「两窗口/预置冲突」）。该外部写与第二窗口写命中的是同一 stale-writer CAS 路径（同一个 WorkbenchSessionStore.Save：current != baseline → 记录 conflict + 返回 false）；**不声称验证了双窗口显示/多窗口枚举**，New Window 入口本轮未走。
- 触发：页面 OnLoaded 基线加载后，外部把 session document_id 改成另一文档；随后 UIA 选 DocList 中的另一个真实 ListItem（SelectionItemPattern.Select）→ OnDocSelected → SaveSession → CAS 失败 → SetStatus(Pending) → ShowSessionConflictAsync → 真 ContentDialog 出现。
- 点击：对真 ContentDialog 的按钮用 UIA InvokePattern.Invoke（PrimaryButton/SecondaryButton）。
- 数据：nf-app-core iade-import-text 造 3 个文档：A id iade-aa08c8ac8e13、B id iade-29f6b087a156、C id iade-d5a83d913208；均走真实 core。

### 实测经过（最终 run：2026-12-27T12:56:09Z → 12:56:15Z，6.4s，32/32 PASS，exit 0）

| 步骤 | 观察（UIA / 磁盘） |
|---|---|
| 进入工作台 | DocList UIA 列出 3 个 ListItem：uia-doc-A.md · iade-aa08c8ac8e13 / uia-doc-B.md · iade-29f6b087a156 / uia-doc-C.md · iade-d5a83d913208；ShellContextText=工作台；自动选 A 并写 workbench-session.json document_id=A |
| 预置冲突 + 本地改选 | 外部写 session document_id=B（sha 改变）；UIA 选中 uia-doc-C.md · iade-d5a83d913208；磁盘仍是 doc B（本地 C 未写，冲突前不覆盖） |
| 对话框出现（第 1 次） | 名为「另一窗口已修改工作台会话」的元素：ControlType.Window / className Popup；按钮 PrimaryButton=重新载入、SecondaryButton=保留本地、CloseButton=取消（均 ControlType.Button） |
| 冲突记录 | logs/workbench-session-conflicts.ndjson 第 1 条：schema nf-workbench-session-conflict/1、reason=stale-writer、kept_current=true，baseline_sha256/current_sha256 有值 |
| 点击「重新载入」 | Invoke PrimaryButton；对话框标题元素消失；LeftStatus=已重新载入另一窗口保存的工作台会话；磁盘 document_id 仍 B（对方版本，未被本地 C 覆盖）；UIA 选中项变为 uia-doc-B.md · iade-29f6b087a156 |
| 第二次预置冲突 | 外部写 session document_id=A；UIA 选中 C；磁盘仍是 doc A（未覆盖本地）；对话框第 2 次出现（标题/按钮同上）；冲突日志增至 2 条，仍 reason=stale-writer、kept_current=true |
| 点击「保留本地」 | Invoke SecondaryButton；对话框标题元素消失；LeftStatus=已按你的选择保留本地工作台会话并覆盖磁盘；磁盘 document_id 变为 C（本地版本，覆盖了对方 A）；UIA 仍选中 uia-doc-C.md · iade-d5a83d913208 |
| 结束 | 进程仍活着 → CloseMainWindow → 优雅退出 ExitCode=0、killed=false |

- 运行：PID 7788，HWND 1837190；exe sha 649B48…37BC（同 A 的新构建）；HEAD ca17f1354；该轮 dirtyPaths=1，唯一项为当时还未跟踪的新脚本 ?? scripts/windows_ui_uia_session_conflict.ps1（A 轮之后新增）。
- 数据根（保留）：D:\NinFenz\.nf-logs\winui-uia-runs\conflict-20261227-205609-22408
- artifacts（hash 在清理前算）：
  - workbench-session.json — 184 bytes，sha256 0D3FF5DFFD7532111BFBFDDE1FA9FA57B2637DF3EF6C07B786BF17E34E3D7924（最终 document_id=iade-d5a83d913208）
  - logs/workbench-session-conflicts.ndjson — 814 bytes，sha256 3A795616A168ED2D1E2B85ADB1E014937C4B6931456A4215E03164A47C60B583（2 条 stale-writer）
- 脚本前两轮失败均为测试自身问题、已修：① 首轮只按普通 Button 名称枚举找不到 Primary（改用 AutomationId PrimaryButton/SecondaryButton 后 name 确认为「重新载入」「保留本地」）；② 第二轮点击保留本地后立刻读 LeftStatus 被旧的 Pending 文案（也含「保留本地」子串）误命中、读盘过早（改为等成功文案「已按你的选择保留本地…」并等磁盘 document_id=C）。两轮的临时数据根已删除，未保留为证据；最终第 3 轮 32/32、exit 0。

## C. 证据文件（全部新文件；位于 results/app/WINDOWS_IADE_AUDIT-2026-12-21/）

- SUBAGENT-WINUI-UIA-FINAL-ca17f1354-REPORT.md（本报告）
- logs/winui-uia-final-ca17f1354/msbuild.log
- logs/winui-uia-final-ca17f1354/winui-uia-smoke.json（53841 bytes，schema nf-winui-uia-smoke/1，63/63）
- logs/winui-uia-final-ca17f1354/winui-uia-smoke.log
- logs/winui-uia-final-ca17f1354/winui-uia-smoke.summary.md
- logs/winui-uia-final-ca17f1354/winui-uia-session-conflict.json（93936 bytes，schema nf-winui-uia-session-conflict/1，32/32）
- logs/winui-uia-final-ca17f1354/winui-uia-session-conflict.log
- logs/winui-uia-final-ca17f1354/winui-uia-session-conflict.summary.md
- logs/winui-uia-final-ca17f1354/static-gates.log（21 passed in 0.63s：test_windows_ux_save_shortcuts.py + test_windows_ux_undo.py + test_windows_setparams_session_conflict.py）
- scripts/windows_ui_uia_session_conflict.ps1（新）
- 旧文件 scripts/windows_ui_uia_smoke.ps1、scripts/windows_ux_p12_uia.ps1、app/tests/test_windows_ux_save_shortcuts.py 及上一轮日志未改。

复跑：

    # A) 干净树 63 项（约 21 秒）
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/windows_ui_uia_smoke.ps1 -OutDir results\app\WINDOWS_IADE_AUDIT-2026-12-21\logs\winui-uia-final-ca17f1354 -KeepDataRoot

    # B) 预置冲突 + 真 ContentDialog 点击（约 7 秒）
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/windows_ui_uia_session_conflict.ps1 -OutDir results\app\WINDOWS_IADE_AUDIT-2026-12-21\logs\winui-uia-final-ca17f1354 -KeepDataRoot

## D. 限制 / 未覆盖

- 冲突对话框用预置外部写触发，**非两个真实窗口**；未验证多窗口枚举、窗口间显示、New Window 入口。若 lead 必须双窗证据，需要再开一轮专门做（需枚举同 PID 顶层 HWND、分别操作两个 UIA 根）。
- 仍未接 CI（无解锁交互桌面/self-hosted runner；托管 windows-latest 未验证能跑 WinUI 桌面 UIA）。
- 未跑全量 Windows pytest（只跑相关 3 个文件 21 条）；未截屏（可选）。
- 既有观察未变：HelpLink UIA Name 是原始 key "help.shell_link_tip"。
- 测试过程副作用：只新增本任务文件、数据根与日志；旧证据文件保持原样。未 commit、未改 GATES/SELF_AUDIT/conftest。

## E. 结论

**可标 task=winui-uia 在 ca17f1354 的复测 done**：干净源码树 Release 重建 exit 0，63/63 真窗 UIA 检查全过并记录新 HEAD；WorkbenchSession stale-writer 冲突的 ContentDialog 在真窗口出现、两个选择都被真实 UIA 点击，磁盘结果分别为「保持对方版本（B）/用本地覆盖（C）」并有冲突日志与哈希；单窗口预置冲突这一边界已如实记录。
