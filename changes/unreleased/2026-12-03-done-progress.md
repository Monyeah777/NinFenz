type: fix
surface: app/series
note: 任务置为 done 时进度强制 100——此前调用方传 40 也会写 40，进度条会显示「已完成但只有 40%」
