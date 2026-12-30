#!/usr/bin/env bash
# Look at this machine and say what is there. Changes nothing; needs no sudo for most of it.
# The agent doing the install reads this before deciding which steps apply (docs/INSTALL.md).
set -u
row() { printf '%-22s %s\n' "$1" "$2"; }
have() { command -v "$1" >/dev/null 2>&1; }
ver() { have "$1" && "$@" 2>&1 | head -1 || echo "not installed"; }
. /etc/os-release 2>/dev/null
echo "== machine"
row "os" "${PRETTY_NAME:-unknown} ($(uname -m))"
row "supported" "$([ "${ID:-}" = ubuntu ] && [ "${VERSION_ID:-}" = 24.04 ] && [ "$(uname -m)" = x86_64 ] && echo "yes: Ubuntu 24.04 x86_64 is what this was proven on" || echo "NOT PROVEN: written for Ubuntu 24.04 x86_64; expect to adapt (docs/INSTALL.md, Other systems)")"
row "hostname" "$(hostname)"
row "cpus / memory" "$(nproc) / $(awk '/MemTotal/ {printf "%.1f GB", $2/1048576}' /proc/meminfo)"
row "disk free on /" "$(df -h / | awk 'NR==2 {print $4 " of " $2}')"
row "virtualisation" "$(v=$(systemd-detect-virt 2>/dev/null); echo "${v:-unknown}")"
row "init" "$(ps -p 1 -o comm= 2>/dev/null)"
row "you are" "$(id -un) (sudo without password: $(sudo -n true 2>/dev/null && echo yes || echo "no: the install needs it, see docs/INSTALL.md"))"
echo "== network"
row "addresses" "$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $2"="$4}' | tr '\n' ' ')"
row "outbound https" "$(curl -s -m 8 -o /dev/null -w '%{http_code}' https://www.cloudflare.com/cdn-cgi/trace 2>/dev/null | grep -q 200 && echo ok || echo FAILED)"
row "outbound udp 7844" "cloudflared prefers QUIC (udp 7844) and falls back to tcp 7844; neither needs an inbound port"
row "listening on 80/443" "$( (ss -ltnH 2>/dev/null || true) | awk '{print $4}' | grep -E ':(80|443)$' | tr '\n' ' ' | grep . || echo nothing)"
row "ssh port" "$(p=$(sudo -n sshd -T 2>/dev/null | awk '/^port /{print $2}' | tr '\n' ' '); echo "${p:-22 (assumed; could not ask sshd)}")"
echo "== already here"
row "docker" "$(ver docker --version)"
row "dokku" "$(have dokku && dokku version 2>&1 | head -1 || echo "not installed")"
row "nginx" "$(have nginx && nginx -v 2>&1 || echo "not installed")"
row "other web servers" "$(for s in apache2 caddy traefik haproxy; do systemctl is-active -q $s 2>/dev/null && printf '%s ' $s; done | grep . || echo none)"
row "cloudflared" "$(ver cloudflared --version)"
row "cloudflared service" "$(systemctl is-active cloudflared 2>/dev/null || true)"
row "node" "$(ver node --version)"
row "claude" "$(ver claude --version)"
row "tmux" "$(ver tmux -V)"
row "git" "$(ver git --version)"
row "ufw" "$(have ufw && (sudo -n ufw status 2>/dev/null | head -1 || echo "installed (status needs sudo)") || echo "not installed")"
row "opsbox config" "$([ -r /etc/opsbox/opsbox.env ] && echo "/etc/opsbox/opsbox.env exists (a previous install)" || echo none)"
row "claude token" "$(sudo -n test -s /etc/opsbox/claude.env 2>/dev/null && echo present || echo "not set")"
row "dokku apps" "$(have dokku && sudo -n dokku apps:list 2>/dev/null | grep -v '=====' | tr '\n' ' ' | grep . || echo none)"
row "containers running" "$(have docker && (docker ps -q 2>/dev/null || sudo -n docker ps -q 2>/dev/null) | wc -l || echo 0)"
row "human accounts" "$(getent passwd | awk -F: '$3>=1000 && $3<60000 {print $1}' | tr '\n' ' ')"
echo "== what this means"
echo "A machine with nothing under 'already here' takes every step in docs/INSTALL.md."
echo "Anything already here is somebody's working setup: read docs/INSTALL.md 'A machine that is already in use' before changing it."
