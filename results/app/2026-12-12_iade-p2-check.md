# IADE P2 剩余交互点验尝试（2026-12-12）

## 做了什么

1. 复核承接面：HO-0003、`IADE-NATIVE-PLAN-2026-12-12`、`IADE_LEDGER`，以及工作区状态（原生 IADE 改动仍未提交，Compose 参考改动同时在场）。
2. 复跑基线：`cargo test --offline` 全绿（`--test iade` 21 passed）；`MSBuild NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64` 生成成功。
3. 新写 UI 自动化驱动 `app/windows/tests/NFStudio.IadeSmoke`（UIA + 应用内嵌 `#32770` 文件对话框），目标是让 P2 三项（资产导出文件夹选择 / 修复工作区 / 搜索下一页）变成可复现点验，而不是靠手感。
4. 结果：驱动能起 app、进 IADE、调按钮、枚举并驱动到对话框；但**三项点验仍未完成**，卡在“拿不到交互桌面输入所有权”（证据见下）。

## 阻塞证据

- `SetForegroundWindow` + `AttachThreadInput` + `SwitchToThisWindow` 组合返回 false；全程 `GetForegroundWindow()` 是用户的浏览器（pid 45960），不是 NF Studio。
- `keybd_event` 注入 Alt+Tab 连发 8 次，前台窗口不变。
- 鼠标 `SetCursorPos(500,500)` 后立刻读回是 (438,492)，且两次采样间光标自己动过——同一桌面有人正在操作。
- 截图取证：UIA 报对话框在 (49,83)-(1327,884)，实际该区域是浏览器；对话框被创建（控件树可枚举：`打开(O)`、`文件名(N):`、id=1148/1152）但始终压在后面，`SetWindowPos(HWND_TOPMOST)` 未改变可见性。
- 结论：本会话没有对活人正在用的桌面的输入控制权。继续强推会打断用户，且拿到的不是可复现证据。

## 顺带修掉的两个 UI 缺陷（代码层，未点验）

1. **操作结果被状态栏覆盖**：`ImportAsync` / `OnImportFolder` / `OnRepair` 都是先 `SetStatus(操作结果)` 再 `Refresh()`，而 `Refresh()` 会把状态栏改写成统计行 —— 「已导入：x.md」「修复：重建 N 个块缓存…」对用户根本不可见。已改为先刷新/选中、最后写操作结果。
2. **搜索末页文案错**：`LoadSearchPage` 在最后一页仍显示「（可下一页）」。已改为末页「（已到末页）」，0 命中「命中 0 个块」。

改动只在 `app/windows/src/NFStudio.App/Pages/IadePage.xaml.cs`，MSBuild 重新生成成功；但没有 UI 点验，按台账口径只能算 code，不算 done。

## 覆盖到哪

| P2 项 | 服务层 | UI 层 |
|---|---|---|
| 修复工作区 | `app/core/tests/iade.rs::repairs_missing_block_cache`（rebuilt_blocks=1） | 未点验 |
| 搜索下一页 | `search_paginates_hits`（limit/offset 分页） | 未点验（本轮修了末页文案） |
| 资产导出文件夹选择器 | 资产导出/验签有 core 测试 | 未点验（选择器在壳层，环境阻塞） |

## 遗留

- P2 三项仍 OPEN，判据不变：需要一个空闲的交互桌面（人工点一次，或让 agent 在无人使用的会话里跑）。
- 本机 app 的数据目录没落到 `~/NFStudio`，而是回退到 `bin/…/NFStudioData`（HomePaths 前两个候选建不出来）；测试工作区留在该目录（`native-sample.pdf`、`iade-sample.md`、本机 Ed25519 密钥），未清理。
- macOS 构建/运行仍 OPEN-EXTERNAL（无 Swift/macOS 工具链）。
- 存储后端（JSON workspace vs SQLite）与 Compose reference 去留仍待作者决策；commit/push 仍待作者批准。
- 驱动本身保留为下次点验的起点；它在“app 能拿到前台”的环境里应可直接跑完三项。
- 仓库门禁现状（与本次改动无关，已用“搬走本次新增 results 文件再跑”验证）：`nf conformance` 两格红——`modeling` 契约执行异常（`'NoneType' object has no attribute 'split'`）、`audit` AUD-0009（`.gitattributes` 被审对象已变）。`nf approve --verify` 仍全绿。未处理：重审/改写需要作者确认。
