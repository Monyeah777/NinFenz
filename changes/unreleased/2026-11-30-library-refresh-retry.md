type: fix
note: 冷启动库页空态（有数据却显示「0 个项目 · 0 个 Pack」，切页才恢复）根因定位：LibraryHomeState 用普通 var 承载 packs/projects/refreshing，remember 之后子组合不重组——refresh 已拿到 1 个项目但库页仍渲染旧值，下拉刷新指示器也卡在屏上。改为 Compose State 后，模拟器 force-stop/重启 3 次均直接显示「1 个项目 · 1 个 Pack」；复现与截图见 results/app/0.4.0_DEVICE.md §6
surface: app/android
