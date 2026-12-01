type: feat
note: App 写入口挂能力闸（D3 接线）：`safeCall` 成为唯一闸口——注册表里没有的 op（只读）直接放行，写 op 先调核心 `cap-check`，拒绝时不调用目标 op 并原样返回 NF-AUTH-001；注册表拿不到即 fail-closed（NF-E-005）。注册表来自核心 `capability-list`（不复制 op→能力表，避免漂移）；会话授权落 `session-grant.json`（`SessionGrantStore`），首次写入 App 最小默认集 run/export/import/pack/edit/ccos——刻意不给 trust（App 无该入口，给了等于给将来的 bug 留暗门）；授权文件损坏按空授权拒绝，不"修复"成通配。新增 5 条注入式用例（只读放行、写 op 询问、拒绝不触达目标、注册表缺席 fail-closed、默认授权不含 trust）。Android JVM 736 用例 failures=0
surface: app/android
