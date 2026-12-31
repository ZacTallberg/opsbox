#!/usr/bin/env python3
"""Google's and OpenAI's programs ask this before every tool call, as Claude Code asks tool-log.py and
operator-guard.py (docs/ADR/K017). It turns what they send into Claude Code's shape, hands it to those same
two, and gives the guard's refusal back in the words the asking program understands. So a chat with any of
the three is written in the one action log, and held by the one short list of things that cannot be undone.

    agent-hook.py gemini|chatgpt [log]             the call is JSON on standard input (log: another file, in tests)
    agent-hook.py --file gemini|chatgpt [folders]  the hooks file that names it, for the bring-up and the doctor;
                                                   nothing is deleted under those folders (the backups)

It is named in a file of root's: /etc/codex/hooks.json for ChatGPT, ~/.gemini/config/hooks.json for Gemini
(the only place that program reads). Like the two it calls, it lets through whatever it cannot read.
"""
import json
import os
import re
import shlex
import subprocess
import sys

# Where the sign-ins are. A step that names one is refused: it stops a slip or a page's bad advice, not a command
# written to get round it (docs/SECURITY.md).
SIGN_INS = re.compile(r"antigravity-(oauth-token|unified-session)|\.gemini/opsbox-api-key|\.codex/auth\.json|/etc/opsbox/agent-signin")
HERE = os.path.dirname(os.path.realpath(__file__))
# Google's names for its tools, as Claude Code's: the log's reader and the guard know those.
AGY = {"run_command": "Bash", "write_file": "Write", "edit_file": "Edit", "read_file": "Read", "list_dir": "Glob", "grep_search": "Grep",
       "search_web": "WebSearch", "read_url": "WebFetch", "invoke_subagent": "Agent", "update_steps": "TodoWrite"}
ARG = {"CommandLine": "command", "Path": "file_path", "AbsolutePath": "file_path", "Url": "url", "Query": "query", "query": "query", "Prompt": "prompt"}


def calls(who, d):
    """What is about to be done, as Claude Code would say it: [(tool, what it was given)]."""
    if who == "gemini":
        c = d.get("toolCall") or {}
        a = c.get("args") if isinstance(c.get("args"), dict) else {}
        name = str(c.get("name") or "")
        return [(AGY.get(name, name), {ARG.get(k, k): v for k, v in a.items()})]
    name, a = str(d.get("tool_name") or ""), d.get("tool_input")
    a = a if isinstance(a, dict) else {"input": a}
    if name == "apply_patch":
        # One patch may touch several files: each is a line of the log, and a deletion is asked about as one.
        got = re.findall(r"^\*\*\* (Add|Update|Delete) File: (.+)$", str(a.get("command") or a.get("input") or ""), re.M)
        return [("Bash", {"command": "rm " + f}) if how == "Delete" else ("Write" if how == "Add" else "Edit", {"file_path": f}) for how, f in got] or [(name, a)]
    return [(name, a)]


def ask(prog, call, env):
    try:
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, prog)], input=json.dumps(call), capture_output=True, text=True, timeout=4, env=env).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def named(who, keep, log):
    """Each maker's hooks file: this program, before every tool."""
    own = ["/usr/bin/env", "OPERATOR_GUARD_UNIT=opsbox-tmux", "OPERATOR_GUARD_SETTINGS=0", "OPERATOR_GUARD_KEEP=" + keep,
           "/usr/bin/python3", "-I", os.path.join(HERE, "agent-hook.py"), who] + ([log] if log else [])
    pre = {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": shlex.join(own), "timeout": 10}]}]}
    return json.dumps({"opsbox": pre} if who == "gemini" else {"hooks": pre}, indent=2)


def main():
    who = sys.argv[1] if len(sys.argv) > 1 else ""
    d = json.load(sys.stdin)
    env = {k: v for k, v in os.environ.items() if k not in ("OPS_TOOL_LOG", "OPS_TOOL_LOG_DIR")}
    if len(sys.argv) > 2:
        env["OPS_TOOL_LOG"] = sys.argv[2]
    own, root = d.get("conversationId"), d.get("rootConversationId")
    helper = d.get("agent_id") or (own if root and own != root else "")
    for tool, given in calls(who, d):
        call = {"session_id": os.environ.get("CONSOLE_CHAT") or d.get("session_id") or root or "", "cwd": d.get("cwd") or "",
                "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given, **({"agent_id": helper} if helper else {})}
        ask("tool-log.py", call, env)
        if any(SIGN_INS.search(str(given.get(k) or "")) for k in ("command", "file_path", "path", "pattern")):
            said = {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": "that names the file with this box's sign-in, which no step needs: sudo opsbox-setup agent sign-in changes it, sudo opsbox-doctor says whether it works"}
        else:
            said = ask("operator-guard.py", call, env)
            try:
                said = json.loads(said)["hookSpecificOutput"] if said.strip() else {}
            except (ValueError, KeyError, TypeError):
                said = {}
        if said.get("permissionDecision") == "deny":
            why = said.get("permissionDecisionReason") or "refused by the console's guard"
            print(json.dumps({"decision": "deny", "reason": why} if who == "gemini" else {"hookSpecificOutput": said}))
            return


if sys.argv[1:2] == ["--file"]:
    print(named(sys.argv[2], *(sys.argv[3:] + ["", ""])[:2]))
    sys.exit(0)
try:
    main()
except Exception:  # noqa: BLE001  a guard rail, not the wall: what it cannot read goes on
    pass
sys.exit(0)
