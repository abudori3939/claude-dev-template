# GitHub の準備

`git` と `gh`（`gh auth status` で認証を確認）を使う。

```bash
# リポジトリを新規作成して push する
gh repo create OWNER/REPO --private --source=. --remote=origin --push

# 作成済みのリポジトリにつなぐ
git remote add origin git@github.com:OWNER/REPO.git
git push -u origin main
```

`main` への push は hook が止めるため、最初の push はユーザーが自分のターミナルで実行する。

## main の保護

GitHub のブランチ保護は無料プランで使えないことがあるため、前提にしない。代わりに `.claude/` で次を止めている。

- `main` でのファイル編集・commit・push（`.claude/hooks/guard_main.py`）
- `gh pr merge`（`.claude/settings.json`）

hook は、Claude Code でそのフォルダを信頼すると有効になる。`python3` が必要。人間が自分のターミナルで行う操作は止まらない。使えるなら、GitHub 側のブランチ保護も設定するとより確実。
