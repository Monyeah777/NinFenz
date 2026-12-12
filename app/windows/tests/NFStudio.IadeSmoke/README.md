# NFStudio.IadeSmoke（实验性）

原生 IADE 页的 UI 点验驱动：UIA + Win32，目标是「资产导出文件夹选择 / 修复工作区 / 搜索下一页」三项各留一条可复现记录。

**现状**：2026-12-12 在本机没跑通。驱动能起 app、进 IADE、调按钮、枚举并操作内嵌 `#32770` 文件对话框，但拿不到前台（`SetForegroundWindow`/`AttachThreadInput`/`SwitchToThisWindow` 全部无效，Alt+Tab 注入也不动），对话框被创建却压在别的窗口后面，鼠标键盘进不了它。详见 `results/app/2026-12-12_iade-p2-check.md`。

**在空闲桌面上怎么用**：

```bat
dotnet run --project app/windows/tests/NFStudio.IadeSmoke
```

会打印每一步状态文本、命中数、修复重建数、资产落盘路径，日志写在 `.nf-logs/iade-smoke/run.log`。`-- dump` 只枚举对话框控件树，用来排查选择器结构。
