# ADR-0006：数据根解析、目录边界与链接逃逸拒绝

- 状态：accepted（2026-12-25）
- 背景：SR-07 的 `StartsWith(root)` 会放行同前缀兄弟目录与 `..`；R-01 季度探针又证实：数据根内的 junction 指向外部时，纯词法判断放行，而 `WorkbenchPage.Ade.cs` 的 artifact/code/dataset 写路径正是 `DataRootPath.IsInside` 之后直接落盘。数据根本身还有默认根/显式覆盖/便携标记、旧根迁移、双开锁与静默回退等约束。
- 决策：`HomePaths.Resolve` 是唯一优先级来源：`--data-root` > `NFSTUDIO_HOME` > exe 旁 `NFSTUDIO.portable` → `NFStudioData` > LocalAppData\NFStudio > appdir。`DataHome` 幂等建布局（state/data/cache/logs/crashes/backups/tmp/diagnostics + layout.json）；仅在 localappdata/portable/appdir 可写失败时回退并写 `FallbackNotice`，不静默换根。同一个数据根用 `.instance.lock` 的 `CreateNew` 原子获取；同 PID 可重入，死 PID/start-time 不符视为陈旧锁，近期损坏锁 fail-closed。`DataRootPath.IsInside` 先 `GetFullPath` 再逐段解析 ReparsePoint 到最终目标，按真实目录边界（含尾分隔符）做严格子路径比较；读路径用同一谓词，Home 样例区重叠检查也复用它。
- 后果：同前缀兄弟目录、`..` 与现存 junction/符号链接逃逸全部拒绝（QuarterlyRedTeamTests 真实输入覆盖 junction）；R-01 修复前该探针 exit 1，修复后 exit 0。残留：检查到写入之间仍有 TOCTOU（未做句柄级 containment），未解析的悬空链接不在本次覆盖内。
- 证据：app/windows/src/NFStudio.App.Core/DataRootPath.cs；app/windows/src/NFStudio.App.Core/HomePaths.cs；app/windows/src/NFStudio.App/Pages/WorkbenchPage.Ade.cs:105-109,154-162（写前 IsInside）；app/windows/tests/NFStudio.App.Core.Tests/QuarterlyRedTeamTests.cs；results/app/WINDOWS_IADE_AUDIT-2026-12-21/R01_EVIDENCE/01-redteam-before-fix.log、02-redteam-after-fix.log。
