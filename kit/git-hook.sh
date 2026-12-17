#!/usr/bin/env bash
# The agent account's git hooks (core.hooksPath), one script under every hook name (ADR 0010).
#
# Each chat is meant to work in its own copy (`chatwork <repo>`, ADR 0009). This is what holds when
# one does not: before a commit it refuses files that ANOTHER chat edited in the last 12 hours,
# read from the action log (tool-log.py). A `git add -A` in a shared checkout would otherwise
# commit another chat's half-finished work as its own. It names the files and the way on.
# Anything it cannot work out, it lets through.
#   OPS_SHARED_OK=1 git commit ...     commit them anyway (they are yours, or the other chat is done)
# Then the repository's own hook of the same name runs, if it has one.
name="$(basename "$0")"
if [ "$name" = pre-commit ] && [ -n "${CLAUDE_CODE_SESSION_ID:-}" ] && [ "${OPS_SHARED_OK:-}" != 1 ]; then
  top="$(git rev-parse --show-toplevel 2>/dev/null)"
  log="${OPS_TOOL_LOG:-${OPS_TOOL_LOG_DIR:-/var/log/opsbox}}"
  if [ -n "$top" ] && [ -r "$log" ]; then
    theirs="$(git diff --cached --name-only --diff-filter=ACMR 2>/dev/null | TOP="$top" LOG="$log" ME="$CLAUDE_CODE_SESSION_ID" python3 -c '
import json, os, sys, time
top, me = os.environ["TOP"], os.environ["ME"]
staged = {os.path.join(top, l.strip()) for l in sys.stdin if l.strip()}
last = {}
since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 12 * 3600))
import glob
log = os.environ["LOG"]
# One file, or the folder of monthly files: every file written to in the hours looked at. (Next
# month is made ahead of time and empty; "the newest two" once picked it over the file in use.)
if os.path.isdir(log):
    files = [n for n in glob.glob(os.path.join(log, "actions*.jsonl")) if os.path.getmtime(n) >= time.time() - 12 * 3600 - 300]
else:
    files = [log]
rows = []
for name in files:
    with open(name, "rb") as f:
        start = max(0, os.path.getsize(name) - 4_000_000)
        f.seek(start)
        if start:
            f.readline()  # the row the seek landed inside
        for line in f:
            # A row that is not what the hook writes is passed over; it must not switch the check off.
            try:
                o = json.loads(line)
                if (isinstance(o, dict) and o.get("tool") in ("Edit", "Write", "MultiEdit", "NotebookEdit")
                        and isinstance(o.get("at"), str) and o["at"] >= since
                        and isinstance(o.get("what"), str) and o["what"] in staged):
                    rows.append(o)
            except (ValueError, TypeError):
                continue
for o in sorted(rows, key=lambda o: o["at"]):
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
