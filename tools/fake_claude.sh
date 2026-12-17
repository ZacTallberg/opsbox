#!/usr/bin/env bash
# A stand-in for the claude CLI for tools/test_console_windows.py. It draws the parts of the screen
# the console reads (input box, mode line, spinner, an approval dialog) and keeps a record per
# conversation the way the CLI does, so chat windows can be tested with no model behind them.
#   work N   records a step, is busy for N seconds, then records the answer "done work N"
#   ask      shows the approval dialog; Enter records "approved", Esc "denied"
#   words    prints the phrases the console must not mistake for state, as output
id=""; mode=""
while [ $# -gt 0 ]; do
  case "$1" in
    --session-id) mode=new; id="$2"; shift ;;
    --resume) mode=resume; id="$2"; shift ;;
  esac
  shift
done
proj="$HOME/.claude/projects/$(pwd | sed 's#[/.]#-#g')"
mkdir -p "$proj"
now() { date -u +%Y-%m-%dT%H:%M:%S.000Z; }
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
echo "FAKE claude $mode $id"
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
    ask)
      cat "$FAKE_DIALOG"
      IFS= read -rsn1 key
      if [ -z "$key" ]; then rec assistant approved; echo "● approved"; else rec assistant denied; echo "● denied"; fi
      box "" ;;
    words)
      printf '● Bash(grep -n PERM console_api.py)\n  ⎿  Do you want to proceed| ❯ 1. Yes |Tab to amend|Allow this|Always allow\n     esc to interrupt|requires confirmation\n'
      rec assistant words; box "" ;;
    *)
      rec assistant "echo $line"; printf '● echo %s\n' "$line"; box "" ;;
  esac
done
