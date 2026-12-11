type: fix
note: 导出清单 source.plan_digest/spec_digest 不再写成空哈希：核心 export 在请求带 plan/spec 对象时自己算规范摘要（resolve_digest 新增对象回退），App 单文件导出传 plan 对象 + 项目 spec 摘要、批量导出传 plan+spec 对象；新增 Rust 用例断言两份摘要等于 canonical digest
surface: app/core app/android
