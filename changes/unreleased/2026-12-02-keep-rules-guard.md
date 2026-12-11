type: test
note: keep 规则也要有判据（不只靠"下次构建 release 才发现"）：新增源码级检查，`CoreNativeLib` 的 class/interface 两条 keep、`com.sun.jna.**`、`com.tom_roush.**` 必须仍在 `proguard-rules.pro` 里。背景是 0.3.7 曾因规则写错类名导致接口被改名、方法被裁 → 所有核心 op 报 NF-E-005；这条闸让同类改动在提交时红，而不是发布后才炸。连同 mapping 判据共 3 条
surface: app/tests
