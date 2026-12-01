type: feat
note: 影响闭包补 `--command`：把受影响 check 渲染成 `bash verify.sh --only-check N,N`（同一 affected 判定，不另算一套），并在 stderr 说明该开关需作者批准——verify.sh 被 conformance/审计(AUD-0005/AUD-0008)/批准记录三重锁，agent 改不了。附 1 条渲染一致性用例。实测过的 --only-check 补丁（fail-closed 空集/越界拒绝、子集不写缓存、横幅非门禁结论）记在 NF-Plan/E1-only-check-PATCH.md，等作者签
surface: scripts
