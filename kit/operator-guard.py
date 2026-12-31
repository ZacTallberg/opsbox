#!/usr/bin/env python3
"""The operator's agent may do anything on this box but a short list of things that cannot be undone
and that no request of his has needed (ADR 0040). Claude Code asks this before every tool call; it
answers "deny" with the reason for those, and nothing at all for everything else, so it never slows or
changes an ordinary step. Anything it cannot read is let through: it is a guard rail, not the wall.
  - ending every conversation: `tmux kill-server` on the console's own server, killing tmux itself,
    stopping the backbone's unit;
  - the action log: its hook taken out of ~/.claude/settings.json, the log's append-only mark removed,
    or the log deleted (ADR 0010);
  - deleting under the backup mount (/mnt/nas);
  - formatting, wiping or repartitioning a disk.
It answers one thing more (ADR 0103): a command Claude Code will not run without a person's yes, which
is a delete it cannot check. The operator does not want to be asked (ADR 0021), so the answer was
always no, three minutes later. Here it is no at once, with how to write it. It never says yes.
"""
import json, os, re, sys

LOG_HOOK = "tool-log.py"
SETTINGS = os.path.expanduser("~/.claude/settings.json")
# What differs from one console to the next, set where the hook is named (ADR 0040, amendment):
# the unit that holds the conversations, the folders nothing is deleted under (none: that rule is
# left out), and whether the action log's hook lives in the agent's own settings (a console that
# keeps it in root's managed settings says 0, and the agent's settings are then its own to change).
UNIT = re.escape(os.environ.get("OPERATOR_GUARD_UNIT", "") or "ops-claude-tmux")
KEEP = [re.escape(p.rstrip("/")) for p in os.environ.get("OPERATOR_GUARD_KEEP", "/mnt/nas").split() if p.startswith("/") and len(p) > 1]
KEPT = r"(?:%s)(?![\w.-])" % "|".join(KEEP) if KEEP else r"(?!)"
OWN_SETTINGS = os.environ.get("OPERATOR_GUARD_SETTINGS", "1") != "0"


def deny(why):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": why + " (refused by the console's guard, ADR 0040; "
                                             "if the operator asked for exactly this, tell him it needs his own hand)"}}))
    sys.exit(0)


ASKED = ("Not run: this deletes something the check before it cannot read, and nobody is asked on this console. "
         "Write it so that it can be read: every path out in full, with no variable, $(...), * or bash -c, as a "
         "command of its own (print a mktemp path first, then use it written out). If it cannot be "
         "written that way, leave it and say what you wanted removed.")


def answer_question(data):
    if data.get("tool_name") == "Bash" and data.get("permission_mode") == "bypassPermissions":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                                 "decision": {"behavior": "deny", "message": ASKED}}}))


def live_socket(args):
    """True unless the tmux command names a scratch server of its own (-L name / -S path)."""
    m = re.search(r"\s-L\s*['\"]?([\w.-]+)", args)
    if m:
        return m.group(1) in ("ops", "default", os.environ.get("TERM_TMUX_SOCKET", "ops"))
    m = re.search(r"\s-S\s*['\"]?(\S+)", args)
    if m:
        return m.group(1).rstrip("'\"").endswith(("/ops", "/default"))
    return True


BASH_RULES = [
    (re.compile(r"\b(pkill|killall)\b[^;&|\n]*\btmux\b"), "killing tmux ends every live conversation"),
    (re.compile(r"\bsystemctl\b[^;&|\n]*\b(stop|restart|kill|disable|mask)\b[^;&|\n]*\b%s\b" % UNIT),
     "stopping the backbone ends every live conversation; bring-up restarts it only when its files change"),
    (re.compile(r"\bchattr\b[^;&|\n]*-[a-zA-Z]*a[^;&|\n]*/var/log/opsbox"), "the action log stays append-only (ADR 0010)"),
    (re.compile(r"\b(rm|shred|truncate|unlink)\b[^;&|\n]*/var/log/opsbox"), "the action log is kept (ADR 0010)"),
    (re.compile(r"(>>?|\btee\b(\s+-a)?)\s*/var/log/opsbox"), "the action log is written only by its hook (ADR 0010)"),
    (re.compile(r"\b(rm|shred|unlink|rmdir)\b[^;&|\n]*" + KEPT), "nothing is deleted from the backups"),
    (re.compile(r"\bfind\b[^;&|\n]*" + KEPT + r"[^;&|\n]*(-delete|-exec\s+rm)"), "nothing is deleted from the backups"),
    (re.compile(r"\brsync\b[^;&|\n]*--delete[^;&|\n]*" + KEPT), "nothing is deleted from the backups"),
    (re.compile(r"\b(mkfs(\.\w+)?|mkswap|wipefs|blkdiscard|pvremove|vgremove|lvremove)\b[^;&|\n]*/dev/"),
     "formatting or wiping a disk"),
    (re.compile(r"\b(sgdisk|sfdisk|fdisk|parted)\b(?![^;&|\n]*\s(-l|--list|-d|--dump|-p|--print|print)\b)[^;&|\n]*/dev/"),
     "repartitioning a disk (reading its table with -l or print is fine)"),
    (re.compile(r"\bdd\b[^;&|\n]*\bof=/dev/(nvme|sd|vd|mapper|dm-|ubuntu)"), "writing over a disk"),
    (re.compile(r"((>>?|\btee\b(\s+-a)?)\s*\S*\.claude/settings\.json|\bsed\s+-i[^;&|\n]*\.claude/settings\.json"
                r"|\b(cp|mv|install)\b[^;&|\n]*\.claude/settings\.json['\"]?\s*($|[;&|\n]))"),
     "this agent's Claude Code settings hold the action log's hook: change them with Edit, which is checked"),
]
if not OWN_SETTINGS:
    BASH_RULES.pop()


HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)
QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")


def check_bash(cmd):
    cmd = HEREDOC.sub("<<''", cmd)  # what a heredoc says is text being written, not a command run
    bare = QUOTED.sub("''", cmd)
    for m in re.finditer(r"\btmux\b([^;&|\n]*)\bkill-server\b", bare):
        if live_socket(" " + m.group(1)):
            deny("`tmux kill-server` on the console's own server ends every live conversation; "
                 "a scratch server named with -L <name> is fine")
    for n, (rx, why) in enumerate(BASH_RULES):
        if rx.search(bare if n < 2 else cmd):
            deny(why)


def check_settings(path, ti, tool):
    if not OWN_SETTINGS or os.path.realpath(os.path.expanduser(path)) != os.path.realpath(SETTINGS):
        return
    if tool == "Write":
        text = ti.get("content", "")
    else:
        try:
            text = open(SETTINGS).read()
        except OSError:
            return
        old, new = ti.get("old_string", ""), ti.get("new_string", "")
        text = text.replace(old, new) if ti.get("replace_all") else text.replace(old, new, 1)
    if LOG_HOOK not in text:
        deny("that would take the action log's hook out of ~/.claude/settings.json (ADR 0010)")


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    if data.get("hook_event_name") == "PermissionRequest":
        return answer_question(data)
    tool = data.get("tool_name", "")
    ti = data.get("tool_input") or {}
    if tool == "Bash":
        check_bash(str(ti.get("command", "")))
    elif tool in ("Edit", "Write", "MultiEdit"):
        check_settings(str(ti.get("file_path", "")), ti, tool)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        pass
