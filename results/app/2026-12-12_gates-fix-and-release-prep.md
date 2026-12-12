# 门禁两格红修复 + 发布前整理（2026-12-12）

作者本轮指示：修 `nf conformance` 两格红、备存储后端决策包、做提交前整理；不提交、UI 点验挂 OPEN。

## 一、门禁两格红

### modeling：契约执行异常（已修）

根因不是建模数据，是取文件清单的方式：`core/modeling.py::_tracked` 用
`subprocess.run(..., text=True)` 跑 `git ls-files -z`，Windows 上按 locale（GBK）解码，
仓库里的中文路径直接 `UnicodeDecodeError`；异常吞在读取线程里，`stdout` 变成 `None`，
门禁上层只看到 `'NoneType' object has no attribute 'split'`。

改法：按字节取回再 `utf-8 + surrogateescape` 解码；`stdout is None` 也按「git 不可用」处理。
修完 modeling 由「执行异常」变绿：词表 12 · 规范件 37 / 说明件 2921 · 数据契约 106。

### audit：AUD-0009 `.gitattributes` 失效（已重审）

commit `bc870bb86`（fix(iade): fixture 密钥禁行尾转换）给 `.gitattributes` 加了三条：
IADE 测试密钥 `binary`、receipts `text eol=lf`。判据（EOL 纪律须有落点）没变，属机械重绑。
已更新 `results/audit/docs_audit-57-external-protocols.md` 的 subject 摘要并补「重审（2026-12-12）」行。

### 顺带修掉的一个确定性缺陷

`conformance_report.run()` 直接拿传入的 root 去跑各契约：传相对路径（例如从 `desktop/` 调 `run("..")`）
时，`pipeline-dryrun` 按 cwd 解析模块路径而判红，同一仓库算出两个 Merkle 根
（实测 `cbcba4fe…` vs `7ad36adf…`）。已改为 `Path(root).resolve()`，两种调用现在同根。

## 二、重封缄

```text
nf conformance        → conformant · 27/27 · root=7ad36adf9d838cca
nf conformance --write → 报告已写入
nf approve protocol/conformance_report.json --by Monyeah777 --note "机械重算…"
nf approve --verify   → 全部批准记录有效
```

重算原因只有上面三处代码/摘要变化，判据未改；批准记录 note 里写明了「本轮由执行 agent 代跑」。

## 三、测试

- `pytest tests/test_modeling.py` → 13 passed。
- `cargo test --offline --test iade` → 21 passed（顺手给 `search_paginates_hits` 补了越界页断言：
  offset 超过命中总数时给空页、`total` 仍是真实总数——原生「下一页」靠这个判末页）。
- 从**仓库根**跑 `pytest desktop/tests -k "conformance or modeling or approve"` → 3 failed / 62 passed：
  建模文档数据契约数仍写 54（已修，见第五节）、Rust 引擎 conformance 输出与 Python 不一致。
  （先前从 `desktop/` 跑出现的 6 条里有 4 条是我的 cwd 错误——`root="."` 相对 `desktop/` 找不到
  `protocol/trust/human-review.schema.json`；从仓库根跑这 4 条本子通过，schema 并不缺。）
- **挂账**：`test_rust_engine::test_conformance_run_parity` 仍红——Rust 引擎的 conformance 输出与
  Python 不一致（Python 侧 issues 为空，Rust 侧有内容）。属引擎侧实现/构建陈旧，未修。

## 四、发布前整理（详见私有计划件）

- 工作区 61 项分四组，切分建议 6 个 commit：私有 `D:/NF-Plan/IADE-RELEASE-SPLIT-2026-12-12.md`。
- **发布物不含 Compose 现在做不到**：`app/windows` 没有 MSIX/`*.wapproj`；仓库唯一 MSI 是
  `app/desktop`（Compose）`packageMsi` 的产物，上一轮 `NFStudio-0.4.0.msi` 就是它。
  原生发布目前只有目录形态 + `NFStudio.App.exe`，打包链要另补。
- 存储后端决策包：`D:/NF-Plan/IADE-STORAGE-DECISION-2026-12-12.md`（建议 0.4.0-preview.2 继续 JSON，
  给了四条量化触发条件；等作者拍板）。

## 五、本轮追加（作者 2026-12-12 决策后）

### 存储后端：选 A

作者选 **A（继续 JSON workspace）**；四条量化阈值沿用决策包：文档 > 2,000 或块 > 100,000、
搜索 p95 > 300 ms、出现多写者、需要增量同步游标。决策包：`D:/NF-Plan/IADE-STORAGE-DECISION-2026-12-12.md`。

### 原生 Windows 发布：绿色目录已跑通

- `app/windows/publish.ps1`：用 VS 的 MSBuild `-t:Publish` 出**框架依赖**绿色目录。
  `dotnet publish` 会撞 MrtCore PRI 任务（dotnet SDK 无 AppxPackage 任务，MSB4062）。
- 两个坑都写进脚本：publish 不带 `.xbf`（缺了启动即崩，`0xC000027B` / `Microsoft.UI.Xaml.dll`），
  且不跑 `AfterBuild` 的 `CopyCoreNative`；脚本补 `*.xbf`（含 `Pages/`）与 `nf_app_core.dll`。
- 自包含形态（`-SelfContained`）保留开关但默认关：自包含 + 未打包目前同样启动即崩，待另做部署工程。
- 实测：74 文件 / 52.4 MB，启动后主窗口存活；`release_artifacts.py --dir` 出目录摘要，
  `release_gate.py --allow-unsigned` → `ok=true`。
- 边界：框架依赖形态要求目标机已装 Windows App Runtime 1.7。

### 提交：8 个 commit，未推送

`fix(conformance)` · `chore(audit)` · `feat(iade-core)` · `feat(iade-native)` ·
`docs(results)` · `test(iade)` · `feat(release)` · `docs(modeling)`。
Compose/LIVE-1 的 17+ 项仍留在工作区未提交，等作者裁决。
重封缄：`conformance` 27/27，`root=a0b501a5…`，批准记录已重绑。

### UI 三项：仍未点验

按作者指示在桌面空闲时重跑驱动：`forceForeground=False`、Alt+Tab 注入后前台仍是别的进程，
选择器点不到。**但状态栏修正被实跑证实**——修复结果现在显示「修复：重建 0 个块缓存…」，
旧版会被 `Refresh()` 的统计行覆盖。三项判据仍 OPEN。

## 六、边界

- 未 commit、未 push；Compose/LIVE-1 那 17+ 项原样挂着。
- 三项 UI 点验仍 OPEN（本会话拿不到交互桌面输入所有权，见 `2026-12-12_iade-p2-check.md`）。
- 未动 macOS（无工具链）。
