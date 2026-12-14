# NFStudio.IadeSmoke（实验性）

原生 IADE 页的 UI 点验驱动：UIA + Win32，目标是「资产导出文件夹选择 / 修复工作区 / 搜索下一页」三项各留一条可复现记录。

**现状（2026-12-13 复核）**：仍跑不通，四项全 FAIL（`.nf-logs/iade-smoke/run.log`）。驱动能起 app、进 IADE、调按钮、枚举并操作内嵌 `#32770` 文件对话框，但拿不到前台：`SetForegroundWindow` / `AttachThreadInput` / `SwitchToThisWindow` 全部无效，Alt+Tab 注入也不动，对话框被创建却压在别的窗口后面，鼠标键盘进不了它。

**替代证据**：同一能力的「默认目录」路径已由 `NFStudio.WorkbenchSmoke -- p2` 覆盖（搜索三页 / 修复重建 / 资产导出+校验），见 `results/app/2026-12-12_iade-p2-check.md`。**文件夹选择器本身仍无自动化证据**，只能人工点验。

**在空闲桌面上怎么用**：

```bat
rem 默认取 app/windows/src/NFStudio.App/bin/x64/Release/...；可用 NF_IADE_EXE / NF_CORE_DLL 覆盖
dotnet run --project app/windows/tests/NFStudio.IadeSmoke
```

会打印每一步状态文本、命中数、修复重建数、资产落盘路径，日志写在 `.nf-logs/iade-smoke/run.log`。`-- dump` 只枚举对话框控件树，用来排查选择器结构。
