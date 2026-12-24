namespace NFStudio.App.Core;

/// <summary>P0-2 导航条目：一级入口 8 个 + 专家工作台里的 V6 工具页。纯数据，不依赖 XAML。</summary>
public sealed record NavItem(
    string Id,
    string Title,
    string EnglishTitle,
    string Area,
    string Keywords,
    string PageKey);

/// <summary>全局搜索命中：Recent 标记来自最近访问；Score 越大越靠前。</summary>
public sealed record NavHit(NavItem Item, bool Recent, int Score);

/// <summary>
/// P0-2 的导航索引：8 个一级入口（主页/生产单/资料/工作台/交付/资产/设置/专家工作台），
/// 以及收进专家工作台的 77 个既有导航按钮（V6 工具页）。搜索 = 标题 + 角色关键词 + 最近。
/// </summary>
public static class AppNavigation
{
    public const string ExpertWorkbenchId = "expert.workbench";
    public const int MaxRecent = 8;

    private static readonly NavItem[] PrimaryItems =
    {
        new("home", "主页", "Home", "开始", "新建生产单 导入 继续上次 最近 import orders new", "ImportPage"),
        new("orders", "生产单", "Orders", "交付", "orders production order 列表 新建 生产单", "OrdersPage"),
        new("library", "资料", "Library", "资料", "library docs recipes packs 文档 样例 做法 包", "LibraryPage"),
        new("workbench", "工作台", "Workbench", "创作", "workbench iade editor 写作 编辑 装配", "WorkbenchPage"),
        new("deliveries", "交付", "Deliveries", "交付", "delivery deliveries export 导出 回执 交付", "DeliveryPage"),
        new("assets", "资产", "Assets", "资产", "assets dataset model projection 数据集 模型 投影", "DatasetPage"),
        new("settings", "设置", "Settings", "系统", "settings preferences 偏好 审计 模式", "SettingsPage"),
        new("expert.workbench", "专家工作台", "Expert Workbench", "专家", "expert workbench tools v6 全部工具 专家 审计", ""),
    };

    // expert 组 0..25
    private static readonly NavItem[] ExpertA =
    {
        new("expert.newWindow", "New Window", "New Window", "基础", "", ""),
        new("expert.SearchPage", "Search", "Search", "基础", "", "SearchPage"),
        new("expert.CommandPalettePage", "Commands", "Commands", "基础", "", "CommandPalettePage"),
        new("expert.LibraryPage", "Library", "Library", "基础", "", "LibraryPage"),
        new("expert.OrdersPage", "Orders", "Orders", "基础", "", "OrdersPage"),
        new("expert.AssemblyViewPage", "装配视图", "Assembly View", "生产链", "打开装配视图（生产单五段链：输入槽 → 做法 → 运行 → 产物 → 交付）", "AssemblyViewPage"),
        new("expert.ImportPage", "Import", "Import", "生产链", "", "ImportPage"),
        new("expert.EditorPage", "Editor", "Editor", "生产链", "", "EditorPage"),
        new("expert.ReaderPage", "Reader", "Reader", "生产链", "", "ReaderPage"),
        new("expert.OutlinePage", "Outline", "Outline", "生产链", "", "OutlinePage"),
        new("expert.BlocksPage", "Blocks", "Blocks", "生产链", "", "BlocksPage"),
        new("expert.ExportPage", "Export", "Export", "生产链", "", "ExportPage"),
        new("expert.BatchPage", "Batch", "Batch", "生产链", "", "BatchPage"),
        new("expert.RecipePage", "Recipes", "Recipes", "生产链", "", "RecipePage"),
        new("expert.PackPage", "Packs", "Packs", "生产链", "", "PackPage"),
        new("expert.ComboWorkbenchPage", "组合工作台", "Combo Workbench", "生产链", "打开组合工作台（跨域自由组合）", "ComboWorkbenchPage"),
        new("expert.DomainPackWizardPage", "域包向导", "Domain Pack Wizard", "生产链", "打开域包制作向导（参数化模板草案 校验 本地安装 复制现有包）", "DomainPackWizardPage"),
        new("expert.ReferenceImpactPage", "谁在用", "Who Uses It", "生产链", "打开引用影响面（谁在用）：查任一做法资产被哪些对象引用并可跳转", "ReferenceImpactPage"),
        new("expert.PackageSourcePage", "离线包源", "Offline Package Sources", "形态", "打开离线包源：本地文件夹 zip 已装区的看包 验签 安装 升级 卸载（全程离线）", "PackageSourcePage"),
        new("expert.ObjectModelerPage", "对象类型建模器", "Object Type Modeler", "形态", "打开对象类型可视化建模器：字段建模 自动表单 校验 保存 搜索 导出（V6-21）", "ObjectModelerPage"),
        new("expert.DatasetPage", "数据槽位", "Data Slots", "形态", "打开数据槽位工作台：数据集导入 列契约 绑定 校验 换数据 重装配 清单 digest（V6-22）", "DatasetPage"),
        new("expert.MappingPage", "输入映射表", "Input Mapping", "形态", "打开数据输入映射表：选预设 源列到字段映射 错列提示 默认映射 订单档案 digest（V6-28）", "MappingPage"),
        new("expert.DeliveryFormPage", "交付形态", "Delivery Forms", "形态", "打开发付形态注册表（V6-29）：形态列表来自注册表 内置三形态与域包数据新形态 订单必选 delivery_form 缺/错单元校验 issues 带 path unit fix", "DeliveryFormPage"),
        new("expert.ProjectionPage", "同源投影", "Multi-form Projection", "形态", "打开同源多形投影（V6-30）：来源图 sources point_unit computed_number quantity 到 longform cards qa placements 改 source 后看影响面 只重投影 affected 本地微调保留来源链", "ProjectionPage"),
        new("expert.CardPage", "图文卡片", "Card Deck", "形态", "打开长文到图文卡片（V6-31）：按声明规则生成封面 一卡一点正文 来源脚注 每卡为什么在这可解释 逐张微调保留来源链 改源后重投影并看差异", "CardPage"),
        new("expert.QaPage", "长文问答", "Q&A", "验证", "打开长文到问答（V6-32）：规则化候选问答 每条答案带来源块 问答与来源互跳 无来源或坏来源不给已确认 可改可删留痕 改源后重投影", "QaPage"),
    };

    // expert 组 26..51
    private static readonly NavItem[] ExpertB =
    {
        new("expert.ConsistencyPage", "形态一致性", "Form Consistency", "验证", "打开形态间一致性检查（V6-33）：声明共享数字 名称 结论单元 从长文 卡片 问答收集观察 与 canonical 比较 mismatch 定位 form path found expected 修复走既有重投影 报告可保存可复核", "ConsistencyPage"),
        new("expert.FormTemplatePage", "形态模板与样例", "Form Templates & Samples", "验证", "打开形态模板与样例库（V6-34）：longform cards qa 各有模板和完整样例 可打开 可装配 可导出 以此形态开一单 模板只读 域包可带模板 校验问题带修复指引", "FormTemplatePage"),
        new("expert.StartPage", "按形态起步", "Start by Form", "验证", "打开按形态起步（V6-36）：首问这次要产出什么形态 来自 V6-29 注册表 含域包自定义形态 选后给模板 样例 空白 三步 1/3 2/3 3/3 到真实订单 可恢复 已创建显示 same 订单", "StartPage"),
        new("expert.FormPreviewPage", "形态专用预览", "Form Preview", "验证", "打开形态专用预览（V6-37）：长文分块 卡片分页 问答列表 每形态专用视图 与真实导出可见文本一致 parity aligned 或 mismatch 来源锚点回源 click 只读", "FormPreviewPage"),
        new("expert.InputLockPage", "输入指纹锁", "Input Fingerprint Lock", "验证", "打开输入指纹锁（V6-38）：按槽位内容寻址的输入指纹清单 缺 digest 直接失败 不自动填 两次运行按槽位 diff 显示旧新 digest 与字节 verify 复算 文件被改或缺失即失败", "InputLockPage"),
        new("expert.ImpactPage", "输入→产物影响面", "Input→Output Impact", "验证", "打开输入到产物影响面（V6-40）：先看后改 只读预演 跨形态 受影响清单 槽位 段 卡片 问答 预览 输出 旧新摘要 原因 重建计划 确认后 只重建受影响项 投影 卡片 问答 重投影 未受影响不重写 失败回滚 报告存证 复核 过期 不假绿", "ImpactPage"),
        new("expert.RebuildPage", "重建验证", "Rebuild Verification", "验证", "打开重建验证（V6-39）：对已交付生产单一键隔离重建 逐槽位 文件 输出 比较 旧新 摘要 与 字节 差异 定位 first_diff 偏移 行 旧新文本 缺锁 坏锁 输入不符 重建失败 阻断 不假通过 不改原交付 旧报告不覆盖", "RebuildPage"),
        new("expert.EnvironmentPage", "环境指纹", "Environment Fingerprint", "验证", "打开环境指纹（V6-41）：运行与重建时采集 操作系统 家族 版本 架构 核心版本 语言 地区 时区 字体清单 覆盖 捕获时间 环境摘要；字段级 旧值 新值 差异；可调 语言 时区 重跑 并 归类 环境差异 内容差异 仅环境不同 未归类 阻断；不导出 环境变量 密钥；保存快照 需确认 与 原因", "EnvironmentPage"),
        new("expert.SlotTasksPage", "槽位任务合同", "Slot Task Contract", "AI 任务", "打开槽位任务合同（V6-45）：一个 AI 任务 等于 给某个已声明槽位 填一份可验收输出 槽位 表单 单元 路径 模板 必须真实解析 模板单元 或 真实 placement 输入 上下文 引用 带 摘要 输出模式 封闭 JSON 模式 子集 约束 长度 禁用词 必需词 引用 验收 非空 字段 包含 相等 引用可追 全部通过 才 已接受 否则 拒绝 并 给 位置 与 修复 不能入稿 任务不含 模型 供应商 换模型 不改任务 没有槽位 的任务 不存在 入稿 是 接受记录 需要 确认 与 原因 任务卡 候选 结果 拒绝 键盘 读屏", "SlotTasksPage"),
        new("expert.CandidatesPage", "候选区与真源隔离", "Candidates", "AI 任务", "打开候选区与真源隔离（V6-46）：Agent 输出 先落 候选区 不写目标 不写正文 保留 目标 基线 摘要 来源 模型 供应商 上下文 摘要 输入引用 对照 目标 差异 行级 差异 接受 拒绝 再改 整批 丢弃 已接受 保留 需 确认 原因 基线 仍 匹配 输出 校验 通过 才 应用 正文 被改 过期 不通过 摘要 一致 键盘 读屏", "CandidatesPage"),
        new("expert.AiActionsPage", "AI 动作 = 类型化操作", "AI Actions (Typed)", "AI 任务", "打开 AI 动作类型化操作（V6-47）：仅调用已注册类型化 op slot-edit block-rewrite suggestion-insert query validate；无直接追加文本后门；先预览 不写目标；应用 需确认 校验 前摘要；可撤销 重做；整会话 撤销 到 初始或指定 序号；journal 只追加 可回放 篡改 拒绝", "AiActionsPage"),
        new("expert.LocalModelPage", "本地模型接入", "Local Model", "AI 任务", "打开本地模型接入（V6-51）：nf-local-provider 1 配置 command stdio JSON 或仅 localhost 的 ollama_http endpoint；拒绝远端 URL 与密钥字段；连通检查 缺命令 超时 非零 无服务 不可用 给原因与修复；取 V6-45 槽位任务与 V6-48 上下文清单 精确 context_text context_digest；输出 schema 验收 约束包 校验 成功才写运行记录；失败零写 不入稿；断网可运行 无外发 不存密钥 不回退云服务", "LocalModelPage"),
        new("expert.AiLedgerPage", "AI 运行史料", "AI Run Ledger", "AI 任务", "打开 AI 运行史料（V6-52）：对象中心 append-only provenance 账本；每段 AI 生成或改动挂 provider model prompt_version context digest token cost output digest accepted_by；subject kind id path digest_before digest_after；可按对象 路径 摘要 筛选；追踪一跳回查 task context provider candidate action acceptance；JSON CSV 导出带 manifest digest；复核被改拒绝；不改原对象", "AiLedgerPage"),
        new("expert.OfflineTaskPackagePage", "离线任务包", "Offline Task Package", "AI 任务", "打开 CCOS 离线任务包（V6-53）：导出含任务 画像 上下文 输入文件 manifest sha256 的确定性 zip；另一机或外部跑后导回 result 校验 package task context output digest；错包 篡改 错摘要拒收零写；人的确认独立显式 机器不能自确认 确认永久保留", "OfflineTaskPackagePage"),
        new("expert.ReadingSetPage", "最小读集路由", "Minimal Reading Set", "AI 任务", "打开最小读集路由（V6-54）：按任务或槽位 needs 生成最小必备文档与资产读集 非全仓；逐项 why 可解释 同输入同策略同 digest；显示 items optional skipped token；gate 缺 坏 stale 或未挂接读集 allowed=false blocked 带 missing fix 不放行；citations 只可引用读集项并列出 cited unused；save attach 需 confirm reason；读集不可变 换读集需重建并重新挂接", "ReadingSetPage"),
        new("expert.EvidenceGapPage", "证据缺口提示", "Evidence Gaps", "AI 任务", "打开证据缺口提示（V6-55）：候选接受前逐句和数字查来源 无来源为待证 needs_evidence 不当事实 不入已确认；引用未知或证据不符为 invalid_evidence；仅 claim-ledger 与 claim-evidence 实链有效才 supported；缺口列表显示 line span reason fix 可一键跳转补来源；evidence-gap-link 只绑真实 verified claim 与 evidence 需 confirm reason；有缺口 accept 阻断 target 不变；全部 supported 后才可 accepted confirmed", "EvidenceGapPage"),
        new("expert.TaskCenterPage", "统一任务中心", "Task Center", "确认与规则", "打开统一任务中心（V6-58）：导入 装配 导出 CCOS AI 所有受控长任务一个持久化列表；进度每步落盘 取消立即生效 失败给原因与修复 重试保留旧失败历史 完成后产物可跳 path 与 sha256 重启恢复 tamper 拒绝", "TaskCenterPage"),
        new("expert.MyActionsPage", "我的动作", "My Actions", "确认与规则", "打开我的动作（V6-60）：把已注册 op 组合成命名参数化动作 保存 列出 展示 改版 运行；每步可见可改 op args 是否写；只读步骤直接 写步骤需显式批准与会话授权且有效参数显式 confirm reason 缺则在该步 blocked 不继续；失败定位 step op code message fix 与已完成步 摘要；不写脚本 同层执行", "MyActionsPage"),
        new("expert.ProtectionLockPage", "保护锁（锁定槽位）", "Protection Locks", "确认与规则", "打开锁定槽位保护对象（V6-61）：锁定整文件 JSON Pointer 字段 行区间 集合槽位；记录摘要 原因 具名人类锁定人；列表显示原因 释放留痕 stale；公共 guard 在候选接受 AI 动作 重装配写入前拦截 阻塞零写并给锁 id 原因 路径 fix；释放需具名 原因 确认；WinUI 构建与读屏器未实机跑", "ProtectionLockPage"),
        new("expert.WorkspaceBundlePage", "工作区可携带包", "Workspace Bundle", "确认与规则", "打开工作区可携带包（V6-59）：单项目 zip 导出 导入 校验 缺件列表 续跑重建；不带无关项目数据；缺件不称 ready", "WorkspaceBundlePage"),
        new("expert.HumanConfirmPage", "人工确认点（恒真）", "Human Confirm", "确认与规则", "打开人工确认点（V6-56）：AI-origin 内容进入正文 交付 标已审前必须有具名人类对匹配 subject digest 的确认；接受人是身份不是点击量；机器或模型身份 空 reason 无 digest 拒；批量逐项显式列全 digest 缺项整批拒绝 不得一键或计数默默通过；恒真门无确认 decision=blocked 不可导出 交付 标已审 accepted=true 不能绕过；非AI 显式 ai_origin=false 免确认给理由；确认可追到人 show list verify；确认只增不改不删 被改 tamper fail", "HumanConfirmPage"),
        new("expert.ContextPage", "上下文装配单", "Context Manifest", "确认与规则", "打开上下文装配单（V6-48）：AI 当时看到什么 清单；纳入 文档 块 约束 证据；token 预算 token_budget tokens_used；固定估算 token_estimate；裁剪决定 included truncated dropped；context_text context_digest；按 call_id 保存 回看 核验；被改 拒绝", "ContextPage"),
        new("expert.ConstraintPage", "约束包", "Constraint Pack", "确认与规则", "打开约束包（V6-49）：可复用版本化规则集合 必需词 禁止词 必含字段 字数 语气 引用要求；规则 kind level enabled params message fix；pack_digest；检测违规定位 rule_id path offset line column match context；启用禁用开关；挂接 task 钉住版本摘要 生成新 task 版本；candidate accept 拒违规；context assemble 注入规则文本", "ConstraintPage"),
        new("expert.ProviderPage", "供应商能力卡 / 模型无关路由", "Provider Cards", "确认与规则", "打开供应商能力卡与模型无关路由（V6-50）：provider 能力卡 kind local online capabilities context_limit tokens cost privacy_level offline availability limits stats provider_digest；needs 模型无关 不写 provider 名；route-plan 候选永远列本地与在线 含不合格 给 eligible met missing 缺项 need value required actual message score why chosen；无合格 chosen 为空 不静默 fallback；无效卡 blocked 不选；换 provider 不改任务与做法；同 needs 同能力卡目录 plan_digest 相同；route-verify 判 stale 与重算；attach-needs 挂任务新版本或 recipe；不联网 不调用模型", "ProviderPage"),
        new("expert.VariablesPage", "可变项声明", "Variables", "确认与规则", "打开可变项声明（V6-44）：显式声明 日期 时间 随机 机器 环境变量；当前值 时区 冻结 来源 种子；冻结当前值 同配置 幂等；显式刷新 随机种子 draw 加一 日期时间按新时钟；值 与 摘要 进 运行锁 与 重建 判定 稳定 或 变量漂移；用户能看见 哪里用了 今天 槽位 路径 产物；冻结 刷新 需 确认 与 原因", "VariablesPage"),
        new("expert.RegressionPage", "样例回归集", "Regression Suite", "确认与规则", "打开样例回归集（V6-42）：包或做法绑定样例回归套件 每个样例有输入 指纹 与期望 摘要 断言 真实运行 既有 验证 导出 重建 操作 逐例 通过 失败 定位 path 期望 实际 first_diff 只重跑 受影响样例 无套件 零样例 不可执行 不算 可交付 报告可保存复核 stale 不假绿", "RegressionPage"),
    };

    // expert 组 52..76
    private static readonly NavItem[] ExpertC =
    {
        new("expert.DiffPage", "产物 diff / 两次装配对照", "Artifact Diff", "对照与数字", "打开产物 diff 两次装配对照（V6-43）：同一生产单两次运行 或 两套做法 两个产物 按 section 块 card qa id 对齐；changed 给 行级 Myers 加减 hunks 与 before after 文本 与 source_refs 回源；added removed 明确；identical 只在 零 changes 且 内容 digest 相同；接受某次结果 为交付版 须显式选侧 加 确认 不默认选边 不自动选新", "DiffPage"),
        new("expert.ProjectionSpecPage", "形态投影声明", "Projection Spec", "对照与数字", "打开形态投影声明（V6-35）：声明是可编辑纯数据 校验 只读预览 确认后应用 仅改声明即可换投影 支持域包新注册形态 模板只允许白名单占位符 不做脚本或表达式求值", "ProjectionSpecPage"),
        new("expert.NumberPage", "可复算数字", "Computable Numbers", "对照与数字", "打开可复算数字：受限公式 AST 求值 recomputable 标记 回溯 三格式一致（V6-23）", "NumberPage"),
        new("expert.StalePage", "数据陈旧标记", "Stale Marker", "对照与数字", "打开数据陈旧标记：旧稿可看但标 stale 预检阻断 一键只重算受影响项（V6-24）", "StalePage"),
        new("expert.PointPage", "要点单元", "Point Units", "对照与数字", "打开要点单元：一个要点一份真相 三形态只引用同一点 改一次同步 来源可追 被谁引用可看（V6-26）", "PointPage"),
        new("expert.LengthPage", "长度预算", "Length Budget", "对照与数字", "打开长度预算槽位：模板可配 min max 实时用量 超限定位到槽位与差多少 预检拦截（V6-25）", "LengthPage"),
        new("expert.WorkbenchPage", "工作台", "Workbench", "工作台与系统", "", "WorkbenchPage"),
        new("expert.IadePage", "IADE", "IADE", "工作台与系统", "", "IadePage"),
        new("expert.ValidationPage", "Validate", "Validate", "工作台与系统", "", "ValidationPage"),
        new("expert.MergePage", "Merge", "Merge", "工作台与系统", "", "MergePage"),
        new("expert.IncrementalPage", "Incremental", "Incremental", "工作台与系统", "", "IncrementalPage"),
        new("expert.AiPage", "AI", "AI", "工作台与系统", "", "AiPage"),
        new("expert.TranslatePage", "Translate", "Translate", "工作台与系统", "", "TranslatePage"),
        new("expert.AgentPage", "Agent", "Agent", "工作台与系统", "", "AgentPage"),
        new("expert.CcosPage", "CCOS", "CCOS", "工作台与系统", "", "CcosPage"),
        new("expert.BoardPage", "Board", "Board", "工作台与系统", "", "BoardPage"),
        new("expert.PerformancePage", "Perf", "Perf", "工作台与系统", "", "PerformancePage"),
        new("expert.StylePage", "Style", "Style", "工作台与系统", "", "StylePage"),
        new("expert.SharePage", "Share", "Share", "工作台与系统", "", "SharePage"),
        new("expert.BackupPage", "Backup", "Backup", "工作台与系统", "", "BackupPage"),
        new("expert.SecurityPage", "Security", "Security", "工作台与系统", "", "SecurityPage"),
        new("expert.PortablePage", "Portable", "Portable", "工作台与系统", "", "PortablePage"),
        new("expert.MigrationPage", "Migration", "Migration", "工作台与系统", "", "MigrationPage"),
        new("expert.DeliveryPage", "Delivery", "Delivery", "工作台与系统", "", "DeliveryPage"),
        new("expert.SettingsPage", "Settings", "Settings", "工作台与系统", "", "SettingsPage"),
    };

    private static readonly IReadOnlyList<NavItem> AllItems = BuildAll();

    /// <summary>一级入口（固定 8 个）。</summary>
    public static IReadOnlyList<NavItem> Primary => PrimaryItems;

    /// <summary>一级入口 + 专家工作台的全部工具页。</summary>
    public static IReadOnlyList<NavItem> All => AllItems;

    private static IReadOnlyList<NavItem> BuildAll()
    {
        var all = new List<NavItem>(PrimaryItems);
        all.AddRange(ExpertA);
        all.AddRange(ExpertB);
        all.AddRange(ExpertC);
        return all;
    }

    /// <summary>中文/英文界面下的显示标题。</summary>
    public static string DisplayTitle(NavItem item) => Localization.IsEnglish ? item.EnglishTitle : item.Title;

    /// <summary>按页面类型名反查导航条目（最近列表与标题用）。</summary>
    public static NavItem? FindByPageKey(string pageKey)
    {
        if (string.IsNullOrWhiteSpace(pageKey)) return null;
        foreach (var item in AllItems)
            if (string.Equals(item.PageKey, pageKey, StringComparison.Ordinal)) return item;
        return null;
    }

    /// <summary>最近访问里显示的人话标题；不在导航目录里的页退回页名去掉 Page。</summary>
    public static string TitleForPageKey(string pageKey)
    {
        var item = FindByPageKey(pageKey);
        if (item is not null) return DisplayTitle(item);
        var extra = ExtraTitle(pageKey);
        if (extra is not null) return Localization.IsEnglish ? extra.Value.En : extra.Value.Zh;
        return pageKey.EndsWith("Page", StringComparison.Ordinal) ? pageKey[..^4] : pageKey;
    }

    private static (string Zh, string En)? ExtraTitle(string pageKey) => pageKey switch
    {
        "OrderDetailPage" => ("生产单详情", "Order Detail"),
        "ProjectDetailPage" => ("项目详情", "Project Detail"),
        "InductionPage" => ("导入引导", "Induction"),
        "RecordingPage" => ("录制", "Recording"),
        "ReflowPage" => ("重排", "Reflow"),
        "ReviewPage" => ("评审", "Review"),
        _ => null,
    };

    /// <summary>P0-2 全局搜索：空查询 = 最近 → 8 个一级入口；非空 = 多词 AND，标题命中优先，其次专家工具。</summary>
    public static IReadOnlyList<NavHit> Search(string? query, IReadOnlyList<NavItem> items, IReadOnlyList<string> recentPageKeys, int take = 12)
    {
        var q = (query ?? string.Empty).Trim();
        var hits = new List<NavHit>();
        if (q.Length == 0)
        {
            foreach (var key in recentPageKeys)
            {
                var recent = items.FirstOrDefault(i => string.Equals(i.PageKey, key, StringComparison.Ordinal));
                if (recent is not null && hits.All(h => h.Item.Id != recent.Id)) hits.Add(new NavHit(recent, true, 0));
            }
            foreach (var primary in items.Where(i => PrimaryItems.Any(p => p.Id == i.Id)))
                if (hits.All(h => h.Item.Id != primary.Id)) hits.Add(new NavHit(primary, false, 0));
            return hits.Take(take).ToList();
        }
        var recentKeys = new HashSet<string>(recentPageKeys, StringComparer.Ordinal);
        foreach (var item in items)
        {
            var score = Score(item, q);
            if (score <= 0) continue;
            var isRecent = item.PageKey.Length > 0 && recentKeys.Contains(item.PageKey);
            var isPrimary = PrimaryItems.Any(p => p.Id == item.Id);
            hits.Add(new NavHit(item, isRecent, score + (isPrimary ? 30 : 0) + (isRecent ? 25 : 0)));
        }
        return hits.OrderByDescending(h => h.Score).ThenBy(h => h.Item.Id, StringComparer.Ordinal).Take(take).ToList();
    }

    private static int Score(NavItem item, string query)
    {
        var tokens = query.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        if (tokens.Length == 0) return 0;
        var title = item.Title + " " + item.EnglishTitle;
        var hay = title + " " + item.Keywords + " " + item.Area + " " + item.Id;
        var score = 0;
        foreach (var token in tokens)
        {
            if (title.StartsWith(token, StringComparison.OrdinalIgnoreCase)) score += 80;
            else if (title.IndexOf(token, StringComparison.OrdinalIgnoreCase) >= 0) score += 55;
            else if (hay.IndexOf(token, StringComparison.OrdinalIgnoreCase) >= 0) score += 15;
            else return 0;
        }
        return score;
    }
}
