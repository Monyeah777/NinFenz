type: feat
note: 能力面：核心 PDF/HTML/EPUB、Reader 系统打印（UIA 实跑）、默认 nf-ocr（Windows.Media.Ocr）、L1 门、ADE 9 类嵌套与 annotation apply/rollback、资产入槽。
note: 发布：Windows dist 82 文件/77.1 MB 重发并 smoke；Android .so 用 NDK r26d 重编（16KB 对齐）；release manifest 按当前产物重生成，release_gate --allow-unsigned exit 0。
note: 桌面基线：117 个红文件收至 3 个（rust_engine 3 例、rust_module_wiring 1 例、daemon_parity chunk1）；子代理修文档契约/核心/信任/杂面，补 ruff 拆件导入与门面再导出，修 UTF-8 stdio 与 CI SHA。
note: 守门：goldens/check_reads/权重/断言/资产报告/bench/verify_report/CQ6/sbom/notices 全部按实况重生成；conformance 27/27 + 审计重绑 + 回执重算 + 批准有效；verify --checks-only PASS=102。
surface: app/core + app/windows + app/android + desktop + scripts + .github + docs + protocol + results
