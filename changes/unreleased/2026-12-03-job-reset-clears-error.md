type: test
surface: app/series
note: 补证「重置为排队会清掉上次错误」——JobStore.update 带 error=null 时本就 remove(error)，新增 JobStoreTest 断言 state/progress/error 三处状态
