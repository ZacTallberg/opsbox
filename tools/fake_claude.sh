#!/usr/bin/env bash
# A stand-in for the claude CLI for tools/test_console_windows.py. It draws the parts of the screen
# the console reads (input box, mode line, spinner, an approval dialog) and keeps a record per
# conversation the way the CLI does, so chat windows can be tested with no model behind them.
#   work N   records a step, is busy for N seconds, then records the answer "done work N"
#   team N   is busy for 6 seconds with N helper agents listed under its mode line, as Claude Code lists them
#   odd N    is busy for N seconds on a screen drawn some way the console has not been taught to read:
#            nothing on it says "working", it is only written to several times a second
#   ask      shows the approval dialog; Enter records "approved", Esc "denied"
#   words    prints the phrases the console must not mistake for state, as output
#   shell    starts a shell as Claude Code's Bash tool does, with the environment it was itself started
#            with, which writes its environment to $HOME/shell-env and starts a shell of its own with
#            ANTHROPIC_API_KEY=handed, whose answer goes to $HOME/handed
#   limit    the answer fails for lack of usage, as long as $HOME/out-of-usage names this model
#            (in the words of $HOME/out-of-usage-words when that file is there)
# With -p it is the one-line question the console asks to learn whether a model answers: READY,
# unless $HOME/out-of-usage names the model.
id=""; mode=""; model=""; print=0
while [ $# -gt 0 ]; do
  case "$1" in
    --session-id) mode=new; id="$2"; shift ;;
    --resume) mode=resume; id="$2"; shift ;;
    --model) model="$2"; shift ;;
    -p) print=1 ;;
  esac
  shift
done
out_of_usage() { grep -qxF "$model" "$HOME/out-of-usage" 2>/dev/null; }
# What it says then: as the CLI did on the box on 2026-12-18, or whatever $HOME/out-of-usage-words holds.
say_out() { if [ -s "$HOME/out-of-usage-words" ]; then cat "$HOME/out-of-usage-words"; else echo "You've reached your Fable limit. /model to switch models."; fi; }
if [ "$print" = 1 ]; then
  if out_of_usage; then say_out; exit 1; fi
  echo READY; exit 0
fi
proj="$HOME/.claude/projects/$(pwd | sed 's#[/.]#-#g')"
mkdir -p "$proj"
now() { date -u +%Y-%m-%dT%H:%M:%S.%3NZ; }
# Rows shaped as the CLI writes them: what was typed, a step in progress, a finished answer.
rec() {
  case "$1" in
    user) printf '{"type":"user","timestamp":"%s","message":{"content":"%s"}}\n' "$(now)" "$2" ;;
    step) printf '{"type":"assistant","timestamp":"%s","message":{"stop_reason":"tool_use","content":[{"type":"tool_use","name":"Bash","input":{"command":"%s"}}]}}\n' "$(now)" "$2" ;;
    *) printf '{"type":"assistant","timestamp":"%s","message":{"stop_reason":"end_turn","content":[{"type":"text","text":"%s"}]}}\n' "$(now)" "$2" ;;
  esac >> "$proj/$id.jsonl"
}
rule="────────────────────────────────────────────────────────────"
box() { printf '%s\n❯ \n%s\n  ⏵⏵ bypass permissions on (shift+tab to cycle)%s\n' "$rule" "$rule" "$1"; }
# The names it was started with that would hold it, or the helpers it starts, to one model (ADR 0078).
pins="$(env | sed -n 's/^\(ANTHROPIC_MODEL\|ANTHROPIC_DEFAULT_[A-Z]*_MODEL\|CLAUDE_CODE_[A-Z_]*SUBAGENT_MODEL[A-Z_]*\)=.*/\1/p' | sort | tr '\n' ' ')"
echo "FAKE claude $mode $id model=$model pins=${pins:-none}"
box ""
while IFS= read -r line; do
  [ -n "$line" ] || continue
  rec user "$line"
  case "$line" in
    work\ *)
      n="${line#work }"
      rec step "sleep $n"
      printf '❯ %s\n* Working… (1s · ↓ 1 tokens)\n' "$line"; box " · esc to interrupt"
      sleep "$n"
      rec assistant "done work $n"
      printf '● done work %s\n✻ Baked for %ss\n' "$n" "$n"; box "" ;;
    deaf\ *)
      n="${line#deaf }"
      rec step "sleep $n"
      trap '' HUP
      printf '❯ %s\n* Working… (1s · ↓ 1 tokens)\n' "$line"; box " · esc to interrupt"
      sleep "$n"
      rec assistant "done deaf $n" ;;
    team\ *)
      n="${line#team }"
      rec step "helpers $n"
      printf '❯ %s\n* Working… (1s · ↓ 1 tokens)\n' "$line"; box " · /tasks to see subagents · esc to interrupt · ↓ to manage"
      printf '  ● main\n'; for i in $(seq 1 "$n"); do printf '  ◯ general-purpose  Helper %s                                4s · ↓ 11.1k tokens\n' "$i"; done
      sleep 6
      rec assistant "done team $n"
      printf '● done team %s\n✻ Baked for 6s\n' "$n"; box "" ;;
    odd\ *)
      n="${line#odd }"
      rec step "odd $n"
      printf '❯ %s\n' "$line"; box " · a mode line from some later version"
      end=$(( $(date +%s) + n ))
      while [ "$(date +%s)" -lt "$end" ]; do printf '\r  busy %s' "$(date +%N)"; sleep 0.2; done
      rec assistant "done odd $n"
      printf '\n● done odd %s\n' "$n"; box "" ;;
    ask)
      cat "$FAKE_DIALOG"
      IFS= read -rsn1 key
      if [ -z "$key" ]; then rec assistant approved; echo "● approved"; else rec assistant denied; echo "● denied"; fi
      box "" ;;
    limit)
      if out_of_usage; then
        words="$(say_out)"
        printf '{"type":"assistant","isApiErrorMessage":true,"error":"%s","timestamp":"%s","message":{"model":"<synthetic>","stop_reason":"stop_sequence","content":[{"type":"text","text":"%s"}]}}\n' "$( [ -s "$HOME/out-of-usage-words" ] && echo unknown || echo rate_limit)" "$(now)" "$words" >> "$proj/$id.jsonl"
        printf '❯ limit\n  ⎿  %s\n' "$words"
        [ -s "$HOME/out-of-usage-words" ] || printf '     /usage-credits to finish what you are working on.\n'
        printf '\n✻ Cooked for 0s\n\n'; box ""
      else
        rec assistant "echo limit"; printf '● echo limit\n'; box ""
      fi ;;
    words)
      printf '● Bash(grep -n PERM console_api.py)\n  ⎿  Do you want to proceed| ❯ 1. Yes |Tab to amend|Allow this|Always allow\n     esc to interrupt|requires confirmation\n'
      rec assistant words; box "" ;;
    shell)
      # Claude Code is not a shell: its shells get what it was given, not what bash made of it here, and a
      # socket for standard input, on which bash reads BASH_ENV only when SHLVL says it is not the first.
      python3 -I -c '
import socket, subprocess, sys
with open("/proc/%s/environ" % sys.argv[1], "rb") as f:
    env = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
a, b = socket.socketpair()
subprocess.run(["/bin/bash", "-c", "env > \"$HOME/shell-env\"; ANTHROPIC_API_KEY=handed bash -c \"printenv ANTHROPIC_API_KEY\" > \"$HOME/handed\""],
               env=env, stdin=a)' "$$"
      rec assistant "shell"; printf '● shell\n'; box "" ;;
    *)
      rec assistant "echo $line"; printf '● echo %s\n' "$line"; box "" ;;
  esac
done
