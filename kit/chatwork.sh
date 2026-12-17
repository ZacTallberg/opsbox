#!/usr/bin/env bash
# A working copy of a repository that belongs to this chat alone, so chats working at the same time
# never edit, build or commit over each other.
#
#   cd "$(chatwork <repo>)"     this chat's own copy of ~/work/<repo> (made on first use), on its own branch
#   chatwork --land <repo>      bring its commits onto the mirror's main branch and push them
#   chatwork --done <repo>      remove the copy once its work is on main
#   chatwork --list             every chat's copies
#
# The copy is a git worktree of ~/work/<repo>: same history, separate files, branch chat-<id>.
# Commit there. `--land` rebases onto what other chats pushed meanwhile and pushes to main; if two
# chats changed the same lines it stops and says so, with both versions kept, instead of one
# silently overwriting the other.
set -euo pipefail
WORK=${CHATWORK_ROOT:-$HOME/work}
chat="${CONSOLE_CHAT:-}"
[ -n "$chat" ] || chat=$(tmux display-message -p -t "${TMUX_PANE:-}" '#{@conv}' 2>/dev/null || true)
short="${chat:0:8}"
cmd=path
case "${1:-}" in --land|--done|--list) cmd="${1#--}"; shift ;; -*|"") sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;; esac

if [ "$cmd" = list ]; then
  for d in "$WORK"/.chats/*/*/; do [ -d "$d" ] || continue
    printf '%s\t%s\t%s\n' "$(basename "$(dirname "$d")")" "$(basename "$d")" "$(git -C "$d" status --porcelain | wc -l) uncommitted, $(git -C "$d" rev-list --count '@{upstream}..HEAD' 2>/dev/null || echo '?') not on main"
  done | column -t -s $'\t'
  exit 0
fi
repo="${1:?which repository?}"
[ -n "$short" ] || { echo "chatwork: cannot tell which chat this is (CONSOLE_CHAT is not set)" >&2; exit 1; }
main="$WORK/$repo"; mine="$WORK/.chats/$short/$repo"; branch="chat-$short"
if [ ! -d "$main/.git" ]; then
  [ -d "/srv/git/$repo.git" ] || { echo "chatwork: no ~/work/$repo and no mirror /srv/git/$repo.git" >&2; exit 1; }
  git clone -q "/srv/git/$repo.git" "$main"
fi
base=$(git -C "$main" symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null || echo origin/main)
git -C "$main" rev-parse -q --verify "$base" >/dev/null || base=origin/master

case "$cmd" in
  path)
    if [ ! -d "$mine" ]; then
      git -C "$main" fetch -q origin
      mkdir -p "$(dirname "$mine")"
      if git -C "$main" rev-parse -q --verify "$branch" >/dev/null; then git -C "$main" worktree add -q "$mine" "$branch"
      else git -C "$main" worktree add -q -b "$branch" "$mine" "$base"; fi
      git -C "$mine" branch -q --set-upstream-to="$base" >/dev/null
      echo "chatwork: made $mine on $branch from $base. Commit here, then: chatwork --land $repo" >&2
    fi
    echo "$mine" ;;
  land)
    [ -d "$mine" ] || { echo "chatwork: this chat has no copy of $repo" >&2; exit 1; }
    [ -z "$(git -C "$mine" status --porcelain)" ] || { echo "chatwork: commit first, the copy has changes that are not committed" >&2; exit 1; }
    git -C "$mine" fetch -q origin
    if ! git -C "$mine" rebase -q "$base" >/dev/null 2>&1; then
      git -C "$mine" rebase --abort >/dev/null 2>&1 || true
      echo "chatwork: another chat changed the same lines on main. Nothing was pushed and nothing was lost." >&2
      echo "  In $mine run: git rebase $base   then settle the marked files, git rebase --continue, and land again." >&2
      exit 1
    fi
    git -C "$mine" push -q origin "HEAD:${base#origin/}"
    git -C "$mine" fetch -q origin
    echo "landed $(git -C "$mine" rev-parse --short=7 HEAD) on ${base#origin/}; ship from $mine" ;;
  done)
    [ -d "$mine" ] || exit 0
    git -C "$mine" fetch -q origin
    [ -z "$(git -C "$mine" status --porcelain)" ] || { echo "chatwork: the copy has changes that are not committed; not removed" >&2; exit 1; }
    [ "$(git -C "$mine" rev-list --count "$base..HEAD")" = 0 ] || { echo "chatwork: the copy has commits that are not on main; land them first" >&2; exit 1; }
    git -C "$main" worktree remove "$mine" && git -C "$main" branch -q -D "$branch" && echo "removed $mine" ;;
esac
