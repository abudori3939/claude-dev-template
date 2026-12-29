#!/usr/bin/env python3
"""main ブランチでの編集・commit・merge・push と、PR のマージを止める PreToolUse hook。

exit 2 で操作を止め、stderr の内容を理由として Claude に返す。
事故防止が目的で、シェル経由のあらゆる書き込みを防ぐものではない（commit と push で止める）。
"""
import json
import os
import re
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
    """シェルのコマンド列を、単純コマンドごとの単語リストに分ける。

    引用符を外し、コメント・リダイレクト・heredoc の本文は除く。
    """
    # heredoc の本文は実行されない（PR 本文の中の git push などに反応しないため）
    command = re.sub(
        r"(?<!<)<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n(?:.*?\n)??[ \t]*\2(?=\W|$)",
        r"\3", command, flags=re.S,
    )
    commands, words = [], []
    word, quote, is_target = None, None, False  # word=None は単語の外、is_target はリダイレクト先

    def end_word():
        nonlocal word, is_target
        if word is not None:
            if not is_target:
                words.append(word)
            word, is_target = None, False

    i = 0
    while i < len(command):
        c = command[i]
        if quote:
            if c == quote:
                quote = None
            elif c == "\\" and quote == '"' and i + 1 < len(command):
                i += 1
                word += command[i]
            else:
                word += c
        elif c in "'\"":
            quote, word = c, word or ""
        elif c == "\\" and i + 1 < len(command):
            i += 1
            if command[i] != "\n":
                word = (word or "") + command[i]
        elif c in " \t\r":
            end_word()
        elif c == "#" and word is None:
            while i + 1 < len(command) and command[i + 1] != "\n":
                i += 1
        elif c in "<>" or command[i:i + 2] == "&>":
            if word is not None and word.isdigit():
                word = None  # 2> の 2
            end_word()
            i += re.match(r"&?[<>]+[&|]?", command[i:]).end() - 1
            is_target = command[i + 1:i + 2] != "("
        elif c in SEPARATORS:
            end_word()
            is_target = False
            commands.append(words)
            words = []
        else:
            word = (word or "") + c
        i += 1
    end_word()
    return commands + [words]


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


def resolve(cwd, path):
    """cd や git -C の行き先。変数やコマンド置換で分からなければ、元の場所のままとみなす。"""
    path = os.path.expanduser(os.path.expandvars(path))
    if "$" in path or "`" in path:
        return cwd
    return os.path.normpath(os.path.join(cwd, path))


def check_bash(command, cwd):
    project = common_dir(os.environ.get("CLAUDE_PROJECT_DIR", cwd))
    previous = cwd  # cd - の戻り先
    switched = {}  # このコマンド内で切り替えたブランチ（checkout の場所 → ブランチ名）
    for words in split_commands(command):
        words = strip_prefix(words)
        if not words:
            continue
        name, args = words[0], words[1:]
        if name == "cd" and args:
            # 行き先がまだ無い場合（同じコマンドで作る worktree など）も、そのパスのまま進めて対象外にする
            cwd, previous = (previous if args[-1] == "-" else resolve(cwd, args[-1])), cwd
        elif name == "gh":
            while args and args[0].startswith("-"):
                args = args[2:] if args[0] in ("-R", "--repo") else args[1:]
            if args[:2] == ["pr", "merge"] or (
                args[:1] == ["api"] and any(re.fullmatch(r"\S*pulls/\d+/merge", a) for a in args)
            ):
                block("PR のマージは人間が行います。完了報告をして止まってください。")
        elif name == "git":
            where = cwd
            while args and args[0].startswith("-"):
                if args[0] == "-C" and len(args) > 1:
                    where = resolve(where, args[1])
                args = args[2:] if args[0] in GIT_OPTS_WITH_VALUE else args[1:]
            if not args or not os.path.isdir(where) or common_dir(where) != project or project is None:
                continue  # 別リポジトリは対象外
            check_git(args[0], args[1:], where, switched)


def check_git(sub, args, where, switched):
    top = git(where, "rev-parse", "--show-toplevel") or where
    branch = switched[top] if top in switched else current_branch(where)
    if sub in ("switch", "checkout"):
        new = [args[i + 1] for i, a in enumerate(args[:-1]) if a in NEW_BRANCH]
        new += [m[1] for a in args if (m := re.fullmatch(r"(?:--(?:force-)?create=|-[cCbB])(.+)", a))]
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
