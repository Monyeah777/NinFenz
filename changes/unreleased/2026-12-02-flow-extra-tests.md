type: test
note: 再补 3 条状态级判据：①召回收成——候选进 moduleRecall、recallError 清空，且请求里的需求文本确实带了章节/槽位（不是只有标题）；②立锁无清单——ensurePackLock 返回 false、packLock 为 null、必须给出 packLockNote 原因；③导出失败——核心错误原样交给调用方、不报 done，并断言导出请求带 plan 对象与 spec 摘要（核心据此算 plan_digest）。Android JVM 764 用例 failures=0
surface: app/android
