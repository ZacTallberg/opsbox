#!/usr/bin/env bash
# Launch wrapper run INSIDE the tmux session as the window's command (TERM_CMD).
#
# Two jobs:
#  1. Keep Claude alive across exits (respawn loop) so the tmux window — and thus the
#     session — never dies on a crash/usage-limit/`/exit`.
#  2. Pick the conversation. It never picks up "the latest one in this cwd", which can be
#     someone else's conversation in the same checkout. Only these continue one:
#       - a restart inside this window after claude exits: the conversation it was running;
#       - CC_SESSION_ID from the environment: the console opens every chat's window with the
#         id of its conversation, resumed if it has a record, new under that id if not;
#       - CC_RESUME_ID from the environment.
#     (The force-new and resume-id markers of the one-window console are still honoured for a
#     window started without an id.)
#
# Each admin has their own tmux session, `u-<name>`, and each chat its own window in
# it, which keeps running while the admin looks at another chat (ADR 0006). The window carries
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
  # Name who this window belongs to. The wording is each console's own (CC_SESSION_NOTE in its units,
  # with {admin} standing for the name): the operator's console has one person, a site studio several.
  # Wording copied from another console once named admins and a publish command that did not exist
  # here and contradicted the brief (ADR 0005).
  say="This console window is the operator '{admin}''s session; every message in it comes from them."
  [ -n "${CC_SESSION_NOTE:-}" ] && say="$CC_SESSION_NOTE"
  note=(--append-system-prompt "${say//\{admin\}/$admin}")
fi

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

  # Permissions come from CC_CLAUDE_FLAGS, which the units set to --dangerously-skip-permissions
  # (ADR 0001). There is no PreToolUse guard on this box; the comment that said so was copied
  # from an older kit and was not true here (ADR 0005).
  # The tools that stop a turn on a dialog only the terminal can answer (a multiple-choice
  # question, a plan to approve) are off: the operator approves nothing in this console, and the
  # agent asks in plain words when it has to (ADR 0006). CC_DISALLOWED_TOOLS="" turns that off.
  # The agent's commands can tell which chat they belong to: `chatwork` gives each chat its own
  # working copy and `ship` records who shipped.
  export CONSOLE_CHAT="$id"
  start=$(date +%s)
  # Fable always (operator order 2026-12-11, ADR 0005): the main agent, and through the units'
  # ANTHROPIC_*_MODEL / CLAUDE_CODE_SUBAGENT_MODEL, every model Claude Code would otherwise
  # pick for itself. Effort is set with the flag, not with emphatic words in the brief.
  # While the console's own model is out of usage, live/model-override names the one to carry on
  # with (ADR 0014): every model Claude Code would pick for itself is pointed at it too.
  # The name "opus" is left meaning Opus for the agent itself, so that `/model opus` typed in the
  # terminal view is a way out by hand (on 2026-12-18 it answered "Set model to Fable" while Fable
  # was the model that had run out). Nothing picks that name by itself: helpers are pinned above.
  model="${CC_MODEL:-claude-fable-5-2}"; menv=(env -u ANTHROPIC_DEFAULT_OPUS_MODEL)
  # The console's own model as its bring-up names it in $STATE/console-model (ADR 0061: Opus for
  # everything, Zac 2026-12-23), which outranks the tmux unit's CC_MODEL and pins: changing that
  # unit ends every conversation. Every model Claude Code would pick for itself follows it.
  if [ -s "$STATE/console-model" ]; then
    c="$(head -c 80 "$STATE/console-model" | tr -dc 'A-Za-z0-9._-')"
    if [ -n "$c" ] && [ "$c" != "$model" ]; then
      model="$c"
      menv=(env -u ANTHROPIC_DEFAULT_OPUS_MODEL "ANTHROPIC_SMALL_FAST_MODEL=$c" "ANTHROPIC_DEFAULT_HAIKU_MODEL=$c" "ANTHROPIC_DEFAULT_SONNET_MODEL=$c" "CLAUDE_CODE_SUBAGENT_MODEL=$c")
    fi
  fi
  if [ -s "$LIVE/model-override" ]; then
    o="$(head -c 80 "$LIVE/model-override" | tr -dc 'A-Za-z0-9._-')"
    if [ -n "$o" ]; then
      model="$o"
      menv=(env "ANTHROPIC_SMALL_FAST_MODEL=$o" "ANTHROPIC_DEFAULT_HAIKU_MODEL=$o" "ANTHROPIC_DEFAULT_SONNET_MODEL=$o" "ANTHROPIC_DEFAULT_OPUS_MODEL=$o" "CLAUDE_CODE_SUBAGENT_MODEL=$o")
    fi
  fi
  # A console may have a step of its own before its agent starts (CC_LAUNCH_HOOK, a file its bring-up
  # installs, read here): it may change `model`, add to `menv`, and export what Claude should see.
  # What only one console does (another login to fall back to, switches for its own mode) lives there.
  if [ -n "${CC_LAUNCH_HOOK:-}" ] && [ -r "$CC_LAUNCH_HOOK" ]; then . "$CC_LAUNCH_HOOK"; fi
  [ -n "${TMUX_PANE:-}" ] && tmux set-option -w -t "$TMUX_PANE" @model "$model" 2>/dev/null
  # Which sign-in this chat starts with (its mark, never the token): the control service starts an
  # idle chat again when the sign-in in force is no longer this one. The one in this environment is
  # the one Claude Code signs in with; with none here, live/signin names the one in force (ADR 0071).
  if [ -n "${TMUX_PANE:-}" ]; then
    m="${CLAUDE_CODE_OAUTH_TOKEN:-${ANTHROPIC_API_KEY:-}}"
    if [ -n "$m" ]; then m="$(printf %s "$m" | sha256sum | cut -c1-12)"
    else m="$(sed -n 's/.*"mark": *"\([0-9a-f]\{12\}\)".*/\1/p' "$LIVE/signin" 2>/dev/null | head -n 1)"; fi
    if [ -n "$m" ]; then tmux set-option -w -t "$TMUX_PANE" @tok "$m" 2>/dev/null; else tmux set-option -wu -t "$TMUX_PANE" @tok 2>/dev/null; fi
  fi
  # The shells the agent starts hold neither sign-in (ADR 0071): bash reads the file BASH_ENV names
  # before it runs anything, and this one takes both away, and itself, so that a shell started on
  # purpose with a key of its own keeps it. Claude Code itself keeps the sign-in it starts with.
  if printf 'unset CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY BASH_ENV\n' > "$LIVE/bash-env.$$" 2>/dev/null \
    && mv -f "$LIVE/bash-env.$$" "$LIVE/bash-env"; then
    menv+=("BASH_ENV=$LIVE/bash-env")
  fi
  # A chat's whole context is read again at every step, so a long chat's steps cost by its length
  # (ADR 0035): on 2026-12-18 chats grew to 960k tokens before Claude Code compacted them, and the
  # same day replayed with a 300k window re-read half as much. 200k since ADR 0054: 2026-12-19
  # replayed re-read a further 26%. CC_COMPACT_WINDOW set to nothing leaves it to Claude Code's own
  # (the model's full window).
  if [ -n "${CC_COMPACT_WINDOW-200000}" ]; then export CLAUDE_CODE_AUTO_COMPACT_WINDOW="${CC_COMPACT_WINDOW-200000}"; fi
  # CC_EFFORT set to nothing leaves the effort to Claude Code's own default. live/effort, when it
  # holds one of the CLI's levels, is used in its place (ADR 0054: a trial of `medium` must not
  # change the unit, which holds every live chat). Take the file away and the unit's is back.
  e="${CC_EFFORT-high}"
  case "$(head -c 12 "$LIVE/effort" 2>/dev/null | tr -dc 'a-z')" in
    low|medium|high|xhigh|max) e="$(head -c 12 "$LIVE/effort" | tr -dc 'a-z')" ;;
  esac
  effort=(--effort "$e")
  [ -n "${effort[1]}" ] || effort=()
  # Helpers work at the top effort whatever the chat's own is (ADR 0062, Zac 2026-12-23: helpers must
  # be as capable as a main chat, the highest quality): without this they took the chat's, `medium`
  # in the usage trial. live/subagent-effort, when it holds a level, is used in its place.
  se="${CC_SUBAGENT_EFFORT-max}"
  case "$(head -c 12 "$LIVE/subagent-effort" 2>/dev/null | tr -dc 'a-z')" in
    low|medium|high|xhigh|max) se="$(head -c 12 "$LIVE/subagent-effort" | tr -dc 'a-z')" ;;
  esac
  if [ -n "$se" ]; then export CLAUDE_CODE_SUBAGENT_EFFORT="$se"; else unset CLAUDE_CODE_SUBAGENT_EFFORT; fi
  # No ceiling on helpers he would meet (ADR 0066, Zac 2026-12-23: "I CERTAINLY don't want us to be
  # limiting ourselves on helpers"): Claude Code allows 20 at once in a chat and helpers of helpers
  # 3 deep; the Quarry chat stood at 20 that day.
  export CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS="${CC_MAX_HELPERS-500}" CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH="${CC_HELPER_DEPTH-10}"
  "${menv[@]}" "$CLAUDE" --model "$model" "${effort[@]}" ${CC_CLAUDE_FLAGS:---permission-mode auto} "${noask[@]}" "${note[@]}" "$@"
  code=$?
  dur=$(( $(date +%s) - start ))
  # How an agent ended is written down: the screen that said why is cleared when the next one starts.
  printf '%s\t%s\t%s\texit %s after %ss\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$S" "${id:-?}" "$code" "$dur" >> "$LIVE/agent-exits.log" 2>/dev/null
  [ "$(wc -l < "$LIVE/agent-exits.log" 2>/dev/null || echo 0)" -lt 2000 ] || { tail -n 1000 "$LIVE/agent-exits.log" > "$LIVE/agent-exits.log.tmp" && mv "$LIVE/agent-exits.log.tmp" "$LIVE/agent-exits.log"; } 2>/dev/null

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
