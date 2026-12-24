# SUBAGENT-T02-REPORT — 蓝图 D2「E2E journey 3 条」

- Timeline: `tree=tree-8e24d54d8f5d9ac3` · `task=t-02`
- 日期: 2026-12-24
- 范围: 只新增 `app/tests/test_windows_e2e_journeys.py`；未改现有测试 / thresholds / `app/windows/src` / `app/core`；未 commit。

## 做了什么

新增 `app/tests/test_windows_e2e_journeys.py`（仅本文件内含 helper），使用 `conftest.run_cli` / `conftest.run_core_raw` 走真实 CLI + `nf-app-core.exe`，不 mock core：

1. **`test_journey1_new_order_to_delivery_receipt`**（新单 → 交付表 → 输入 → 做法 → 运行 → 产物 → 交付打包/回执）
   - `order new --form longform` → `form show`（单上归档 `form_digest` 与注册表一致）→ `form check --delivery`（必需单元/顺序/格式 passed）。
   - `input-lock build` 复算真实输入文件 digest；`recipe card` 由真实 recipe/spec/graph 派生（例证已验证 → `ready`/`runnable`，recipe_ref digest 与单一致）。
   - `order release` 后注入失败点：改坏输入文件 → `order run` 在创建 run 前 `NF-FPR-007` 失败，整棵 root 逐字节零写、无 `runs/`；恢复输入后真跑 `order run --spec --inputs`。
   - 断言真实产物 `run_dir/result.md`（含渲染后的输入正文）、`result.meta.json`/`provenance.json`/`run.json`/`input-lock.json` 与单上 `runs[]` 引用；`run.json` 状态 completed。
   - `bundle export`（BagIt + RO-Crate 复现包）→ `bundle verify` `verdict=pass`、`missing=[]`；`delivery-receipt deliver --dir bundle --confirm --by human:alice` 生成 `nf-delivery-receipt/1`，逐文件复算 sha256/bytes，独立 `verify` 通过、`status=up_to_date`。

2. **`test_journey2_goal_candidates_block_fix_recheck`**（从目标倒推 → 候选 → 建单 → 阻断提示 → 修 → 再预检）
   - `order from-goal`（真实 fixture spec + 样张 + `--candidates`）只读不建单；断言 requirements 有 evidence、inputs_needed 两槽、候选路径 id/digest/fit/why/missing 且初始未选。
   - 未确认提案 `order from-proposal` 被 `NF-GOAL-005` 拒绝零写；`proposal-edit --confirm-all --select-path 0` → `from-proposal --form longform` 建 draft（recipe 来自所选候选，state=draft/runs=[]/无 release_digest）。
   - 补真实 inputs digest → `order edit` → `order release`。
   - `order can-build --plan --inventory` 首次 **cannot_build**（exit 0），阻断 `kind=delivery_form` / `reason_code=delivery_form_missing` / `fix_options` 非空；两次预检前后 root 逐字节零写。
   - 写交付单元清单后重跑 `can-build --delivery` → **can_build**、witness 非空、`delivery_form.passed=true`、blockers=[]、requirements 全 met、`can_build_digest` 变化且 64 hex。

3. **`test_journey3_legacy_iade_import_signed_receipt_mismatch_rollback`**（导入旧 IADE → 签名 receipt → 校验/失配提示 → 回滚）
   - IADE 操作没有 CLI 子命令，本用例用 `run_core_raw(core, op, req)` 直调真实 core op。
   - 基线：`iade-import-text` 建当前文档 → `iade-backup` 得到回滚点 archive/tree；`iade-import-folder` 导入旧 IADE 文件夹两个文档（imported=2）→ `iade-list`/`iade-open` 可读旧正文。
   - `iade-receipt-create`（subject=旧导入内容目录摘要）生成本机 Ed25519 `nf-iade-receipt/1`：断言 payload_digest、signature、public_key、key_fingerprint 与回执落盘；`iade-receipt-verify` 通过（含 pin 本机指纹）。
   - 失配：钉错 `key_fingerprint` / 改 `actor` 的回执 → `NF-IADE-007`（exit 3，分别提示 key_fingerprint / payload_digest）；验签与失配过程零写（home 树快照一致）。
   - 回滚：`iade-restore` 缺 confirm → `NF-IADE-001`（非零退出）零写；`confirm=true` → 精确回到导入前基线（home 树逐字节一致、旧文档消失、新增 keys/receipts 目录移除）。回滚后原回执凭内嵌 public_key 仍 `verified=true`（SR-05）。

## 验证命令与结果

```
cd D:\NinFenz
python -X utf8 -m pytest app/tests/test_windows_e2e_journeys.py -q
# 3 passed in 41.87s

python -X utf8 -m pytest app/tests/test_order_from_goal_acceptance.py app/tests/test_order_can_build.py -q
# 8 passed in 54.45s
```

工作区改动：仅新增 `app/tests/test_windows_e2e_journeys.py`（git status 显示 `?? app/tests/test_windows_e2e_journeys.py`），本报告为第二项新增文件；未 commit。

## 遗留 / 障碍 / 观察

- 无阻塞项；三条 journey 的新测试均真实通过，且既有 2 个相关回归文件 8 passed。
- 尝试整跑 `app/tests/test_v7_08_e2e.py`（delivery-receipt 全量 14 道）在单次 600s 工具预算内未收齐结果（非本任务要求的 1-2 个回归文件；journey1 已对其 deliver/verify/status 做真实断言）。
- 非阻塞观察（未改代码）：`order run --from-can-build <digest>` 复算预检时 `order run` 没有 `--delivery` 入口；若 digest 来自带 `--delivery` 的 `order can-build`，复算会因缺交付证据不同而报 `NF-CAN-004`。journey2 的验收终点是「再预检通过」，未在用例中串联该 run，本项留给后续任务评估。

## 设计偏差

- 无设计偏差；未修改既有 fixture。`recipe_card/spec.json` 夹具在测试副本中补了 `references: []`（`assemble` 校验要求显式 references，原件不动）。
- 复用 `app/fixtures/recipe_card/spec.json` + `graph.json` 与既有 CLI/op 语义；journey2 按蓝图停在 can-build 通过，产物/回执由 journey1 覆盖；journey3 的 IADE 操作按仓库现状走 core op（`run_core_raw`）。
