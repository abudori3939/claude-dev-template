#!/usr/bin/env python3
"""main ブランチでの編集・commit・merge・push と、PR のマージを止める PreToolUse hook。

exit 2 で操作を止め、stderr の内容を理由として Claude に返す。
事故防止が目的で、シェル経由のあらゆる書き込みを防ぐものではない（commit と push で止める）。
"""
import json
import os
import re
import shlex
import subprocess
import sys

PROTECTED = ("main", "master")
SEPARATORS = ";&|()\n"
# コマンドの前に付くもの。読み飛ばして、その後ろのコマンドを見る
PREFIXES = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "env", "command", "exec"}
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
PUSH_OPTS_WITH_VALUE = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
NEW_BRANCH = {"-c", "-C", "--create", "--force-create", "-b", "-B", "--orphan"}
USE_BRANCH = "先に `git switch -c <ブランチ名>` で作業ブランチを切ってください。"


def git(cwd, *args):
    """git の出力を返す。失敗したら None。"""
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def current_branch(cwd):
    """現在のブランチ名。最初のコミット前と detached HEAD は None。"""
    if git(cwd, "rev-parse", "--verify", "HEAD") is None:
        return None
    return git(cwd, "symbolic-ref", "--short", "HEAD")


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
    if current_branch(parent) in PROTECTED and git(parent, "check-ignore", path) is None:
        block("main では編集できません。" + USE_BRANCH)


def split_commands(command):
    """シェルのコマンド列を、単純コマンドごとの単語リストに分ける。"""
    # heredoc の本文は実行されないので除く（PR 本文の中の git push などに反応しない）
    command = re.sub(
        r"(?<!<)<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n(?:.*?\n)??[ \t]*\2(?=\W|$)",
        r"\3", command, flags=re.S,
    )
    command = command.replace("\\\n", " ")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        # コメントは改行まで読み捨てられるので、先に行末の改行を残す形で処理する
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:  # 引用符が閉じていないなど
        tokens = re.findall(r"[;&|()\n]+|[^\s;&|()]+", command)
    words, comment = [], False
    for token in tokens:
        if token and set(token) <= set(SEPARATORS):
            if comment and "\n" not in token:
                continue
            comment = False
            yield words
            words = []
        elif comment or token.startswith("#"):
            comment = True
        else:
            words.append(token)
    yield words


def strip_prefix(words):
    while words and (words[0] in PREFIXES or re.match(r"\w+=", words[0])):
        words = words[1:]
    return words


def pushes_to_protected(args, branch):
    """git push の引数が、保護ブランチへの push になるか。"""
    flags, positional, i = set(), [], 0
    while i < len(args):
        if args[i].startswith("-"):
            flags.add(args[i])
            i += 1 if args[i] in PUSH_OPTS_WITH_VALUE else 0
        else:
            positional.append(args[i])
        i += 1
    if flags & {"--all", "--mirror", "--branches"}:
        return True
    refs = positional[1:]
    if not refs:
        return branch in PROTECTED and "--tags" not in flags
    for ref in refs:
        target = ref.lstrip("+").split(":")[-1]
        if target in ("HEAD", "@"):
            target = branch
        if target and target.removeprefix("refs/heads/") in PROTECTED:
            return True
    return False


def check_bash(command, cwd):
    project = common_dir(os.environ.get("CLAUDE_PROJECT_DIR", cwd))
    switched = {}  # このコマンド内で切り替えたブランチ（checkout の場所 → ブランチ名）
    for words in split_commands(command):
        words = strip_prefix(words)
        if not words:
            continue
        name, args = words[0], words[1:]
        if name == "cd" and args:
            target = os.path.join(cwd, os.path.expanduser(os.path.expandvars(args[-1])))
            cwd = target if os.path.isdir(target) else cwd
        elif name == "gh":
            text = " ".join(args)
            if re.search(r"\bpr merge\b", text) or (args[:1] == ["api"] and re.search(r"pulls/\d+/merge\b", text)):
                block("PR のマージは人間が行います。完了報告をして止まってください。")
        elif name == "git":
            where = cwd
            while args and args[0].startswith("-"):
                if args[0] == "-C" and len(args) > 1:
                    where = os.path.join(where, os.path.expanduser(os.path.expandvars(args[1])))
                args = args[2:] if args[0] in GIT_OPTS_WITH_VALUE else args[1:]
            if not args or not os.path.isdir(where) or common_dir(where) != project or project is None:
                continue  # 別リポジトリは対象外
            check_git(args[0], args[1:], where, switched)


def check_git(sub, args, where, switched):
    top = git(where, "rev-parse", "--show-toplevel") or where
    branch = switched[top] if top in switched else current_branch(where)
    if sub in ("switch", "checkout"):
        new = [args[i + 1] for i, a in enumerate(args[:-1]) if a in NEW_BRANCH]
        names = [a for a in args if not a.startswith("-") or a == "-"]
        if new:
            switched[top] = new[0]
        elif names and "--" not in args and (
            sub == "switch" or names[0] == "-" or git(where, "rev-parse", "--verify", "refs/heads/" + names[0])
        ):
            switched[top] = names[0]
    elif sub == "push" and pushes_to_protected(args, branch):
        block("main へは push できません。作業ブランチを push して PR を作ってください。")
    elif branch in PROTECTED:
        if sub in ("commit", "cherry-pick", "revert", "am"):
            block(f"main では {sub} できません。" + USE_BRANCH)
        # origin/main の取り込みと中断は、main を最新にする操作なので通す
        if sub == "merge" and not {"--abort", "--quit", "origin/main", "origin/master"} & set(args):
            block("main へのマージは人間が行います。")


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
