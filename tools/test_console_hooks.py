#!/usr/bin/env python3
"""The action log hook and the commit check (ADR 0010), with no Claude and no root.

  tools/test_console_hooks.py <tool-log.py> <git-hook.sh>
"""
import json
import os
import subprocess
import sys
import tempfile

LOGGER, HOOK = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
bad = 0


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else detail)


tmp = tempfile.mkdtemp()
log = os.path.join(tmp, "actions.jsonl")
open(log, "w").close()
env = dict(os.environ, OPS_TOOL_LOG=log)


def hook(payload, **kw):
    return subprocess.run([sys.executable, LOGGER], input=payload, capture_output=True, text=True, env=dict(env, **kw))


def rows():
    return [json.loads(l) for l in open(log) if l.strip()]


r = hook(json.dumps({"session_id": "chat-a", "cwd": "/w", "tool_name": "Bash", "tool_input": {"command": "rm -rf build"}}))
check("a command is written down with its chat and folder",
      rows()[-1:] == [dict(rows()[-1], chat="chat-a", cwd="/w", tool="Bash", what="rm -rf build")] and len(rows()) == 1, rows())
check("the hook prints nothing and exits 0, so it decides nothing", r.returncode == 0 and r.stdout == "" and r.stderr == "", (r.returncode, r.stdout, r.stderr))
hook(json.dumps({"session_id": "chat-a", "tool_name": "Read", "tool_input": {"file_path": "/w/a.py"}}))
check("looking something up is not written down", len(rows()) == 1)
hook(json.dumps({"session_id": "chat-a", "tool_name": "Bash", "tool_input": {"command": "x" * 20000}}))
check("a very long command is cut, with its length and hash kept", len(rows()[-1]["what"]) == 6000 and rows()[-1]["cut"] == 20000 and len(rows()[-1]["sha256"]) == 64)
r = hook("this is not json")
check("a call it cannot read still goes ahead", r.returncode == 0 and r.stdout == "" and len(rows()) == 2)
r = hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": "true"}}), OPS_TOOL_LOG="/nonexistent/dir/log")
check("a log that cannot be written still lets the call go ahead", r.returncode == 0 and r.stdout == "")

# The commit check, in a scratch repository with the hook under every name.
repo = os.path.join(tmp, "repo")
hooks = os.path.join(tmp, "hooks")
os.makedirs(repo)
os.makedirs(hooks)
os.symlink(HOOK, os.path.join(hooks, "pre-commit"))
os.symlink(HOOK, os.path.join(hooks, "commit-msg"))
genv = dict(env, HOME=tmp, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
genv.pop("CLAUDE_CODE_SESSION_ID", None)
genv.pop("OPS_SHARED_OK", None)


def git(*a, **kw):
    return subprocess.run(["git", "-C", repo, "-c", "core.hooksPath=" + hooks, *a], capture_output=True, text=True, env=dict(genv, **kw))


git("init", "-q", "-b", "main")
for name in ("mine.py", "theirs.py"):
    open(os.path.join(repo, name), "w").write("1\n")
hook(json.dumps({"session_id": "chat-a", "tool_name": "Edit", "tool_input": {"file_path": os.path.join(repo, "mine.py")}}))
hook(json.dumps({"session_id": "chat-b", "tool_name": "Write", "tool_input": {"file_path": os.path.join(repo, "theirs.py")}}))
git("add", "-A")
r = git("commit", "-q", "-m", "both", CLAUDE_CODE_SESSION_ID="chat-a")
check("a commit that would take another chat's file is refused, naming it",
      r.returncode != 0 and "theirs.py" in r.stderr and "mine.py" not in r.stderr.split("Commit only")[0], r.stderr)
git("reset", "-q", "theirs.py")
r = git("commit", "-q", "-m", "mine", CLAUDE_CODE_SESSION_ID="chat-a")
check("the chat's own file commits", r.returncode == 0, r.stderr)
git("add", "-A")
r = git("commit", "-q", "-m", "theirs", CLAUDE_CODE_SESSION_ID="chat-a", OPS_SHARED_OK="1")
check("OPS_SHARED_OK=1 commits it anyway", r.returncode == 0, r.stderr)
open(os.path.join(repo, "theirs.py"), "w").write("2\n")
git("add", "-A")
r = git("commit", "-q", "-m", "person", )
check("a commit from outside any chat is not checked", r.returncode == 0, r.stderr)
open(os.path.join(repo, "theirs.py"), "w").write("3\n")
git("add", "-A")
r = git("commit", "-q", "-m", "no log", CLAUDE_CODE_SESSION_ID="chat-a", OPS_TOOL_LOG=os.path.join(tmp, "missing"))
check("with no log to read, the commit goes through", r.returncode == 0, r.stderr)
own = os.path.join(repo, ".git", "hooks", "commit-msg")
open(own, "w").write("#!/bin/sh\necho ran > \"$(git rev-parse --show-toplevel)/own-hook-ran\"\n")
os.chmod(own, 0o755)
open(os.path.join(repo, "mine.py"), "w").write("4\n")
git("add", "mine.py")
git("commit", "-q", "-m", "own hook", CLAUDE_CODE_SESSION_ID="chat-a")
check("the repository's own hook of the same name still runs", os.path.exists(os.path.join(repo, "own-hook-ran")))
# The log as it is on the box: a folder with one file a month. The other chat's edit is the very first
# row of this month's file, next month's file exists and is empty and newer, and odd rows are in the way.
import time
folder = os.path.join(tmp, "logdir")
os.makedirs(folder)
now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
open(os.path.join(repo, "theirs.py"), "w").write("5\n")
with open(os.path.join(folder, time.strftime("actions-%Y-%m.jsonl", time.gmtime())), "w") as f:
    f.write(json.dumps({"at": now, "chat": "chat-b", "cwd": repo, "tool": "Edit", "what": os.path.join(repo, "theirs.py")}) + "\n")
    f.write("7\n")
    f.write(json.dumps({"at": now, "chat": "chat-b", "tool": "Edit", "what": ["a", "list"]}) + "\n")
    f.write("not json at all\n")
open(os.path.join(folder, "actions-2099-01.jsonl"), "w").close()
open(os.path.join(folder, "actions.jsonl"), "w").close()
os.utime(os.path.join(folder, "actions.jsonl"), (time.time() - 40 * 86400,) * 2)
git("add", "-A")
r = git("commit", "-q", "-m", "takes theirs", CLAUDE_CODE_SESSION_ID="chat-a", OPS_TOOL_LOG=folder)
check("with a file a month, the first row counts, an empty newer file is not read instead, and odd rows do not switch the check off",
      r.returncode != 0 and "theirs.py" in r.stderr, r.stderr)
raise SystemExit(1 if bad else 0)
