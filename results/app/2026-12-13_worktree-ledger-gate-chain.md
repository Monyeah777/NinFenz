# 工作区增量台账与门禁修复链（2026-12-13）

> 本件只记录当前未提交增量的归属、孤儿增量的核验水位，以及门禁红的完整原因与修复实测。不是"门禁全绿"宣称。

## 一、未提交增量（20 条，不含本台账；修复前快照）

| 组 | 条目 | 归属记录 | 状态 |
|---|---|---|---|
| A | `app/desktop/src/main/kotlin/.../live/`（7 件：AdeSession / ArtifactGraph / ArtifactTask / DemoAgent / JavaRunner / Metric / SelectionContext）+ `resources/live-demo/`（4 件）+ `IadeAdePanel.kt`、`IadeImportSession.kt` 及对应测试、`IadeScreen.kt`/`App.kt`/`Main.kt`/`build.gradle.kts` | `results/app/2026-12-12_LIVE_DEMO.md`（自述 not release evidence） | 有记录；Compose reference 面，不作 0.4.0-preview 证据 |
| B | `protocol/conformance_report.json`、`results/app/2026-12-13_conformance-refresh.md` | `results/app/2026-12-13_conformance-refresh.md` | 有记录；root `c7f149c4`，27/27 |
| C | `app/core/src/iade.rs`（+35 行，2026-12-13 19:53） | 无 | 孤儿增量，见 §二 |

计数口径（与 §四 4.7 一致）：修前 **20** 条（7 未跟踪 + 13 已跟踪，不含本台账）→ 起草本台账时 **21** 条（8 未跟踪 + 13 已跟踪）→ 2026-12-13 门禁修复收尾 **31** 条（8 未跟踪 + 23 已跟踪）。下表是修复前快照；本轮新增的 10 个已跟踪改动见 §四 4.7。

> **外部并发件（不并入本台账计数）**：`plugins/nf-mesh/` 于 2026-12-13 20:42:00 由另一并发会话新建，未跟踪（`git status` 计 1 条 `?? plugins/`；截至 2026-12-13 20:48:09 已 14 个文件，可能仍在增长）。本次收口未触碰、未纳入 31。截至 2026-12-13 20:48：本台账写面收尾 31 条、全局 `git status --porcelain` 32 条，差额为 `plugins/`。此后外部并发件继续增长（20:49 另有 `app/android` 5 条改动等），本台账**一律不并计**——全局计数随外部会话变动，不构成本台账断言。

## 二、孤儿增量：PDF 单测

增量仅为文件末尾 `#[cfg(test)] mod pdf_tests`（2 个测试），不进入运行路径。

静态核验（已做，全部通过）：

- 覆盖对象是已提交代码：`89931afc5`（ASCII85）、`0186e1fc5`（ToUnicode CMap）。
- 引用符号与签名一致：`pdf_parse_cmap(&str, &mut HashMap<Vec<u8>, String>)`（`app/core/src/iade.rs:430`）、`pdf_decode_bytes(&[u8], &HashMap<Vec<u8>, String>) -> String`（:470）、`pdf_ascii85(&[u8]) -> Option<Vec<u8>>`（:601）；`use std::collections::HashMap` 见 :17。
- 断言类型成立：`Vec<u8>` 与 `&[u8; N]` 有 std 比较实现；`Option::expect` 用法正确。

动态核验（2026-12-13 20:52 补测）：

由派单方独立复跑两次；本收口会话未重跑，避免对 `app/core/target` 产生写面。

```text
# 在 app/core 下
cargo test --offline --lib pdf_tests
running 2 tests
test iade::pdf_tests::ascii85_decodes_pdf_filter ... ok
test iade::pdf_tests::cmap_maps_cid_to_unicode ... ok
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 15 filtered out; finished in 0.01s
CARGO_EXIT=0
```

环境前提（2026-12-13）：Rust 工具链在 19:52–20:30 被非本任务整体删除，20:47 经作者批准后重装**同版本** `rustc 1.99.1 (58cf8f9c3) host=x86_64-pc-windows-gnu`（未换版本）；`cargo fetch` 经 rsproxy 拉取 49 crates（exit 0），旧 registry 随工具链删除、依赖 rlib 指纹失效，故 `cargo test` 触发依赖全量重编 23.41s，`app/core/target` 既有产物未被破坏，明细见 `.nf-logs/2026-12-13_cargo-reinstall.md`（本地日志、不入仓、不纳入本台账计数）。风险：工具链被删的根因未查清（需管理员 USN），若同类清理再发生需重跑安装 + `cargo fetch`——属环境脆弱性，不是测试或代码缺陷。

结论：静态与动态双向成立：这两个测试是生效中的回归测试，覆盖已提交的 CMap/ASCII85 路径。

## 三、门禁红的两处独立原因（修复前诊断）

1. 批准失效（`nf approve --verify`，**节录**：stderr 的 `[FAIL]` 行与 stdout 表头合并展示，省略 PowerShell 的 stderr 包装行）：

```text
[FAIL] 批准已失效（对象内容已改）：protocol/conformance_report.json（修复指引：重新批准）
== nf approve --verify（1 条）==
```

2. 协议层回执过期：`receipts.verify_scope(protocol/RECEIPTS.json)` 报 3 条（**逐字**引用函数返回的字符串；CLI 打印时会在每条前加 `[FAIL] `）：

```text
协议回执根不一致：记录=9307550c88c28e0b 实测=edc434329b9309fd（修复指引：nf receipts --scope protocol --write）
文件内容已变：STRATEGY.md
文件内容已变：protocol/conformance_report.json
```

文案真源：`desktop/src/core/receipts.py:275`（`"文件内容已变：%s"`）与 `:281-291`（根不一致消息）。此前本件写作「文件摘要已变」属转述失真，已按原文改正。

**口径标注**：上面「实测 edc434329b9309fd」是「**HEAD 回执 + 当时工作区受覆面**」口径（用 HEAD 回执的条目集、读工作区字节重算）。若换成纯 **git 对象口径**（对 HEAD 每个回执件取 `git show HEAD:<path>` 字节重算），根为 `dd946c3a98438490…`，仍为同样 3 条（根不一致 + `STRATEGY.md` + `protocol/conformance_report.json`）——条目集合不变、只有根值不同。两个口径不混用：§四 的闭合值 `edc434329b9309fd` 属工作区口径。

**最早断点**在 `protocol/conformance_report.json`：HEAD 回执记录的摘要是 `da4ce0063da18fce…`，而该文件自 `7ebe8d734`（2026-12-12 19:50，「docs(modeling): 现状对照数字按 nf model --json 重核」）起摘要已变为 `46da3ec77a8e7aac…`；`7ebe8d734^` 的摘要仍与记录相符（`da4ce006…`）。STRATEGY.md 的两处改动（`e1534f177` 2026-12-12 21:03、`14096108d` 2026-12-12 22:03）也都晚于它；回执刷新在 `5ab6cba2a`（2026-12-06，其写入的回执根 `9307550c…` 与 HEAD 一致）。因此最早断点是 `7ebe8d734`，早于本次 20:26 刷新（`2026-12-13` conformance 刷新与台账起草），「只重批 conformance 不足以让门禁回绿」的结论成立。

实测状态（2026-12-13 20:32）：第 2 条已闭合——`protocol/RECEIPTS.json` 重算后 root=`edc434329b9309fd`、`verify_scope` issues 为空；第 1 条仍红且是唯一红项，重批留给作者。详见 §四。

## 四、修复实测与收口路径（2026-12-13 修复轮：task-1 实测 + 本次收口）

（4.1–4.5 的命令输出代码块均为**节录**：保留判定关键行，省略 PowerShell 对 stderr 的包装行与空行，stdout 表头与 stderr `[FAIL]` 行的先后按语义归并。）

4.1–4.5 是 task-1 已发生的实测记录，不是收口命令；收口序列见 4.6。

已实测：协议层回执重算后 root=`edc434329b9309fd`、`verify_scope` issues 为空；conformance root 未变（`c7f149c478e907c8`，27/27）；approve 唯一红项 = 批准失效（4.1–4.5）。

**顺序真源是 `protocol/release_policy.json` 的 `freeze_chain`，本台账只做转述、不另立顺序。** 收口路径取决于作者一个决定：两份新结果记录（本件、`2026-12-13_conformance-refresh.md`）是否入仓——两条路径见 4.6。内建链按以下机制排定：① conformance 的说明件计数只认 git tracked 面（见 §五），commit 会改变在册件数 → root 变，故 `conformance --write` 须在 commit 之后；② 协议层回执逐字节含 `protocol/conformance_report.json`，故 `receipts --write` 须在报告最终字节之后；③ 批准绑定对象 digest，故 `approve` 须在报告最终字节之后。

### 4.1 修前复核（三条全中）

```text
python scripts/nf.py receipts --scope protocol
  [FAIL] 协议回执根不一致：记录=9307550c88c28e0b 实测=edc434329b9309fd（修复指引：nf receipts --scope protocol --write）
  [FAIL] 文件内容已变：STRATEGY.md
  [FAIL] 文件内容已变：protocol/conformance_report.json
```

### 4.2 步骤 1：重算协议层回执

```text
python scripts/nf.py receipts --scope protocol --write
  ✓ 协议层回执已写入：protocol/RECEIPTS.json（根 edc434329b9309fd · 66 件）
  ↻ 派生面联动刷新：protocol/generated/receipt_chain.json · results/interop/*.json（12 面）
```

### 4.3 步骤 2：回执闭合证明（判据：issues 为空）

```text
python -c "import json,sys; sys.path.insert(0,'desktop/src'); from core import receipts; print(receipts.verify_scope(json.load(open('protocol/RECEIPTS.json',encoding='utf-8')),'.')[0])"
ISSUES= []
COUNT= 0
```

CLI 侧同结论：

```text
python scripts/nf.py receipts --scope protocol
== nf receipts --scope protocol（66 件 · root=edc434329b9309fd）==
  ✓ 每条回执折叠到根，且根与实时重算一致
```

### 4.4 步骤 3：conformance 只读复核——root 未变，未执行 --write

```text
python scripts/nf.py conformance
  conformant · 27/27 契约 · root=c7f149c478e907c8
  ✓ （27 条契约全 ✓，明细略）
```

机器面逐字比对：实时重算 root 全值 `c7f149c478e907c85b467e054b4589e75b1a8d43a8398f7c0870b62e7fc98621`，与在盘 `protocol/conformance_report.json` 的 `root` 相等（`root_equal=True`），亦与 §一 记录一致 → **root 未变动**，故不需要 `conformance --write`。

### 4.5 步骤 4：approve 仍 FAIL，且为唯一红项

```text
python scripts/nf.py approve --verify
  [FAIL] 批准已失效（对象内容已改）：protocol/conformance_report.json（修复指引：重新批准）
== nf approve --verify（1 条）==
```

```json
{"issues": ["批准已失效（对象内容已改）：protocol/conformance_report.json（修复指引：重新批准）"],
 "stats": {"records": 1, "stale": ["protocol/conformance_report.json"],
           "subjects": ["protocol/conformance_report.json"]}}
```

失效记录：主体 `protocol/conformance_report.json`，`by Monyeah777`，`approved_at 2026-12-12`，`stale: true`。

门禁级复核：`nf verify --only 35` 报「check 35 尚未迁入引擎」，故按 `verify.sh` 第 2404–2468 行**逐字抽出** check35 判据体（sha256 `234ca1f99fd5e8eab3733db10dea8cbe86071c9b7dd11d119e613b88db50950b`）单独执行：

```text
[FAIL] 批准记录：批准已失效（对象内容已改）：protocol/conformance_report.json（修复指引：重新批准）
深化面统计：管线 114 条（advisory 1142）· 回执 27 条 · 报告 conformant
```

其余子面（管线 dry-run / 馆藏回执 / 模块边界 / 一致性报告 / 无效语料 / 协议回执 / advisory 台账）零问题。即「两处红 → 只剩批准一处红」在 check35 判据上成立，不是只看两条 CLI 输出。

### 4.6 收口路径（二选一，取决于是否入仓）

**顺序真源**：`protocol/release_policy.json` → `freeze_chain` = `conformance --write` → `approve protocol/conformance_report.json` → `receipts --scope protocol --write`。本台账只转述。

> 沿革：上一版（派单方自拟，非首版）的收口顺序是 `commit → conformance --write → receipts --write → approve`，已按内建冻结链**整体替换**并删除，不保留两版并存；责任在派单方。

**路径 A：两份新结果记录现在不入仓、重批前不动 `protocol/` 任何在册文件**

```bash
python scripts/nf.py approve protocol/conformance_report.json --by Monyeah777 --note "conformance 2026-12-13 刷新 + 协议回执重算（root c7f149c478e907c8）"
python scripts/nf.py approve --verify    # 期望：无 [FAIL]
```

此处**有意省略冻结链末步 `receipts --write`**：回执已于 20:30 写入（root=`edc434329b9309fd`），而 `protocol/conformance_report.json` 的字节此后未变（mtime 停在 11:56:09，内容与实时重算一致），末步重算只会逐字节写回同值，省略不破坏闭合。边界：此后**任何入仓（commit）或写 `protocol/` 在册文件的动作**都会让批准再次失效；打算入仓就直接走路径 B，不要走完 A 再入仓。

**路径 B：决定入仓（commit 由作者本人执行；按内建冻结链）**

```bash
# 作者决定提交范围后提交（含两份新结果记录）
git add <决定入仓的路径> && git commit
python scripts/nf.py conformance --write        # ① commit 后 root 才稳定（说明件计数只认 tracked 面）
python scripts/nf.py approve protocol/conformance_report.json --by Monyeah777 --note "conformance 入仓后重封缄"
python scripts/nf.py receipts --scope protocol --write   # ② 回执逐字节含 conformance_report.json，须在报告最终字节之后
python scripts/nf.py approve --verify           # ③ 复核：期望无 [FAIL]
```

**事实依据（已核）**：`protocol/RECEIPTS.json` 的 66 条回执**不含** `protocol/approvals/*`（approvals 不在回执覆盖面，实测命中 0 条），故「approve→receipts」与「receipts→approve」两种次序都能闭合；但 `freeze_chain` 是正式协议，agent 自拟顺序不得覆盖——一旦将来回执覆盖面扩到 approvals，自拟顺序会静默失效。这是采用内建链的理由。

两条路径的批准动作都不能由 agent 代跑：批准是作者身份行为。本次收口未跑任何批准与 `--write`；§四 4.2 的回执重算与 4.7 的派生面刷新由 task-1 步骤 1 于 20:30:32 执行；路径 B 的 commit 与三步 `--write` 本次收口未跑。

### 4.7 本轮写面与计数口径

```text
protocol/RECEIPTS.json
protocol/generated/receipt_chain.json
results/interop/{c2pa,cid,cyclonedx,intoto,prov,sbom,slsa,vc}.json   （12 面同刻重刷，8 面内容有变）
```

未改 `protocol/conformance_report.json`（mtime 停在 11:56:09，早于修复轮 task-1；其工作区改动属 §一 B 组既有增量），未动 `app/`。

**责任句**：任务派单声明的写面是 `protocol/` 与 `results/app/`，未点名派生面 `results/interop/*.json`（`protocol/generated/receipt_chain.json` 落在已声明的 `protocol/` 前缀内，但同样未被点名）。这是派单方的写面声明疏漏；上述文件由命令 `nf receipts --write` 的内建派生面刷新写入，不是越权手写。

**计数口径统一**：修前 **20** 条（7 未跟踪 + 13 已跟踪，不含本台账）→ 起草本台账时 **21** 条（8 未跟踪 + 13 已跟踪）→ 本轮收尾 **31** 条（8 未跟踪 + 23 已跟踪；+10 为门禁修复写面的已跟踪改动）。

## 五、边界

- 修复轮与本次收口均未 commit、未 push、未代签批准。
- 全量 `verify.sh` 未跑（本机预计数小时）；已取证的是两条门禁 CLI + check35 判据体（从 verify.sh 逐字抽取后单独执行），其余 check 未取证，不得据此宣称门禁全绿。
- **说明件 2926 → 2928 的来源已定位**（此前的「未定位」推理作废）：`22d0536b7` 新增 `results/app/2026-12-12_iade-workbench-w1-w6.md`、`b87b8884d` 新增 `results/app/2026-12-12_iade-workbench-acceptance.md`；二者都落在 `protocol/normative.json` 的 informative glob `results/**` 内且已 tracked，各 +1（实测：`22d0536b7^`=2926 → `22d0536b7`=2927 → `b87b8884d`=2928）。
- **机制**：说明件计数只认 git tracked 面——`desktop/src/core/modeling.py:237-242`（`_tracked_filter`）→ `:370-388`（`_tracked`，跑 `git -C <root> ls-files -z`）。未跟踪新增**不影响** root（实测：工作区 glob 命中 3626 件、与 tracked 交集 2928 件，`nf conformance` 报 2928）；**一旦提交，在册说明件 +2 → modeling 契约 detail 变、conformance root 变**；在盘报告随即过期，按 §四 路径 B 重写报告后 `protocol/conformance_report.json` 字节变，**批准再次失效**。这是路径 B 必须先 commit 再 `conformance --write`、且 `approve` 必须放在报告最终字节之后（冻结链里它排在 `receipts --write` 之前）的原因。
