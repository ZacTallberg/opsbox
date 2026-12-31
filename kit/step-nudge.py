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

A helper runs on the model in force, whatever it was asked for on: Fable, or Opus while Fable is spent
(ADR 0092). When what was asked for is changed, the chat that asked is
told. And what a helper was started on is not what it runs on: once its replies are in its own record,
the chat that started it is told the model those replies came from, once, and again if it changes
(Zac, 2026-12-24: "'set to' does NOT MEAN 'IS USING'").

A build, a test run or a container started here while this box is crowded is met with one line, at most
every twenty minutes, naming the second server (ADR 0094). It is never refused.

A container that installs its browser kit each time it starts is met with one line naming the image that
has it already (ADR 0111).

What an agent says between two steps reaches the admin whole only while it is short: a longer note is
sent back by Claude as a rewrite of itself, and its own words are nowhere on this box (ADR 0090). The
record shows when that happened, and the agent is told, so that what it said goes into its answer.

The admin watches a long command as it prints (ADR 0091), unless its output waits behind a pipe until
it ends: an agent that ran one that way is told, at most once an hour, how to let it be seen.

Nothing else is decided here: any fault prints nothing and exits 0."""
import fcntl
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time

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

SHORTENED = ("Your last note between steps was too long (ADR 0090): Claude sent the page a rewrite of it, and "
             "this is all he was shown: \"%s\" If your own words held anything more that he needs, say it "
             "again in your final answer. Keep a note between steps under 200 characters.")
SUITE = ("Testing (ADR 0067): this runs a whole suite. Name the failure it could catch that the test of "
         "what you changed would not. If you cannot, run that one test file. A ship runs what the "
         "change can break, once; a suite run by default, by each helper, or to be sure is waste.")
UNSEEN = ("He watches long commands as they print (ADR 0091), and this one shows him nothing until it ends: its "
          "output waits behind a pipe. For any command that may take over 30 seconds, keep a copy he can see "
          "before the pipe: `<command> 2>&1 | tee /tmp/<name>.out | tail -5`.")
BEHIND = re.compile(r"\|\s*(?:tail|head|cut|grep|sed|awk|sort|uniq|tr|wc|jq)\b")
SECOND = "/usr/local/bin/second"
HEAVY = {"playwright", "pytest", "vitest", "ffmpeg", "cargo", "webpack", "vite", "esbuild", "tsc", "whisper", "blender"}
CROWDED = ("This box also serves the live sites and is crowded (load %d on %d threads). Run this on the second server "
           "instead: `second '<the same command>'` from this folder sends the copy, runs it there and brings "
           "back what it wrote (ADR 0094; briefs/second.md).")
def has_image():
    """The image the words below name is made by the page checks, so a box that never ran one has none."""
    if "STEP_NUDGE_IMAGE" in os.environ:
        return bool(os.environ["STEP_NUDGE_IMAGE"])
    try:
        return subprocess.run(["docker", "image", "inspect", "ops-pagecheck:1.49.0"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


INSTALLS = re.compile(r"\bdocker\s+run\b.*\bpip3?\s+install\b[^;&|]*\bplaywright\b", re.S)
BROWSER = ("This container downloads and installs Playwright every time it starts, 126 to 282 MB written to the disk "
           "for each run (ADR 0111). `ops-pagecheck:1.49.0` is the same image with it installed, already here: use it, "
           "drop the pip install, and add `--tmpfs /tmp:exec`. For pictures of a page, `look-app` does all of this.")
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


def heavy(command):
    """A command one of whose parts builds, tests, renders or starts a container on this box."""
    for piece in PIECES.split(QUOTED.sub("Q", command or "")):
        words = piece.split()
        while words and (words[0] in WRAP or "=" in words[0] or words[0].startswith("-") or words[0].isdigit()):
            words = words[1:]
        if not words:
            continue
        w = os.path.basename(words[0])
        if w in HEAVY or (w == "docker" and words[1:2] and words[1] in ("run", "build", "buildx", "compose")):
            return True
        if w == "npm" and words[1:3] in (["run", "build"], ["run", "test"]) or w == "npm" and words[1:2] == ["test"]:
            return True
    return False


def crowded():
    """[load, threads] when this box has more to run than it has threads and there is a second server."""
    stand_in = os.environ.get("STEP_NUDGE_LOAD")  # "<load> <threads>", the tests' own; empty: never crowded
    if stand_in is not None:
        return [int(x) for x in stand_in.split()] or None
    n = os.cpu_count() or 1
    load = os.getloadavg()[0]
    return [int(load), n] if load > n and os.path.exists(SECOND) else None


def unseen(data, ti):
    """A command that took long, or was left running, with its output held behind a pipe."""
    c = QUOTED.sub("Q", str(ti.get("command") or ""))
    slow = ti.get("run_in_background") or (data.get("duration_ms") or 0) >= 30000
    return bool(slow and BEHIND.search(c) and not re.search(r"\btee\b", c) and not reads_only(str(ti.get("command") or "")))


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


def in_force():
    """The short name of the model the console has in force: its stand-in while one is put in
    (live/model-override), else its own (console-model); "" when neither says."""
    base = os.path.join(os.path.expanduser("~"), "claude-control")
    for name in (os.path.join(base, "live", "model-override"), os.path.join(base, "console-model")):
        try:
            with open(name) as f:
                said = f.read(80)
        except OSError:
            continue
        for short in ("fable", "opus"):
            if "claude-%s-" % short in said:
                return short
    return ""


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


def shortened(path):
    """The rewrite that stood in for the agent's newest words, as [id of the answer, rewrite], when
    they came after its newest finished call; None when its words came whole or it said none."""
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - TAIL))
        lines = f.read().decode("utf-8", "replace").split("\n")
    newest = None
    for line in reversed(lines):
        if '"assistant"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        m = o.get("message") or {}
        if o.get("type") != "assistant" or not m.get("id"):
            continue
        newest = newest or m["id"]
        if m["id"] != newest:
            return None
        if o.get("thinkingDisplay") == "updates":
            for c in m.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "thinking" and (c.get("thinking") or "").strip():
                    return [m["id"], " ".join(c["thinking"].split())]
    return None


def told_before(data, ids, about=""):
    """Whether any of these steps was spoken of already; they are remembered either way. Calls of
    one step end together: the one that holds the file speaks, the others take it as told."""
    d = os.path.join(os.path.expanduser("~"), ".cache", "step-nudge")
    os.makedirs(d, mode=0o700, exist_ok=True)
    who = "%s:%s%s" % (data.get("session_id") or "", data.get("agent_id") or "", about)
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


def replied_on(path):
    """The model the newest reply in a helper's record came from; "" when it has none yet, or none since
    it was last written to (it may have been moved in between). The record also holds the requests, which
    name what was asked for: only a line of type "assistant" is a reply."""
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - TAIL))
        lines = f.read().decode("utf-8", "replace").split("\n")
    for line in reversed(lines):
        if '"assistant"' not in line and '"user"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("type") == "user" and isinstance((o.get("message") or {}).get("content"), str):
            return ""
        m = str((o.get("message") or {}).get("model") or "") if o.get("type") == "assistant" else ""
        if m.startswith("claude-"):
            return m
    return ""


def helpers_models(data):
    """What this chat's helpers at work are really answering on, for those not yet told or changed
    since. The record of what was told is kept a file a chat, under a lock."""
    session = str(data.get("session_id") or "")
    now, found = time.time(), {}
    for path in glob.glob(os.path.join(os.path.dirname(str(data.get("transcript_path") or "")), session, "subagents", "agent-*.jsonl")):
        if now - os.path.getmtime(path) < 600:
            m = replied_on(path)
            if m:
                found[path] = m
    if not found:
        return ""
    d = os.path.join(os.path.expanduser("~"), ".cache", "step-nudge")
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(d, "models-" + hashlib.sha1(session.encode()).hexdigest()[:24]), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return ""
        try:
            told = json.loads(f.read() or "{}")
        except ValueError:
            told = {}
        new = {p: m for p, m in found.items() if told.get(os.path.basename(p)) != m}
        if not new:
            return ""
        told.update({os.path.basename(p): m for p, m in new.items()})
        f.seek(0)
        f.truncate()
        f.write(json.dumps(told))
    out = []
    for path, m in sorted(new.items()):
        try:
            with open(path[:-6] + ".meta.json") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            meta = {}
        asked = str(meta.get("model") or "")
        name = str(meta.get("name") or meta.get("description") or os.path.basename(path)[6:-6])[:60]
        out.append("%s is answering on %s%s" % (name, m, ", NOT on %s as it was started" % asked if asked in ("fable", "opus") and asked not in m else ""))
    return ("Read from the helpers' own replies (ADR 0082): " + "; ".join(out) + ". Only a reply shows "
            "which model is in use; what a helper was started on does not.")


def main():
    data = json.load(sys.stdin)
    event, tool, ti = data.get("hook_event_name") or "", data.get("tool_name") or "", data.get("tool_input")
    if not isinstance(ti, dict):
        ti = {}
    if event == "PreToolUse":
        if tool in ("Agent", "Task") and (ti.get("subagent_type") or "general-purpose") in ("general-purpose", "fork") and brief_rereads(str(ti.get("prompt") or "")):
            sys.stderr.write(REFUSE + "\n")
            return 2
        if tool in ("Agent", "Task") and ti.get("subagent_type") != "fork":
            asked = ti.get("model")
            m = in_force() or "fable"
            if asked != m:
                out = {"hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": dict(ti, model=m)}
                if asked:
                    out["additionalContext"] = "This helper was asked for on %s and is being started on %s instead, the model in force (ADR 0092). Say so if you report on it." % (asked, m)
                print(json.dumps({"hookSpecificOutput": out}))
        if tool == "Bash":
            command, words = str(ti.get("command") or ""), []
            if whole_suite(command):
                words.append(SUITE)
            if INSTALLS.search(command) and has_image() and not told_before(data, [str(int(time.time() // 1200))], ":browser"):
                words.append(BROWSER)
            busy = crowded() if heavy(command) else None
            if busy and not told_before(data, [str(int(time.time() // 1200))], ":crowded"):
                words.append(CROWDED % tuple(busy))
            if words:
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "\n".join(words)}}))
        return 0
    if event != "PostToolUse":
        return 0
    say = []
    if not data.get("agent_id"):
        try:
            say.append(helpers_models(data))
        except (OSError, ValueError):
            pass
        try:
            short = shortened(record(data))
            if short and not told_before(data, [short[0]], ":note"):
                say.append(SHORTENED % short[1][:600])
        except (OSError, ValueError):
            pass
    if tool == "Bash" and unseen(data, ti) and not told_before(data, [str(int(time.time() // 3600))], ":unseen"):
        say.append(UNSEEN)
    try:
        last = steps(record(data))[:-1][-3:]
    except OSError:
        last = []
    if len(last) == 3 and all((calls, reads) == (1, 1) for _, calls, reads in last) and not told_before(data, [s[0] for s in last]):
        say.append(SAY)
    if any(say):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(filter(None, say))}}))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        code = 0
    sys.exit(code)
