#!/usr/bin/env bash
# Launch wrapper run INSIDE the tmux session as the window's command (TERM_CMD).
#
# Two jobs:
#  1. Keep Claude alive across exits (respawn loop) so the tmux window — and thus the
#     session — never dies on a crash/usage-limit/`/exit`.
#  2. Pick the conversation. It never picks up "the latest one in this cwd", which can be
#     another chat's conversation in the same folder. Only these continue one:
#       - a restart inside this window after claude exits: the conversation it was running;
#       - CC_SESSION_ID from the environment: the console opens every chat's window with the
#         id of its conversation, resumed if it has a record, new under that id if not;
#       - CC_RESUME_ID from the environment.
#     (The force-new and resume-id markers of the one-window console are still honoured for a
#     window started without an id.)
#
# Each admin has their own tmux session, `u-<name>`, and each chat its own window in
# it, which keeps running while the admin looks at another chat (docs/ADR/0006). The window carries
# its conversation id in the tmux window option @conv. The session's first window, started with
# no id, opens the chat that was last on screen (live/<session>.id), and every conversation is
# recorded as owned by the session that started it (owners/<id>).
#
# Claude runs in the FOREGROUND (not backgrounded) so it owns the controlling tty and its
# interactive TUI receives keyboard input correctly.
set -u
CLAUDE="${CLAUDE_BIN:-/usr/bin/claude}"
STATE="${CONSOLE_STATE_DIR:-$HOME/claude-control}"
LIVE="$STATE/live"
OWNERS="$STATE/owners"
mkdir -p "$LIVE" "$OWNERS"
S="$(tmux display-message -p '#S' 2>/dev/null || echo '?')"
FLAG="$LIVE/$S.force-new"
RESUME_MARK="$LIVE/$S.resume-id"
admin=""
case "$S" in u-*) admin="${S#u-}" ;; esac
fast=0
cur=""
if [ -n "$admin" ] && [ -s "$LIVE/$S.id" ]; then
  cur="$(head -c 64 "$LIVE/$S.id" | tr -dc '0-9a-fA-F-')"
fi
note=()
if [ -n "$admin" ]; then
  # Name who this window belongs to. Only the operator can sign in to this console
  # (console/studio/views.py: OPERATOR_USERNAME, superuser only).
  note=(--append-system-prompt "This console window is the operator '$admin''s session; every message in it comes from them.")
fi

# Folders outside the work folder that the agent reads and writes as a matter of course (the
# operator's uploads, the outbox): named here so the file tools need no permission for them.
dirs=()
for d in ${CC_ADD_DIRS:-}; do [ -d "$d" ] && dirs+=(--add-dir "$d"); done

noask=()
off="${CC_DISALLOWED_TOOLS-AskUserQuestion,EnterPlanMode,ExitPlanMode}"
[ -n "$off" ] && noask=(--disallowedTools "$off")

while true; do
  # Name THIS window's conversation at launch, so the control plane maps windows to
  # conversations reliably (claude doesn't hold the .jsonl fd open, and mtime is ambiguous once
  # several conversations exist).
  slug="$(pwd | sed 's#[/.]#-#g')"
  proj="$HOME/.claude/projects/$slug"
  id=""
  if [ -n "${CC_RESUME_ID:-}" ]; then
    id="$CC_RESUME_ID"
    set -- --resume "$id"                   # this session owns a specific conversation
  elif [ -n "${CC_SESSION_ID:-}" ]; then
    id="$CC_SESSION_ID"
    if [ -f "$proj/$id.jsonl" ]; then set -- --resume "$id"; else set -- --session-id "$id"; fi
  elif [ -e "$FLAG" ]; then
    rm -f "$FLAG"
    # Deliberate fresh start. Choose the id here and record it below, so the console shows this
    # new, empty conversation at once instead of the previous one until the first message.
    id="$(cat /proc/sys/kernel/random/uuid)"
    set -- --session-id "$id"
  elif [ -s "$RESUME_MARK" ]; then
    want="$(head -c 64 "$RESUME_MARK" | tr -dc '0-9a-fA-F-')"
    rm -f "$RESUME_MARK"
    if [ -n "$want" ] && [ -f "$proj/$want.jsonl" ]; then
      id="$want"
      set -- --resume "$id"
    else
      id="$(cat /proc/sys/kernel/random/uuid)"
      set -- --session-id "$id"
    fi
  elif [ -n "$cur" ] && [ -f "$proj/$cur.jsonl" ]; then
    id="$cur"
    set -- --resume "$id"
  else
    id="$(cat /proc/sys/kernel/random/uuid)"
    set -- --session-id "$id"
  fi
  cur="$id"
  if [ -n "$id" ]; then
    if [ -n "${TMUX_PANE:-}" ]; then
      tmux set-option -w -t "$TMUX_PANE" @conv "$id" 2>/dev/null
      # The sidecar names the chat on screen; a chat restarting in the background leaves it alone.
      [ "$(tmux display-message -p -t "$TMUX_PANE" '#{window_active}' 2>/dev/null)" = 1 ] && printf '%s\n' "$id" > "$LIVE/$S.id"
    else
      printf '%s\n' "$id" > "$LIVE/$S.id"
    fi
    [ -e "$OWNERS/$id" ] || printf '%s\n' "$S" > "$OWNERS/$id"
  fi
  # Start on a clean screen. The console reads this screen to tell what the agent is doing, and
  # text left from the last run in this window is not this run's state.
  clear 2>/dev/null; [ -n "${TMUX_PANE:-}" ] && tmux clear-history -t "$TMUX_PANE" 2>/dev/null

  # Permissions come from CC_CLAUDE_FLAGS, which the units set from OPSBOX_CLAUDE_FLAGS in
  # /etc/opsbox/opsbox.env (docs/ADR/0001). Nothing on the box refuses an action; every action is
  # written to a log the agent cannot rewrite (docs/ADR/0010).
  # The tools that stop a turn on a dialog only the terminal can answer (a multiple-choice
  # question, a plan to approve) are off: the operator approves nothing in this console, and the
  # agent asks in plain words when it has to (docs/ADR/0006). CC_DISALLOWED_TOOLS="" turns that off.
  # The agent's commands can tell which chat they belong to: `chatwork` gives each chat its own
  # working copy and `ship` records who shipped.
  export CONSOLE_CHAT="$id"
  start=$(date +%s)
  # One model for everything (docs/ADR/0005): the main agent, and through the units'
  # ANTHROPIC_*_MODEL / CLAUDE_CODE_SUBAGENT_MODEL, every model Claude Code would otherwise
  # pick for itself. Effort is set with the flag, not with emphatic words in the brief.
  "$CLAUDE" --model "${CC_MODEL:-fable}" --effort "${CC_EFFORT:-high}" ${CC_CLAUDE_FLAGS:---permission-mode auto} "${dirs[@]}" "${noask[@]}" "${note[@]}" "$@"
  code=$?
  dur=$(( $(date +%s) - start ))

  if [ "$dur" -lt 5 ]; then fast=$((fast+1)); else fast=0; fi
  if [ "$fast" -ge 3 ]; then
    printf '\r\n\033[31m[claude exited %s× within 5s (code %s) — check credentials / usage limit.\r\n Retrying in 30s; press any key to retry now.]\033[0m\r\n' "$fast" "$code"
    read -r -t 30 -n 1 _ </dev/tty 2>/dev/null || true
    fast=0
  else
    printf '\r\n\033[33m[claude exited (code %s) — restarting; your conversation resumes]\033[0m\r\n' "$code"
    sleep 1
  fi
done
