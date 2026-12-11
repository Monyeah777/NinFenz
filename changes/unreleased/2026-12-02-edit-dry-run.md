type: feat
note: `nf edit replay --dry-run`：只验不写——确认这条日志还能重放（给出会改哪些块与结果摘要），不修改工作区文档。用途是把「编辑归属链是否仍成立」放进 CI/评审，而不是靠人肉跑完再看 diff。补 1 条用例（断言文档字节未变）
surface: app/cli
