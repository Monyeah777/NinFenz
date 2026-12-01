type: fix
note: 修 app 门禁 QA1 长期红灯：回滚失败与「备份清单/schema 非法」原先共用 NF-PCK-007（登记 exit 1），而回滚契约要求 exit 2。改为回滚路径使用已在册但一直未接线的 NF-PCK-010（回滚失败：备份缺失/摘要不符，exit 2），007 仍留给备份清单/schema 非法；CLI help、命令说明与 3 条契约测试同步；app/gates QA0–QA6 全绿
surface: app/cli
