type: refactor
note: 按「内容生产底座」口径改版：README 三语与 site/facts.json 的主叙事由「内容契约层」改为「规范组装生产的底座 + 审计兜底」（STRATEGY §一.1/§一.2，新增 §一.4「不绑定任何外部平台」）；删除 App 的多规格一键建项入口（PlatformStarter / PlatformStartDialog / 库页入口 / 相关字符串与单测），内置产线包的规格改按交付形态命名（长文 / 图文卡片 / 问答，id spec-longform / spec-cards / spec-qa）、删去重复规格并重算 pack manifest，生成器与测试同步收敛；编码卫生门禁新增第 ⑤ 面「外部平台名混入产品面即判红」（第三方资料目录与判据实现文件豁免）；results 与 changes 中的历史记录按同一口径改写并标注命名口径
surface: repo
