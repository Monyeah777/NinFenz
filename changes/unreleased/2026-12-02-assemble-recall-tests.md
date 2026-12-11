type: test
note: 再补 2 条状态级判据：①装配成功路径——必须先 pack-resolve 立锁再 assemble，markdown 写回状态；②召回失败——不假装有候选（moduleRecall 为 null）且把原因挂 recallError。Android JVM 761 用例 failures=0
surface: app/android
