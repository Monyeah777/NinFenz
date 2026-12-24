# NF 本体 · ON-08 vertical slice 独立验收

日期：2026-12-24 纽约? no 2026-12-25 +08  · HEAD `8a4e7ea91f4cba76c651747b24c48d1be00758f1`
范围：ON-06/07 的 G-06 freshness 只读链 + 三消费者同 state/同 evidence。

## 结论（限定范围）
**PASS（slice-local）**：在同一隔离 store 重新走 cold→run→adjudicate→三面 compare，三个消费者 view_digest 相同；acceptance 12/12。

## 独立复跑
- `python -m pytest app/tests/test_windows_on06_slice.py -q` → **16 passed**
- `python scripts/on06_slice.py acceptance --root D:/NinFenz --workdir <新临时目录> --json` → exit 0，**12/12 cases PASS**
- 新建 fresh store，独立执行 init→capture→cold state/audit/ui-probe→compare (expect UNKNOWN/incomplete) →run→adjudicate→state/audit/ui→compare (expect FAIL/blocked)。两步 compare 都 exit 0、ok=true。

## 结果
- S0（独立 capture 本次）：`sha256:cfe287f8db733ddb27699c261da8730c57a3dd8caf7aee58e5041b43bfe6ed75`
- 冷启动：state=UNKNOWN，eligibility_now=incomplete，三消费者 view_digest 同 `sha256:bb1c6e22e52a28131f5214037761ab300ef99ba83099691a184e6548119c656f`
- 当前快照合法裁决后：state=FAIL，eligibility_now=blocked，三消费者 view_digest 同 `sha256:060a85db6c731ca0687c138e26956e82a640a068578afaa3ef1f492856d1bee0`
- consumers = ["cli","audit","ui"]；compare problems 为空；原始 run exit=1、ok=false。

## 限制/偏差
- `ui-probe` 是共享 Core read-only view model，不是 WinUI 真窗/UIA；报告明示 is_real_window=false。
- authority 是 slice-local 夹具；无外部 witness、无跨进程锁、无 TTL/撤回、无 MCP。
- 未覆盖产品级 release 权限/globalschema；不能当作全仓 canonical 已启用。
- 证据文件均在 `ON08_ACCEPTANCE/`；操作在 `.nf-logs/on08-acceptance2` 的隔离 store 中，不改生产 GATES/SELF_AUDIT 或真实 Release。

## 判定依据
ON-06 §5.3 acceptance matrix; ON-04 ledger schema; ON-05 identity. 本报告只裁决这个 slice 的可观察结果，不等于 NF 全局 quality 或 production release。
