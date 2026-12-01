type: test
note: 能力闸的**接线**判据：把 `Core.bridge` 做成可注入（`installForTest`，生产仍固定原生桥），新增 3 条 `safeCall` 级用例——写 op 被拒时目标 op 一次都没到桥、授权足时按 cap-check→op 顺序放行、只读 op 完全跳过授权。此前只测了闸本身，没人验证它真的挂在 safeCall 上（摘掉也会全绿）
surface: app/android
