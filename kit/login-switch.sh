#!/usr/bin/env bash
# More than one sign-in to Claude, so that one running out (or being revoked) does not stop every
# chat (ADR 0031). Run as root; the control service calls it through sudo when a chat's answer fails
# for lack of usage or of a sign-in that works, and every half hour while a fallback is in force.
#
# The sign-in in force is still the one file (CLAUDE_LOGIN_ENV, default /etc/opsbox/claude.env):
# every console follows that file by itself (login-apply.sh). The others are kept beside it in
# logins/<name>.env, and logins/order lists them all, first choice first. A file put in place of
# oauth.env by hand (a new account, ADR 0024) that is not one of them becomes the first choice.
#
#   login-switch.sh [--agent <account>] [--note <file>] [--wait <seconds>] [--skip <names>] <verb>
#     list                 every sign-in in order: its name, a fingerprint, and which is in force
#     try <model>          ask each one for a word on that model: ok, out (of usage), broken, or no answer
#     next <model>         put in force the first other sign-in that answers on that model; prints its name
#     home <model>         put in force the first sign-in ahead of the one in force that answers; prints its name
#     use <name>           put that one in force
#     usage <model>        how much of each one's week is left: what Claude Code says of it with one answer
#     ask <model>          one request with the one in force, as the agent, the question on standard input
#                          (--system <file>: its instructions; --stream: only what `usage` passes on)
#     add <name>           keep a new sign-in as the last choice; its token is read from standard input
#     first <name>         make that one the first choice (it is not put in force by this)
#     name <name> <new>    call one by another name
#     drop <name>          forget one that is not in force
# `next` and `home` exit 1 when there is none. No token is ever printed or put on a command line.
# --note names a file (readable by the agent) that says, without the token, which one is in force.
# --wait is how long to wait for another switch to finish (600 seconds unless given). One that does
# not get its turn exits 75 and has done nothing: a caller that gives up on it sooner would leave it
# waiting, to make its move minutes after it was told the move had not happened.
# --skip names sign-ins (a,b) that `next` and `home` pass over without asking: the service's list of
# those whose week of its model is all but spent (ADR 0044), which still answer.
set -euo pipefail
AGENT=""; NOTE=""; WAIT=600; SKIP=",,"
while [ $# -gt 0 ]; do
  case "$1" in
    --agent) AGENT="$2"; shift 2 ;;
    --note) NOTE="$2"; shift 2 ;;
    --wait) WAIT="$2"; shift 2 ;;
    --skip) SKIP=",$2,"; shift 2 ;;
    *) break ;;
  esac
done
verb="${1:-}"; arg="${2:-}"
case "$WAIT" in ""|*[!0-9]*) echo "login-switch: --wait takes a number of seconds" >&2; exit 2 ;; esac
case "$SKIP" in *[!a-z0-9,-]*) echo "login-switch: --skip takes names, a comma between them" >&2; exit 2 ;; esac
# Run by hand from where bring-up installed it (beside the console's live/ folder), it keeps the
# same note and asks as the same account as the service does, without being told.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -d "$here/live" ]; then
  [ -n "$NOTE" ] || NOTE="$here/live/login-now"
  [ -n "$AGENT" ] || AGENT="$(stat -c %U "$here/live")"
fi
ENVF="${CLAUDE_LOGIN_ENV:-/etc/opsbox/claude.env}"
DIR="$(dirname "$ENVF")/logins"
ORDER="$DIR/order"
CLAUDE="${CLAUDE_BIN:-/usr/bin/claude}"
umask 077
mkdir -p "$DIR"

token() { sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$1" 2>/dev/null | tail -n 1 | tr -d "\"'\r"; }
mark() { printf %s "$1" | sha256sum | cut -c1-12; }
names() { [ -f "$ORDER" ] && grep -E '^[a-z0-9][a-z0-9-]{0,30}$' "$ORDER" | while read -r n; do [ -s "$DIR/$n.env" ] && echo "$n"; done || true; }
good_name() { case "$1" in ""|*[!a-z0-9-]*|-*) return 1 ;; esac; [ "${#1}" -le 31 ]; }
good_token() { [ -n "$1" ] && case "$1" in *[!A-Za-z0-9_.~+/=-]*) return 1 ;; esac; }
good_model() { case "$1" in ""|*[!A-Za-z0-9._-]*) return 1 ;; esac; }
in_force() { local want n; want="$(mark "$(token "$ENVF")")"; for n in $(names); do [ "$(mark "$(token "$DIR/$n.env")")" = "$want" ] && { echo "$n"; return 0; }; done; return 1; }

# What is in oauth.env is always one of the kept ones. A file put there by hand is taken in as the
# first choice: it is what the operator last chose.
adopt() {
  local tok cur n
  tok="$(token "$ENVF")"
  good_token "$tok" || return 0
  in_force >/dev/null && return 0
  n="added-$(date -u +%Y%m%d-%H%M)"
  printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$tok" > "$DIR/$n.env"
  { echo "$n"; names; } > "$ORDER.tmp"; mv -f "$ORDER.tmp" "$ORDER"
}

note() {  # <why> [<the one about to be put in force>]
  [ -n "$NOTE" ] || return 0
  local cur place=0 total=0 n i=0
  cur="${2:-$(in_force || true)}"
  for n in $(names); do i=$((i + 1)); total=$i; [ "$n" = "$cur" ] && place=$i; done
  printf '{"name": "%s", "place": %d, "of": %d, "at": %d, "why": "%s"}\n' "$cur" "$place" "$total" "$(date +%s)" "$1" > "$NOTE.tmp"
  chmod 644 "$NOTE.tmp"; mv -f "$NOTE.tmp" "$NOTE"
}

# One small real request with one sign-in: ok | out | broken | none. Run as the agent, with the token
# in the environment only.
answers() {  # <name> <model>
  local tok out home
  tok="$(token "$DIR/$1.env")"
  good_token "$tok" || { echo broken; return 0; }
  home="$( [ -n "$AGENT" ] && getent passwd "$AGENT" | cut -d: -f6 || echo "${HOME:-/root}")"
  out="$(
    cd "$(mktemp -d /tmp/login-switch.XXXXXX)" && chmod 755 . && {
      export CLAUDE_CODE_OAUTH_TOKEN="$tok" HOME="$home" DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
        ANTHROPIC_SMALL_FAST_MODEL="$2" ANTHROPIC_DEFAULT_HAIKU_MODEL="$2" ANTHROPIC_DEFAULT_SONNET_MODEL="$2" \
        ANTHROPIC_DEFAULT_OPUS_MODEL="$2" CLAUDE_CODE_SUBAGENT_MODEL="$2"
      set -- "$CLAUDE" -p "Reply with the single word READY." --model "$2" --effort low --tools "" \
        --no-session-persistence --disable-slash-commands --strict-mcp-config
      if [ -n "$AGENT" ] && [ "$(id -u)" = 0 ]; then timeout 90 runuser -u "$AGENT" -- "$@" || true; else timeout 90 "$@" || true; fi
      d="$PWD"; cd /; rmdir "$d" 2>/dev/null || true
    } 2>&1 </dev/null | head -c 600 || true
  )"
  case "$out" in
    *READY*) echo ok ;;
    *"out of usage"*|*"usage limit"*|*"usage credits"*|*"Credit balance is too low"*|*"eached your"*"limit"*|*"limit reached"*|*"/model to switch"*|*"/usage-credits"*|*"witch to another model"*) echo out ;;
    *"Invalid API key"*|*"Please run /login"*|*"expired"*|*"revoked"*|*"authentication"*|*"Not logged in"*) echo broken ;;
    *) echo none ;;
  esac
}

# How much of one sign-in's week is left (ADR 0033, amendment). Every answer comes with the account's limits
# (a "rate_limit_event" when Claude Code is asked for stream-json), and so does a refusal for lack
# of usage: the same small request as `answers`, of which only those lines and the result's are
# printed. They hold figures and times, and never the token.
reading() {  # <name> <model> <a folder of its own to run in>
  local tok home d="$3"
  tok="$(token "$DIR/$1.env")"
  good_token "$tok" || return 0
  home="$( [ -n "$AGENT" ] && getent passwd "$AGENT" | cut -d: -f6 || echo "${HOME:-/root}")"
  # Not `mkdir -p`: a reading that starts after its caller was stopped must not make the folder again.
  mkdir "$d" 2>/dev/null && chmod 755 "$d" || return 0
  (
    cd "$d" || exit 0
    export CLAUDE_CODE_OAUTH_TOKEN="$tok" HOME="$home" DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
      ANTHROPIC_SMALL_FAST_MODEL="$2" ANTHROPIC_DEFAULT_HAIKU_MODEL="$2" ANTHROPIC_DEFAULT_SONNET_MODEL="$2" \
      ANTHROPIC_DEFAULT_OPUS_MODEL="$2" CLAUDE_CODE_SUBAGENT_MODEL="$2"
    set -- "$CLAUDE" -p "Reply with the single word READY." --model "$2" --effort low --tools "" \
      --no-session-persistence --disable-slash-commands --strict-mcp-config --output-format stream-json --verbose
    if [ -n "$AGENT" ] && [ "$(id -u)" = 0 ]; then timeout 90 runuser -u "$AGENT" -- "$@" || true; else timeout 90 "$@" || true; fi
  ) 2>/dev/null </dev/null 8>&- | grep -a -E '^\{.*"type":"(rate_limit_event|result)"' | awk 'length($0) <= 6000' | head -n 6 || true
}

# One request with the sign-in in force, for a service that holds none itself (ADR 0071): a chat's
# name, a notification's words, whether a model answers, a reading of the week. Asked as the agent
# with the token in that one request's environment. The question is read from standard input (sudo
# writes a command line whole to the system log) and only the answer is printed; its exit code is
# Claude Code's. With no token in the file, the agent's own sign-in answers.
ask() {  # <model> [--system <file>] [--stream]
  local model="${1:-}" sys="" stream="" tok home
  [ $# -gt 0 ] && shift
  while [ $# -gt 0 ]; do
    case "$1" in
      --system) sys="${2:-}"; shift; [ $# -gt 0 ] && shift ;;
      --stream) stream=1; shift ;;
      *) model=""; break ;;
    esac
  done
  good_model "$model" && case "$sys" in ""|/*) true ;; *) false ;; esac \
    || { echo "usage: login-switch.sh ask <model> [--system <full path>] [--stream]   (the question on standard input)" >&2; exit 2; }
  tok="$(token "$ENVF" || true)"
  home="$( [ -n "$AGENT" ] && getent passwd "$AGENT" | cut -d: -f6 || echo "${HOME:-/root}")"
  (
    cd "$(mktemp -d /tmp/login-switch.XXXXXX)" && chmod 755 . || exit 1
    unset CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY
    if good_token "$tok"; then export CLAUDE_CODE_OAUTH_TOKEN="$tok"; fi
    export HOME="$home" DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
      ANTHROPIC_SMALL_FAST_MODEL="$model" ANTHROPIC_DEFAULT_HAIKU_MODEL="$model" ANTHROPIC_DEFAULT_SONNET_MODEL="$model" \
      ANTHROPIC_DEFAULT_OPUS_MODEL="$model" CLAUDE_CODE_SUBAGENT_MODEL="$model"
    set -- "$CLAUDE" -p --model "$model" --effort low --tools "" --no-session-persistence --disable-slash-commands --strict-mcp-config
    [ -z "$sys" ] || set -- "$@" --system-prompt-file "$sys"
    [ -z "$stream" ] || set -- "$@" --output-format stream-json --verbose
    rc=0
    if [ -n "$AGENT" ] && [ "$(id -u)" = 0 ]; then timeout 90 runuser -u "$AGENT" -- "$@" || rc=$?; else timeout 90 "$@" || rc=$?; fi
    d="$PWD"; cd /; rmdir "$d" 2>/dev/null || true
    exit "$rc"
  ) 2>/dev/null | if [ -n "$stream" ]; then { grep -a -E '^\{.*"type":"(rate_limit_event|result)"' || true; } | awk 'length($0) <= 6000' | head -n 6; else head -c 65536; fi
}

use() {  # <name> <why>
  [ -s "$DIR/$1.env" ] || { echo "login-switch: no sign-in named $1" >&2; exit 1; }
  good_token "$(token "$DIR/$1.env")" || { echo "login-switch: $1 holds no token" >&2; exit 1; }
  # The file is replaced in one step, with the owner and mode it had: every console's watch sees it change.
  install -m 600 -o root -g root "$DIR/$1.env" "$ENVF.new" 2>/dev/null || install -m 600 "$DIR/$1.env" "$ENVF.new"
  # The note first: the change of file starts every console's follower, which may restart the service
  # that called this (a studio's still does), and a note written after it may never be written.
  note "$2" "$1"
  mv -f "$ENVF.new" "$ENVF"
}

# Housekeeping (add, first, drop) keeps why the one in force is in force: writing "added" over
# "fallback" would switch the console's own way back off.
why_now() { local w=""; [ -n "$NOTE" ] && [ -s "$NOTE" ] && w="$(sed -n 's/.*"why": "\([a-z]*\)".*/\1/p' "$NOTE")"; case "$w" in fallback|back|chosen) echo "$w" ;; *) echo "$1" ;; esac; }
# A question changes nothing, and must not wait minutes behind a move: it is answered without the lock.
if [ "$verb" = ask ]; then shift; ask "$@"; exit; fi
exec 8>"$DIR/.lock"
flock -w "$WAIT" 8 || { echo "login-switch: another switch is running" >&2; exit 75; }
adopt
case "$verb" in
  list)
    cur="$(in_force || true)"; i=0
    for n in $(names); do i=$((i + 1)); echo "$i $n $(mark "$(token "$DIR/$n.env")") $( [ "$n" = "$cur" ] && echo in-force || echo standby)"; done
    [ -z "$NOTE" ] || [ -s "$NOTE" ] || note listed ;;
  try)
    good_model "$arg" || { echo "usage: login-switch.sh try <model>" >&2; exit 2; }
    for n in $(names); do echo "$n $(answers "$n" "$arg")"; done ;;
  next)
    good_model "$arg" || { echo "usage: login-switch.sh next <model>" >&2; exit 2; }
    cur="$(in_force || true)"
    for n in $(names); do
      [ "$n" = "$cur" ] && continue
      case "$SKIP" in *",$n,"*) continue ;; esac
      if [ "$(answers "$n" "$arg")" = ok ]; then use "$n" fallback; echo "$n"; exit 0; fi
    done
    exit 1 ;;
  home)
    good_model "$arg" || { echo "usage: login-switch.sh home <model>" >&2; exit 2; }
    cur="$(in_force || true)"
    for n in $(names); do
      [ "$n" = "$cur" ] && break
      case "$SKIP" in *",$n,"*) continue ;; esac
      if [ "$(answers "$n" "$arg")" = ok ]; then use "$n" back; echo "$n"; exit 0; fi
    done
    exit 1 ;;
  use)
    good_name "$arg" || { echo "usage: login-switch.sh use <name>" >&2; exit 2; }
    use "$arg" chosen; echo "$arg" ;;
  usage)
    good_model "$arg" || { echo "usage: login-switch.sh usage <model>" >&2; exit 2; }
    # Nothing is changed by a reading, and a move to another sign-in must not wait behind one: the
    # lock is given up once the names are known. They are all asked at once.
    # Everything it writes is in one folder, removed however this ends: the service that asked is
    # started again by a move to another sign-in, and takes a reading in flight down with it.
    cur="$(in_force || true)"; all="$(names)"; out="$(mktemp -d /tmp/login-switch.XXXXXX)"
    # Ended however this ends: readings still starting are stopped first, and the folder is removed
    # again if one of them was writing into it as it went. A second stop (sudo passes one on, a service's
    # stop reaches every process) must not end the clean-up half way: it is not listened to by then.
    trap 'trap "" TERM INT HUP; set +e; kill $(jobs -p) 2>/dev/null; rm -rf "$out" 2>/dev/null || { sleep 0.3; rm -rf "$out"; }; true' EXIT; trap 'exit 143' TERM INT HUP
    chmod 711 "$out"
    flock -u 8
    for n in $all; do reading "$n" "$arg" "$out/$n.d" > "$out/$n" 8>&- & done
    wait
    for n in $all; do
      echo "== $n $( [ "$n" = "$cur" ] && echo in-force || echo standby)"
      cat "$out/$n" 2>/dev/null || true
    done ;;
  add)
    good_name "$arg" || { echo "usage: login-switch.sh add <name>   (the token on standard input; a name is a-z, 0-9 and -)" >&2; exit 2; }
    [ ! -e "$DIR/$arg.env" ] || { echo "login-switch: there is a sign-in named $arg already" >&2; exit 1; }
    IFS= read -r tok || true
    tok="$(printf %s "${tok#CLAUDE_CODE_OAUTH_TOKEN=}" | tr -d "\"'\r ")"
    good_token "$tok" || { echo "login-switch: that is not a token" >&2; exit 1; }
    for n in $(names); do [ "$(mark "$(token "$DIR/$n.env")")" != "$(mark "$tok")" ] || { echo "login-switch: that sign-in is kept already, as $n" >&2; exit 1; }; done
    printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$tok" > "$DIR/$arg.env"
    { names | grep -vx "$arg" || true; echo "$arg"; } > "$ORDER.tmp"; mv -f "$ORDER.tmp" "$ORDER"
    note "$(why_now added)"; echo "$arg" ;;
  first)
    good_name "$arg" && [ -s "$DIR/$arg.env" ] || { echo "login-switch: no sign-in named $arg" >&2; exit 1; }
    { echo "$arg"; names | grep -vx "$arg" || true; } > "$ORDER.tmp"; mv -f "$ORDER.tmp" "$ORDER"
    note "$(why_now ordered)"; echo "$arg" ;;
  name)
    new="${3:-}"
    good_name "$arg" && [ -s "$DIR/$arg.env" ] || { echo "login-switch: no sign-in named $arg" >&2; exit 1; }
    good_name "$new" && [ ! -e "$DIR/$new.env" ] || { echo "usage: login-switch.sh name <name> <new name>   (a-z, 0-9 and -, not one in use)" >&2; exit 2; }
    names | sed "s/^$arg\$/$new/" > "$ORDER.tmp"; mv -f "$DIR/$arg.env" "$DIR/$new.env"; mv -f "$ORDER.tmp" "$ORDER"
    [ -z "$NOTE" ] || note "$( [ -s "$NOTE" ] && sed -n 's/.*"why": "\([a-z]*\)".*/\1/p' "$NOTE" || echo listed)"; echo "$new" ;;
  drop)
    good_name "$arg" && [ -s "$DIR/$arg.env" ] || { echo "login-switch: no sign-in named $arg" >&2; exit 1; }
    [ "$(in_force || true)" != "$arg" ] || { echo "login-switch: $arg is the one in force; put another in force first" >&2; exit 1; }
    { names | grep -vx "$arg" || true; } > "$ORDER.tmp"; mv -f "$ORDER.tmp" "$ORDER"
    rm -f "$DIR/$arg.env"; note "$(why_now dropped)"; echo "dropped $arg" ;;
  *) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
esac
