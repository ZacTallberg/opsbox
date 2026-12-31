"""The step hook (ADR 0054): it speaks once when three finished steps in a row were each one read,
stays silent when reads shared a step or work came between, refuses a helper's brief that sends it
to read what it already has, and never gets in the way.
  python3 tools/test_step_nudge.py _ops/console/step-nudge.py"""
import json
import time
import os
import subprocess
import sys
import tempfile

HOOK = sys.argv[1]
T = tempfile.mkdtemp(prefix="step-nudge-test-")
ENV = dict(os.environ, HOME=T, STEP_NUDGE_LOAD="")
READ = ("Read", {"file_path": "/tmp/a"})
GREP = ("Bash", {"command": "cd /srv && grep -n \"a\\|b; c > d\" a.py | head -3; sudo cat /etc/hostname 2>/dev/null"})
SHIP = ("Bash", {"command": "grep -c x a.py; ship tally"})
WRITE = ("Bash", {"command": "cat > /tmp/a <<'EOF'\nx\nEOF"})


def record(name, *steps):
    """A chat's record: each step is the calls of one answer, written one block a line as Claude
    Code does; the string "person" is a message from the operator."""
    path, n = os.path.join(T, name + ".jsonl"), 0
    with open(path, "w") as f:
        f.write("a first line the hook may meet cut in half\n")
        for i, calls in enumerate(steps):
            if calls == "person":
                f.write(json.dumps({"type": "user", "message": {"content": "and now?"}}) + "\n")
                continue
            for tool, ti in calls:
                n += 1
                f.write(json.dumps({"type": "assistant", "message": {"id": "msg_%d" % i, "content": [{"type": "tool_use", "id": "toolu_%d" % n, "name": tool, "input": ti}]}}) + "\n")
                f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_%d" % n, "content": "ok"}]}}) + "\n")
    return path


def hook(event, tool="Read", ti=None, path="", chat="c", raw=None):
    body = raw if raw is not None else json.dumps({"hook_event_name": event, "tool_name": tool, "tool_input": ti or {}, "session_id": chat, "transcript_path": path})
    r = subprocess.run([sys.executable, "-I", HOOK], input=body, capture_output=True, text=True, env=ENV, timeout=10)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def said(name, *steps):
    code, out, _ = hook("PostToolUse", path=record(name, *steps), chat=name)
    assert code == 0, name
    return out


# Three lone reads and the step now running: the note, and once only for those three.
lone = ([READ], [GREP], [READ], [READ])
assert "ADR 0054" in json.loads(said("lone", *lone))["hookSpecificOutput"]["additionalContext"]
assert said("lone", *lone) == "" and said("lone", *lone, [GREP]) == "", "it said so again for the same steps"
# The newest answer in the record may still be gaining calls: three lone reads are not yet three finished.
assert said("open", [READ], [GREP], [READ]) == ""
# Reads that shared a step, work between reads, a write that begins with `cat`, a word from the operator.
assert said("shared", [READ], [READ, GREP], [READ], [READ], [READ]) == ""
assert said("working", [READ], [SHIP], [READ], [GREP], [READ]) == ""
assert said("writing", [READ], [GREP], [WRITE], [READ]) == ""
assert said("turns", [READ], [GREP], "person", [READ], [READ]) == ""

# A record longer than the hook reads: the oldest answer it finds may have lost a call to the cut.
big = ("Bash", {"command": "ship tally " + "x" * 300000})
assert said("cut", [big, READ], [READ], [GREP], [READ]) == ""

for brief in ("Read `/home/zacops/work/CLAUDE.md` first, then fix the page.", "Start by reading ~/work/CLAUDE.md.",
              "Change no files. Do not ship. Read ~/work/CLAUDE.md first.", "Read %s/.claude/projects/-x/memory/MEMORY.md first." % T,
              "Read ~/work/briefs/console.md and ~/work/CLAUDE.md first.", "~/work/CLAUDE.md is the brief: read it first."):
    code, _, err = hook("PreToolUse", "Agent", {"prompt": brief})
    assert code == 2 and "helper is given" in err, brief
for brief in ("You have ~/work/CLAUDE.md; do not re-read it.", "There is no need to read ~/work/CLAUDE.md: you have it.",
              "Read the repository's own `CLAUDE.md` and `README.md` first.", "Fix the typo in /home/zacops/work/ops/CLAUDE.md."):
    assert hook("PreToolUse", "Agent", {"prompt": brief})[0] == 0, brief

# A whole suite is spoken to before it runs and never refused; a named test file is not (ADR 0067).
for cmd in ("cd /x && npx vitest run 2>&1 | tail -5", "node --test tools/sim/test/ > /tmp/o 2>&1", "nice -n 10 tools/check-console.sh"):
    code, out, _ = hook("PreToolUse", "Bash", {"command": cmd})
    assert code == 0 and "ADR 0067" in out, cmd
for cmd in ("npx vitest run src/table.test.ts", "node --test tools/sim/test/grow.test.mjs", "grep -n vitest package.json", "tools/ship-console.sh kit"):
    assert hook("PreToolUse", "Bash", {"command": cmd})[:2] == (0, ""), cmd

# On a crowded box a build, a test run or a container is told of the second server, once in a while and
# never refused; what already goes there, what only reads, and a box with room are left alone (ADR 0094).
ENV["STEP_NUDGE_LOAD"] = "70 12"
for i, cmd in enumerate(("docker run --rm x", "cd /x && npx vitest run src/a.test.ts", "sudo docker build -t a .", "npm run build 2>&1 | tee /tmp/o")):
    code, out, _ = hook("PreToolUse", "Bash", {"command": cmd}, chat="busy%d" % i)
    assert code == 0 and "ADR 0094" in out and "70 on 12" in out, cmd
    assert hook("PreToolUse", "Bash", {"command": cmd}, chat="busy%d" % i)[:2] == (0, ""), "said twice: " + cmd
for cmd in ("second 'npx vitest run src/a.test.ts'", "ship tally", "docker ps", "grep -rn 'docker run' .", "ssh second docker run x"):
    assert hook("PreToolUse", "Bash", {"command": cmd}, chat="calm")[:2] == (0, ""), cmd
ENV["STEP_NUDGE_LOAD"] = ""
assert hook("PreToolUse", "Bash", {"command": "docker run --rm x"}, chat="room")[:2] == (0, "")

# A container that installs its browser kit at every start is told of the image that has it (ADR 0111).
PIP = "docker run --rm -v /w:/w mcr.microsoft.com/playwright/python:v1.49.0-noble bash -c 'pip install -q playwright==1.49.0 2>/dev/null; python /w/s.py'"
ENV["STEP_NUDGE_IMAGE"] = ""
assert hook("PreToolUse", "Bash", {"command": PIP}, chat="none")[:2] == (0, ""), "told of an image this box does not have"
ENV["STEP_NUDGE_IMAGE"] = "yes"
for i, cmd in enumerate((PIP, "cd /x && sudo " + PIP, "second \"%s\"" % PIP)):
    assert "ops-pagecheck:1.49.0" in hook("PreToolUse", "Bash", {"command": cmd}, chat="pip%d" % i)[1], cmd
    assert hook("PreToolUse", "Bash", {"command": cmd}, chat="pip%d" % i)[:2] == (0, ""), "said twice: " + cmd
for cmd in ("docker run --rm -v /w:/w ops-pagecheck:1.49.0 python /w/s.py", "docker run --rm x pip install pillow; echo playwright"):
    assert hook("PreToolUse", "Bash", {"command": cmd}, chat="made")[:2] == (0, ""), cmd

# A helper runs on the model in force, whatever it was asked for on: Fable, or Opus while Fable is spent
# (ADR 0092).
live = os.path.join(ENV["HOME"], "claude-control", "live")
os.makedirs(live, exist_ok=True)
with open(os.path.join(live, "usage.json"), "w") as f:
    json.dump({"tok": "x", "windows": {"fable": {"used": 0.1}}}, f)
def helper(**ti):
    out = hook("PreToolUse", "Agent", dict({"prompt": "Fix the page."}, **ti))[1]
    return json.loads(out)["hookSpecificOutput"]["updatedInput"] if out else None
for asked in ({}, {"model": "haiku"}, {"model": "opus"}, {"subagent_type": "Explore"}):
    assert helper(**asked) == dict({"prompt": "Fix the page."}, **dict(asked, model="fable")), asked
assert helper(model="fable") is None and helper(subagent_type="fork") is None
assert "asked for on haiku" in hook("PreToolUse", "Agent", {"prompt": "Fix it.", "model": "haiku"})[1]
with open(os.path.join(live, "model-override"), "w") as f:
    f.write("claude-opus-5-6\n")
assert helper()["model"] == "opus" and helper(model="fable")["model"] == "opus"
os.remove(os.path.join(live, "model-override"))

# The chat is told what a helper's replies came from, not what it was started on: nothing before the first
# reply, a plain "NOT" when the two differ, once, and again when it changes (ADR 0082).
subs = os.path.join(T, "lead", "subagents")
os.makedirs(subs)
def reply(model):
    with open(os.path.join(subs, "agent-a1.jsonl"), "a") as f:
        f.write(json.dumps({"type": "assistant", "message": {"id": "m", "model": model, "content": []}}) + "\n")
def told():
    out = hook("PostToolUse", path=os.path.join(T, "lead.jsonl"), chat="lead")[1]
    return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""
with open(os.path.join(subs, "agent-a1.meta.json"), "w") as f:
    json.dump({"name": "door", "model": "fable"}, f)
reply("<synthetic>")
assert told() == ""
reply("claude-opus-5-6")
assert "door is answering on claude-opus-5-6, NOT on fable" in told() and told() == ""
with open(os.path.join(subs, "agent-a1.jsonl"), "a") as f:
    f.write(json.dumps({"type": "user", "message": {"content": "carry on"}}) + "\n")
    f.write(json.dumps({"type": "api-request", "model": "claude-fable-5-2"}) + "\n")
assert told() == "", "a request, or a reply from before it was written to, was taken for a reply"
reply("claude-fable-5-2")
now = told()
assert "door is answering on claude-fable-5-2" in now and "NOT on" not in now, now

# A note Claude shortened before it was sent (ADR 0090): the agent is told once, with what was shown.
def noted(name, *rows):
    p = os.path.join(T, name + ".jsonl")
    with open(p, "w") as f:
        for mid, blocks, extra in rows:
            f.write(json.dumps(dict({"type": "assistant", "message": {"id": mid, "content": blocks}}, **extra)) + "\n")
    out = hook("PostToolUse", path=p, chat=name)[1]
    return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""
RUN = [{"type": "tool_use", "id": "toolu_x", "name": "Bash", "input": {"command": "ship tally"}}]
REWRITE = ("m1", [{"type": "thinking", "thinking": "Found it:\nthe page cuts it."}], {"thinkingDisplay": "updates"})
assert "Found it: the page cuts it." in noted("short", REWRITE, ("m1", RUN, {})) and noted("short", REWRITE, ("m1", RUN, {})) == ""
assert noted("whole", ("m1", [{"type": "text", "text": "Found it."}], {}), ("m1", RUN, {})) == ""
assert noted("quiet", ("m1", [{"type": "thinking", "thinking": ""}], {"thinkingDisplay": "updates"}), ("m1", RUN, {})) == ""
assert noted("older", REWRITE, ("m1", RUN, {}), ("m2", RUN, {})) == ""

# A long command whose output waits behind a pipe (ADR 0091): said once, and not of one that keeps a copy.
def ran(chat, command, ms=0, **ti):
    return "tee" in hook("PostToolUse", raw=json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": chat, "duration_ms": ms,
                                                       "tool_input": dict(ti, command=command), "transcript_path": "/no/such/record"}))[1]
assert ran("held", "ship tally 2>&1 | tail -3", 57000) and not ran("held", "ship tally 2>&1 | tail -3", 57000)
assert ran("left", "ship tally | tail -3", 40, run_in_background=True)
assert not any((ran("quick", "ship tally | tail -3", 900), ran("copied", "ship tally | tee /tmp/a.out | tail -3", 57000), ran("plain", "ship tally", 57000)))

assert hook("", raw="not json")[:2] == (0, "") and hook("PostToolUse", path="/no/such/record")[:2] == (0, "")
print("ok: the step hook speaks once for three lone reads, not for shared steps or work, and refuses a brief that re-reads the brief")
