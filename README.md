# claude-dev-template

Claude Code でプログラムを開発するためのテンプレート。設計で境界を固め、着手を承認したら、テスト・実装・PR・レビューまで Claude が止まらずに進める。人間は**着手承認**と**マージ**を担当する。

対応スタック: ROS 2 / C++、ROS 2 / Python、RP2040・RP2350 ファームウェア。KiCad と PPTX は別テンプレートで扱う。

## 流れ

1. GitHub の「Use this template」か `gh repo create <name> --template abudori3939/claude-dev-template --private` でリポジトリを作り、Claude Code で開いてフォルダを信頼する（hook が有効になる）。
2. `/phase0` で設計を固め、できた PR をマージする。上位のプロジェクト管理リポジトリがあれば、その場所を伝えると要件をそこから読む。無くても進められる。
3. 新しいセッションで「次の機能を進めて」と頼む。計画とテストケースの一覧を確認して承認する。
4. PR の完了報告を確認してマージする。終わったら `/clear` して次へ進む。

承認後は途中で止まらないので、着手時の**テストケース一覧と前提**をよく見る。

## 構成

| 場所 | 内容 |
|---|---|
| `CLAUDE.md` | 開発サイクルと、止まる条件 |
| `REVIEW.md` | レビューで報告する基準 |
| `.claude/settings.json`・`.claude/hooks/` | `main` での編集・commit・merge・push と、Claude によるマージを止める |
| `.claude/skills/phase0/` | 設計フェーズの手順 |
| `agent_docs/common/` | スタック共通の作法 |
| `agent_docs/stacks/` | スタック別のビルド・テスト・規約 |
| `agent_docs/project/` | プロジェクト固有の計画・仕様・進捗・ADR |

## 使い方のコツ

- 普段は Opus の `medium` で十分。既存バグの修正や、見落としやすい変更では `/effort high` にする。
- 長い作業を任せるときは、`/goal` で完了条件を渡す。
- 同じ訂正を2回したら、`CLAUDE.md` に1行足すか、例外のない規則なら hook にする。
- テンプレートへの不満は `agent_docs/common/upstream_feedback.md` に沿って戻す。

## ライセンス

[MIT](LICENSE)
