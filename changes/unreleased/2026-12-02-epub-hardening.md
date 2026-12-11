type: fix
note: EPUB 解析层硬化：禁外部实体（general/parameter）、禁外部 DTD 加载、开 SECURE_PROCESSING、关实体展开，并给单个 XML 条目加 8MB 上限（先读入受限字节再解析，防超大 opf 撑爆内存）。**没有**禁 DOCTYPE——试过，自家导出的 XHTML 带 `<!DOCTYPE html>`，禁了会把合法产物判死（被 `EpubValidatorTest.acceptsExporterOutput` 当场抓住）。用例口径相应改成 DoS 判据：带十亿笑声实体的 opf 必须在 2 秒内返回（而非"必须拒绝"）。Android JVM 789 用例 failures=0
surface: app/android
