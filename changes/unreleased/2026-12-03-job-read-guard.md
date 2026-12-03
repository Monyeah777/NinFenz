type: fix
surface: app/series
note: JobStore 读侧也校验状态——坏状态文件在 list() 阶段被跳过，不再以未知任务形态漏到 UI
