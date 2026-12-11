type: fix
note: 修站点英文页断链（22 → 0）：`site/en/index.html` 里 `llms.txt`/`llms-full.txt`/`nf.txt`/`agent.txt`/`facts.json` 用裸文件名，实际文件在站点根（英文访客点 agent 入口会 404）；`site/en/use/index.html` 的 `../facts.json` 解析到不存在的 `site/en/facts.json`（应为 `../../`）。新增 1 条判据：解析全部 10 个页面的相对与站内绝对链接，任一不可达即红（外链不联网验证）。过程教训：第一版用「把目标当站点根文件再 relpath」的通用规则批量改，把 `../#official` 也改坏了——已还原后只做精确替换，并用同一解析器复验
surface: site
