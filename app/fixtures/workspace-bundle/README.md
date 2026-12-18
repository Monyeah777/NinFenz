# V6-59 工作区可携带包夹具

- `app/fixtures/schema/valid/nf-workspace-bundle*/valid.json`：6 个新 schema 的正样例（manifest 的 manifest_digest/bundle_id 可复算）。
- `app/fixtures/schema/invalid/nf-workspace-bundle*/*.json`：每个 schema ≥2 个反样例（EXPECTED.json 登记 NF-WSB 期望码）。
- 真实项目 root 在 `app/tests/test_v6_59_e2e.py` 的 `_build_root` 里用既有 `nf order new/release/run` + `nf rebuild verify` 现建：生产单、做法 recipe（含 spec/graph）、文件+文本输入、run 目录（含 lock/input-lock/rebuild-source/result）、锁 store、绑定 rebuild 报告与无关项目 sentinel；不把真实 root 静态入库。
- 坏 zip（改 payload/manifest、删 payload、清单外文件、各路径穿越/symlink/重名/嵌套/坏 zip）在测试中由真实导出 zip 现改。
