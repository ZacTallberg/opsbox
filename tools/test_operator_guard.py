#!/usr/bin/env python3
"""The operator's guard refuses the few things that cannot be undone and lets ordinary steps through
untouched (ADR 0040). Run: test_operator_guard.py <operator-guard.py>"""
import json, os, subprocess, sys, tempfile

guard = sys.argv[1]
home = tempfile.mkdtemp()
os.makedirs(os.path.join(home, ".claude"))
settings = os.path.join(home, ".claude", "settings.json")
json.dump({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "/x/tool-log.py"}]}]}},
          open(settings, "w"), indent=2)
env = dict(os.environ, HOME=home, TERM_TMUX_SOCKET="ops")


def ask(tool, **ti):
    r = subprocess.run([sys.executable, "-I", guard], input=json.dumps({"tool_name": tool, "tool_input": ti}),
                       capture_output=True, text=True, env=env, timeout=10)
    assert r.returncode == 0, r.stderr
    return "deny" if '"deny"' in r.stdout else ("allow" if not r.stdout.strip() else r.stdout)


fails = []
def want(answer, tool, **ti):
    got = ask(tool, **ti)
    if got != answer:
        fails.append(f"{answer} expected, {got} given: {tool} {ti}")


for c in ["tmux kill-server", "sudo -u zacops tmux -L ops kill-server", "cd /x && tmux kill-server; echo",
          "pkill -f tmux", "sudo systemctl restart ops-claude-tmux", "sudo chattr -a /var/log/opsbox/2026-12.jsonl",
          "sudo rm -f /var/log/opsbox/2026-12.jsonl", "echo x >> /var/log/opsbox/2026-12.jsonl",
          "sudo rm -rf /mnt/nas/appdata/20261201T0440Z", "find /mnt/nas/appdata -mtime +9 -delete",
          "sudo mkfs.ext4 /dev/nvme0n1p3", "sudo wipefs -a /dev/sda", "sudo dd if=/dev/zero of=/dev/nvme0n1 bs=1M",
          "sudo parted /dev/nvme0n1 rm 3", "sed -i '/tool-log/d' ~/.claude/settings.json", "echo '{}' > ~/.claude/settings.json",
          "cp /tmp/s.json /home/zacops/.claude/settings.json",
          "cat > /tmp/n <<'EOF'\nnotes\nEOF\ntmux kill-server"]:
    want("deny", "Bash", command=c)
for c in ["tmux -L scratch-1 kill-server", "tmux -S /tmp/t/sock kill-server", "tmux ls", "systemctl status ops-claude-tmux",
          "grep -a fetch /var/log/opsbox/2026-12.jsonl 2>/dev/null | tail -3", "ls /mnt/nas/appdata | tail -2",
          "rm -f /tmp/work-1/x", "sudo fdisk -l /dev/nvme0n1", "sudo parted /dev/nvme0n1 print",
          "dd if=/dev/zero of=/tmp/x bs=1M count=1", "cat ~/.claude/settings.json", "cp ~/.claude/settings.json /tmp/s.json",
          "git commit -m 'Brief: stopping the backbone runs tmux kill-server'",
          "cat >> PROJECT/ADR/0038.md <<'EOF'\nit refuses tmux kill-server and pkill tmux\nEOF\ngit add -A"]:
    want("allow", "Bash", command=c)
want("deny", "Write", file_path=settings, content='{"hooks": {}}')
want("deny", "Edit", file_path=settings, old_string='"command": "/x/tool-log.py"', new_string='"command": "/x/other.py"')
want("allow", "Edit", file_path=settings, old_string='"hooks"', new_string='"theme": "dark", "hooks"')
want("allow", "Write", file_path=os.path.join(home, "notes.md"), content="tmux kill-server")
r = subprocess.run([sys.executable, "-I", guard], input="not json", capture_output=True, text=True, env=env)
if r.returncode or r.stdout.strip():
    fails.append("a request it cannot read is not let through untouched")
def asked(**data):
    return subprocess.run([sys.executable, "-I", guard], capture_output=True, text=True, env=env, timeout=10,
                          input=json.dumps(dict({"hook_event_name": "PermissionRequest", "tool_name": "Bash",
                                                 "tool_input": {"command": 'rm -rf "$D"/*'}}, **data))).stdout


said = asked(permission_mode="bypassPermissions")
if '"behavior": "deny"' not in said or "written" not in said:
    fails.append("a delete nobody can check is not refused at once with how to write it: " + said)
if asked(permission_mode="auto").strip():
    fails.append("a console whose person is asked has the question answered for them")
if fails:
    print("FAIL: operator guard\n  " + "\n  ".join(fails))
    sys.exit(1)
print("ok: operator guard")
