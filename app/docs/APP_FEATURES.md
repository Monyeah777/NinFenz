# NF App 功能全表（生成物）

> 真源：`app/fixtures/v4/extensions.json` → `app/fixtures/app/features.json`；
> 生成器：`app/scripts/app_features_doc.py`。不要手改本文件。
> 三端 `platforms` 仍为 `unknown`；平台交付面见 [`PARITY.md`](PARITY.md)。

## 摘要

- 模块：38；格：114
- 状态：done 15 / code 92 / bounded 0 / author 7 / todo 0 / failed 0

## 功能表

### 创作面

| 模块 | MVP | V1 | V2 |
|---|---|---|---|
| A1 捕获 | code：分享/文件/剪贴板/拍照；落草稿箱 | author：剪贴板历史、网页剪藏、批量导入、来源标签、重复提示 | author：布局感知 PDF/OCR 双通道；自动聚类/来源图谱；离线队列 |
| A2 起稿 | done：粘贴→切片→大纲→首稿 | code：多源合并、按章节生成、风格模板、失败续跑、来源标注 | code：无 AI 结构化起稿；增量起稿只重算变化段；来源可追 |
| A3 大纲 | done：章节增/删/拖/合并 | code：覆盖率/长度/平衡提示；从素材生成章节；章节模板 | code：约束求解大纲；论证图；节奏分析；可解释评分 |
| A4 编辑器 | done：标题/段落/列表/引用/代码 | code：表格/图片/公式/脚注；斜杠命令；查找替换；多选 | code：命令日志/时间旅行；Merkle 块 DAG；协作预留 |
| A5 行内 AI | code：选中→改写/续写→diff | code：扩写/缩写/润色/语气/翻译/摘要；术语约束；批量改 | author：流式 diff；局部重写；风格指纹；本地小模型降级 |
| A6 素材 | code：列表/标签/搜索 | code：拖入编辑器；来源/引用；去重；批量打标；收藏 | code：语义召回；FTS+向量混合；素材图谱；引用网络 |
| A7 风格 | code：风格档案/术语/禁词 | code：从样本提取；逐节风格；可读性提示；术语不一致提示 | author：约束解码；风格一致性评分；跨语言风格迁移 |
| A8 配方 | code：引用 Pack/Graph/Spec | code：可视化编辑；参数；预览；版本；从项目另存 | code：配方归纳（从样例）；正交组合；编译期兼容检查 |
| A9 版本 | done：自动版本/命名/恢复 | code：块级 diff；并排对比；分支；版本备注 | code：三路合并；冲突图；时间旅行；可重放 |
| A10 多语言 | code：逐块翻译/术语表 | code：双语对照；翻译记忆；RTL；批量译 | code：术语约束解码；段落对齐；风格保持 |
| A11 富块 | code：表格/图片/代码 | code：公式/Mermaid/脚注/引用/alt；拖拽排序 | author：屏幕/打印同源布局；确定性 PDF/HTML |
| A12 查找替换 | code：全文查找/替换 | code：正则；结构查询（标题级/块类型）；批量格式 | code：查询 DSL；影响面预览；批量撤销 |

### 装配面

| 模块 | MVP | V1 | V2 |
|---|---|---|---|
| B1 一键装配 | done：草稿→plan→assemble | code：预览/失败重试；无 AI 也能跑；按节预览 | code：增量装配只重算受影响 step；字节稳定 |
| B2 填槽 | code：从草稿/素材填槽 | code：置信度；逐槽接受/编辑；缺槽提示；批量填 | code：约束求解填槽；每槽来源可追 |
| B3 局部重算 | code：选中块/节重写 | code：diff；锁定；依赖下游提示；重试 | code：内容寻址重算；其余字节不变 |
| B4 变体 | done：长文→摘要/问答/卡片 | code：并排对比；独立编辑/导出；事实点保留 | code：约束传播；多形态一致 |
| B5 系列 | code：配方+输入→队列 | code：暂停/续跑；失败隔离；预算；整批 manifest | code：事件溯源 job log；逐份重放 |
| B6 合并 | code：合并 2 稿 | code：三路合并；重复提示；连续性检查；冲突 UI | code：语义去重；冲突图；可重放 |
| B7 质量 | done：规则型检查 | code：可读性/重复/术语/风格/覆盖；一键修 | code：风格指纹；术语一致性；LLM 评审 |
| B8 路由 | done：模型注册/超时 | code：预算；失败回退；成本显示；任务画像 | code：成本-质量 Pareto 自适应 |
| B9 看板 | code：job 列表 | code：暂停/重试/产物；失败隔离；断点 | code：事件溯源时间轴；回放 |
| B10 交付预设 | done：md/docx 预设 | code：多格式包；命名/封面/元数据；历史 | done：可复现交付包（内容哈希+manifest） |

### 通用 C 端

| 模块 | MVP | V1 | V2 |
|---|---|---|---|
| C1 首页 | code：三个动作+最近 | code：继续上次；模板入口；离线提示 | code：本地意图路由（一句话→动作） |
| C2 模式 | code：Quick/Studio/Expert | code：切换不丢状态；高级入口；能力感知 | code：同一草稿跨模式无缝 |
| C3 模板 | code：模板卡片 | code：预览；分类/搜索；一键用；版本 | code：从用户文档归纳配方 |
| C4 阅读 | done：目录/字号/夜间 | code：进度/书签/专注/分享选中 | code：屏幕/打印同源排版 |
| C5 库 | code：草稿/成品列表 | code：标签/收藏/搜索/封面/归档 | code：个人知识图谱；混合检索 |
| C6 分享 | code：文本/文件分享 | code：图片卡片；脱敏；预设；撤销 | code：客户端卡片渲染；水印 |
| C7 导出 | code：格式列表 | code：预设；历史；重导；失败原因 | code：多格式同源编译；逐项校验 |
| C8 命令 | code：命令面板 | code：快捷键；手势；最近命令；NL 命令 | code：命令合成（Agent 计划→命令） |
| C9 离线 | code：离线主流程 | code：portable 导出/导入；冲突提示 | code：本地优先合并（CRDT 预留） |
| C10 引导 | code：问题卡/示例 | code：下一句建议；可关闭；按场景 | code：下一最佳动作推荐 |

### 横切

| 模块 | MVP | V1 | V2 |
|---|---|---|---|
| D1 Agent | done：计划/只读工具 | code：写工具；权限；trace；撤销 | code：Autopilot；批量；能力内核 |
| D2 搜索 | done：FTS | code：中文分词；增量；高亮；过滤 | code：本地 embedding；混合检索 |
| D3 性能 | code：预算/基准 | author：启动/编辑/滚动；真机 | code：块级帧预算；零拷贝（评估） |
| D4 数据 | done：schema/迁移 | code：夹具；向后兼容；文档 | code：类型化 IR；schema 演进+重放 |
| D5 a11y | code：语义/48dp | author：200%；RTL；TalkBack 走查 | code：无障碍优先编辑器 |
| D6 安全 | code：沙箱/脱敏 | code：权限；负例；无网络 | done：注入防火墙；能力化权限 |

## 边界

- 本表是功能索引，不替代 `nf-tools.json`（op）、`app/schema`（结构）与测试证据。
- `done` 必须有探针；`code` 必须挂测试；`author`/`bounded` 必须写原因/缺口。
- 平台列在三端矩阵填实前不写 yes，避免把“有代码”误报成“三端可用”。
