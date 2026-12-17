#!/usr/bin/env bash
# The agent account's git hooks (core.hooksPath), one script under every hook name (docs/ADR/0010).
#
# Each chat is meant to work in its own copy (`chatwork <repo>`, docs/ADR/0009). This is what holds when
# one does not: before a commit it refuses files that ANOTHER chat edited in the last 12 hours,
# read from the action log (tool-log.py). A `git add -A` in a shared checkout would otherwise
# commit another chat's half-finished work as its own. It names the files and the way on.
# Anything it cannot work out, it lets through.
#   OPS_SHARED_OK=1 git commit ...     commit them anyway (they are yours, or the other chat is done)
# Then the repository's own hook of the same name runs, if it has one.
name="$(basename "$0")"
if [ "$name" = pre-commit ] && [ -n "${CLAUDE_CODE_SESSION_ID:-}" ] && [ "${OPS_SHARED_OK:-}" != 1 ]; then
  top="$(git rev-parse --show-toplevel 2>/dev/null)"
  log="${OPS_TOOL_LOG:-/var/log/opsbox/actions.jsonl}"
  if [ -n "$top" ] && [ -r "$log" ]; then
    theirs="$(git diff --cached --name-only --diff-filter=ACMR 2>/dev/null | TOP="$top" LOG="$log" ME="$CLAUDE_CODE_SESSION_ID" python3 -c '
import json, os, sys, time
top, me = os.environ["TOP"], os.environ["ME"]
staged = {os.path.join(top, l.strip()) for l in sys.stdin if l.strip()}
last = {}
since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 12 * 3600))
with open(os.environ["LOG"], "rb") as f:
    f.seek(max(0, os.path.getsize(os.environ["LOG"]) - 4_000_000))
    f.readline()
    for line in f:
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("tool") in ("Edit", "Write", "MultiEdit", "NotebookEdit") and o.get("at", "") >= since and o.get("what") in staged:
            last[o["what"]] = o
names = {}
try:
    names = json.load(open(os.path.expanduser("~/claude-control/live/titles.json")))
except Exception:
    pass
for path, o in sorted(last.items()):
    if o.get("chat") and o["chat"] != me:
        label = (names.get(o["chat"]) or {}).get("title") or o["chat"][:8]
        print("  %s   (chat: %s, %s)" % (os.path.relpath(path, top), label, o["at"]))
' 2>/dev/null)"
    if [ -n "$theirs" ]; then
      {
        echo "Another chat edited these files in this checkout and this commit would take them:"
        echo "$theirs"
        echo "Commit only your own files (git reset <file> for the others), and work in your own copy:"
        echo "  cd \"\$(chatwork $(basename "$top"))\""
        echo "If they are yours to commit: OPS_SHARED_OK=1 git commit ..."
      } >&2
      exit 1
    fi
  fi
fi
own="$(git rev-parse --git-common-dir 2>/dev/null)/hooks/$name"
if [ -x "$own" ] && [ "$(readlink -f "$own")" != "$(readlink -f "$0")" ]; then exec "$own" "$@"; fi
exit 0
