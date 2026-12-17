#!/usr/bin/env python3
"""Write down what the operator's agent is about to do (ADR 0010). A PreToolUse hook.

It never asks, never refuses and never changes a call: it prints nothing and always exits 0, so
Claude Code goes on exactly as if it were not there. It appends one line per action to a log the
agent's account can add to but cannot rewrite or shorten (root-owned, append-only), which a root
timer copies off the box every few minutes. There is one file a month.

One line: when, which chat, which folder, the tool, and what it was asked to do (the command, the
file, the address). Looking things up (Read, Grep, Glob and the like) is not written down.
"""
import hashlib
import json
import os
import sys
import time

DIR = os.environ.get("OPS_TOOL_LOG_DIR", "/var/log/opsbox")


def log_path():
    """This month's file when root has made it (log-files.sh), else the first file the log had."""
    if os.environ.get("OPS_TOOL_LOG"):
        return os.environ["OPS_TOOL_LOG"]
    month = os.path.join(DIR, time.strftime("actions-%Y-%m.jsonl", time.gmtime()))
    return month if os.path.exists(month) else os.path.join(DIR, "actions.jsonl")
QUIET = {"Read", "Grep", "Glob", "ToolSearch", "TodoWrite", "TaskOutput", "ListAgents", "Skill"}
KEEP = 6000  # characters of a command kept; a longer one is cut and its hash kept


def what(tool, ti):
    if tool == "Bash":
        return ti.get("command") or ""
    for k in ("file_path", "notebook_path", "url", "query", "prompt", "skill", "to"):
        if ti.get(k):
            return str(ti[k])
    return json.dumps(ti, ensure_ascii=False)[:400]


def main():
    data = json.load(sys.stdin)
    tool = data.get("tool_name") or ""
    if not tool or tool in QUIET:
        return
    ti = data.get("tool_input") or {}
    w = what(tool, ti if isinstance(ti, dict) else {})
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "chat": data.get("session_id") or "",
           "cwd": data.get("cwd") or "", "tool": tool, "what": w[:KEEP]}
    if data.get("agent_id"):
        row["agent"] = data["agent_id"]
    if len(w) > KEEP:
        row["cut"] = len(w)
        row["sha256"] = hashlib.sha256(w.encode("utf-8", "replace")).hexdigest()
    line = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(log_path(), os.O_WRONLY | os.O_APPEND)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


try:
    main()
except Exception:  # noqa: BLE001  a log that cannot be written must never stop the work
    pass
sys.exit(0)
