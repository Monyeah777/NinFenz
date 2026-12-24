# P-03 合同保持的「片段宏」最小原型 · Scratch 结果

> 日期：2026-12-24 · Timeline：`tree-2c5acfe2060aca6c` · 任务：`p03-spec` / `p03-build` / `p03-run`
> 性质：**scratch-only 内部机制原型**；不是生产 schema、门禁、测试清单或质量结论，不自动立项。

## 1. 做了什么

按 `PAPER_MECHANISM_ABSORPTION-2026-12-24.md` §4 P-03（实读 191–197 行）做合同保持的片段宏。手选 **两份 community 的同职责（口径登记 M01）模块文档**：

- `community/数据标注与标注质量域包/modules/C02a_数据标注与标注质量口径登记.md`（全文 sha256 `300dc95ed2fb7ce08b94fc83f34709dc3649f9fbeb7d4c0e9eb56e0488a917cb`）
- `community/合成数据生成域包/modules/C03a_合成数据生成口径登记.md`（全文 sha256 `7381a54af928e16eb84061a389beab1e95d2915bab1e6374cff56b51ee82b356`）

每份抽 4 个 section：`§1 职责`、`§3 产出面（可机验）`、`§4 事件联动（机读契约）`、`§5 边界与不宣称`；`§2 协议声明` 是带具体 module id/域名的协议 YAML，未纳入 motif。两份文档的 §1/§3/§5 文本逐字节相同，§4 仅事件名前缀 `c02`/`c03` 不同，故可建立一个共享模板宏；这只证明模板骨架可宏化，**不宣称两个域的语义可互换**。

在 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/` 新增：

| 位置 | 内容 / 摘要 |
|---|---|
| `candidate.json` | 手选候选/角色/端口/合同/来源选择说明；文件 sha256 `c07f5e54973eac2ea771c9af4d04b57b4b59c86aa369b1505392a729dc1586eb`，其 canonical digest `ab44303faa8d62ca6afb6f4d1f5b18bdd4a968358b01fa3d518d873b624206fb` |
| `section-graph.json` | 8 节点 / 20 条边；sha256 `de11f9e03220c35c1bdff515803caf856a560fe0c47c412a427695c3f9c3983c` |
| `harness.py` | 仅标准库的 scratch 判官/重写/展开/负例驱动；sha256 `571b7f47d6da46ddde962b52d68239688539b41da5e3eb0873be2bc122be83ee` |
| `result/run1/`、`result/run2/` | 两次独立运行的 `macro.canonical.json`、`compressed.canonical.json`、`result.json` |
| `result/determinism.json` | run1/run2 逐文件字节比较 |
| `result/negatives/` | N1/N2/N3 与 `summary.json` |

## 2. section-graph 与宏模型

### 2.1 节点（8 个；每份 4 个）

节点字段严格含 `id, role, in_ports[], out_ports[], resource_family, verifier_hooks[], source{path, heading, start, end, sha256}`。`source.start/end` 是 1-based 闭区间行号；`sha256` 覆盖该区间精确 UTF-8 字节（含行终止符）。

| role | 源 section | 行区间 | resource_family | verifier_hooks |
|---|---|---|---|---|
| `scope` | `§1 职责` | 29–34 | `doc_only` | `[]` |
| `produce` | `§3 产出面（可机验）` | 57–65 | `domain_pack_outputs` | `[check32]`（§3 的 REPORT 行显式写出 check32） |
| `emit` | `§4 事件联动（机读契约）` | 66–79 | `event_bus` | `[check32]`（§4 未写 check；由实际 verifier 代码与注册表证实，见 2.3） |
| `boundary` | `§5 边界与不宣称` | 80–84 | `doc_only` | `[]`（该段找不到 verifier hook，如实留空） |

各节点的 `source.sha256`（导出与展开后原/新一致）：

| node id | role | source sha256 |
|---|---|---|
| `c02a.scope` | scope | `7bc5bbc55b586c724283b6f09383441906b1f94463135af036c81b00ea29781e` |
| `c02a.produce` | produce | `fec9f08e1ee364e254b50221895f55cab538656083c855e1d76e41ffb824c3a8` |
| `c02a.emit` | emit | `7471ba88186966d7f0000eef0abcdea340b3fd1b3c293e88a4eb8e9ecd17fa62` |
| `c02a.boundary` | boundary | `d8bac381c118a3340c6f3de4ad0eeb1ed9c3a437cd42492557c81da1d9767a01` |
| `c03a.scope` | scope | `7bc5bbc55b586c724283b6f09383441906b1f94463135af036c81b00ea29781e` |
| `c03a.produce` | produce | `fec9f08e1ee364e254b50221895f55cab538656083c855e1d76e41ffb824c3a8` |
| `c03a.emit` | emit | `1184a4d47d03661fa6ae65279e350b5d142b59bb37d1f29a11fe0786a18e830d` |
| `c03a.boundary` | boundary | `f31dcd1e703917fdc0a3c8ea19c7eff9e33cd0ee87d08f40b405cb15a9d6f0f8` |

### 2.2 端口、边、宏

- 宏 `M_g:registry-declaration-surfaces` 的角色序为 `scope→produce→emit→boundary`；`I_g` 含 `produce.domain_assets : asset_set(DOMAIN_SPEC,CONCEPT_GRAPH)`；`O_g` 含 produce 的 4 个产出（`outputs/DOMAIN_SPEC.json` T3/structured、`outputs/REPORT.json` T4/recomputable_report、`outputs/charts/*.vega.json` T3/vega_chart_spec、`outputs/CONCEPT_DAG.graphml` T3/graphml）和 emit 的两个事件端口（`ready`、`conflict`，payload 类型逐字按 §4 转写）。
- `port map φ_ω`：produce 的资产/产出名两者相同；emit 的 `ready→c02_spec_ready/c03_spec_ready`、`conflict→c02_spec_conflict/c03_spec_conflict`。模板变量仅 `p=c02/c03`、`P=C02/C03`。
- 每份 occurrence 有 3 条内部 `weak_order` 边（scope→produce→emit→boundary，按文档节序建模，不是数据依赖）＋7 条外部边（1 条入 `domain_assets`、6 条出：produce 4 + emit 2）；共 20 条边。外部边都带具体端口名。
- 可执行合同 `χ_g`：effectful roles = `[produce, emit]`；declarative roles = `[scope, boundary]`；合同要求每个 effectful role 的 verifier hook 均为 `check32`。`dictionary.rules[].source_expansion` 指向各 occurrence 的节点 id，`dictionary.provenance` 保留完整 source 指针。
- 这些 typed ports / role / resource_family / contract 是为 scratch 手写的图模型（类型记号 T3/T4 等是 §3 档位的缩写）；不是 NF 生产 schema 的自动解析产物，也没有被注册。

### 2.3 verifier hook 取证（不伪造）

- `check32` 确实存在：`verify.sh:1886-1929 check32()` 调 `desktop/src/core/quality_depth_scan.py::scan()`；该 scan 在 L102 调 `payload_registry.scan`、L106 调 `output_forms.scan`。
- `produce` 的 hook 是**文档显式**：两份文档 §3 L62 的 REPORT 行写「度量族重算（check32 逐字段比对）」，且两个域包 `outputs/INDEX.json` 的 REPORT 条目写有 `recompute` 与 check32 重算比对。
- `emit` 的 hook **不是 §4 文档显式**：由真实 `check32 → payload_registry.scan()`（`desktop/src/core/payload_registry.py:52-77`：校验 `protocol/event_registry.json` schema 并检查已登记/已用事件防死注册与漏登）推出；`protocol/event_registry.json` 的 L2491/L2473/L2563/L2545 确有 `c02_spec_ready/c02_spec_conflict/c03_spec_ready/c03_spec_conflict`，其 declared fields 与 §4 的 payload 类型一致。限制：这只证明事件名/载荷登记的机检面，不是运行时发布或行为证明。
- 未把 `check16`/`check28` 乱贴到本 motif：它们读的是各模块的 `machine_contract` 块（在所选 §2 之外），不是这四个 section。`scope`/`boundary` 无找到的 hook，保持 `[]`。**没有运行完整 verify.sh 或完整 check32**，仅静态核对了 hook 定义、子扫描调用、registry 条目。

## 3. 命令与正面结果

从仓库根执行（实际均 exit 0；stdout 仅摘要）：

    python results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/harness.py build
    python results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/harness.py run --out-dir results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/result/run1
    python results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/harness.py run --out-dir results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/result/run2
    python results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/harness.py compare results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/result/run1 results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/result/run2 --out results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/result/determinism.json
    python results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/harness.py negative --out-dir results/app/WINDOWS_IADE_AUDIT-2026-12-21/P03_SECTION_MACRO/result/negatives

### 3.1 occurrence、准入、digest

- `source_integrity`: 8/8 节点 source 切片逐字节 sha256 与文件一致；候选声明 2 个 occurrence，均非冲突并被计数；`frequency=2`、distinct documents=2。
- `interface_stable`: **PASS**（两 occurrence 的 role/resource_family/verifier_hooks/端口类型经 φ 对齐后全一致）。
- `execution_closed`: **PASS**（每个 effectful node 的 in-port 经内部依赖或宏输入暴露，out-port 全部消费或宏输出；内部 weak_order 与合同序一致；无 unresolved/unexposed）。
- `verification_reachable`: **PASS**（2 occurrences × 2 effectful roles 的 `reachable_hooks` 均为 `[check32]`；scope/boundary 非 effectful，无 hook 不伪造）。
- `dictionary_eligible: true`。
- canonicalization = `json.dumps(ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')`。**macro canonical sha256 = `2132a962ece470533c8c107122acb426b1eac0fdac32925b3df8d93d6305596f`（2553 bytes）**；**compressed canonical sha256 = `921bafe24ac2ee8b4e5eab30a3bc2bc54eaecdb7702fc1a74c4baa34cbd12809`（8207 bytes）**。
- run1/run2 的 `macro.canonical.json`、`compressed.canonical.json`、`result.json` 三件逐字节相同（`determinism.json: equal=true, file_count=3`）；determinism bundle sha256 `0afe6a7f8999cb838e944a397bc2ed6b5b0dccc20caff5720997eb07b10920e1`；`result.json` sha256 `8988142702815f87f1d82ffe493613f353899adc3c1d3059a1ef14aa88901d3a`。结果无时间戳/随机数/绝对路径。

### 3.2 可逆 expand 与逐字节 sha256

`expand_compressed` 从压缩对象本身（模板 + bindings + 宏接口/role_specs + rules 的 source_expansion + provenance）重建：**nodes_equal=true、edges_equal=true**；展开的 8 个 section 文本与原文件对应行 bytes_equal=true、sha256_equal=true。展开 nodes canonical sha256 = 原 nodes canonical sha256 = `140e0afdf757d7db99e1f74aba407fd041431c453921562a755ab057536b1fac`；edges canonical sha256 = 原 edges canonical sha256 = `a6f27fe829be3aa7a18218fb919daa7120be4f0bf175947a2286b18baf3eb4b0`。各节点原/展开 sha256 即 2.1 表中 8 个值。

### 3.3 Δ(g)（按本原型明示的字节口径）

`L(x)` = canonical JSON 的 UTF-8 字节数。主账：`L(g)` 是单个 occurrence 内联子图的 canonical 字节（节点含 section 原文 `text`，连同端口/来源指针等元数据）；`L(M_g)` = macro canonical bytes；`L(rule_g)` = 压缩对象剩余字节（`L(compressed)-L(M_g)`，含 rules/bindings/φ/provenance/重写后的 external edges）。

- `freq=2`；c02a inline=5041 bytes，c03a inline=4969 bytes，`Σ=freq·L(g)均值=10010`（均值 5005）
- `L(M_g)=2553`，`L(rule_g)=5654`，`L(compressed)=8207`
- **`Δ(g)=10010−2553−5654=1803 bytes >0`**（占内联表示 18.012%）→ 在本口径下可入字典。
- **口径敏感性**：两份四节原文纯文本合计只有 2892 bytes；若只把纯文本当 `L(g)`、仍把全部压缩表示（8207）计入，则 `2892−8207=−5315`，不为正。这里的 `+1803` 是**图级/可执行表示的内联字节口径**（含节点元数据），不是纯文本压缩比；不得把它引用为文本压缩收益。Reuse/Cut/Risk 项未加。

## 4. 三个负例（实际均按预期被拒；harness exit 0）

| case | 构造（只改 scratch 输入） | frequency | 关键结果 | 写入字典/重写 |
|---|---|---:|---|---|
| N1 端口/资源不一致 | c03a.emit 的 `c03_spec_ready` 类型 number→string；c03a.produce 的 resource_family `domain_pack_outputs→domain_pack_assets`；文本不改 | 2 | 文本相似度 `0.996471`，仅凭文本相似度会合并；`interface_stable=false`（两条 mismatch：emit/out_port 类型、produce/resource_family），execution_closed=true、verification_reachable=true | eligible=false，rewritten=false |
| N2 吞掉 verifier | 保留模板/接口，把 macro.contract.verifier_requirements 的 `emit` 键删掉（produce 仍 check32） | 2 | interface_stable=true、execution_closed=true；**verification_reachable=false**（c02a/c03a 的 emit：node_hooks=[check32]、contract_hooks=[]、reachable_hooks=[]，原因 contract has no verifier requirement for effectful role）。同时该缺陷宏的 expand 仍 nodes/edges/text bytes/sha 全等（8/8）→ 文本可逆不够，第③准入拦住 | eligible=false，rewritten=false |
| N3 共享内部节点/端口冲突 | 把 c03a.emit 节点 id 改为 `c02a.emit`（两 occurrence 共享），c03a 映射改指它；共享节点的 out_ports 追加同名 `c02_spec_ready` 但类型改为 string | **0** | 冲突：`duplicate_node_id`（count 2）、`cross_occurrence_shared_node`、`duplicate_port_name`（out `c02_spec_ready` count 2）；两 occurrence 均 invalid，counted=[] | eligible=false，rewritten=false |

`result/negatives/summary.json`: `case_count=3`，`all_blocked_as_expected=true`。N1 的 `text_only_would_merge=true` 表示若只看文字相似度会误合；N2 的 `diagnostic_expand_with_flawed_macro.pass=true` 表示展开文本成功并不能替代 verifier 可达性准入。

## 5. 失败、残留、边界与设计偏差

**失败/异常**：本轮正例命令均 exit 0；三个负例是“故意构造的失败”且均按预期被拒（N2 的缺陷宏在 expand 成功后仍被准入③拒绝）。未观察到意外的 harness 异常；`build` 的源文件切片 hash 全过。

**残留**：
- 只覆盖手选的两份同模板 occurrence；没有自动挖掘全仓，也没有把其它可能同形的口径登记模块计入频率。freq=2 仅限本候选的两个 occurrence，不能外推为全仓复用率。
- 只做静态 hook 取证，未运行完整 verify.sh、完整 check32、pytest 或任何生产门禁；因此这里的 verifier 存在性/可达性是 scratch 图的合同级结论，不是运行态保证。
- emit 的 check32 hook 不是章节原文显式，是从 payload_registry 子扫描和 registry 条目实际推导；其覆盖面有限（登记/schema 面）。若要求“文档中显式且真实执行”的 hook，该节点只能如实标为“§4 未记 hook”；本原型用真实实现补齐并保留该区别。
- `scope`/`boundary` 节点无 verifier hook；它们是非 effectful 声明性节点，故不触发第③条，但没有对它们的机检。
- 未做真实运行、语义等价、领域可替换性、或规范质量/成熟度结论。

**设计偏差（主动登记）**：
- 把 section 抽象为 typed operation 节点、手写端口/资源族/可执行合同；这是原型图模型，不是 NF 生产 schema 的解析结果。weak_order 仅表示文档节序，不是真实数据流；`§2 协议声明` 被刻意排除在 g 外。
- 主 Δ 用内联 section-graph 的 canonical JSON 字节口径；纯文本字节口径为负（见 3.3），因此该正收益不得表述为纯文本压缩率。
- 模板重建包含 `{{p}}/{{P}}` 两个变量；bindings 与 φ 都纳入 compressed 并计入 L(rule_g)。`source_expansion` 存节点 id 指针，完整 source 指针冗余保存在 dictionary.provenance（计入压缩字节）。
- 未改原模块/生产 schema/verify.sh/GATES/baseline/tests list；未 commit/reset；只在 `P03_SECTION_MACRO/` 与本报告落盘。`git status` 的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改在开工前已存在（其它会话），另有并发出现的未跟踪 ON03 报告；均非本轮改动。

—— 报告完 · P-03 scratch prototype · tree-2c5acfe2060aca6c ——
