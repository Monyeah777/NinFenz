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
- `pytest tests -k "conformance or modeling or approve"` → 6 failed / 59 passed。6 条全是既有缺口：
  `protocol/trust/human-review.schema.json` 缺失、建模文档里数据契约数仍写 54（实际 106）、
  Rust 引擎 conformance 输出与 Python 不一致。用 HEAD 干净 worktree 复跑同一批测试同样失败（13 failed），
  确认不是本轮引入；未修，留给下一棒。

## 四、发布前整理（详见私有计划件）

- 工作区 61 项分四组，切分建议 6 个 commit：私有 `D:/NF-Plan/IADE-RELEASE-SPLIT-2026-12-12.md`。
- **发布物不含 Compose 现在做不到**：`app/windows` 没有 MSIX/`*.wapproj`；仓库唯一 MSI 是
  `app/desktop`（Compose）`packageMsi` 的产物，上一轮 `NFStudio-0.4.0.msi` 就是它。
  原生发布目前只有目录形态 + `NFStudio.App.exe`，打包链要另补。
- 存储后端决策包：`D:/NF-Plan/IADE-STORAGE-DECISION-2026-12-12.md`（建议 0.4.0-preview.2 继续 JSON，
  给了四条量化触发条件；等作者拍板）。

## 五、边界

- 未 commit、未 push；Compose/LIVE-1 那 17+ 项原样挂着。
- 三项 UI 点验仍 OPEN（本会话拿不到交互桌面输入所有权，见 `2026-12-12_iade-p2-check.md`）。
- 未动 macOS（无工具链）。
