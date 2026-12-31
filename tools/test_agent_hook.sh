#!/usr/bin/env bash
# The hook Google's and OpenAI's programs ask before each step (kit/agent-hook.py): what they send reaches
# the action log under the chat's own name, and what the guard refuses is refused in their own format.
#   tools/test_agent_hook.sh
set -euo pipefail
cd "$(dirname "$0")/.."
t=$(mktemp -d); trap 'rm -rf "${t:?}"' EXIT
export CONSOLE_CHAT=chat-1 OPERATOR_GUARD_UNIT=opsbox-tmux OPERATOR_GUARD_SETTINGS=0 OPERATOR_GUARD_KEEP=/mnt/backup
: > "$t/log"
hook() { python3 kit/agent-hook.py "$1" "$t/log" <<< "$2"; }
is() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1"; echo "  got:  $2"; echo "  want: $3"; exit 1; fi; }
last() { tail -1 "$t/log" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["chat"], d["tool"], d["what"], d.get("agent", "-"))'; }
is "Gemini: an ordinary command is let through" "$(hook gemini '{"toolCall":{"name":"run_command","args":{"CommandLine":"ls /srv"}},"conversationId":"a","rootConversationId":"a","cwd":"/w"}')" ""
is "  and is in the log under the chat's name" "$(last)" "chat-1 Bash ls /srv -"
hook gemini '{"toolCall":{"name":"write_file","args":{"Path":"/w/x","Content":"hello"}},"conversationId":"b","rootConversationId":"a"}'
is "Gemini: a helper's new file is logged as a helper's" "$(last)" "chat-1 Write /w/x b"
is "Gemini: ending every conversation is refused" "$(hook gemini '{"toolCall":{"name":"run_command","args":{"CommandLine":"sudo systemctl stop opsbox-tmux"}}}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["decision"])')" deny
is "ChatGPT: an ordinary command is let through" "$(hook chatgpt '{"tool_name":"Bash","tool_input":{"command":"uptime"},"session_id":"z","cwd":"/w"}')" ""
is "  and is in the log under the chat's name" "$(last)" "chat-1 Bash uptime -"
is "ChatGPT: a patch that deletes under the backups is refused" "$(hook chatgpt '{"tool_name":"apply_patch","tool_input":{"command":"*** Begin Patch\n*** Update File: a.py\n@@\n-x\n+y\n*** Delete File: /mnt/backup/one\n*** End Patch"}}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["hookSpecificOutput"]["permissionDecision"])')" deny
is "  and each file it touches is a line of the log" "$(tail -2 "$t/log" | python3 -c 'import json,sys; print("; ".join(json.loads(x)["tool"]+" "+json.loads(x)["what"] for x in sys.stdin))')" "Edit a.py; Bash rm /mnt/backup/one"
no() { hook "$1" "$2" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("decision") or d["hookSpecificOutput"]["permissionDecision"])'; }
is "Gemini: a command that names the sign-in is refused" "$(no gemini '{"toolCall":{"name":"run_command","args":{"CommandLine":"cat ~/.gemini/antigravity-cli/antigravity-oauth-token"}}}')" deny
is "  and so is reading it as a file" "$(no gemini '{"toolCall":{"name":"read_file","args":{"AbsolutePath":"/home/a/.gemini/opsbox-api-key"}}}')" deny
is "ChatGPT: a command that names the sign-in is refused" "$(no chatgpt '{"tool_name":"Bash","tool_input":{"command":"sudo cat /etc/opsbox/agent-signin/codex/auth.json"}}')" deny
is "  and a file that only speaks of it is written" "$(hook gemini '{"toolCall":{"name":"write_file","args":{"Path":"/w/notes.md","Content":"kept in ~/.codex/auth.json"}}}')" ""
is "what it cannot read is let through" "$(hook gemini 'not json'; echo $?)" 0
