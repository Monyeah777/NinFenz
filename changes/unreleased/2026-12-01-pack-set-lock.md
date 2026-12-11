type: feat
note: D2 版本锁：新增 `nf-pack-set-lock/1` schema 与两个 op——`pack-resolve`（从根 Pack 递归解析 requires 区间、取区间内最高版本；依赖缺失/无解 → NF-PCK-005，同 id+version 双树 → NF-PCK-004；结果按 id 升序、set_digest 只取 [{id,version,tree}]，顺序无关）与 `pack-lock-verify`（逐条比对锁与现场 Pack，缺件/树不符/set_digest 与内容不一致 → NF-PCK-008，fail-closed）。Rust 新增 8 条用例（含「可用列表顺序不影响 set_digest」与「改 tree 不动摘要被抓」）；正反夹具 4 份，schema 计数 56→57，nf-tools 重生成（op 105、none 62）
surface: app/core
