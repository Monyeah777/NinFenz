type: fix
note: Windows 原生清偿技术债：导入 picker 对齐 import 白名单、导出自动建目录并修正产物校验命名、CCOS 导入回填任务路径、Board Retry/Replay 先 Ensure 且改异步、Outline/Validation 改读写装配结果、Delivery manifest 记录 delivered/missing、数据根收敛到 HomePaths、ABI 版本 fail-fast、四页接入导航与命令面板。
note: 多窗口与错误面：WindowInterop 按所属窗口取 HWND（替换 24 处），主题逐窗应用，关窗移除列表；Changed 退订；未处理异常改可见对话框；Share/Portable/Pack/Workbench-attach 的 IO 热点补局部 try/catch。
note: 状态与发布：工作台 NavigationCacheMode=Required + WorkbenchSessionStore（跨进程恢复选中文档/回滚栈/检查点）；publish.ps1 改 PS5.1 可执行（ASCII 注释、-restore），重发并通过 minimal 启动 + release_gate（unsigned）。
note: 治理链：nf_tools 收全别名（167 op）、Windows op 漂移 pytest、capabilities 补 24 写 op、CLI.md 补 iade-search field/sort 与 agent-plan-execute grant 并级联重生成 nf-tools/app-ops/agent-tools/Android 注册表、sample-pack(-v2) 漂移修复。
note: 文档与测试：core README/IADE_LEDGER/RELEASE_CHECKLIST/IadeSmoke README 对齐现状；App.Core.Tests 与 Smoke 程序集分离；UiSmoke 重写为 52 项真判据；冒烟路径可覆盖且优先当前 x64 构建。
