type: fix
surface: app/series
note: failed 状态下不带新错误时保留上一次的 error——避免手动推进状态把失败原因抹掉；queued/done 等其它状态仍清错
