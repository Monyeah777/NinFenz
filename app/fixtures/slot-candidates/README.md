# V7-17 slot-candidates fixtures

- `root/slot-tasks/st_07f7576141ef3402.json`: 真实 V6-45 slot task 绑定（从 app/fixtures/slot-tasks 复制）。
- `root/assets/brief-a.md`, `root/assets/brief-b.md`: asset 来源真实文件；source.digest = 文件 bytes sha256。
- `root/inputs/source-notes.json`: input 来源真实文件；source.digest = 文件 bytes sha256。
- `draft.json`: 3 个初始候选（asset/input/ai_task），create 用；ai_task source.ref 指向真实 slot task id，digest 为声明摘要。
- `add-candidates.json`: 2 个追加候选（manual + 第二个 asset），add-candidates 用。

`root/` 初始不含 slot-candidate-sets/；create 只新增该目录下文件，不改 assets/inputs/slot-tasks。
