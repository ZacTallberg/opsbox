#!/usr/bin/env bash
# The sign-in follower on a scratch tmux server (ADR 0021 amendment). Needs sudo (it runs as root).
#   tools/test_login_apply.sh <login-apply.sh>
set -uo pipefail
script="$1"; bad=0; me="$(id -un)"; sock="logintest$$"
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
t="$(mktemp -d)"; trap 'tmux -L "$sock" kill-server 2>/dev/null; find "$t" -depth -delete' EXIT
env -u TMUX -u TMUX_PANE CLAUDE_CODE_OAUTH_TOKEN=sk-ant-first-AAAA tmux -L "$sock" new-session -d -s keep "tail -f /dev/null"
held() { tmux -L "$sock" show-environment -g CLAUDE_CODE_OAUTH_TOKEN | sed 's/^[^=]*=//'; }
printf 'CLAUDE_CODE_OAUTH_TOKEN=sk-ant-2nd-BBBB_bb-2\n' > "$t/oauth.env"
out="$(sudo env CLAUDE_LOGIN_ENV="$t/oauth.env" bash "$script" "$me" "$sock" 2>&1)"
check "a changed file reaches the backbone's environment, with the backbone left running" \
  "$([ "$(held)" = sk-ant-2nd-BBBB_bb-2 ] && tmux -L "$sock" has-session -t keep 2>/dev/null && echo ok)" "$out"
check "the token is not in what it prints" "$(grep -q 'sk-ant' <<<"$out" || echo ok)" "$out"
tmux -L "$sock" new-window -d -t keep "sh -c 'printf %s \"\$CLAUDE_CODE_OAUTH_TOKEN\" > $t/seen; sleep 5'"; sleep 0.6
check "a chat started afterwards gets the new sign-in" "$([ "$(cat "$t/seen" 2>/dev/null)" = sk-ant-2nd-BBBB_bb-2 ] && echo ok)"
out="$(sudo env CLAUDE_LOGIN_ENV="$t/oauth.env" bash "$script" "$me" "$sock" 2>&1)"
check "run again, it changes nothing" "$(grep -q 'already' <<<"$out" && echo ok)" "$out"
printf 'CLAUDE_CODE_OAUTH_TOKEN=x"; run-shell "touch %s/pwned"\n' "$t" > "$t/oauth.env"
sudo env CLAUDE_LOGIN_ENV="$t/oauth.env" bash "$script" "$me" "$sock" >/dev/null 2>&1; rc=$?
check "a file whose token is not a token is refused and nothing runs" "$([ "$rc" != 0 ] && [ ! -e "$t/pwned" ] && [ "$(held)" = sk-ant-2nd-BBBB_bb-2 ] && echo ok)" "rc=$rc"
: > "$t/oauth.env"
sudo env CLAUDE_LOGIN_ENV="$t/oauth.env" bash "$script" "$me" "$sock" >/dev/null 2>&1; rc=$?
check "an empty file changes nothing" "$([ "$rc" = 0 ] && [ "$(held)" = sk-ant-2nd-BBBB_bb-2 ] && echo ok)" "rc=$rc"
# A backbone started before there was any sign-in (a console installed first, linked afterwards).
tmux -L "$sock" kill-server 2>/dev/null; sleep 0.3
env -u TMUX -u TMUX_PANE -u CLAUDE_CODE_OAUTH_TOKEN tmux -L "$sock" new-session -d -s keep "tail -f /dev/null"
tmux -L "$sock" set-environment -g -u CLAUDE_CODE_OAUTH_TOKEN 2>/dev/null
printf 'CLAUDE_CODE_OAUTH_TOKEN=sk-ant-third-CCCC\n' > "$t/oauth.env"
out="$(sudo env CLAUDE_LOGIN_ENV="$t/oauth.env" bash "$script" "$me" "$sock" opsconsole-no-such-unit.service 2>&1)"; rc=$?
check "a backbone that held no sign-in is given the first one" "$([ "$rc" = 0 ] && [ "$(held)" = sk-ant-third-CCCC ] && echo ok)" "rc=$rc $out"
exit $bad
