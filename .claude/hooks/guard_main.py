#!/usr/bin/env python3
"""main ブランチでの編集・commit・push を止める PreToolUse hook。

exit 2 で操作を止め、stderr の内容を理由として Claude に返す。
事故防止が目的で、シェル経由のあらゆる書き込みを防ぐものではない（commit と push で止める）。
"""
import json
import os
import re
import subprocess
import sys

PROTECTED = ("main", "master")
# 行頭または ; & | ( の直後にある git コマンドだけを見る（文中の "git push" には反応しない）
GIT = r"(?:^|[;&|(])\s*git\s+(?:-c\s+\S+\s+)*"


def git(cwd, *args):
    """git の出力を返す。失敗したら None。"""
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def on_protected(cwd):
    """保護ブランチ上か。最初のコミット前のリポジトリは対象外。"""
    return (
        git(cwd, "symbolic-ref", "--short", "HEAD") in PROTECTED
        and git(cwd, "rev-parse", "--verify", "HEAD") is not None
    )


def common_dir(cwd):
    """worktree を含め、同じリポジトリなら同じ値になるパス。"""
    d = git(cwd, "rev-parse", "--git-common-dir")
    return os.path.realpath(os.path.join(cwd, d)) if d else None


def block(reason):
    print(reason, file=sys.stderr)
    sys.exit(2)


def check_edit(path, cwd):
    path = os.path.realpath(os.path.join(cwd, path))
    parent = os.path.dirname(path)
    while not os.path.isdir(parent):
        parent = os.path.dirname(parent)
    project = os.environ.get("CLAUDE_PROJECT_DIR", cwd)
    repo = common_dir(parent)
    if repo is None or repo != common_dir(project):
        return  # 別リポジトリやメモリ・一時ファイルは対象外
    if on_protected(parent) and git(parent, "check-ignore", path) is None:
        block("main では編集できません。先に `git switch -c <ブランチ名>` で作業ブランチを切ってください。")


def check_bash(command, cwd):
    for m in re.finditer(GIT + r"push\b([^;&|\n]*)", command, re.M):
        refs = [a.lstrip("+").split(":")[-1] for a in m.group(1).split()]
        if any(r.removeprefix("refs/heads/") in PROTECTED for r in refs):
            block("main へは push できません。作業ブランチを push して PR を作ってください。")
    # 同じコマンド内でブランチを切っている場合は、その後の commit / push を許す
    if re.search(GIT + r"(?:switch\s+(?:-c|-C|--create)|checkout\s+-[bB])\b", command, re.M):
        return
    if re.search(GIT + r"(?:commit|push)\b", command, re.M) and on_protected(cwd):
        block("main では commit / push できません。先に `git switch -c <ブランチ名>` で作業ブランチを切ってください。")


def main():
    data = json.load(sys.stdin)
    cwd = data.get("cwd") or os.getcwd()
    tool_input = data.get("tool_input", {})
    if data.get("tool_name") == "Bash":
        check_bash(tool_input.get("command", ""), cwd)
    else:
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        if path:
            check_edit(path, cwd)


if __name__ == "__main__":
    main()
