# NF 本体 · ON-07 G-06 freshness slice 实施报告

> 文件名日期 2026-12-24；实际实现与执行约 2026-12-25 00:46–00:57 +08:00。Timeline：tree=tree-89b8fc11482685fa；task=onto-slice-build。仓库 D:/NinFenz。
> 本报告记录一个**切片内原型**：只读链、隔离 store、隔离演练 Release。不是已批准全局 schema，不是生产发布门，不写真实 Release，不改生产 GATES/SELF_AUDIT/gates.json/验证脚本/阈值/baseline；未 commit、未 reset。

## 0. 先给结论

1. 已新增 [scripts/on06_slice.py](D:/NinFenz/scripts/on06_slice.py)：包含 append-only JSONL 账本、content-addressed blobs、冻结 gate definition/authority、只读 capture、真实/夹具 run、独立审计重放、七状态派生、共享 read model、compare、隔离演练 release、acceptance 命令。
2. 已新增 [desktop/src/core/on06_g06_readonly_view.py](D:/NinFenz/desktop/src/core/on06_g06_readonly_view.py)：与 CLI/audit 共用同一 state view 的只读 view model；ui-probe 如实标为**非真窗**，未驱动 WinUI、未使用 UIA。
3. 已新增 [app/tests/test_windows_on06_slice.py](D:/NinFenz/app/tests/test_windows_on06_slice.py)：16 条测试全部通过（16 passed in 20.16s）。
4. 验收命令 `python scripts/on06_slice.py acceptance --root D:/NinFenz --workdir .nf-logs\on06-acceptance --json` 返回 **ok=true，12/12 cases ok，exit 0**；结果保存在 `.nf-logs/on06-acceptance/acceptance-20261224T165524Z-2e780cfc/`。
5. 独立真实快照（非夹具）：冷启动查询为 **UNKNOWN(NO_ADJUDICATION)**；真实运行现有 `windows_gates_freshness.py --check --json` 得 exit 1 / ok=false，经独立审计登记裁决后 canonical state 为 **FAIL**、eligibility 为 **blocked**；三消费者 view_digest 相同；授权演练决定只能是 **withheld**，`released` 被拒且不写账本。

## 1. 实施内容

### 1.1 新增文件（只新增以下实现与测试，未改生产文件）

| 文件 | 内容 |
|---|---|
| `scripts/on06_slice.py` | 126672 bytes；`sha256:b937a22d9451ce595c95fb0ee53f69fff2f9c50519e95be6ad2cc991cb778cf2`。完整 slice 实现 + CLI + acceptance harness。 |
| `desktop/src/core/on06_g06_readonly_view.py` | 3039 bytes；纯只读 view-model 投影，无写通路、无时钟、无 gate 逻辑。 |
| `app/tests/test_windows_on06_slice.py` | 14751 bytes；隔离 store 的 pytest 测试与 CLI 冒烟。 |

### 1.2 隔离 store 结构

`init --store <dir> --root <repo>` 新建且拒绝覆盖非空目录，包含：

- `authority.json`：canonical JSON 的冻结 authority（should C0、policy、gate definition（含 evaluator pin）、具名 actors、ledger id）。`authority_digest = H("nf-on06:authority/1", canon(authority))`。
- `gate_definition.json`：canonical JSON 的冻结 D body；读取时校验与 authority 内 definition 一致，且重算 `H("nf-gate/1:definition", canon(D_body))`。
- `ledger.jsonl`：只追加、每条一行 canonical JSON；entry 含 schema/ledger_id/seq/prev/kind/recorded_at/writer/idempotency_key/body/entry_digest。读时逐条重算 seq、prev、entry_digest、writer 授权、body 公式与摘要、idempotency key 唯一，坏字节/缺口/非 canonical/未知 kind 一律 **CONFLICT(LEDGER_INVALID)**，不截断坏尾。
- `blobs/<64hex>`：以原始字节 SHA-256 寻址的 case bundle 与冻结 evaluator 脚本；缺失不默认通过，哈希不符为完整性失败。

冻结常数：`ledger_id=ldg:on06-g06`、`gate:windows-iade:g06-freshness@1`、`g06-freshness-input/1`、`release:on06-g06-rehearsal:1`。本次 authority_digest = `sha256:492dff90ea51da51f2c8ef656313e88160c0f6aff17144c4b074e0f417be8fbc`，gate definition_digest = `sha256:27b624d233feaa0f01fab6e9f320b3076bc0680d526ede4ae931525e141ca01f`，evaluator raw pin = `sha256:8138a334300b2e925bead379edd897ec237d715eb2407526982b5373a100dd92`（与 ON-06 一致，脚本未改）。

实现的 ON-04 公式：`H(domain, bytes)=sha256(UTF8(domain)||0x00||bytes)`，`entry_digest`、`intent_digest`、`ledger_digest`、`checkpoint prefix{seq,head_digest,ledger_digest}`、`evidence_set_digest`、`view_digest`、run/adjudication/release digest 均按提案公式计算。空账本前缀定义为 `seq=0, head_digest=GENESIS`（ledger_digest 对空 entry_digests 列表计算），这是 cold-start 可比较的基础。

### 1.3 实现的命令面

```text
python scripts/on06_slice.py init --store <dir> --root D:/NinFenz --json
python scripts/on06_slice.py capture --root D:/NinFenz --out <S.json> --json
python scripts/on06_slice.py run --store <dir> --root D:/NinFenz --subject-file <S.json> --json
python scripts/on06_slice.py adjudicate --store <dir> --subject-file <S.json> --json   # 授权 auditor 独立重放后追加 A
python scripts/on06_slice.py state --store <dir> --subject-file <S.json> --consumer cli|audit|ui --json
python scripts/on06_slice.py audit --store <dir> --subject-file <S.json> --json         # 独立重放（镜像子进程）
python scripts/on06_slice.py ui-probe --store <dir> --subject-file <S.json> --json      # 非真窗 view-model
python scripts/on06_slice.py compare --cli <f> --audit <f> --ui <f> --expect-state ... --expect-eligibility ... --require-equal-view-digest --json
python scripts/on06_slice.py release --store <dir> --subject-file <S.json> --by <actor> --decision withheld|released --reason <text> --json
python scripts/on06_slice.py release-status --store <dir> --subject-file <S.json> --json
python scripts/on06_slice.py acceptance --root D:/NinFenz --workdir <dir> --json
```

- `run` 只记 did：只读捕获 HEAD + 三份输入（捕获前后重取，变动则重试/放弃，不拼接两个时刻），核对真实 evaluator 脚本 raw hash 等于 D pin，运行根仓库的 `scripts/windows_gates_freshness.py --check --json`，运行后再次捕获确认快照未动；随后冻结 case bytes、append `evidence.recorded` 与 `run.closed`，**不写裁决**。
- `adjudicate` 只记 was：auditor 从冻结 ledger/authority/blob 重新读，独立用冻结 evaluator bytes 在临时镜像（git init + 捕获 HEAD）重放 `--check --json`，对照 case observed、outcome/native 映射、run 绑定、plan_digest、writer 授权后，才 append `adjudication.recorded`。runner 与 auditor 是不同 actor 角色。
- `state` 每次都从原始 ledger/authority/blob 派生（无缓存状态字段）；同一派生 payload 生成 `view_digest=H("nf-on06:state-view/1",canon(view))`，外层为 `{consumer, read_at, view_digest, view}`。
- `audit` 重新读盘并用镜像子进程重放；与 in-process 重放结果不一致时强制 `CONFLICT(AUDIT_REPLAY_MISMATCH)`，不挑绿。
- `compare` 同时核对每个 wrapper 的 canonical view_digest、state/gate_ref/subject/eligibility 一致、期望 state/eligibility、可选三者 digest 全等。
- `release` 只有 authority 中具名 `release_owner`（本 slice 夹具身份 `fixture-release-owner`）可写；`released` 还要求当前 state=PASS 且 eligibility=eligible；否则 `RELEASE_BLOCKED` 且不写账本。本 slice 的 release 仅是 `release:on06-g06-rehearsal:1` / scope `on06-g06-rehearsal`，`artifact_set_digest=null`，不是真实产品 Release。
- 七状态派生实现 ON-04 §6.2 / ON-06 §4.4 的收紧规则：多 active 异 digest → CONFLICT；无 active → UNKNOWN；同一 (D,S) 多份不同 case → CONFLICT(AMBIGUOUS_EVIDENCE_SET)；缺 blob/缺 evaluator → UNKNOWN(EVIDENCE_OR_EVALUATOR_UNAVAILABLE)；字节 hash 不符 → CONFLICT(EVIDENCE_INTEGRITY_INVALID)；同 id/version 不同 gate digest → CONFLICT(DEFINITION_DIGEST_MISMATCH)；合法版本升级旧裁决不沿用 → UNKNOWN(NO_ADJUDICATION_CURRENT_DEFINITION)；C 中所有有效裁决 outcome 必须一致，否则 CONFLICT(CONTRADICTORY_ADJUDICATIONS) 或复算不等 CONFLICT(ADJUDICATION_RECOMPUTE_MISMATCH)；旧主体有可准入裁决而当前主体无 → STALE(SUBJECT_CHANGED, prior_subject)；冷启动空账本 → UNKNOWN(NO_ADJUDICATION)；永不因 seq 靠后/时间新而选最后一条。

## 2. 验收执行与证据

### 2.1 规定 acceptance 命令

```text
python scripts/on06_slice.py acceptance --root D:/NinFenz --workdir .nf-logs\on06-acceptance --json
```

实际结果：**exit 0；ok=true；passed 12/12；failed=[]**；run_dir = `.nf-logs/on06-acceptance/acceptance-20261224T165524Z-2e780cfc`（内含每 case store、subject/wrapper/result JSON 与 `acceptance.json`）。同时单独运行 `pytest app/tests/test_windows_on06_slice.py -q` = **16 passed in 20.16s**。

| 矩阵 case | 结果 | state / eligibility | reason / 备注 |
|---|---|---|---|
| cold_start_unknown | ok | UNKNOWN / incomplete | NO_ADJUDICATION；三消费者 digest 同 |
| pass_fixture_eligible | ok | PASS / eligible | 夹具；自动化不 release，仅具名 owner 可追加 released |
| fail_fixture_blocked | ok | FAIL / blocked | released 被拒，owner withheld 成功 |
| evaluator_error_blocked | ok | ERROR / blocked | exit 2 夹具，不降格 PASS |
| stale_subject | ok | STALE / stale | 旧 PASS 仍为旧主体历史，prior_subject=S_old |
| gate_digest_mismatch_conflict | ok | CONFLICT / blocked | DEFINITION_DIGEST_MISMATCH（同 id/version 换 digest） |
| definition_bump_unknown | ok | UNKNOWN / incomplete | 合法升版 NO_ADJUDICATION_CURRENT_DEFINITION，不是 STALE |
| missing_evidence_unknown | ok | UNKNOWN / incomplete | EVIDENCE_OR_EVALUATOR_UNAVAILABLE；缺 blob |
| tampered_evidence_conflict | ok | CONFLICT / blocked | EVIDENCE_INTEGRITY_INVALID；改一字节 |
| missing_evaluator_unknown | ok | UNKNOWN / incomplete | 缺 evaluator 正文同样不可评 |
| conflicting_adjudications_conflict | ok | CONFLICT / blocked | 先 FAIL 再追加伪 PASS 记录，仍 CONFLICT（ADJUDICATION_RECOMPUTE_MISMATCH）；两条记录保留，不按 seq 取最后 |
| real_snapshot | ok | FAIL / blocked | 真实根仓库只读执行 + 独立重放；详见 2.2 |

各 case 的完整 view_digest 在 result JSON 中；e.g. cold_start = `sha256:33767ff1fdbe9d583f1044c3e9e396b024a24f711229b51478c82ff991f39270`，pass fixture = `sha256:7356655fcd6ec295ed36e9c7d41eb940cf6f17220fcced258d3e31e4fe37ca44`，fail fixture = `sha256:efce806a43ba22e5411fcb7e85db100c794ad9fa9f4006b2122e111b436bbab4`。

### 2.2 独立真实 S0 冷启动 + 当前快照合法裁决（CLI 逐条执行）

独立产物目录：`.nf-logs/on06-real-snapshot/`。未修改任何生产输入，只读；当前工作区已有的 `app/results/GATES.json` / `SELF_AUDIT.json` 修改是并行会话既有状态，不是本任务写入（`git status` 只多出本次三个新增文件与报告）。

**捕获（2026-12-25 00:54 +08）**

- HEAD = `b69624a83738e9b1db9313514566490d265e919a`（ON-06 规格里的 c682 已移动；输入文件字节 hash 仍与规格 §2.2 同一组）。
- 三份输入原始 SHA-256：
  - `app/gates/gates.json` = `sha256:6808ef633e6c9e476bb4b9251abba142244af7bac3ae2d3800a6021a17e439e3`
  - `app/results/GATES.json` = `sha256:3b2eb8b45a2457ab2634da13b1ce42de983965cdcb65db2864be0947da2a1f34`
  - `app/results/SELF_AUDIT.json` = `sha256:2b686050ea0a03dcded0bdd59005f49445db3fd291bd5b12ad29c7ae24ca7fb9`
- 按 ON-06 §2.1 计算 SubjectRef：`{"kind":"g06-freshness-input/1","digest":"sha256:5d43f1d2939608586f32542bd1d30ebf6ff97699bed7cd83fa65ee2f27d8d1d3"}`（HEAD 变了，所以与 ON-06 文本里的 S0 700f… 不同；这是当前快照的新 S_now，不把旧向量当当前）。

**冷启动（init 后、任何 entry 之前；subject 来自上述捕获）**

- `state --consumer cli` / `state --consumer audit` / `state --consumer ui` / 独立 `audit` / `ui-probe` 全部：state = **UNKNOWN**，reason_code = **NO_ADJUDICATION**，eligibility = **incomplete**。
- 三消费者 view_digest 同为 `sha256:0748fddd6a0bd9c589f1807368c70abc6a72d88d205cedb28bde7aecd915e79d`；`compare --expect-state UNKNOWN --expect-eligibility incomplete --require-equal-view-digest` = ok true，consumers [cli, audit, ui]，prefix seq 0 / head_digest = GENESIS / ledger_digest = `sha256:796dc6e5cba17c36b1f67e91100c0fadefd5625a447ffb801819d036b211da8a`。
- 没有拿旧 GATES 的 38 PASS 或旧 a119 head 作当前状态；空账本不显示 PASS/FAIL。

**真实只读运行（根仓库实际脚本子进程）**

- `run --subject-file S0.json` exit 0（命令成功），记录：
  - run_id = `run:on06-runner:6172fba339db4e26acfb65d0d11da960`
  - run_digest = `sha256:5cbbacdae09db81288df0ea56d84ab03c576edadad061dcc8ff6717f09fe1927`
  - evidence_id = `ev:sha256:50f32f535e959324a9bfadf020bf7e846308d30f3e2db5489d624bc09184059f`（case bytes 81617 bytes）
  - 原生 exit_code = **1**，ok=false，native_verdict = **exit=1;ok=false**；issue 完整为：
    - `stale GATES.head: a1194815b5fc54be1f2263ff501521cf1396e07b != git HEAD b69624a83738e9b1db9313514566490d265e919a`
    - `stale SELF_AUDIT.head: a1194815b5fc54be1f2263ff501521cf1396e07b != git HEAD b69624a83738e9b1db9313514566490d265e919a`
    - gates_present/expected 均为 QA0..QA8，gates_missing=[]。
- run 后、adjudicate 前再查 state = **UNKNOWN / NO_ADJUDICATION**（证实 runner 不自裁、有证据不等于有 was）。

**独立审计重放与裁决**

- `adjudicate` 由 auditor 角色从冻结 bytes 在临时镜像子进程重放，exit 1；append A：
  - adjudication_id = `adj:sha256:9d429c5308bfd60afaa39c8c121a762373ac5a9df2dbe40ff4e736b358d5252a`
  - adjudication_digest = `sha256:9d429c5308bfd60afaa39c8c121a762373ac5a9df2dbe40ff4e736b358d5252a`
  - outcome = **fail**，native_verdict = **exit=1;ok=false**，evidence_set = [上面的 ev]，run_refs 引用上面的 run。

**裁决后的 state（seq=3，三消费者相同）**

- state = **FAIL**，outcome = fail，native_verdict = exit=1;ok=false，eligibility_now = **blocked**，reason_code = null。
- prefix = {seq: 3, head_digest: `sha256:73e2121d937792ac65c17b172aa69c1e3b71422d7b3e7af2d7eef4369c8c59c3`, ledger_digest: `sha256:eb8d22d667d4d0d2ba09b9fe2e759a78880a8215b2e3db38caa3899ea2d9479f`}。
- view_digest = `sha256:17a5f3df671f1d9e4f861ce556d42491aeaedfd2e531210331cdad53fa8b039f`。
- `compare --expect-state FAIL --expect-eligibility blocked --require-equal-view-digest` = **ok true**，consumers=[cli,audit,ui]，同 digest；state --consumer audit / ui 的 digest 也与 cli 相同（同一 read model）。
- ui-probe：ui.primary_label = **FAIL／阻断**，blocked=true，is_real_window=**false**，uia=**false**，deviation=“非真窗：未驱动真实 WinUI 窗口或控件，未使用 UIA；仅共享 Core 只读 view model 投影。”；trace 带 gate_ref、subject、ledger_seq=3、head_digest、ledger_digest、authority_digest、view_digest。未出现“已通过”或“可发布”文案。

**隔离演练 Release（不是真实 Release）**

- 在 FAIL/blocked 下对 `release:on06-g06-rehearsal:1` 尝试 `--decision released --by fixture-release-owner`：CLI exit 1，错误码 **RELEASE_BLOCKED**（"state FAIL / eligibility blocked blocks released"），账本仍 4 行（未写入）。
- 授权 owner 追加 `withheld`：release_digest = `sha256:479c19dab01946d82d8523b3b569eca19b9cfe82fc86aedf180553c3d0b0af6e`，seq 4；`release-status` = status **withheld**, released **false**, state FAIL, eligibility_now blocked。scope 为 `on06-g06-rehearsal`，不触碰产品发布字段。

**账本 4 条 entry（独立运行）**

```text
1 evidence.recorded   sha256:b410ca835cfef57061aa29269bebc3f4fa0a91be217b01bc50855d0a243c6dc6
2 run.closed          sha256:ce870b1c7c477c3608785b2c7490b5db59f12a0438a5eb3acb4cfa0f5ad10d7e
3 adjudication.recorded sha256:73e2121d937792ac65c17b172aa69c1e3b71422d7b3e7af2d7eef4369c8c59c3
4 release.decided     sha256:5990be57b14a7543f767e35910b5cdcd51f4ef20ec53129ed7e63ac291952127
```

另：acceptance 内 real_snapshot 在同一次运行中复验同样链路（HEAD 同为 b69624…，捕获 S 同为 5d43…，snapshot_moved=false，subject_still_current_at_end=true，exit 1/fail/FAIL/blocked；before-release view_digest=`sha256:56963e69ae38c654dfdbca335c4da76a25e662dba5de6051b9bca11ccb7eb18e`，after-withheld=`sha256:5604309f2589ce1ecf5509199a5bdf88e5735b9c685c4c6ad3f289ad352d43b4`）。独立运行的 digest 与 acceptance 不同是正常的：run/attempt/时间戳不同，证据内容地址相同、basis prefix/seq 相同；不是缓存复用。验收后若 HEAD/三份输入再变，必须重新 capture 得新 S，旧值只作历史。

## 3. 偏差 / 解释选择

1. **UI 偏差（必须明示）**：没有驱动真实 NF Studio WinUI 只读控件，也没有 UIA 取证；ui-probe 只调用共享 Core 的纯 view model（`desktop/src/core/on06_g06_readonly_view.py::project`），输出明确标 `is_real_window=false, uia=false` 与“非真窗”说明。它真实读取的是与 CLI/audit 同一份 view payload 与 view_digest，不是用 CLI 字符串伪造；但“真实窗口可观察控件”这一验收项仍是遗留。
2. **cold-start reason_code 优先级**：ON-04 §6.2 步骤 3 先选 E，严格顺序会先报 NO_EVIDENCE_SET；ON-06 §5.3 明确要求冷启动 `UNKNOWN(NO_ADJUDICATION)`。实现取：无任何 adjudication 且无当前 evidence → `NO_ADJUDICATION`；账本已有 evidence/run 但当前无唯一 case → `NO_EVIDENCE_SET`；有 case 但无当前裁决（且无旧主体可准入裁决）→ `NO_ADJUDICATION`。STALE 依据 ON-06 §6 反例 1：当前主体无 case/裁决但存在同 D 对旧主体的可准入裁决 → STALE，不因先选 E 提前返回 UNKNOWN。
3. **STALE 的可准入性**：只把“同 D 且旧主体、记录完整、证据/evaluator 可用、复算一致、run 绑定正确、授权正确”的旧裁决当 prior；若旧证据缺失或旧裁决不可准入，不给 STALE，按无依据 UNKNOWN。
4. **fixture 注入**：acceptance 的 PASS/FAIL/ERROR/stale 等夹具使用 `make_fixture_inputs` 的隔离三文件与确定 HEAD，使用冻结 evaluator 的 `evaluate()` 在进程内模拟原脚本 `--check --json` 的 stdout/exit（ERROR 夹具按原脚本 main 的 exit 2 分支模拟）；真实快照路径则是根仓库实际 `scripts/windows_gates_freshness.py --check --json` 子进程。所有 admission 都从冻结 case bytes 重新执行固定 pin 的 evaluator，并核对 observed/exit/native/outcome，不信任自报。审计重放用临时镜像子进程（复制 evaluator 原字节、写回捕获三文件、git init 后把 HEAD 设为捕获 oid），与 in-process 重放交叉核对；两者不一致即 CONFLICT。
5. **空账本 prefix**：`seq=0, head_digest=GENESIS, ledger_digest=H(log,canon({ledger_id,entry_digests:[]}))`；ON-04 未给 N=0 公式，这是为可重复 cold-start 视图明确的实现约定。
6. **authority 是切片内夹具权威**：actor（on06-runner/on06-auditor/fixture-release-owner）是隔离演练身份，不是生产认证/签名；C0/should/policy/schema 为 ON-06 局部口径，未写 protocol/schema 全局注册。acceptance 的 authority 变体（同版本换内容、合法升版）由内部 fixture helper 写 store authority 文件模拟定义 owner 发布新快照，不提供生产 CLI。
7. **无撤回/撤销、无外部见证、无 TTL**：按 ON-06 范围未实现 adjudication.revoked / evidence.withdrawn / release.revoked；单本地 ledger JSONL 只有单写者假设，无跨进程锁；evidence.recorded 与 run.closed 分两次 append（中间崩溃会留下未闭合 run，读侧 fail-closed），不做自动回滚。哈希链不防能整体重写链的本地管理员。这些都是遗留而非已完成承诺。
8. 额外提供了 `release` / `release-status` 与 `init` / `capture` 命令（ON-06 §5.2 目标命令的扩展）；`release` 只写隔离演练 scope，`artifact_set_digest=null` 按规格。

## 4. 未做 / 遗留

- 未接真实 NF Studio WinUI 只读 G-06 控件、未用 UIA/截图取证；当前仅共享 Core view-model。
- 未建全局 authority/角色注册/认证/双签或签名，未把 C0/D/policy 写入全局已批准 schema/registry；未做真实产品 Release、scope/version 真源与 artifact_set 绑定。
- 未实现撤回/撤销、TTL、外部 anchor/witness、多账本/迁移、MCP 工具面；未迁移旧 GATES/SELF_AUDIT 报告或人工回溯裁决。
- 未跑完整 `verify.sh`、全量 pytest、MSBuild/UI smoke、其它 QA；当前工作区 fresh 测试本来受并行会话的 GATES/SELF_AUDIT 修改影响（head 仍 a119，vs git HEAD b696），本任务不刷新旧绿、不修 QA。仅跑了本次新增 16 条测试与 acceptance。
- 未 commit、未 reset；未改生产 GATES/SELF_AUDIT/gates.json/verify/threshold/baseline。当前 git status 除并行会话既有的两份报告修改外，只多出本任务的新实现/测试与报告文件。
- 报告中的 HEAD、S 摘要、seq、view_digest、release_digest 都是特定快照/运行的值；快照移动必须重新捕获和重跑，不能把本报告当永久当前状态。

## 5. 复跑命令（真实快照独立链）

```powershell
$w='.nf-logs\on06-real-snapshot'
python scripts/on06_slice.py init --store "$w\store" --root D:/NinFenz --json
python scripts/on06_slice.py capture --root D:/NinFenz --out "$w\S0.json" --json
# 冷启动三面（新 store 无 entry）
python scripts/on06_slice.py state --store "$w\store" --subject-file "$w\S0.json" --consumer cli --json > "$w\cold_cli.json"
python scripts/on06_slice.py audit --store "$w\store" --subject-file "$w\S0.json" --json > "$w\cold_audit.json"
python scripts/on06_slice.py ui-probe --store "$w\store" --subject-file "$w\S0.json" --json > "$w\cold_ui.json"
python scripts/on06_slice.py compare --cli "$w\cold_cli.json" --audit "$w\cold_audit.json" --ui "$w\cold_ui.json" --expect-state UNKNOWN --expect-eligibility incomplete --require-equal-view-digest --json
# 真实只读 run → 独立审计裁决 → 三面 compare
python scripts/on06_slice.py run --store "$w\store" --root D:/NinFenz --subject-file "$w\S0.json" --json
python scripts/on06_slice.py adjudicate --store "$w\store" --subject-file "$w\S0.json" --json
python scripts/on06_slice.py state --store "$w\store" --subject-file "$w\S0.json" --consumer cli --json > "$w\cli.json"
python scripts/on06_slice.py audit --store "$w\store" --subject-file "$w\S0.json" --json > "$w\audit.json"
python scripts/on06_slice.py ui-probe --store "$w\store" --subject-file "$w\S0.json" --json > "$w\ui.json"
python scripts/on06_slice.py compare --cli "$w\cli.json" --audit "$w\audit.json" --ui "$w\ui.json" --expect-state FAIL --expect-eligibility blocked --require-equal-view-digest --json
# 演练 release：FAIL 下 released 应被拒；withheld 可写
python scripts/on06_slice.py release --store "$w\store" --subject-file "$w\S0.json" --by fixture-release-owner --decision withheld --reason "FAIL blocks released" --json
python scripts/on06_slice.py release-status --store "$w\store" --subject-file "$w\S0.json" --json
# 矩阵
python scripts/on06_slice.py acceptance --root D:/NinFenz --workdir .nf-logs\on06-acceptance --json
python -m pytest app/tests/test_windows_on06_slice.py -q
```
