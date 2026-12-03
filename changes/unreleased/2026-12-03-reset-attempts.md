type: fix
surface: app/series
note: 重置为排队时把 attempts 归零（此前只改 state/progress/error，重启后的重试计数会带着旧值继续累加）
