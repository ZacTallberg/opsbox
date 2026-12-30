#!/usr/bin/python3 -I
"""Say so when steps are being spent one read at a time (ADR 0054). A hook on tool calls.

Every step an agent takes re-reads its whole chat, and on 2026-12-19 15% of all steps were a single
read straight after a single read. A hook is not told which step a call belongs to, and Claude Code
starts each call of a step as it arrives, so the clock cannot tell either. The chat's own record
can: every call is written there with the id of the answer it came in. After each call this reads
the end of that record, and when three finished steps in a row were each one read it tells the
agent, in one line, once for those three. The newest answer in the record is left out, because it
may still be gaining calls.

Before a helper is started, it also refuses a brief that sends the helper to read the operator's
brief or the memory index: a helper is given both when it starts.

Before a command that runs a whole test suite, it says in one line what such a run is for
(ADR 0067, 0069): the rule in words alone was read past on 2026-12-23, when seven helpers each ran
the same suite. It never refuses the run.

Nothing else is decided here: any fault prints nothing and exits 0."""
import fcntl
import glob
import hashlib
import json
import os
import re
import sys

TAIL = 262144
READERS = {"cat", "grep", "head", "tail", "ls", "find", "wc", "rg", "cut", "sort", "uniq", "tr", "stat", "du", "file", "jq", "cd", "echo", "true"}
PIECES = re.compile(r"&&|\|\||[;|\n]")
QUIET = re.compile(r"\d?>\s*/dev/null|2>&1")
QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")
HOME = re.escape(os.path.expanduser("~"))
PATH = re.compile(r"(?:~|\$HOME|/home/\w+)/work/CLAUDE\.md|(?:~|\$HOME|%s)/\.claude/projects/[^\s`'\"]*/MEMORY\.md|(?<![\w/.-])MEMORY\.md" % HOME)
VERB = re.compile(r"\b(?:re-?)?(?:read|reading|open|opening|cat|start with|begin with|follow|see|go through|consult|study)\b", re.I)
NOT = re.compile(r"\b(?:not|never|no need|already|without|skip)\b|n't", re.I)
SENTENCE = re.compile(r"[.!?;:](?=\s)|\n")
SAY = ("Usage (ADR 0054): three steps in a row were each a single read. Every step re-reads the whole "
       "chat. Decide what else you need to know and ask for all of it in one step.")
REFUSE = ("A helper is given ~/work/CLAUDE.md and the memory index when it starts (ADR 0054): reading "
          "them again carries them twice through every later step. Take that instruction out of the "
          "brief and start the helper again. (A brief that is about that file, not an order to read "
          "it, can call it \"the operator's brief\" and leave the path out.)")

SUITE = ("Testing (ADR 0067): this runs a whole suite. Name the failure it could catch that the test of "
         "what you changed would not. If you cannot, run that one test file. A ship runs what the "
         "change can break, once; a suite run by default, by each helper, or to be sure is waste.")
WRAP = {"sudo", "nice", "npx", "exec", "time", "bash", "sh", "python3", "python"}


def whole_suite(command):
    """A command one of whose parts runs a test runner with no test named: the whole suite."""
    for piece in PIECES.split(QUOTED.sub("Q", command or "")):
        words = piece.split()
        for i, x in enumerate(words):
            if x[:1] in "<>&" or x[:2] in ("2>", "1>"):
                words = words[:i]
                break
        while words and (words[0] in WRAP or "=" in words[0] or words[0].startswith("-") or words[0].isdigit()):
            words = words[1:]
        if not words:
            continue
        w, named = os.path.basename(words[0]), [x for x in words[1:] if not x.startswith("-")]
        if w == "check-console.sh":
            return True
        if w == "vitest" and not [x for x in named if x != "run"]:
            return True
        if w == "pytest" and not named:
            return True
        if w == "npm" and named in (["test"], ["run", "test"]):
            return True
        if w == "node" and "--test" in words and all(x.endswith("/") or "." not in os.path.basename(x) for x in named):
            return True
    return False


def reads_only(command):
    """A shell command that only looks: every part of it starts with a reader and nothing is written."""
    c = QUOTED.sub(lambda m: m.group(0) if m.group(0)[0] == '"' and ("$(" in m.group(0) or "`" in m.group(0)) else "Q", QUIET.sub(" ", command or ""))
    if not c.strip() or ">" in c or "<<" in c or " -delete" in c or " -exec" in c:
        return False
    for piece in PIECES.split(c):
        words = piece.split()
        while words and (words[0] == "sudo" or "=" in words[0]):
            words = words[1:]
        if not words:
            continue
        w = os.path.basename(words[0])
        if w == "sed":
            if "-n" not in words or any(x.startswith("-i") or x == "--in-place" for x in words):
                return False
        elif w == "git":
            if not any(x in ("log", "status", "diff", "show", "ls-tree", "ls-files", "rev-parse", "branch") for x in words[1:4]):
                return False
        elif w not in READERS:
            return False
    return True


def is_read(tool, ti):
    return tool in ("Read", "Grep", "Glob") or (tool == "Bash" and isinstance(ti, dict) and reads_only(str(ti.get("command") or "")))


def brief_rereads(prompt):
    """True when a brief orders the helper to read what it already has: a verb for reading within
    reach of the path, with no "not" between the start of that verb's own sentence and the verb."""
    for m in PATH.finditer(prompt):
        start = max(prompt.rfind("\n\n", 0, m.start()), m.start() - 200, 0)
        end = prompt.find("\n", m.end())
        around = prompt[start:m.end() + 80 if end < 0 else min(end, m.end() + 80)]
        for v in VERB.finditer(around):
            ends = [s.end() for s in SENTENCE.finditer(around, 0, v.start())]
            if not NOT.search(around, ends[-1] if ends else 0, v.start()):
                return True
    return False


def record(data):
    path = str(data.get("transcript_path") or "")
    if data.get("agent_id"):
        found = glob.glob(os.path.join(os.path.dirname(path), str(data.get("session_id") or ""), "subagents", "agent-%s.jsonl" % data["agent_id"]))
        path = found[0] if found else ""
    return path


def steps(path):
    """The answers in the end of the record, oldest first: [id, calls, reads]. A message from a
    person starts the list again. When the end of the record begins part-way through the chat,
    the oldest answer found may have lost calls to the cut, so it is left out."""
    with open(path, "rb") as f:
        whole = os.path.getsize(path) <= TAIL
        f.seek(0 if whole else os.path.getsize(path) - TAIL)
        lines = f.read().decode("utf-8", "replace").split("\n")[0 if whole else 1:]
    out = []
    for line in lines:
        if '"tool_use"' not in line and '"user"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        m = o.get("message") or {}
        content = m.get("content")
        if o.get("type") == "user":
            if isinstance(content, str) or not any(isinstance(c, dict) and c.get("type") == "tool_result" for c in content or []):
                out, whole = [], True
            continue
        if o.get("type") != "assistant" or not m.get("id"):
            continue
        for c in content or []:
            if isinstance(c, dict) and c.get("type") == "tool_use":
                if not out or out[-1][0] != m["id"]:
                    out.append([m["id"], 0, 0])
                out[-1][1] += 1
                out[-1][2] += 1 if is_read(c.get("name") or "", c.get("input") or {}) else 0
    return out if whole else out[1:]


def told_before(data, ids):
    """Whether any of these steps was spoken of already; they are remembered either way. Calls of
    one step end together: the one that holds the file speaks, the others take it as told."""
    d = os.path.join(os.path.expanduser("~"), ".cache", "step-nudge")
    os.makedirs(d, mode=0o700, exist_ok=True)
    who = "%s:%s" % (data.get("session_id") or "", data.get("agent_id") or "")
    fd = os.open(os.path.join(d, hashlib.sha1(who.encode()).hexdigest()[:24]), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        before = f.read(4096).split()
        f.seek(0)
        f.truncate()
        f.write(" ".join(ids))
    return bool(set(before) & set(ids))


def main():
    data = json.load(sys.stdin)
    event, tool, ti = data.get("hook_event_name") or "", data.get("tool_name") or "", data.get("tool_input")
    if not isinstance(ti, dict):
        ti = {}
    if event == "PreToolUse":
        if tool in ("Agent", "Task") and (ti.get("subagent_type") or "general-purpose") in ("general-purpose", "fork") and brief_rereads(str(ti.get("prompt") or "")):
            sys.stderr.write(REFUSE + "\n")
            return 2
        if tool == "Bash" and whole_suite(str(ti.get("command") or "")):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": SUITE}}))
        return 0
    if event != "PostToolUse":
        return 0
    done = steps(record(data))[:-1]
    last = done[-3:]
    if len(last) == 3 and all((calls, reads) == (1, 1) for _, calls, reads in last) and not told_before(data, [s[0] for s in last]):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": SAY}}))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        code = 0
    sys.exit(code)
