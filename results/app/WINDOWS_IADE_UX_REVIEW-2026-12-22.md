# Windows IADE 产品级 UI/UX 深度评审（2026-12-22）

> 范围：`app/windows/src/NFStudio.App` 的 WinUI 3 桌面应用。方法：专家启发式评审（源码 + 真实截图 + 量化）＋ 成熟产品设计原则对照。
> 本次**没有做**真人可用性测试（见 §9 验证计划）。这是一份「上线前必须处理」的产品判断，不是审美评价。

## 0. 结论（先说答案）

**不能。当前 UI/UX 不能以「成熟产品、可供用户使用」对外上线。**

工程上这一轮把正确性、安全、质量门补了很多；但界面暴露的内核是一个**开发者审计控制台**：82 页、77 个一级导航按钮、H1 里出现 `V6-62 · nf-assembly-view/1`，订单列表是 105 条原始 JSON 风格文本。对首次打开产品的用户，它没有告诉他「你是谁 / 我现在该做什么 / 做完得到什么」。

**必须重做的是信息架构与文案层的「任务优先」，不是换皮。** 保留高价值的证据链、digest、human gate、可回滚——但把它们从主视觉降为「需要时展开的专业层」。

好的状态是：用户 30 秒内能说清「这是做交付/装配的地方，我现在在 新建生产单 → 填输入 → 跑 → 看产物 → 交付」，专业用户仍能一键看到完整证据链。

## 1. 证据：我实际看到了什么

截图（本轮用 CUA 抓的原始窗）：

- [装配视图 · Expert](WINDOWS_IADE_UX_REVIEW-2026-12-22/01-assembly-view.webp)
- [生产单列表 · Expert](WINDOWS_IADE_UX_REVIEW-2026-12-22/02-orders-expert.webp)
- [生产单列表 · 切到 Quick 之后](WINDOWS_IADE_UX_REVIEW-2026-12-22/03-orders-quick.webp)

### 1.1 首屏：一屏塞进产品全部内部词汇占满

`装配视图` 的 H1：`装配视图（V6-62 · nf-assembly-view/1）：一个屏看全一条链 — 输入槽 → 做法 → 运行 → 产物 → 交付`。
同屏状态行还直接打印：`数据根：D:\...\NFStudioData`、`submit-task ... fs_write + edit + consent + confirm + 非空 reason`、`V6-56 human gate`、`V6-47 undo`。

- 标签是 `show/select/actions (先看 available/why)`、`submit-task (真写 V6-58 任务中心并回链)`、`rollback (...; 无快照则 disabled)`。
- 大量空面板：`详情 detail（同一 view_digest / node_digest）`、整块空的 `预览 preview`、`差异 diff`。没有空状态解释「选一个节点后会看到什么」。
- 三栏 2560 宽窗口里，主内容的可用高度被多条说明文字和空框占掉；最显眼的字属于工程术语，不是任务。

对照：Nielsen H2「Match between system and real world」、H8「Aesthetic and minimalist design」；Apple HIG「Simplicity」（清晰直接、去掉不必要内容）。见 §2。

### 1.2 生产单列表：105 条原始记录，不是可用的列表

截图里每行是 `● released · UI 解释单 · po_000-expl-0001 · r1 · 下一步 inspect_runs · 2999-01-01T00:00:00+08:00` 这样的成串元数据，共 105 条。

- 没有可读的主标题（是用户填的标题还是产品名？）、没有状态徽标、没有列头、没有排序/筛选/搜索；没有按「需要我处理的 / 草稿 / 已交付」分组。
- 权威 id（`po_...`）、修订号、API 风格的下一个动作名（`inspect_runs`、`bind_inputs`）都在主列表上。
- 105 条堆叠后没有虚拟化/分页提示，视觉上是一堵墙；用户目标「找到上次那张单」没有对应入口。

### 1.3 Quick 模式：mode 文案自相矛盾（直接的 bug 级 UX）

切到 Quick 后，侧栏确实仅剩约 11 项（Library/Import/Editor/Reader/Outline/Blocks/Export/工作台/Settings + New Window）——这是好方向。但截图显示：**Quick 模式下「核心准备中…（首帧后异步加载）」仍停在 ModeText**，而列表早已载入 105 条生产单。
把状态文案写死在 ApplyMode（`ModeText.Text = mode + ...核心准备中...`）而启动完成后再没恢复，会让用户永远以为在加载。这是 Nielsen H1「系统状态可见」的反面。

### 1.4 量化证据（本轮在仓库里数出来的）

| 指标 | 数值 | 含义 |
|---|---:|---|
| XAML 页面 | 82 | 单层 Sidebar 只能靠长度硬撑 |
| 主窗口一级导航按钮 | 77 | 一次给用户的选项数；Expert 全露 |
| 其中 advanced / expertOnly | 55 / 11 | Quick 隐藏约 66 个，但 Studio 仍有 55+ 个 |
| 页面 XAML 中的按钮 | 685 | 每页平均 8.4 个；焦点/下一步不清 |
| 页面 XAML 里的 `V6-数字` | 178 | 内部工作编号出现在面向用户的界面语料 |
| 页面 XAML 里的 `digest` | 688 | 工程术语进入主界面（多处是必要证据，但不应是标题/按钮） |
| 页面 XAML 里的 `schema` | 211 | 同上 |
| 页面 XAML 里的 `nf-*` | 140 | 内部 id/协议名 |
| 页面级 `x:Uid` | 0 | i18n 资源化只在 MainWindow ModeBox 有 1 个；.resw 共 2 键 |
| 已覆盖的 UIA 打开 | 26 基线 + 44 V6 导航页 | 剩 12 页未被任何 UIA 打开断言覆盖 |

注：`V6-` / `digest` 并非都要删——审计价值真实存在；问题是**暴露层级**：它们出现在 H1、按钮名、列表主行，而不是可展开的「证据/高级」区。

### 1.5 仍然做对的地方（保留）

- 暗色主题基本统一，少量 ThemeResource 语义色；侧栏滚动、长页面可看。
- 每个控件普遍有 `AutomationProperties.Name`；键盘 Tab/Enter/Esc 有考虑（UiSmoke 也有验证）。
- 一次写入的确认点（Confirm 勾选、human gate、无令牌不写盘）在文字与行为上是存在的——这是这个产品的核心信任资产。
- 3 个模式（Quick/Studio/Expert）的概念方向对：**问题是它们只是「隐藏按钮」而不是「换一种叙事」**。

## 2. 评判依据：请哪些「顶尖设计师规则」来做标尺

（这是可核对的公开来源，不是引用口号；评审按条目对勾。）

- **Jakob Nielsen 的 10 条可用性启发式** — 系统状态可见；贴合真实世界；用户控制与自由；一致性；错误预防；识别而非记忆；灵活高效；美学与极简；帮助用户识别/恢复错误；帮助文档。 https://www.nngroup.com/articles/ten-usability-heuristics/
- **Don Norman**《The Design of Everyday Things》：可发现性、示能（signifier）、反馈、映射、约束。设计要让「能做/不能做」无需说明书就读得出来。
- **Apple Human Interface Guidelines — Design principles**：Simplicity（清晰直接，去掉不必要内容，每件东西各得其所）、Clarity（清晰传达功能，用层次/顺序/间距/对比引导）。 https://developer.apple.com/design/human-interface-guidelines/design-principles
- **Microsoft Windows design guidelines**：层次、导航、输入、可访问性、材料/层次结构；系统一致性。 https://learn.microsoft.com/en-us/windows/apps/design/guidelines-overview
- **Progressive Disclosure（渐进披露）** — 同一时间只展示当前必要的信息，深层内容按需展开。 https://www.nngroup.com/articles/progressive-disclosure/
- **Laws of UX**：Hick's Law（选择越多越慢）、Miller's Law（人一次处理约 7±2 组信息）、Jakob's Law（用户带着其他产品的预期）、Tesler's Law（复杂度守恒，要把它放到该承担的一侧）。 https://lawsofux.com/hicks-law/
- **Steve Krug**《Don't Make Me Think》：每个页面要能一眼回答「我在哪、我能做什么、下一步在哪」。
- 硅谷成熟消费级/专业产品共同的规则（我们作为验收语用）：**默认即成功（defaults）、一个页面一个主 CTA、空状态当产品来设计、错误文案说下一步、可撤销优于确认框、搜索/命令优先、一次只说一件事**。

## 3. 启发式评估打分（按当前仓库真实状态）

| 启发式 | 现状 | 等级 | 直接证据 |
|---|---|---|---|
| H1 状态可见 | 加载/忙碌/结果混在状态文本；Quick ModeText 永远「准备中」 | S1 | 截图 03；ModeText |
| H2 贴合真实世界 | H1/按钮/列表大量 `V6-xx`、`digest`、`schema`、`po_` | S1 | 178/688/211/140 计数 |
| H3 用户控制与自由 | 可回滚/确认存在，但取消、离开、重做入口散，Undo 只在证据栈 | S2 | 多页 |
| H4 一致性 | 中英混排；按钮名有的是任务动词有的是协议名；同功能不同命名 | S1 | 三张截图 |
| H5 错误预防 | 好：confirm/gate；差：任意列表没有保底操作，错误先是代码 | S2 | ErrorText 常以 code 开头 |
| H6 识别而非记忆 | 77 按钮全靠记位置；没有搜索/最近/收藏（Commands 存在但非首屏主动线） | S1 | MainWindow 77 |
| H7 灵活高效 | 有 KeyboardAccelerator、Command Palette；但高级工具没有角色化捷径 | S2 | MainWindow |
| H8 美学极简 | 一屏多栏 + 空框 + 大段说明；标签密度过高 | S1 | 截图 01 |
| H9 错误恢复 | Err 输出 code+fix 风格；但用户读不到「我现在做什么能恢复」 | S2 | 多页 ErrorText |
| H10 帮助 | 有长说明，但很多是工程说明；没有 contextual help/onboarding | S2 | 图片 01 顶部说明 |
| Progressive disclosure | Quick 只是 collapse 55 个；页面内部没有 Basic→Advanced 层 | S1 | ApplyMode |
| Hick's law | Expert 77 选项；页面 685 按钮 | S1 | 计数 |
| 空状态 | 无插图/无下一步/只有「未选中节点」；很多空 TextBox 像坏掉 | S1 | 截图 01 |
| 可访问性 / i18n | 控件名普遍在；页面 x:Uid=0；resw 2 键；无英文页面 | S2 | 计数 |

**S1 是不应带进上线的阻止项。** S2 是首个正式版前必须排期的改进。

## 4. 重新设计：产品的 North Star

**「一条生产单的一生，一屏说清下一步；证据链永远在场，但不挡路。」**

设计对象不是 82 个页面，而是 4 个用户任务：

1. **我想做一次新交付**：从模板或空白开始 → 填输入 → 跑 → 得到产物 → 交付。
2. **我想处理一个卡住的单**：现在缺什么、谁能补、补了会怎样。
3. **我想证明结果可信**：看证据、digest、谁确认的、能不能回滚。
4. **我想找东西/重来**：搜索、最近、历史、恢复。

### 4.1 信息架构：77 → 8 个一级入口，其余主动作内嵌

建议顶层（sidebar 只有标签 + 图标 + 计数）：

```
主页 Home                （继续上次 / 待我处理 / 新建生产单）
生产单 Orders            ⊃ 列表 → 生产单详情（五段：输入→做法→运行→产物→交付）
资料 Library             ⊃ 文档、样例、Recipe、Pack
工作台 Workbench         ⊃ Combo / IADE / 组合装配等组合工具
交付 Deliveries          （可导出包、回执、核验）
资产 Assets              （模型、数据集、投影）

（底部）设置 · 帮助 · ⌘K 命令搜索
```

**其余 60+ 个 V6 工具**：收进「专家工作台」二级导航（不在 sidebar 平铺），从上下文进入：例如在 OrderDetail 的「运行」段看到「看装配视图」链接；设置里可开关「显示专家工具」。
保留 `Commands` 的 ⌘K：全屏搜索，把 77 个按钮背后的页面按「动作/对象/最近」搜得到。

### 4.2 一次页面的骨架（所有页面共用）

```
┌ 页面标题（用户语言）                           [主操作 1 个] ┐
│ 一句话：这个页面做什么 · 对象状态徽标                     │
├ 主区：当前任务的东西（表单/列表/步骤）                    │
│     空状态：「还没有…」+ 解释 + 一个 CTA                  │
├（可折叠）证据与高级：digest / V6-xx / raw JSON / 复制地址   │
└ 状态栏：已保存/运行中/出错 → 人话 + 下一步  ⌘Z 撤销         ┘
```

**硬规则**：H1 不含 `V6-`/`nf-`/`digest`；内部编号只允许出现在可展开的「证据/高级」区；每屏只有 1 个主 CTA（主色实心，其余 Secondary/Ghost）。

### 4.3 列表页（Orders）重设计示例

```
生产单  [ 新建生产单 ▼ ]                   ⌘K 搜索， 全部状态 ▼ ， 更新时间 ▼
┌ 🔍 搜索标题 / 对象地址...                       我的任务 ▣ 全部 ▢ ┐
│ 状态徽标  标题                    进度        更新           主操作  │
│ ● 需要输入  UI 解释单             3/5 · 需输入 2h 前      继续 →    │
│ ● 草稿      X 标准说明书          1/5            昨天        打开      │
│ ✔ 已交付    2026-12 交付包         5/5            12-20      查看证据  │
└ 共 105 条                                                      ⟨1 2…⟩ ┘
```

- 状态用词：需要输入/草稿/运行中/阻断/已交付；点徽标可筛。
- 主标题 = 用户填的标题；`po_...` 放行 hover/详情 meta，可复制。
- `下一步 inspect_runs` → 人话「下一步：检查运行」；`digest` → 「证据」折叠区。
- 搜索框和筛选必须是列表的一部分，不是隐藏的专家工具。

### 4.4 五段链（OrderDetail）重设计

用 **Stepper/Tabs** 替代「一条巨页 + 十几个空 TextBox」：

```
输入 ━ 做法 ━ 运行 ━ 产物 ━ 交付      （每段：状态圆点 + 一句 summary）
当前段内容（表单 / 结果） + 段内唯一主 CTA「继续」
右侧 / 底部可展开：证据（digest、来源、rule）
```

- 五段状态一眼可见：完成、缺什么、需要谁确认、失败可重试。
- 「可满足性预检」「从目标倒推」「干跑」这些强能力放在当前步骤的「先看看」次级入口，不是永远摊开的表单。
- 专业证据链（`view_digest`、`node_digest`、`schema`、JSON）放「证据」抽屉，一键「复制地址」。

### 4.5 首屏 Home

- 一句「你要做什么？」三个大按钮：**新建生产单** / **继续上次** / **导入已有资料**。
- 待我处理（阻断、等确认）的 top 3 + 「还有 N 条」。
- 最近使用的对象（按标题，不按 id）。
- 首次运行：3 步 tour（用真实最小样例，一次只讲一个概念：单 → 五段 → 证据）。

### 4.6 视觉系统（设计 token 与组件）

- **字阶**：28/20/16/14/12；正文 14、可读 > 85 字符用 13；title 和 body 的对比来自 size/weight 不是全加粗。
- **间距**：4/8/12/16/24/32；所有页面用同一个 PageHeader / SectionHeading / Card 组件。
- **颜色**：状态色语义化（Info/Success/Warning/Danger），不要硬编码 Gray/Orange（已有一部分 ThemeResource 改造）。
- **组件包**：Button（primary/secondary/ghost/danger）、StateBadge（5 态）、EmptyState（icon + headline + explain + CTA）、InlineError（一句话 + 怎么办 + 重试）、Toast、ConfirmDialog（写操作前）、DataTable、Tabs/Stepper、KeyValue（证据展示）、CopyableId。
- **可访问**：所有需键盘可达；focus ring 可见；对比度 4.5:1；Zoom 200% 不破；读屏名称用用户语言不是 V6 编号。
- **i18n**：x:Uid + .resw 真资源化已开第一扇门（1 个 ModeBox）；下一步把所有主界面字符串迁进去，英文/中文各一份；禁止代码里直接 new 文本（UI 文案集中管理）。

## 5. 必须做的 P0（上线阻断，按影响/成本排）

| # | 事项 | 为什么 | 预估 |
|---|---|---|---|
| P0-1 | 清理「用户可见的内部术语」：H1、按钮、空状态中的 V6-xx/nf-*/digest/schema/next-action-id；保留在可折叠证据区 | H2 + H8，直接决定产品是否被当作成品 | 2–3d |
| P0-2 | 重建顶层导航：8 个一级入口；V6 工具移到「专家工作台」；增加 ⌘K 全局搜索与「最近」 | Hick's / H6；77 个按钮不可学 | 3–5d |
| P0-3 | Orders 列表重设计：标题列、状态徽标、进度、搜索/筛选/排序、空状态 | 当前最重要的页面是一堵 JSON 墙 | 2–3d |
| P0-4 | 修 Quick ModeText 陈旧（正确 set loading 状态为三态 idle/loading/ready）| H1 系统状态 | 0.5d |
| P0-5 | 空状态/错误/加载统一组件和文案 | 现在块状空白白像坏了 | 2d |
| P0-6 | 每页一个主 CTA + H1 用用户语言；五段链 Stepper | 让用户知道下一步 | 3–4d |

## 6. P1（首个正式版前）

- 首页 Home + 首次运行 3 步 onboarding + 样例数据。
- 保存/撤销/重做 的可见性与快捷键（⌘Z 与「我的动作」打通）。
- 无障碍：全 Tab 顺序、焦点 trap、屏幕阅读器标题层级（H1→H2 真实），对比度审计。
- 全面 i18n：页面 x:Uid（当前 0）、所有按钮和错误串进 .resw；无硬编码中文。
- 自适应布局：1366×768 可用；导航在窄窗折叠为抽屉；两张主栏可收。
- 设计单元测试：禁止 UI 文案 `V6-\d+` 出现在 TitleTextBlockStyle；每个 Page 有 PageHeader；空状态有 CTA。

## 7. P2（打磨）

- 主题/密度切换、字体缩放；动画与过渡（reduced-motion）。
- Inline help、tour 重看、changelog。
- 空态插图/图示的轻量插画系统。
- 可分享的截图模式（隐藏证据/内部 id）。

## 8. 哪些旧行为是资产，重设计必须保留

- human gate/Confirmation 对话框的存在与清晰：写操作需要理由、可撤销。
- 「证据/Why」能力：现在的问题是被放到首屏而不是能不能看。
- 键盘可达与 AutomationProperties.Name（不要为了美观丢掉）。
- 离线优先、无网络依赖的产品承诺。

## 9. 验证计划（设计好不好，不能靠「我觉得」）

1. **可用性测试**：5 个目标用户（新用户 3 / 专家 2），任务：新建并交付一单 / 找到上次的单 / 看懂证据 / 撤销一次 / 处理一个阻断。记：完成率、时间、错误、SUS。
2. **指标**：首次完成时间；任务成功率 ≥ 80%；SUS ≥ 80（可接受）→ 目标 85；「下一步在哪」帮助调用次数下降。
3. **方法**：moderated think-aloud，回放录屏；对照当前三张截图做 before/after。
4. **退出标准**：P0 全部关闭、SUS 提升 ≥ 15 分、无 S1 级启发式问题、键盘/屏幕阅读器 smoke 通过（UiSmoke 不崩只是最低线）。

## 10. 附：这份评审的局限

- 未做真人测试（§9 给出计划）。
- 截图来自本机数据根（105 个 smoke 测试生产单）：列表拥挤部分是测试数据造成；但**列表没有搜索/筛选/分组/列头**是产品缺陷，不是数据问题。
- 未做高对比/屏幕阅读器的完整审计。

