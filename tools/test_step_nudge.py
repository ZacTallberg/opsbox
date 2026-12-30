"""The step hook (ADR 0054): it speaks once when three finished steps in a row were each one read,
stays silent when reads shared a step or work came between, refuses a helper's brief that sends it
to read what it already has, and never gets in the way.
  python3 tools/test_step_nudge.py _ops/console/step-nudge.py"""
import json
import os
import subprocess
import sys
import tempfile

HOOK = sys.argv[1]
T = tempfile.mkdtemp(prefix="step-nudge-test-")
ENV = dict(os.environ, HOME=T)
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

assert hook("", raw="not json")[:2] == (0, "") and hook("PostToolUse", path="/no/such/record")[:2] == (0, "")
print("ok: the step hook speaks once for three lone reads, not for shared steps or work, and refuses a brief that re-reads the brief")
