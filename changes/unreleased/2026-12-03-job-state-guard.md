type: fix
surface: app/series
note: JobStore.update 加状态机护栏——未知 state 直接返回 null 不落盘，避免拼错状态把任务写成不可见
