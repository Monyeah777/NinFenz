# Windows 底层缺陷猎手（常设流程）

> ⛔ 操作指令：本件是 Windows 底层缺陷的常设可复用流程，不是一次性报告。任何 Windows IADE 预览/合并前执行下面的「一次固定流程」；S2 及以上必须修复或登记带 owner + 到期日的豁免，不得为了变绿调松 --fail-on、删除自测或用无到期的条目压掉 finding。

## 定位

一个离线、stdlib-only 的静态/属性/变异探测器：`scripts/windows_defect_hunter.py`。
它把「刚刚亲历过的缺陷」变成可重复执行的规则 + 正反例自测，而不是一次性排查。

- 工具：`scripts/windows_defect_hunter.py`
- 契约测试：`app/tests/test_windows_defect_hunter.py`（被 `app-ci` 的 `pytest app/tests -q` 自动收集）
- 最近一次快照与结果：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-DEFECT-HUNTER-REPORT.md`
- 已审豁免：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/DEFECT_HUNTER_EXEMPTIONS.json`

它不联网、不靠真实墙钟做断言、不写产品代码，也不改 GATES / SELF_AUDIT / conftest。

## 一条命令

    python -X utf8 scripts/windows_defect_hunter.py --as-of 2026-12-27 --out .nf-logs/windows-defect-hunter.json
    python -X utf8 scripts/windows_defect_hunter.py --self-test
    python -X utf8 -m pytest app/tests/test_windows_defect_hunter.py -q
    python -X utf8 scripts/windows_defect_hunter.py --mutate ux-contract --json

退出码：0 = 没有达到 --fail-on（默认 S2）的 active finding；1 = 有；2 = 用法/内部错误。
`--json` 输出机读快照（schema = nf-windows-defect-hunter/1）；`--out` 同时落文件。
`--hunter rule` 只跑一条规则；`--fail-on S1|S2|S3|none` 调阈值；`--as-of` 固定证据新鲜度的判断日。

严重度口径：S1 = 已确认会造成数据丢失/进程崩溃的主路径缺陷；S2 = 条件性崩溃、丢更新、
假绿测试/假红计时这类高概率缺陷；S3 = 卫生/可维护性/已注释的兜底。

## 规则表（每个都能单独运行）

| rule | 抓什么 | 默认严重度 | 误报控制 |
|---|---|---|---|
| jsonnode-reuse | 方法参数是 JsonObject/JsonNode/JsonArray，被直接挂入新建请求（[...] = x、.Add(x)、new JsonArray(x)）且没有 .DeepClone() | S2 | 只认「方法参数为 JSON 节点」的实参；字面量、JsonNode.Parse、.DeepClone 都放行；字符串/注释里的假代码被屏蔽 |
| unlocked-write | 同一方法里对同一路径 read 后 write（AtomicFile/File.WriteAllText/File.Move...），方法体内没有 lock/Monitor/FileShare.None 等锁，也没有 WriteAllTextIfUnchanged / expectedRevision / expectedDigest 等 CAS | S2（StartupDiag/HomePaths 诊断类 S3） | 读写路径表达式必须相同；不同路径、CAS、锁都放行；有互斥分支造成的已知假阳性进豁免文件并写明理由 |
| rust-rename-gap | Rust core 的 atomic_write 先 `fs::remove_file(target)` 再 `fs::rename(tmp, target)`（7 个模块）；Windows 上读者会瞬时 NotFound，crash 在窗口内会丢旧全量 | S2 | 只认同一 `remove_file(arg)` 后 5 行内 `rename(tmp, arg/dst)` 的同样路径；直接 rename、不存在预删除、注释/临时件删除不报；已知 Rust 1.99.1 Windows `fs::rename` 本身已覆盖目标 |
| async-void | async void 处理器没有把整个函数体放进顶层 try + 非空 catch（或 catch 后还有未保护的语句） | S2 | 有顶层 try 且有非空 catch 的全部放行；并覆盖 49/49 个既有 handler 的真实计数 |
| empty-catch | catch 体为空或只有分号（有没有注释都算；有注释 → S3，无注释 → S2） | S2 / S3 | 注释感知；catch 里有任何语句（含 rethrow / log）就不报；字符串中的 catch { } 不算 |
| absolute-timing-assert | Python 测试里 assert 的数值上界/下界与 time.perf_counter / monotonic / time.time / datetime.now 的污点数据相关，却没有经过 perf_gate | S2（语义等待经审核可豁免） | 只认数值字面量或由数值字面量赋值的阈值；无时间来源、功能断言不报；语义超时等待的 6 条走过期豁免并由 sweep 报告佐证 |
| copy-anchor | Windows 测试用 (anchor in copy) 且 anchor 是中文 UI 文案（等于/包含 resw catalog 值）→ 改一句文案就假红 | S3 | 只认 (a) 正向 in 断言、(b) 断言右侧变量/调用名含 copy/resw/catalog、(c) CJK 字面量、(d) 命中真实 resw 值；「xx not in page」等反向断言不报；英文锚点/代码标识符不报 |
| stale-evidence | 按 --as-of 重算 risk.json 的 evidence_freshness：stale 汇总一条 S3，expired 汇总一条 S2；stored current 但 TTL 过期的列出 id | S2 / S3 | 不信任存储的 state，总是重算；evidence_policy.max_age_days 缺失时用 90；当前 36/36 current 时不报 |
| weak-assertion | 可被平凡变异击穿的断言：... or True / ... and False / assert 字面量 / 无调用的 x == x / len(x) >= 0 | S2 | 不把「两次调用的确定性比较」误判成自比较（left 含 Call 就放过）；is True 不误判；报告是真实可复现的假绿断言 |
| mutation-survivor | 仅 --mutate：对 helper 做 AST 比较/布尔运算突变，选定 pytest 仍然全绿 → 断言弱 | S2（仅 opt-in 运行） | 用临时 pytest 插件注入突变模块，不改仓内文件；只跑指定 helper 的测试子集；超时/非 0/1 退出计 invalid 不计分数 |
| stale-exemption | 豁免文件里已过期（S2）或已不再匹配任何 finding（S3）的条目 | S2 / S3 | 需要 fingerprint 完全一致；有到期日；不会静默吞掉过期豁免 |

## 一次固定流程（每次 Windows IADE 预览/合并前；不依赖 cron）

1. **基线认知**：self-test 必须先绿（它只用临时合成夹具，含正例、负例、对抗例与变异探针）：

       python -X utf8 scripts/windows_defect_hunter.py --self-test

2. **快照扫描**：固定 --as-of 与一个输出文件，报告里必须带 git HEAD、dirty_entries 与 generated_at：

       python -X utf8 scripts/windows_defect_hunter.py --as-of YYYY-MM-DD --out .nf-logs/windows-defect-hunter.json

   默认 --fail-on S2：exit 1 就表示有 S2 以上 active finding，不是工具坏了。

3. **分诊**：按 S2 → S3 顺序处理 findings；每条都有 fingerprint、修复建议、证据行。
   - 可立即修的：改产品/测试，再跑第 2 步；同一 fingerprint 消失即证明修复。
   - 确认是假阳性的：在 DEFECT_HUNTER_EXEMPTIONS.json 加一条，写明 reason、owner、expires（≤ 半年）；不要改 hunter 规则来「绕开」。
   - 真实的测试卫生/债务：保留在清单，安排人修（当前 weak-assertion / copy-anchor 就是这类）。
4. **豁免卫生**：过期豁免会让 finding 重新 active，并作为 stale-exemption S2 报出；
   修好后没删的豁免会以 stale-exemption S3 报出。每次扫描后看 summary 里的
   exemptions_expired / exemptions_stale 两个数。
5. **变异探针（改 helper 或改它的测试时）**：

       python -X utf8 scripts/windows_defect_hunter.py --mutate ux-contract --as-of YYYY-MM-DD --json

   报告 kill_rate 与 surviving mutant（描述到行）。survivors 会作为 mutation-survivor S2
   进入 findings；补一条能区分该边界的断言后重跑，直到 kill_rate 上升（不要求 100%，
   但每个 survivor 要能解释为等价变异或补测）。
6. **风险台账**：stale-evidence hunter 与 scripts/windows_risk_ledger.py --check 使用同一 TTL 语义；
   台账复核后重跑 hunter，不要手写「current」来过关。
7. **新缺陷类**：下次又遇到新的底层缺陷类别时，按同一模式扩一条规则：
   (a) 在 self-test 夹具里先写能复现的正例 + 必须不报的负例/对抗例；
   (b) 在 HUNTERS 里加规则并写清默认严重度与误报边界；
   (c) 跑 --self-test、pytest 该测试文件、真实仓库扫描；
   (d) 在报告里记下：规则、命中数、已修/遗留、误报控制。

## 误报与漂移控制

- 结构扫描用 comments/strings-aware 的 cs_views（字符串/注释里的 {} 或 catch 不参与）；
- 每条 finding 有稳定 fingerprint（规则+路径+符号/文本哈希，不含行号），行号只用于展示；
- 自测同时断言「好写法不报」：DeepClone、lock/CAS、完整 try/catch、perf_gate 接入、
  key-based 断言、反向文案断言、确定性双调用。
- 没有网络调用；不用真实时间做断言；唯一受日期影响的是 stale-evidence 的 --as-of
  （默认今天，测试固定日期；CI 应传固定 --as-of 避免跨日差异）。
- 共同工作区里别的 agent 可能在同一时间改文件：报告必须记录 HEAD 与 dirty_entries，
  findings 只对那次快照负责；修复后重跑而不是引用旧数。
- 当前快照的实测数字、固定豁免的 7 条理由、残余误报/局限与后续建议见结果报告。

## CI（可选，不是前提）

`app-ci` 已经通过 pytest 自动运行本工具的契约测试；若要在合并前把缺陷阈值也当门禁，
在 pytest 之后追加一步（建议先清到无 S2 或固定 --as-of 与已审豁免文件）：

    python -X utf8 scripts/windows_defect_hunter.py --as-of YYYY-MM-DD --json --out defect-hunter.json

本任务不新增 workflow，也不改 GATES/SELF_AUDIT/conftest。
