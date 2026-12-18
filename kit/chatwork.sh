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
# silently overwriting the other. It also stops a commit that would undo what another chat landed
# since this copy last saw main: that is what a squash made with `git reset --soft origin/main`
# on older files does (ADR 0012). CHATWORK_UNDO_OK=1 lands it anyway, when undoing is the point.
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
# `cd "$(chatwork <repo>)"` with nothing printed is `cd ""`, which succeeds and leaves the agent in
# the folder it was in, where its next `git add -A && git commit` then runs. When no copy can be
# given, a path that cannot exist is printed, so the `cd` fails and what follows it does not run.
[ "$cmd" != path ] || trap 'code=$?; [ $code = 0 ] || echo /nonexistent/chatwork-could-not-make-a-copy; exit $code' EXIT
repo="${1:?which repository?}"
[ -n "$short" ] || { echo "chatwork: cannot tell which chat this is (CONSOLE_CHAT is not set)" >&2; exit 1; }
main="$WORK/$repo"; mine="$WORK/.chats/$short/$repo"; branch="chat-$short"
# A copy that is already there is named at once, without waiting for another chat's turn.
if [ "$cmd" = path ] && [ -d "$mine" ]; then echo "$mine"; exit 0; fi
# Chats making or landing copies of one repository at the same moment take turns: git's own locks
# made about half of six such chats fail with "could not lock config file" or "cannot lock ref".
mkdir -p "$WORK/.chats"
exec 8>"$WORK/.chats/.$repo.lock"
flock -w 300 8 || { echo "chatwork: gave up waiting for another chat's turn on $repo" >&2; exit 1; }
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
      git -C "$main" worktree prune  # a copy whose folder is gone is forgotten, so it can be made again
      mkdir -p "$(dirname "$mine")"
      if git -C "$main" rev-parse -q --verify "$branch" >/dev/null; then git -C "$main" worktree add -q "$mine" "$branch"
      else git -C "$main" worktree add -q -b "$branch" "$mine" "$base"; fi
      git -C "$mine" branch -q --set-upstream-to="$base" >/dev/null
      git -C "$mine" update-ref "refs/chatwork/$short" "$(git -C "$mine" rev-parse HEAD)"
      echo "chatwork: made $mine on $branch from $base. Commit here, then: chatwork --land $repo" >&2
    fi
    echo "$mine" ;;
  land)
    [ -d "$mine" ] || { echo "chatwork: this chat has no copy of $repo" >&2; exit 1; }
    # A rebase this chat is in the middle of settling is its to finish. Landing used to abort it
    # (a settled commit can leave the tree clean), throw the settlements away and say nothing was lost.
    gd=$(git -C "$mine" rev-parse --absolute-git-dir)
    if [ -d "$gd/rebase-merge" ] || [ -d "$gd/rebase-apply" ]; then
      echo "chatwork: a rebase is stopped in $mine. Finish it there (git rebase --continue, or --skip for a commit that is no longer needed), then land again. Nothing was changed." >&2
      exit 1
    fi
    [ -z "$(git -C "$mine" status --porcelain)" ] || { echo "chatwork: commit first, the copy has changes that are not committed" >&2; exit 1; }
    git -C "$mine" fetch -q origin
    if ! git -C "$mine" rebase -q "$base" >/dev/null 2>&1; then
      git -C "$mine" rebase --abort >/dev/null 2>&1 || true
      echo "chatwork: another chat changed the same lines on main. Nothing was pushed and nothing was lost." >&2
      echo "  In $mine run: git rebase $base   then settle the marked files, git rebase --continue, and land again." >&2
      exit 1
    fi
    # What main would hold if this copy's work since it last saw main were added to main as it is now.
    # When that merges cleanly and is not what HEAD holds, HEAD has dropped another chat's change.
    seen=$(git -C "$mine" rev-parse -q --verify "refs/chatwork/$short" 2>/dev/null || git -C "$mine" reflog show --format=%H "$branch" 2>/dev/null | tail -1 || true)
    if [ -n "$seen" ] && [ "${CHATWORK_UNDO_OK:-}" != 1 ] && git -C "$mine" merge-base --is-ancestor "$seen" "$base" 2>/dev/null; then
      undone=""; whole=""
      if out=$(git -C "$mine" merge-tree --write-tree --merge-base="$seen" "$base" HEAD 2>/dev/null); then
        whole=$(head -1 <<<"$out")
        if [ -n "$whole" ] && [ "$whole" != "$(git -C "$mine" rev-parse 'HEAD^{tree}')" ]; then
          undone=$(git -C "$mine" diff --name-only HEAD "$whole" | head -20 | tr '\n' ' ')
        fi
      else
        # The other chats' changes and this copy's touch the same lines, so git cannot say what both
        # together would be. Until 2026-12-17 that case was let through unlooked at, and a commit
        # made from older files took a whole change of another chat's off main (ADR 0015). So look
        # at what was added to main since this copy last saw it, file by file: a file of theirs
        # that is gone, or one that has lost half or more of the lines they added, was undone.
        whole=""
        while IFS= read -r f; do
          [ -n "$f" ] || continue
          theirs=$(git -C "$mine" diff -U0 "$seen" "$base" -- "$f" | grep '^+' | grep -v '^+++' | cut -c2- | grep -v '^[[:space:]]*$' | LC_ALL=C sort -u || true)
          [ -n "$theirs" ] || continue
          n=$(wc -l <<<"$theirs")
          if git -C "$mine" cat-file -e "HEAD:$f" 2>/dev/null; then
            gone=$(LC_ALL=C comm -23 <(printf '%s\n' "$theirs") <(git -C "$mine" show "HEAD:$f" | LC_ALL=C sort -u) | wc -l)
          else
            gone=$n
          fi
          if [ "$gone" -ge 3 ] && [ $((gone * 2)) -ge "$n" ]; then undone="$undone$f "; fi
        done < <(git -C "$mine" diff --name-only "$seen" "$base")
        # And a file they changed, however little (one line, or lines taken out), that this copy
        # holds exactly as it was before their change: it did not work on that file, it put the
        # old one back.
        while IFS= read -r f; do
          [ -n "$f" ] || continue
          case " $undone " in *" $f "*) continue ;; esac
          was=$(git -C "$mine" rev-parse -q --verify "$seen:$f" 2>/dev/null || echo none)
          now=$(git -C "$mine" rev-parse -q --verify "HEAD:$f" 2>/dev/null || echo none)
          theirs=$(git -C "$mine" rev-parse -q --verify "$base:$f" 2>/dev/null || echo none)
          if [ "$now" = "$was" ] && [ "$now" != "$theirs" ]; then undone="$undone$f "; fi
        done < <(git -C "$mine" diff --name-only "$seen" "$base")
      fi
      if [ -n "$undone" ]; then
        echo "chatwork: this would undo what another chat landed on main since this copy last saw it. Nothing was pushed." >&2
        echo "  Files that would lose their change: $undone" >&2
        echo "  It happens when a commit is made on top of $base from files older than it (git reset --soft $base)." >&2
        if [ -n "$whole" ]; then
          echo "  To keep both: in $mine run  git read-tree -u --reset $whole && git commit -q --amend --no-edit  then land again." >&2
        else
          echo "  To keep both: in $mine run  git checkout $base -- <those files>  make your own changes to them again, git commit --amend, then land again." >&2
        fi
        echo "  To undo their change on purpose: CHATWORK_UNDO_OK=1 chatwork --land $repo" >&2
        exit 1
      fi
    fi
    git -C "$mine" push -q origin "HEAD:${base#origin/}"
    git -C "$mine" fetch -q origin
    git -C "$mine" update-ref "refs/chatwork/$short" "$(git -C "$mine" rev-parse HEAD)"
    echo "landed $(git -C "$mine" rev-parse --short=7 HEAD) on ${base#origin/}; ship from $mine" ;;
  done)
    [ -d "$mine" ] || exit 0
    git -C "$mine" fetch -q origin
    [ -z "$(git -C "$mine" status --porcelain)" ] || { echo "chatwork: the copy has changes that are not committed; not removed" >&2; exit 1; }
    [ "$(git -C "$mine" rev-list --count "$base..HEAD")" = 0 ] || { echo "chatwork: the copy has commits that are not on main; land them first" >&2; exit 1; }
    git -C "$main" worktree remove "$mine" && git -C "$main" branch -q -D "$branch" && echo "removed $mine"
    git -C "$main" update-ref -d "refs/chatwork/$short" 2>/dev/null || true ;;
esac
