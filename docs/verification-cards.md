# NF 验证卡册（门禁的人读复跑说明）

> 生成方式：`bash verify.sh` 的 check 函数逐条抽取（`scripts/build_verification_cards.py`，**随仓库分发**：`--check` 只校验、`--write` 重写生成区）。
> **生成日期与规模不在此手写**：卡片数 / 门禁行数 / 声明基线 / 段位分布见下方「全册概况」（生成区，随 `--write` 刷新）——钉在散文里必漂（2026-11-13 复核时实测：标题与本节曾停在「40 条 / check1-40 / PASS=70」，而生成区早已是 42 条 / check1-42 / PASS=76）。
> 适用者：**不需要读代码**的人（含作者本人、未来接手的维护者、外部审查者）。

## 为什么有这份卡册

NF 的门禁是一份 bash 脚本，check 条数与声明基线**取自仓库真源而非本文**：见下表「全册概况」（生成区；基线来自 `quality_baseline.EXPECTED_*`，并由 `nf stats --check` 断言入口同步）。
但「PASS=N」本身不说话——它不告诉你每一条到底断言了什么，也不告诉你哪一条可以自己复跑。
这份卡册把每条 check 翻译成同一张五格卡：**结论 / 判据 / 步骤 / 谁验 / 记录**。

它不新增任何机制，也不修改门禁本体；它只是把既有门禁的结论变成可继承的说明。

## 怎么用（三步，约 10 分钟）

1. 在仓库根目录执行：`bash verify.sh`（Windows 下用 Git Bash）。
2. 看最后一行的统计：`PASS=N  WARN=0  FAIL=0`——只有 FAIL 才是阻断，PASS 数以当次输出为准。
3. 若某条不放心，在下表找到它的编号，按卡片里的「复跑命令」单独验证，
   或按卡片里的「记录」字段去找对应日志（**有 FAIL 时脚本会打印日志保留路径**）。

## 全册概况（由生成器统计，非手写）

| 项 | 值 |
|---|---|
| 卡片总数 | 57（= verify.sh 的 check 函数数，实测） |
| 门禁脚本 | 3771 行（verify.sh 实测） |
| 声明基线 | check1-57 · PASS=107（源自 quality_baseline.EXPECTED_*） |
| 段位分布 | 段A 官方核心 6 · 段B 社区包 5 · 段C 代码层 29 · 段D 供应链 17 |
| 断言种类 | 真实单测 6 条 · 结构断言 51 条 |
| 复跑入口 | `bash verify.sh`（全量）；单条见各卡片的「复跑命令」 |
## 卡片索引

| # | 段位 | 门禁标题 | 断言种类 |
|---|---|---|---|
| 1 | 段A | == [1/6·A] 官方核心目录结构（07 §7 项1）== | 结构断言 |
| 2 | 段A | == [2/6·A] 重号 ID 全限定·官方层（07 §7 项5）== | 结构断言 |
| 3 | 段A | == [3/6·A] 五条不变式落点（01 §5 ↔ 07 §7 项6）== | 结构断言 |
| 4 | 段A | == [4/6·A] 可见性边界（06 §4 管线 ↔ M23 可见性域）== | 结构断言 |
| 5 | 段A | == [5/6·A] 质检门（M80 gate_action 流水线 ↔ 06 §5）== | 结构断言 |
| 6 | 段A | == [6/6·A] 入口导航（README → 07 → 协议链/官方目录）== | 结构断言 |
| 7 | 段B | == [7/4·B] 遗留样本结构（protocol/legacy_acl.json 驱动）== | 结构断言 |
| 8 | 段B | == [8/4·B] 社区资产行数溯源（07 §7 项3）== | 结构断言 |
| 9 | 段B | == [9/4·B] 遗留样本资产键可寻址（台账驱动）== | 结构断言 |
| 10 | 段B | == [10/4·B] 遗留样本外部溯源段（台账驱动）== | 结构断言 |
| 11 | 段B | == [11/5·B] 资产-模块-注册表三方对账（全 community，无题材硬编码）== | 结构断言 |
| 12 | 段C | == [12/代码层] 桌面核心单元测试 + 全量 py_compile 语法抽查（v0.6.0 治理补漏）== | 真实单测（unittest） |
| 13 | 段C | == [13/段C] 协议版本一致性 + 迁移完整性（09 方案 T2.3）== | 结构断言 |
| 14 | 段C | == [14/段C] 社区协议登记门禁（v0.7.0 check14：01 §6.1 Schema + 02 §8.3 登记三要件 + registry protocols[] 投影）== | 结构断言 |
| 15 | 段C | == [15/段C] 组合引用门禁（v0.8.0 check15：02 §8.4 references 五断言）== | 结构断言 |
| 16 | 段C | == [16/段C] 契约仲裁门禁（v1.0.0 check16：01 §1.1 machine_contract 机读结构 + 02 §8.4 规则④ references 装配自动仲裁 + 运行时寻址授权一致）== | 结构断言 |
| 17 | 段C | == [17/段C] 质量治理门禁（v1.4.0 check17：16_v1.4.0_质量治理闭环方案.md）== | 真实单测（unittest） |
| 18 | 段C | == [18/段C] 导出契约门禁（v2.0.0 check18：17_v2.0.0_导出层CCV3方案.md）== | 真实单测（unittest） |
| 19 | 段C | == [19/段C] 导出产物 schema 合规（v2.2.0 A1：export_schema 5 格式 shape 自检）== | 真实单测（unittest） |
| 20 | 段C | == [20/段C] 文档完整性门禁（v2.2.0 A3：模块文档必填项——对齐 check16 过渡策略分层）== | 结构断言 |
| 21 | 段C | == [21/段C] registry 引用图闭合门禁（v2.2.0 A4：impact_check 变更影响面——registry 自洽无悬空引用/无裸号重复）== | 真实单测（unittest） |
| 22 | 段C | == [22/段C] 导出物规范体检门禁（v2.4.0 A4：export_schema 硬约束——spec_version 数值/name 规范/description 上限）== | 真实单测（unittest） |
| 23 | 段C | == [23/段C] 资产供应链闭合门禁（40 总纲 v2.7 波A S2：每资产可溯源/可发现/键无孤儿；台账=provenance.json + 文件头双源一致）== | 结构断言 |
| 24 | 段C | == [24/段C] 模块生命周期门禁（40 总纲 v2.8 波B S5：模块 status 位 + deprecate/restore + 引用门禁——deprecated/retired 不得被引用）== | 结构断言 |
| 25 | 段C | == [25/段C] 协议知识签名门禁（41 波C C2：01-36 全量文档签名两遍可复现——知识指纹稳定 = 编译期冲突可发现）== | 结构断言 |
| 26 | 段C | == [26/段C] 语义矛盾扫描门禁（41 波C C3：techdoc 链事件契约断链 + 挂载点/类别漂移——补 check15/21 结构自洽之上的语义空白）== | 结构断言 |
| 27 | 段C | == [27/段C] 架构纯度体检门禁（42 M3：端壳残留/私货可变物/重复标题 grep 断言族 + core raise 消息修复指引审计 + 抽象阶梯归属与越界 R7 + 核心文面去叙述 R8）== | 结构断言 |
| 28 | 段C | == [28/段C] 协议层 IDL schema 门禁（43 A1：protocol/schema 全定义在场 + 全量件过 schema——machine_contract/registry 投影/管线声明/协议包/资产台账/发布策略/接入面，任一字段漂移即 FAIL）== | 结构断言 |
| 29 | 段C | == [29/段C] Conformance 一致性分级门禁（43 A2：01 §1.2 分级——模块机读块/协议包/导出 manifest 声明 ≤ 可证级别，防虚标）== | 结构断言 |
| 30 | 段C | == [30/段C] 扩展策略 + bump 迁移门禁（43 A3：EXTENSION 判据在场 + 版本字段结构性变更须带 01 §7/02 §9.3 迁移记录）== | 结构断言 |
| 31 | 段C | == [31/段C] 生成物同仓 golden 门禁（43 A4：schema 定义 → 生成物可复现，仓库内产物 == 实时重算——双源不一致即过期 FAIL）== | 结构断言 |
| 32 | 段C | == [32/段C] 质量纵深汇总门禁（45 W28：载荷注册表/资产 ledger/指令审计/概念图健康/资产密度·厚度·零引用 + world_model/world_slots）== | 结构断言 |
| 33 | 段C | == [33/段C] 新面汇总门禁（MCP dual-era / stdio 帧纪律 / attestation / 基线回归评分 / 机械修复 / 正文 lint / 许可证门 / 遥测 semconv / 编码卫生 / 互操作导出（含入仓一致性）/ 文档命令面 / 决策层面 / 构建回路）== | 结构断言 |
| 34 | 段C | == [34/段C] 云端图书馆面门禁（frontmatter 真源 / INDEX·ALIAS 投影一致 / 生命周期 / 四型覆盖 / llms.txt 入口 / 内容分级声明 / 投稿面一致）== | 结构断言 |
| 35 | 段C | == [35/段C] 深化面门禁（管线抽象执行 / 馆藏回执单根 / 模块边界冻结 / 内容绑定批准 / 一致性报告工件 / 无效语料）== | 结构断言 |
| 36 | 段C | == [36/段C] 治理面门禁（一致性声明 / RFC 版本史 / 指令档机器面路由 / 实践包 / 跑分台 / 端点契约）== | 结构断言 |
| 37 | 段C | == [37/段C] 知识层门禁（双源知识：权威分层 / 查询有序 / 时效 / 消化可追溯 / 认知裁剪）== | 结构断言 |
| 38 | 段C | == [38/段C] 出口自动化门禁（自述数字 / 他证通道 / GEO 出口 / FDE 样例 / 发布编排 / 接入面）== | 结构断言 |
| 39 | 段C | == [39/段C] 终端与端壳残留门禁（端壳退役已成事实 + 终端入口在场 + 命令面全策展可达 + 顶尖 CLI 基线逐条可核）== | 结构断言 |
| 40 | 段C | == [40/段C] 数字资产契约门禁（数据/代码/脚本三面：格式 + 字段完整性 + 防篡改 + AST 规范 + 可证空指针 + 脚本 I/O 对齐）== | 结构断言 |
| 41 | 段D | == [41/段D] 构建隔离门禁（SLSA L3 Build isolation：构建入口不联网 + 基座按 digest 钉 + 工具链定版）== | 结构断言 |
| 42 | 段D | == [42/段D] 不可伪造 provenance 门禁（SLSA L3 Non-falsifiable：验签在生成进程之外 + 篡改必红）== | 结构断言 |
| 43 | 段D | == [43/段D] Wiki 完整性门禁（G1：覆盖/ID/关系/陈旧/三入口 + 生成物逐字节）== | 结构断言 |
| 44 | 段D | == [44/段D] Spec 编译门禁（G1：intent→spec→task 确定性 + schema + 拒绝未知）== | 结构断言 |
| 45 | 段D | == [45/段D] Trust 证据面门禁（G1：bundle 守恒 + 单 claim + splice + prev 链 + 等级判定，对冻结向量复算）== | 结构断言 |
| 46 | 段D | == [46/段D] Trust 证据链门禁（G2：DSSE + issuer registry + 链头签名 + 锚 组合判定）== | 结构断言 |
| 47 | 段D | == [47/段D] Trust 见证面门禁（G4：T3 组合判定 + parity 证据在位 + T4 不得声称）== | 结构断言 |
| 48 | 段D | == [48/段D] Trust DoD 收口门禁（交付件在位 + claim 无未完成/无证据状态 + PARTIAL 仅限 ENV）== | 结构断言 |
| 49 | 段D | == [49/段D] 生产/治理双平面 import 边界门禁（G0：三平面互斥 + 闭包零跨界 + 动态白名单）== | 结构断言 |
| 50 | 段D | == [50/段D] 生产指标门禁（G2：首次成功/返工/成本/复用 口径可复算 + 缺数据不冒充）== | 结构断言 |
| 51 | 段D | == [51/段D] 治理报告/审计包门禁（G3：可复算 + 诚实等级 + OPEN 有 owner）== | 结构断言 |
| 52 | 段D | == [52/段D] G4 AI 信任面门禁（AI 证据链/模型卡评测绑定/AIBOM/策略默认拒绝/AIGC 标识）== | 结构断言 |
| 53 | 段D | == [53/段D] 文档 claims 一致性门禁（G5：数字/标签/禁用措辞 vs 门禁实测）== | 结构断言 |
| 54 | 段D | == [54/段D] CQ6 综合审查门禁（G5：八维评分卡/红线/棘轮/整改/复审签署状态）== | 结构断言 |
| 55 | 段D | == [55/段D] 自扫描全维度门禁（G5：S0–S15 聚合 + gap/open 诚实登记）== | 结构断言 |
| 56 | 段D | == [56/段D] 跨实现/断网/删除矩阵门禁（G5：parity 诚实 + core-only 断网可用 + 删除可检出）== | 结构断言 |
| 57 | 段D | == [57/段D] 关键词/扩展口门禁（G5：标签在册 + OPEN 不静默关闭 + 禁用词需 [HONESTY]）== | 结构断言 |
---

## 逐条卡片

### V1 · [1/6·A] 官方核心目录结构（07 §7 项1）

| 字段 | 内容 |
|---|---|
| 结论 | [1/6·A] 官方核心目录结构（07 §7 项1） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V2 · [2/6·A] 重号 ID 全限定·官方层（07 §7 项5）

| 字段 | 内容 |
|---|---|
| 结论 | [2/6·A] 重号 ID 全限定·官方层（07 §7 项5） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V3 · [3/6·A] 五条不变式落点（01 §5 ↔ 07 §7 项6）

| 字段 | 内容 |
|---|---|
| 结论 | [3/6·A] 五条不变式落点（01 §5 ↔ 07 §7 项6） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V4 · [4/6·A] 认知边界（06 §4 管线 ↔ M23 认知域）

| 字段 | 内容 |
|---|---|
| 结论 | [4/6·A] 认知边界（06 §4 管线 ↔ M23 认知域） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V5 · [5/6·A] 质检门（M80 gate_action 流水线 ↔ 06 §5）

| 字段 | 内容 |
|---|---|
| 结论 | [5/6·A] 质检门（M80 gate_action 流水线 ↔ 06 §5） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V6 · [6/6·A] 入口导航（README → 07 → 协议链/官方目录）

| 字段 | 内容 |
|---|---|
| 结论 | [6/6·A] 入口导航（README → 07 → 协议链/官方目录） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V7 · [7/4·B] 社区两包结构完整（07 §7 项2，T6 在册数一致性）

| 字段 | 内容 |
|---|---|
| 结论 | [7/4·B] 社区两包结构完整（07 §7 项2，T6 在册数一致性） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V8 · [8/4·B] 社区资产行数溯源（07 §7 项3）

| 字段 | 内容 |
|---|---|
| 结论 | [8/4·B] 社区资产行数溯源（07 §7 项3） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V9 · [9/4·B] 模块-资产引用可寻址 + 社区 README 重号限定（07 §7 项4/5）

| 字段 | 内容 |
|---|---|
| 结论 | [9/4·B] 模块-资产引用可寻址 + 社区 README 重号限定（07 §7 项4/5） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V10 · [10/4·B] EXT 闭合 + 社区红线落地（07 §7 项2/8）

| 字段 | 内容 |
|---|---|
| 结论 | [10/4·B] EXT 闭合 + 社区红线落地（07 §7 项2/8） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V11 · [11/5·B] 资产-模块三方对账（08 方案 T5 A5；02 §8.1 ↔ modules/ ↔ assets/README）

| 字段 | 内容 |
|---|---|
| 结论 | [11/5·B] 资产-模块三方对账（08 方案 T5 A5；02 §8.1 ↔ modules/ ↔ assets/README） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 无独立日志；结论直接打印在门禁输出中 |

### V12 · [12/代码层] 桌面核心单元测试 + 全量 py_compile 语法抽查（v0.6.0 治理补漏）

| 字段 | 内容 |
|---|---|
| 结论 | [12/代码层] 桌面核心单元测试 + 全量 py_compile 语法抽查（v0.6.0 治理补漏） |
| 判据 | 真实单测（unittest） |
| 复跑命令 | cd desktop && python -m unittest discover -s tests -q -q |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check12_unittest.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V13 · [13/段C] 协议版本一致性 + 迁移完整性（09 方案 T2.3）

| 字段 | 内容 |
|---|---|
| 结论 | [13/段C] 协议版本一致性 + 迁移完整性（09 方案 T2.3） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check13_cmp.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V14 · [14/段C] 社区协议登记门禁（v0.7.0 check14：01 §6.1 Schema + 02 §8.3 登记三要件 + registry protocols[] 投影）

| 字段 | 内容 |
|---|---|
| 结论 | [14/段C] 社区协议登记门禁（v0.7.0 check14：01 §6.1 Schema + 02 §8.3 登记三要件 + registry protocols[] 投影） |
| 判据 | 结构断言（文件/目录在场与内容） |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check14.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V15 · [15/段C] 组合引用门禁（v0.8.0 check15：02 §8.4 references 五断言）

| 字段 | 内容 |
|---|---|
| 结论 | [15/段C] 组合引用门禁（v0.8.0 check15：02 §8.4 references 五断言） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check15.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V16 · [16/段C] 契约仲裁门禁（v1.0.0 check16：01 §1.1 machine_contract 机读结构 + 02 §8.4 规则④ references 装配自动仲裁 + 运行时寻址授权一致）

| 字段 | 内容 |
|---|---|
| 结论 | [16/段C] 契约仲裁门禁（v1.0.0 check16：01 §1.1 machine_contract 机读结构 + 02 §8.4 规则④ references 装配自动仲裁 + 运行时寻址授权一致） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check16a.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V17 · [17/段C] 质量治理门禁（v1.4.0 check17：16_v1.4.0_质量治理闭环方案.md）

| 字段 | 内容 |
|---|---|
| 结论 | [17/段C] 质量治理门禁（v1.4.0 check17：16_v1.4.0_质量治理闭环方案.md） |
| 判据 | 真实单测（unittest） |
| 复跑命令 | cd desktop && python -m unittest tests.test_quality_gate -q -q |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check17_unittest.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V18 · [18/段C] 导出契约门禁（v2.0.0 check18：17_v2.0.0_导出层CCV3方案.md）

| 字段 | 内容 |
|---|---|
| 结论 | [18/段C] 导出契约门禁（v2.0.0 check18：17_v2.0.0_导出层CCV3方案.md） |
| 判据 | 真实单测（unittest） |
| 复跑命令 | cd desktop && python -m unittest tests.test_ccv3_adapter tests.test_exporter -q -q |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check18_unittest.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V19 · [19/段C] 导出产物 schema 合规（v2.2.0 A1：export_schema 5 格式 shape 自检）

| 字段 | 内容 |
|---|---|
| 结论 | [19/段C] 导出产物 schema 合规（v2.2.0 A1：export_schema 5 格式 shape 自检） |
| 判据 | 真实单测（unittest） |
| 复跑命令 | cd desktop && python -m unittest tests.test_export_schema -q -q |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check19_unittest.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V20 · [20/段C] 文档完整性门禁（v2.2.0 A3：模块文档必填项——对齐 check16 过渡策略分层）

| 字段 | 内容 |
|---|---|
| 结论 | [20/段C] 文档完整性门禁（v2.2.0 A3：模块文档必填项——对齐 check16 过渡策略分层） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check20.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V21 · [21/段C] registry 引用图闭合门禁（v2.2.0 A4：impact_check 变更影响面——registry 自洽无悬空引用/无裸号重复）

| 字段 | 内容 |
|---|---|
| 结论 | [21/段C] registry 引用图闭合门禁（v2.2.0 A4：impact_check 变更影响面——registry 自洽无悬空引用/无裸号重复） |
| 判据 | 真实单测（unittest） |
| 复跑命令 | cd desktop && python -m unittest tests.test_impact_check -q -q |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check21_unittest.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V22 · [22/段C] 导出物规范体检门禁（v2.4.0 A4：export_schema 硬约束——spec_version 数值/name 规范/description 上限）

| 字段 | 内容 |
|---|---|
| 结论 | [22/段C] 导出物规范体检门禁（v2.4.0 A4：export_schema 硬约束——spec_version 数值/name 规范/description 上限） |
| 判据 | 真实单测（unittest） |
| 复跑命令 | cd desktop && python -m unittest tests.test_export_schema tests.test_ccv3_adapter tests.test_skill_adapter -q -q |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check22_unittest.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V23 · [23/段C] 资产供应链闭合门禁（40 总纲 v2.7 波A S2：每资产可溯源/可发现/键无孤儿；台账=provenance.json + 文件头双源一致）

| 字段 | 内容 |
|---|---|
| 结论 | [23/段C] 资产供应链闭合门禁（40 总纲 v2.7 波A S2：每资产可溯源/可发现/键无孤儿；台账=provenance.json + 文件头双源一致） |
| 判据 | 语义校验（core 模块：asset_ledger） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import asset_ledger"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check23.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V24 · [24/段C] 模块生命周期门禁（40 总纲 v2.8 波B S5：模块 status 位 + deprecate/restore + 引用门禁——deprecated/retired 不得被引用）

| 字段 | 内容 |
|---|---|
| 结论 | [24/段C] 模块生命周期门禁（40 总纲 v2.8 波B S5：模块 status 位 + deprecate/restore + 引用门禁——deprecated/retired 不得被引用） |
| 判据 | 语义校验（core 模块：module_lifecycle） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import module_lifecycle"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check24.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V25 · [25/段C] 协议知识签名门禁（41 波C C2：01-36 全量文档签名两遍可复现——知识指纹稳定 = 编译期冲突可发现）

| 字段 | 内容 |
|---|---|
| 结论 | [25/段C] 协议知识签名门禁（41 波C C2：01-36 全量文档签名两遍可复现——知识指纹稳定 = 编译期冲突可发现） |
| 判据 | 语义校验（core 模块：knowledge_sig） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import knowledge_sig"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check25.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V26 · [26/段C] 语义矛盾扫描门禁（41 波C C3：techdoc 链事件契约断链 + 挂载点/类别漂移——补 check15/21 结构自洽之上的语义空白）

| 字段 | 内容 |
|---|---|
| 结论 | [26/段C] 语义矛盾扫描门禁（41 波C C3：techdoc 链事件契约断链 + 挂载点/类别漂移——补 check15/21 结构自洽之上的语义空白） |
| 判据 | 语义校验（core 模块：semantic_conflict） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import semantic_conflict"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check26.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V27 · [27/段C] 架构纯度体检门禁（42 M3：端壳残留/私货可变物/重复标题 grep 断言族 + core raise 消息修复指引审计 + 抽象阶梯归属与越界 R7）

| 字段 | 内容 |
|---|---|
| 结论 | [27/段C] 架构纯度体检门禁（42 M3：端壳残留/私货可变物/重复标题 grep 断言族 + core raise 消息修复指引审计 + 抽象阶梯归属与越界 R7） |
| 判据 | 语义校验（core 模块：purity_scan 五规则 + layer_model L1–L10） |
| 复跑命令 | `python scripts/nf.py layers --verify`（阶梯面）；其余随全量门禁执行（日志 nf_check27.log） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check27.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V28 · [28/段C] 协议层 IDL schema 门禁（43 A1：protocol/schema 五定义在场 + 全量件过 schema——machine_contract/registry 投影/管线声明/协议包/资产台账，任一字段漂移即 FAIL）

| 字段 | 内容 |
|---|---|
| 结论 | [28/段C] 协议层 IDL schema 门禁（43 A1：protocol/schema 五定义在场 + 全量件过 schema——machine_contract/registry 投影/管线声明/协议包/资产台账，任一字段漂移即 FAIL） |
| 判据 | 语义校验（core 模块：schema_lint） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import schema_lint"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check28.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V29 · [29/段C] Conformance 一致性分级门禁（43 A2：01 §1.2 分级——模块机读块/协议包/导出 manifest 声明 ≤ 可证级别，防虚标）

| 字段 | 内容 |
|---|---|
| 结论 | [29/段C] Conformance 一致性分级门禁（43 A2：01 §1.2 分级——模块机读块/协议包/导出 manifest 声明 ≤ 可证级别，防虚标） |
| 判据 | 语义校验（core 模块：conformance_scan） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import conformance_scan"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check29.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V30 · [30/段C] 扩展策略 + bump 迁移门禁（43 A3：EXTENSION 判据在场 + 版本字段结构性变更须带 01 §7/02 §9.3 迁移记录）

| 字段 | 内容 |
|---|---|
| 结论 | [30/段C] 扩展策略 + bump 迁移门禁（43 A3：EXTENSION 判据在场 + 版本字段结构性变更须带 01 §7/02 §9.3 迁移记录） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check30.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V31 · [31/段C] 生成物同仓 golden 门禁（43 A4：schema 定义 → 生成物可复现，仓库内产物 == 实时重算——双源不一致即过期 FAIL）

| 字段 | 内容 |
|---|---|
| 结论 | [31/段C] 生成物同仓 golden 门禁（43 A4：schema 定义 → 生成物可复现，仓库内产物 == 实时重算——双源不一致即过期 FAIL） |
| 判据 | 语义校验（core 模块：protocol_golden） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import protocol_golden"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check31.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V32 · [32/段C] 质量纵深汇总门禁（45 W28：载荷注册表/资产 ledger/指令审计/资产密度·厚度·零引用 + world_model/world_slots）

| 字段 | 内容 |
|---|---|
| 结论 | [32/段C] 质量纵深汇总门禁（45 W28：载荷注册表/资产 ledger/指令审计/资产密度·厚度·零引用 + world_model/world_slots） |
| 判据 | 语义校验（core 模块：quality_depth_scan） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import quality_depth_scan"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check32.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V33 · [33/段C] 新面汇总门禁（MCP dual-era / attestation / 基线回归评分 / 机械修复 / 正文 lint / 许可证门 / 遥测 semconv）

| 字段 | 内容 |
|---|---|
| 结论 | [33/段C] 新面汇总门禁（MCP dual-era / attestation / 基线回归评分 / 机械修复 / 正文 lint / 许可证门 / 遥测 semconv） |
| 判据 | 语义校验（core 模块：doc_hygiene） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import doc_hygiene"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check33.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V34 · [34/段C] 云端图书馆面门禁（frontmatter 真源 / INDEX·ALIAS 投影一致 / 生命周期 / 四型覆盖 / llms.txt 入口）

| 字段 | 内容 |
|---|---|
| 结论 | [34/段C] 云端图书馆面门禁（frontmatter 真源 / INDEX·ALIAS 投影一致 / 生命周期 / 四型覆盖 / llms.txt 入口） |
| 判据 | 语义校验（core 模块：doc_hygiene / library） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import doc_hygiene, library"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check34.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V35 · [35/段C] 深化面门禁（管线抽象执行 / 馆藏回执单根 / 模块边界冻结 / 内容绑定批准 / 一致性报告工件 / 无效语料）

| 字段 | 内容 |
|---|---|
| 结论 | [35/段C] 深化面门禁（管线抽象执行 / 馆藏回执单根 / 模块边界冻结 / 内容绑定批准 / 一致性报告工件 / 无效语料） |
| 判据 | 语义校验（core 模块：conformance_report / pipelinerun / receipts） |
| 复跑命令 | python -c "import sys; sys.path.insert(0,'desktop/src'); from core import conformance_report, pipelinerun, receipts"  # 直接复跑请用下面的整段命令 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check35.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V36 · [36/段C] 治理面门禁（一致性声明 / RFC 版本史 / 指令档机器面路由 / 实践包 / 跑分台 / 端点契约）

| 字段 | 内容 |
|---|---|
| 结论 | [36/段C] 治理面门禁（一致性声明 / RFC 版本史 / 指令档机器面路由 / 实践包 / 跑分台 / 端点契约） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check36.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V37 · [37/段C] 知识层门禁（双源知识：权威分层 / 查询有序 / 时效 / 消化可追溯 / 认知裁剪）

| 字段 | 内容 |
|---|---|
| 结论 | [37/段C] 知识层门禁（双源知识：权威分层 / 查询有序 / 时效 / 消化可追溯 / 认知裁剪） |
| 判据 | 结构断言 |
| 复跑命令 | （结构断言类，随全量门禁执行；无独立入口） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check37.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V38 · [38/段C] 出口自动化门禁（自述数字 / 他证通道 / GEO 出口 / FDE 样例）

| 字段 | 内容 |
|---|---|
| 结论 | [38/段C] 出口自动化门禁（自述数字 / 他证通道 / GEO 出口 / FDE 样例） |
| 判据 | 语义校验（core 模块：repo_stats；scripts：interop_thirdparty_kit / geo_export / fde_sample_run 四子扫描） |
| 复跑命令 | `python scripts/nf.py stats --check`（自述数字）；其余三面随全量门禁执行 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check38_*.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V39 · [39/段C] 终端与端壳残留门禁（端壳退役零回潮 / nf shell 终端入口 / 菜单无死命令 / 输出确定）

| 字段 | 内容 |
|---|---|
| 结论 | [39/段C] 终端与端壳残留门禁（端壳退役零回潮 / nf shell 终端入口 / 菜单无死命令 / 输出确定） |
| 判据 | 语义校验（core 模块：terminal；判据 = 残留落点 + 全树源件扫描 + 菜单示例解析 + 两遍输出比对） |
| 复跑命令 | `python scripts/nf.py shell --exec "/menu" --no-banner`（终端面）；端壳残留随全量门禁执行 |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check39.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V40 · [40/段C] 数字资产契约门禁（数据/代码/脚本三面：格式 + 字段完整性 + 防篡改 + AST 规范 + 可证空指针 + 脚本 I/O 对齐）

| 字段 | 内容 |
|---|---|
| 结论 | [40/段C] 数字资产契约门禁（数据 / 代码 / 脚本三面） |
| 判据 | 语义校验（core 模块：asset_contract；真源 protocol/asset_contracts.json——数据格式/字段完整性/输入输出一致性/防篡改 + 代码 AST 规范/可证空指针/测试用例在场 + 脚本 nf-io 双源一致与链对齐） |
| 复跑命令 | `python scripts/nf.py asset contract`（人读）/ `--json`（机器面）/ `--freeze`（重冻摘要） |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check40.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V41 · [41/段D] 构建隔离门禁（SLSA L3 Build isolation：构建入口不联网 + 基座按 digest 钉 + 工具链定版）

| 字段 | 内容 |
|---|---|
| 结论 | [41/段D] 构建隔离门禁（构建期读面不被宿主污染） |
| 判据 | 结构断言（core 模块：build_isolation；构建入口取网/取包命令 = 0 · `Dockerfile*` 基座按 `@sha256` 钉且无 `:latest` · 工具链定版：`engines.node` + `engine/rust/Cargo.lock` + CI 的 setup-python/setup-node 版本号） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import build_isolation;print(build_isolation.scan('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check41.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V42 · [42/段D] 不可伪造 provenance 门禁（SLSA L3 Non-falsifiable：验签在生成进程之外 + 篡改必红）

| 字段 | 内容 |
|---|---|
| 结论 | [42/段D] 不可伪造 provenance 门禁（验签方 ≠ 签名方） |
| 判据 | 语义校验（core 模块：provenance_external；`protocol/RECEIPTS.json` 形状 + hmac 级 attestation 交**独立子进程**验签 + 主体摘要改一位后必须判否；外锚 cosign 缺位时如实 WARN） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import provenance_external;print(provenance_external.scan('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check42.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V43 · [43/段D] Wiki 完整性门禁（G1：覆盖/ID/关系/陈旧/三入口 + 生成物逐字节）

| 字段 | 内容 |
|---|---|
| 结论 | [43/段D] Wiki 完整性门禁（覆盖/ID/关系/陈旧/三入口） |
| 判据 | 语义校验（core 模块：wiki_compiler；`check()` 校验页面覆盖、ID、关系、陈旧与三入口，`render()` 生成物逐字节等于真源重算） |
| 复跑命令 | `python scripts/nf.py wiki check` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check43.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V44 · [44/段D] Spec 编译门禁（G1：intent→spec→task 确定性 + schema + 拒绝未知）

| 字段 | 内容 |
|---|---|
| 结论 | [44/段D] Spec 编译门禁（确定性 + schema + 拒绝未知 kind） |
| 判据 | 语义校验（core 模块：spec_compiler；同 intent 两次编译逐字节一致 + bundle schema 校验 + 未知 kind 必须拒绝） |
| 复跑命令 | `python scripts/nf.py spec compile --intent spec/intents/sample-document.json --json` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check44.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V45 · [45/段D] Trust 证据面门禁（G1：bundle 守恒 + 单 claim + splice + prev 链 + 等级判定，对冻结向量复算）

| 字段 | 内容 |
|---|---|
| 结论 | [45/段D] Trust 证据面门禁（bundle 守恒 / 单 claim / splice / prev 链 / 等级判定） |
| 判据 | 语义校验（core 模块：trust.gate；对冻结向量复算证据面组合判据，0 漂移才算绿） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core.trust import gate;print(gate.scan('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check45.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V46 · [46/段D] Trust 证据链门禁（G2：DSSE + issuer registry + 链头签名 + 锚 组合判定）

| 字段 | 内容 |
|---|---|
| 结论 | [46/段D] Trust 证据链门禁（DSSE / issuer registry / 链头签名 / 锚绑定组合一致） |
| 判据 | 语义校验（core 模块：trust.gate_g2；证据链签名、生命周期、锚绑定与等级判定组合一致） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core.trust import gate_g2;print(gate_g2.scan('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check46.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V47 · [47/段D] Trust 见证面门禁（G4：T3 组合判定 + parity 证据在位 + T4 不得声称）

| 字段 | 内容 |
|---|---|
| 结论 | [47/段D] Trust 见证面门禁（T3 可达成 / T4 不声称 / parity 证据在位） |
| 判据 | 语义校验（core 模块：trust.gate_g4；T3 组合判定、parity 证据与 T4 能力声称逐项核对） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core.trust import gate_g4;print(gate_g4.scan('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check47.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V48 · [48/段D] Trust DoD 收口门禁（交付件在位 + claim 无未完成/无证据状态 + PARTIAL 仅限 ENV）

| 字段 | 内容 |
|---|---|
| 结论 | [48/段D] Trust DoD 收口门禁（交付件 / claim 口径 / 自审计 stop 一致） |
| 判据 | 语义校验（core 模块：trust.gate_dod；交付件在位，claim 不得停留在未完成/无证据，PARTIAL 仅限 ENV） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core.trust import gate_dod;print(gate_dod.scan('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check48.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V49 · [49/段D] 生产/治理双平面 import 边界门禁（G0：三平面互斥 + 闭包零跨界 + 动态白名单）

| 字段 | 内容 |
|---|---|
| 结论 | [49/段D] 生产/治理双平面可复算边界门禁（三平面 import 闭包零跨界） |
| 判据 | 结构断言（`scripts/check_independence.py`；生产/治理/fixture 三平面互斥，闭包零跨界，动态白名单外无例外） |
| 复跑命令 | `python scripts/check_independence.py --json` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check49.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V50 · [50/段D] 生产指标门禁（G2：首次成功/返工/成本/复用 口径可复算 + 缺数据不冒充）

| 字段 | 内容 |
|---|---|
| 结论 | [50/段D] 生产指标门禁（measured 可复算 / no-data 有 owner） |
| 判据 | 语义校验（core 模块：production_metrics；首次成功/返工/成本/复用口径可复算，缺数据标 no-data 而非冒充） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import production_metrics as p;print(p.check('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check50.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V51 · [51/段D] 治理报告/审计包门禁（G3：可复算 + 诚实等级 + OPEN 有 owner）

| 字段 | 内容 |
|---|---|
| 结论 | [51/段D] 治理报告/审计包门禁（committed == live + OPEN 有 owner） |
| 判据 | 语义校验（core 模块：governance_report；报告/审计包与实时重算一致，等级诚实，OPEN 项带 owner） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import governance_report as g;print(g.check('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check51.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V52 · [52/段D] G4 AI 信任面门禁（AI 证据链/模型卡评测绑定/AIBOM/策略默认拒绝/AIGC 标识）

| 字段 | 内容 |
|---|---|
| 结论 | [52/段D] G4 AI 信任面门禁（AI 证据链 / 模型卡评测绑定 / AIBOM / 策略默认拒绝 / AIGC 标识） |
| 判据 | 语义校验（core 模块：ai_evidence / aibom_export / aigc_labeling / policy_engine；缺 T4 适配器时策略必须默认拒绝） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import ai_evidence,aibom_export,aigc_labeling,policy_engine;print(ai_evidence.check('.')+aibom_export.check('.')+aigc_labeling.check('.')+policy_engine.check_registry('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check52.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V53 · [53/段D] 文档 claims 一致性门禁（G5：数字/标签/禁用措辞 vs 门禁实测）

| 字段 | 内容 |
|---|---|
| 结论 | [53/段D] 文档 claims 一致性门禁（数字/标签/禁用措辞 vs 门禁实测） |
| 判据 | 语义校验（core 模块：docs_claims；文档声明数字/标签与 `quality_baseline` 实测一致，无认证措辞，报告 committed == live） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import docs_claims as d;print(d.check('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check53.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V54 · [54/段D] CQ6 综合审查门禁（G5：八维评分卡/红线/棘轮/整改/复审签署状态）

| 字段 | 内容 |
|---|---|
| 结论 | [54/段D] CQ6 综合审查门禁（证据重算 + 权重 100 + 无棘轮回退 + 整改有 owner） |
| 判据 | 语义校验（core 模块：cq6_scorecard；八维评分卡可复算，P0=0，AI 不代签，未签保持 pending-human） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import cq6_scorecard as c;print(c.check('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check54.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V55 · [55/段D] 自扫描全维度门禁（G5：S0–S15 聚合 + gap/open 诚实登记）

| 字段 | 内容 |
|---|---|
| 结论 | [55/段D] 自扫描全维度门禁（S0–S15 聚合 + gap/open 诚实登记） |
| 判据 | 语义校验（core 模块：self_scan；S0–S15 齐全，summary 一致；gap/open 必须有 owner+next，covered 必须有证据） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import self_scan as s;print(s.check('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check55.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V56 · [56/段D] 跨实现/断网/删除矩阵门禁（G5：parity 诚实 + core-only 断网可用 + 删除可检出）

| 字段 | 内容 |
|---|---|
| 结论 | [56/段D] 跨实现/断网/删除矩阵门禁（parity 诚实 / 断网可用 / 删除可检出） |
| 判据 | 语义校验（core 模块：crosscheck；报告可复算，parity 如实标 open，断网探针通过，删除用例全部检出） |
| 复跑命令 | `python -c "import sys;sys.path.insert(0,'desktop/src');from core import crosscheck as c;print(c.check('.'))"` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check56.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

### V57 · [57/段D] 关键词/扩展口门禁（G5：标签在册 + OPEN 不静默关闭 + 禁用词需 [HONESTY]）

| 字段 | 内容 |
|---|---|
| 结论 | [57/段D] 关键词/扩展口门禁（标签在册、无孤儿标签、禁用词带 [HONESTY]） |
| 判据 | 结构断言（core 模块：keywords；标签必须在册、无孤儿标签，扩展口不得静默关闭，禁用词须带 [HONESTY]/否定语境） |
| 复跑命令 | `python scripts/nf.py keywords check` |
| 谁验 | 任何有 Python 3 与 bash 的人；不需要读代码 |
| 记录 | 运行日志 nf_check57.log（本次运行的临时目录内；有 FAIL 时脚本会打印保留路径） |

---

> 本册可重建：仓库根执行 `python scripts/build_verification_cards.py --write`（生成器**随仓库分发**，真源 = `verify.sh`），产物逐字节一致；`--check` 为只读校验（生成区 ≠ 实时重算即 exit 1）。
> 门禁变更后应重新生成（否则卡册与门禁会静默漂移——这正是它想防的那种问题）。
> 2026-09-25：check38/39 卡片按同一模板补齐，基线行同步为 check1-39 · PASS=68；下次跑生成器即回归逐字节重建。
> 2026-10-03：check40（数字资产契约三面）按同一模板补齐，基线行同步为 check1-40 · PASS=70。
> 2026-10-05：语言面注册（check34：硬编码双语对 → 注册面）· 发布编排（check38 release_gate）· 接入面目录（check38 integrations）三项**并入既有 check**（序号不变），基线行同步为 check1-40 · **PASS=72**。
> 2026-10-17：check41（构建隔离）/ check42（不可伪造 provenance）按同一模板补齐，**新增段D（供应链面）**；基线行同步为 check1-42 · **PASS=76**。
> 2026-12-14：check43–57 卡片按同一模板补齐；基线行同步为 check1-57 · **PASS=107**。
