# NinFenz · ドキュメント生成工房（仕様駆動）<sub>Spec-driven documentation workshop</sub>

<!-- nf:locales -->
<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en.md">English</a> · <strong><a href="README.ja.md">日本语</a></strong>
</p>

<p align="left">
  <a href="https://github.com/Monyeah777/NinFenz/actions/workflows/ci-verify.yml"><img src="https://github.com/Monyeah777/NinFenz/actions/workflows/ci-verify.yml/badge.svg" alt="ci-verify ゲート" height="20"></a>
  <a href="https://glama.ai/mcp/servers/Monyeah777/NinFenz/score"><img src="https://glama.ai/mcp/servers/Monyeah777/NinFenz/badges/score.svg" alt="Glama code quality score AAA" height="20"></a>
  <a href="https://github.com/punkpeye/awesome-mcp-servers"><img src="https://img.shields.io/badge/Awesome_MCP_Servers-listed-2ea44f?logo=github&amp;logoColor=white" alt="Awesome MCP Servers に掲載" height="20"></a>
</p>

> **唯一の公式リポジトリ**：https://github.com/Monyeah777/NinFenz ｜ npm `ninfenz` ｜ GitHub Packages `@monyeah777/ninfenz`
> 他アカウントの同名リポジトリは**無断のミラー**であり、本プロジェクトを代表しません（Issue/PR も受け付けません）。

**サイト（公開）**: https://ninfenz.dev · machine entry [llms.txt](https://raw.githubusercontent.com/Monyeah777/NinFenz/main/llms.txt)

**NF ターミナル（TUI）** —— 全画面の人間向け入口（標準ライブラリのみ）。メニューと各アクションは `nf` CLI の実コマンドの制御された呼び出し元です。キー操作は一流ターミナルの慣例に従います（`Tab` でパネル切替、`↑↓` で移動、`/` で絞り込み、`?` でキー一覧）。詳細は [tui/README.md](tui/README.md) を参照。

![NF ターミナル TUI デモ（枠線は閲覧者のフォントに依存しません）](site/assets/demo.gif)

`python tui/nf.py` で全画面 UI が開きます。`--selftest` は安全自己検査、`--demo` は上のフレームをそのまま出力、`--exec "nf doctor"` はスクリプト面です
（TTY なしでも可：`--list-actions --json` がエージェント向けにアクションと終了コードを返します）。コマンドはワーカースレッドで実行されるため、実行中の `Ctrl-C` はそのコマンドだけをキャンセルします。
パス引数はリポジトリ内包判定を通り、書き込みは `yes` の入力が必要で、API キーは環境変数からのみ読み取ってマスク表示します。詳細は `tui/README.md` を参照。

> プロトコルとエンジンは MIT · Android アプリは PolyForm Noncommercial 1.0.0（ソース公開・非商用無償）· 派生・引用の際は出典を明記してください

NF は**コンテンツ生産の基盤層（content production base）**です——長文執筆を個人の職人芸から、積み込み可能・バッチ可能・再利用可能な規範組立へ変えます（素材をスロットへ、モジュールとパイプラインで組立、複数形式で書き出し、ゲートはセーフティネット）。主業は規範組立による生産で、監査と受領証はあくまで保険です。プロトコルと資産はドメイン中立・モデル非依存で、特定の外部プラットフォームに依存しません。

**別名と検索語**：NF · NinFenz · 宁封子 · コンテンツ契約層（content contract layer）· 仕様駆動のコンテンツ工場 · 長文生成プロトコル · 組立型コンテンツ生産 · モジュール／パイプライン／資産 · 品質ゲート · ドメインパック · MCP 接続。

**そうではないもの**：モデルではなく、プロンプトテンプレート集でもなく、特定ベンダーの SDK でもありません——プロトコル本体はドメイン中立・モデル非依存で、MCP は接続可能なプロトコルの一つにすぎません。

`bash verify.sh`（現在の基準値は下部の生成領域「品質証憑」行を参照） · `python scripts/nf.py --version`

## ⚡ AI / エージェントの方へ

- これは何か：仕様駆動のドキュメント工場。モジュール／パイプライン／資産を搭載 → 検証 → 出力。
- 入口チェーン：`docs/agent/AGENT_START.md`（着手）→ `docs/agent/AI_ROUTING.md`（経路選択）→ `docs/meta/DEEP_DIVE.md`（深く理解する）。クラウドからの取得・番号による呼び出し・投稿案内は `docs/agent/ROUTES.md` へ。
- 導入後の一歩：`npx -y ninfenz doctor`（健康診断 17/17）→ `nf serve`（読み取り専用 MCP）。「導入 → 自己検査 → MCP 接続」の完全ガイドはリポジトリ直下に同梱されています。
- 機械証憑：`bash verify.sh`（現在の基準値は下部の生成領域「品質証憑」行。`nf stats --write` が書き込みます）。機械向け入口一覧は `llms.txt`。言語面は `README.en.md` · `README.ja.md`（三面の機読事実と言語切替行は check34 の言語面スキャンが常時検証。登録表 = `protocol/locales.json`）。
- 設計意図を知る：[docs/meta/DEEP_DIVE.md](docs/meta/DEEP_DIVE.md) を参照。

> 最終更新：2026-11-12

## クイックスタート

最初の一歩：[`docs/quickstart.md`](docs/quickstart.md) の 6 ステップを順にコピー＆ペースト。ワンコマンドで自己検査する場合は `bash scripts/quickstart_check.sh`（判定：終了コード 0 · 実時間 ≤ 300 秒 · 文書ステップ数 == スクリプトステップ数）。

作者・開発者向け（5 分）：

1. `bash verify.sh`
2. `python scripts/nf.py shell`（対話ターミナル。シェル退役後の人間向け入口。詳細は `docs/terminal.md`）
3. `python scripts/nf.py demo`
4. `python scripts/nf.py --help`
5. `python scripts/nf.py doctor`（健康診断：17/17 合格）
6. `python scripts/nf.py completion bash`

各ステップの合格条件：`bash verify.sh` の最終行が `PASS=` 基準値かつ `FAIL=0`。`nf doctor` とその他のコマンドは終了コード 0 でそのステップ合格です。Windows では `bash verify.sh` を Git Bash から実行してください。静的面だけの高速検査は `bash verify.sh --checks-only`（テストは実行しません）。

> **セキュリティ境界（`nf verify` は対象リポジトリ自身のゲートスクリプトを実行します）**：エンジンは
> 対象リポジトリの `verify.sh` に埋め込まれた Python を**同一プロセス内**で実行します（CWE-94）。
> そのため**現在実行中のコードを含むインストールルートだけ**を自動信頼します。外部リポジトリは
> 公式 `origin` を偽装していても**既定で拒否**します（終了コード 2 + 修復手順）。明示的に
> `nf verify --trust-repo` を付けた場合のみ実行します（自己責任）。fork/ミラーは
> `NF_TRUST_OWNERS` で owner を明示的に opt-in できます。読み取り専用の検査は
> `bash verify.sh` を使用してください。詳細は [SECURITY.md](SECURITY.md)。

AI による組立：

1. `docs/agent/AGENT_START.md` を読む
2. `docs/agent/agent_组装指令包_v0.2.md` を読む
3. 必要に応じて 01/02/06/07 と `community/` のパッケージを取得
4. 「完全版」を組み立て、`##7` のセルフチェックを通す
5. `nf assemble "<要件>" --build --dest <ディレクトリ>`（組立コマンド：単一ファイルの「完全版」を直接生成）
6. `nf assemble "<要件>" --check <out.md>`

### よくある質問（FAQ）

- **NF とは？** コンテンツ契約層です。「AI が長文を安定して産出する」ことをプロトコル＋品質ゲート＋資産基準として定義し、産出物を搭載可能・検証可能・再現可能にします。
- **NF は MCP サーバーですか？** 必須ではありません。プロトコルと資産はすべてプレーンテキストで、clone または直リンクで搭載できます。`nf serve` が追加で MCP 接続面を提供します。
- **対応モデルは？** モデル非依存です。テキストを読める AI ならどれでもプロトコルに従って組立・搭載できます。特定モデルや特定接続プロトコルに縛られません。
- **ネット接続は必須？** 不要です。リポジトリ自体が markdown 原稿です。`bash verify.sh` はローカルのみで完結し、オフラインで実行できます。
- **産出物の合格判定は？** 判定は内部チェーンのみ：verify ゲート（静的に検証可能）＋五次元の縦深自己評価＋実戦例。外部評価は品質の裏付けとして用いません。
- **引用方法は？** プロトコルとエンジンは MIT（`LICENSE`）、Android アプリ（`app/android/**`）は PolyForm Noncommercial 1.0.0（非商用無償、商用は許諾が必要）です。引用時は出典を明記してください。機読メタデータは `CITATION.cff` にあります。
- **輸出・コンプライアンスは？** 暗号は標準ライブラリと外部 `ssh-keygen` のみ（独自アルゴリズムなし）。輸出管理の読み方は `docs/EXPORT.md` にあります。
- **導入手順は？** ゼロインストール：`npx -y ninfenz --version`（npm パッケージ名 `ninfenz`、有料版なし）。プロトコルを改変する／全ゲートを実行する場合は `git clone` 後に `python scripts/nf.py doctor` → `bash verify.sh`。
- **動作環境は？** Python ≥ 3.11（コアは標準ライブラリのみ、pip 不要）。Node ≥ 18.17 は npm 入口のみ必要。Windows では `bash verify.sh` を Git Bash から実行。
- **MCP 接続は？** `nf serve` が読み取り専用の stdio サーバーを起動します。クライアント側で `mcpServers` を `{ "ninfenz": { "command": "npx", "args": ["-y", "ninfenz", "serve"] } }` と宣言してください。能力面は 12 ツール + 1 プロンプト（`assemble_guide`）。

## 機能と資産

<!-- nf:stats:begin -->
**公式コア**：13 モジュール · 3 パイプライン（P00 / P01 / P90） · コアプロトコル 01–07
**コミュニティ規模**：107 登録パッケージ · 308 資産ファイル · 101 概念グラフ · 100 ドメインパック／1200 細分類 · 標準カタログ 370 件（到達可能 332 ／ 不可達 38 · 機関 194 · 206 依存辺） · 標準バインディング 1200 件
**品質証憑**：verify v2.35 · check1-44/45/46/47/48/49/50/51/52/53/54/55/56/57 · PASS=107（bash verify.sh の単一入口。期待基準は quality_baseline.EXPECTED_*） · 所蔵 3 件

分层：data 148 · eng 38 · form 29 · gov 71 · iface 84 （標準カタログ layer 別）

> 本区は python scripts/nf.py stats --write が生成します（手改禁止）。口径と実算真源は protocol/repo_stats.json。
<!-- nf:stats:end -->

## プロトコルチェーンと文書ナビ

| 層 | 入口 |
|---|---|
| 方向 | `STRATEGY.md` |
| プロトコル | `01_核心协议.md` · `02_联动注册表.md` · `06_Agent执行协议.md` · `07_官方核心出厂与社区预设导航.md` · `protocol/WORLD_MODEL.md` |
| ライブラリ | `03_管线库/` · `04_模块库/` · `05_资产库/` |
| コミュニティ | `community/README.md` · `community/模板制作指令包.md` |
| AI | `docs/agent/AGENT_START.md` · `docs/agent/AI_ROUTING.md` · `docs/meta/DEEP_DIVE.md` |
| 全量 | `docs/README.md` |
| ツール | `docs/mcp.md` · `docs/terminal.md` · `docs/layers.md` · `docs/release.md` · `docs/context-packer.md` · `docs/wiki.md` · `scripts/nf.py` · `tui/nf.py` · `verify.sh` |
| 接続面 | `integrations/README.md`（MCP / LSP / CLI / TUI / 図書館 / Skill / npm / Rust / .NET / A2A） |
| 書庫 | `library/INDEX.md` · `docs/agent/ROUTES.md` |

## バージョン

**`ninfenz` 1.0.5** をそのまま導入できます（npm と GitHub Packages の同時公開）:

```bash
npm i -g ninfenz@latest   # 導入・更新
nf --version             # 現在のバージョン
nf stats                 # ゲートとリポジトリの状態
```

同じリポジトリから 3 本のバージョン系列を独立して出しています:

| 系列 | 現在 | 何を決めるか |
|---|---|---|
| **コンテンツ / プロトコル** | **v0.93** | テンプレート・ドメインパック・仕様 —「何を生成できるか」 |
| **コマンドラインツール** | **1.0.5** | `nf` コマンド / npm パッケージ / MCP サーバー —「どう使うか」 |
| **品質ゲート** | `nf stats` を参照 | 自己検査の状態 —「壊れていないか」 |

直近 3 つのコンテンツ版（番号ではなく**追加された機能**で）:

| バージョン | 日付 | この版で増えたもの |
|---|---|---|
| v0.93 | 2026-10-05 | 知識層の検索、ターミナル形態、デジタル資産契約（資産を横断再利用） |
| v0.92 | 2026-09-10 | 世界状態モデル：決定的な抽象状態＋スロット（同じ入力なら同じ出力） |
| v0.82 | 2026-09-09 | 品質の縦深 45 項目＋基盤層 A |

バージョンの真源：CLI 系列 = `pyproject.toml`（npm パッケージのメタデータと突合）。品質基準 = `protocol/repo_stats.json`（`nf stats --check` が断言）。

リリース規則（2026-10-20 以降）：コンテンツ系列は `v0.xx` —— 小さな更新は現行版に統合、小さな突破は **+0.01**、革新的な突破は **+0.1**。CLI 系列は
`1.0.x` で独立。リリースごとに `CHANGELOG.md` を更新し、タグは**機能を含むコミット**に打ちます。

