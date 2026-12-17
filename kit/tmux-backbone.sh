#!/usr/bin/env bash
# Foreground supervisor for the tmux server that holds every live conversation (run by
# opsbox-tmux.service, Type=simple). Creates the primary session if absent, applies options, then
# blocks while it lives, exiting (so systemd Restart= recreates it) only if it disappears. It runs in
# its OWN unit, so restarting the terminal bridge or the control plane never touches a conversation.
set -u
SOCK="${TERM_TMUX_SOCKET:-ops}"
SESS="${TERM_TMUX_SESSION:-ops}"
CWD="${TERM_CWD:-$HOME/work}"
# The primary session only keeps the tmux server (and its environment, which every chat window
# inherits) alive; each signed-in admin gets a session of their own, started by the bridge.
WRAP="${TERM_PRIMARY_CMD:-/usr/bin/tail -f /dev/null}"

if ! tmux -L "$SOCK" has-session -t "$SESS" 2>/dev/null; then
  tmux -L "$SOCK" new-session -d -s "$SESS" -c "$CWD" -x 180 -y 45 "$WRAP"
fi
tmux -L "$SOCK" set -g status off
tmux -L "$SOCK" set -g history-limit 50000
# Fixed size, never client-driven: an attaching browser (or a stray tiny client) must not
# shrink the pane. At <~50 cols the CLI wraps "esc to interrupt", which is the exact string
# the control plane keys "working" on, and a narrow pane silently reads as idle forever.
# On this window only: set globally, tmux 3.4 segfaults on the next detached new-session.
tmux -L "$SOCK" set -g window-size latest
tmux -L "$SOCK" set -w -t "$SESS" window-size manual
tmux -L "$SOCK" resize-window -t "$SESS" -x 180 -y 45
tmux -L "$SOCK" set -g escape-time 10
tmux -L "$SOCK" set -g mouse off
tmux -L "$SOCK" setw -g aggressive-resize off

while tmux -L "$SOCK" has-session -t "$SESS" 2>/dev/null; do
  sleep 5
done
