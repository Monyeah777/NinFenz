type: fix
note: 分享 Inbox 两处硬化：①外部条目落盘加**单件上限**（默认 64MB，超限即停、删半份文件、不把该条当成功）——分享入口是 exported 组件，不设上限等于允许任意 App 用一次分享把内部存储写满（本地 DoS）；②入队 id 从「毫秒时间戳」改成「时间戳+序号」，避免同毫秒多次入队共用同一附件目录（与此前 CcosQueueStore 撞 id 同类）。限流复制抽成 `copyWithLimit` 以便 JVM 直测；补 3 条用例（超限/恰好等于上限/同毫秒不撞 id）。Android JVM 780 用例 failures=0
surface: app/android
