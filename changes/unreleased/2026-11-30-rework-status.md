type: fix
note: 已导出/已复核的项目改稿后重新装配会报「无法从 reviewed 前进到 validated」：状态机只允许前进，重做变死路。改为目标状态早于当前时允许回退（回退同样写 history，交 project-validate 把关），且每次装配都用新 markdown 刷新 refs.assembly（此前只在缺失时写，重装配后摘要一直是旧的）。新增单测覆盖 导出→回装→再校验 全链；模拟器实测 Exported → 装配 → Validated 无报错
surface: app/android
