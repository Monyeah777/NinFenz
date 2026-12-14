# ADR-APP-015：功能注册表单真源（38 模块 / 114 格）

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-015 |
| 状态 | accepted |
| 日期 | 2026-12-07 |
| 范围 | NF APP 三端功能与验收 |
| 上位 | `STRATEGY.md` → `app/docs/CONTRACT.md` |

## 背景

同一 38 模块存在 v4 `extensions.json`、`V4_EXTENSIONS.md`、`V4_ACCEPTANCE.json`、`V2_COMPLIANCE.md` 四份复制；另有 92 节点 UI 地图与 60 格 v5 元能力，数字/状态互相冲突。文档计数 65 错误码/9 命令/1540 字符串/77 schema 均已过时。

## 决策

1. 功能真源 = `app/fixtures/v4/extensions.json`；生成物 = `app/fixtures/app/features.json`，由 `app/scripts/app_features.py` 生成。
2. `features.json` 锁 38 模块 × MVP/V1/V2；每格保留 status/text/accept/probes/tests/missing/author；新增 `platforms/routes/ops/mapping_status` 供三端矩阵填实。
3. `app/docs/APP_FEATURES.md`、`app/docs/PARITY.md` 与验收表从注册表生成；手改生成物视为漂移。
4. `app/tests/test_app_features.py` 校验：38/114、真源一致、done 有探针、code 有测试、author 有理由、bounded 有缺口、无 todo/failed。
5. `FEATURE_CAPABILITY_MAP.md` 降级为“0.2.0 UI 可达面 + 硬技术覆盖基线”，不再作为功能进度真源；`V2_COMPLIANCE` 的 114 表改为指向 v4。

## 后果

- 正面：一个入口判断“有没有/到哪一步/证据在哪”；文档计数可生成；冲突不再靠人记。
- 代价：新增/改功能必须先改注册表；`platforms/routes/ops` 在 P1 前是 unknown/unmapped，不能当已实现。
- 复审：v4 真源升级、38 模块增删、三端矩阵填实后。

## 证据落点

`app/scripts/app_features.py`、`app/fixtures/app/features.json`、`app/tests/test_app_features.py`、`app/fixtures/v4/extensions.json`。
