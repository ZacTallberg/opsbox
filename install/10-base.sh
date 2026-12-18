#!/usr/bin/env bash
# Step 1: the box itself. Settings file, packages, Docker and dokku, the firewall, the repository
# directory and the opsbox-* commands. Idempotent: run it again after changing a setting.
#
#   sudo install/10-base.sh --domain example.com [--operator NAME] [--agent-user NAME] [--model ID]
#                           [--time-zone Area/City] [--lan-cidr 192.168.0.0/24] [--ssh-from CIDR]
#                           [--firewall ufw|none] [--skip-dokku]
#
# Options only matter on the first run (they seed /etc/opsbox/opsbox.env); afterwards edit that file.
. "$(dirname "$0")/lib.sh"
need_root
DOMAIN="" OPERATOR_ARG="" AGENT_ARG="" MODEL_ARG="" TZ_ARG="" LAN_ARG="" SSH_ARG="" FW_ARG="" SKIP_DOKKU=0
while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN=$2; shift ;; --operator) OPERATOR_ARG=$2; shift ;; --agent-user) AGENT_ARG=$2; shift ;;
    --model) MODEL_ARG=$2; shift ;; --time-zone) TZ_ARG=$2; shift ;; --lan-cidr) LAN_ARG=$2; shift ;;
    --ssh-from) SSH_ARG=$2; shift ;; --firewall) FW_ARG=$2; shift ;; --skip-dokku) SKIP_DOKKU=1 ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown option $1" ;;
  esac
  shift
done
DOKKU_TAG="${DOKKU_TAG:-v0.38.17}"

say "settings file"
install -d -o root -g root -m 755 /etc/opsbox
if [ ! -e "$CONF" ]; then
  [ -n "$DOMAIN" ] || die "first run: pass --domain <your domain> (the name your apps will live under)"
  printf '%s' "$DOMAIN" | grep -Eq '^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$' || die "'$DOMAIN' does not look like a domain name"
  install -o root -g root -m 644 "$OPSBOX_REPO/install/opsbox.env.example" "$CONF"
  set_conf OPSBOX_DOMAIN "$DOMAIN"
  set_conf OPSBOX_OPS_HOST "ops.$DOMAIN"
  [ -z "$OPERATOR_ARG" ] || set_conf OPSBOX_OPERATOR "$OPERATOR_ARG"
  [ -z "$AGENT_ARG" ] || set_conf OPSBOX_AGENT_USER "$AGENT_ARG"
  [ -z "$MODEL_ARG" ] || set_conf OPSBOX_MODEL "$MODEL_ARG"
  set_conf OPSBOX_TIME_ZONE "${TZ_ARG:-$(timedatectl show -p Timezone --value 2>/dev/null || echo UTC)}"
  [ -z "$LAN_ARG" ] || set_conf OPSBOX_LAN_CIDR "$LAN_ARG"
  [ -z "$SSH_ARG" ] || set_conf OPSBOX_SSH_FROM "$SSH_ARG"
  [ -z "$FW_ARG" ] || set_conf OPSBOX_FIREWALL "$FW_ARG"
  # Each running chat holds roughly 300-400 MB. Leave the apps most of a small machine.
  mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
  if   [ "$mem_mb" -lt 3500 ];  then set_conf OPSBOX_MAX_LIVE 2; set_conf OPSBOX_MEMORY_MAX 1500M
  elif [ "$mem_mb" -lt 7500 ];  then set_conf OPSBOX_MAX_LIVE 3; set_conf OPSBOX_MEMORY_MAX 2500M
  elif [ "$mem_mb" -lt 15500 ]; then set_conf OPSBOX_MAX_LIVE 5; set_conf OPSBOX_MEMORY_MAX 5G
  else set_conf OPSBOX_MAX_LIVE 8; set_conf OPSBOX_MEMORY_MAX "$((mem_mb / 1024 / 4))G"; fi
  note "wrote $CONF"
else
  note "$CONF exists: keeping it (edit the file to change a setting)"
fi
load_conf
[ "$(echo "$AGENT" | tr -d 'a-z0-9_-')" = "" ] || die "OPSBOX_AGENT_USER must be lowercase letters, digits, - or _"
if getent group "$AGENT" >/dev/null && ! id "$AGENT" >/dev/null 2>&1; then
  die "a group named '$AGENT' exists with no such user; choose another OPSBOX_AGENT_USER in $CONF"
fi
note "domain $OPSBOX_DOMAIN · console https://$HOST · agent account $AGENT · operator sign-in '$OPERATOR'"

say "packages"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
apt-get update -qq
apt-get install -y -qq ca-certificates curl wget git tmux acl jq rsync sqlite3 python3 python3-websockets ufw >/dev/null
note "$(tmux -V) · $(git --version) · python3-websockets $(python3 -c 'import websockets; print(websockets.__version__)')"

if [ "$SKIP_DOKKU" = 1 ]; then
  say "dokku: skipped (--skip-dokku)"
elif command -v dokku >/dev/null 2>&1; then
  say "dokku: already installed ($(dokku version))"
else
  say "Docker and dokku $DOKKU_TAG (this takes a few minutes)"
  listeners=$( (ss -ltnH 2>/dev/null || true) | awk '{print $4}' | grep -E ':(80|443)$' || true)
  [ -z "$listeners" ] || die "something already listens on port 80 or 443 ($listeners). dokku installs nginx there; see docs/INSTALL.md 'A machine that is already in use'"
  tmp=$(mktemp -d)
  wget -q -O "$tmp/bootstrap.sh" "https://dokku.com/install/$DOKKU_TAG/bootstrap.sh"
  # No web installer, virtual hosts on, the domain as the global name: `dokku apps:create x` is x.<domain>.
  echo "dokku dokku/web_config boolean false"            | debconf-set-selections
  echo "dokku dokku/vhost_enable boolean true"           | debconf-set-selections
  echo "dokku dokku/hostname string $OPSBOX_DOMAIN"      | debconf-set-selections
  echo "dokku dokku/skip_key_file boolean true"          | debconf-set-selections
  DOKKU_TAG="$DOKKU_TAG" bash "$tmp/bootstrap.sh" > /var/log/opsbox-dokku-install.log 2>&1 \
    || die "the dokku installer failed: read /var/log/opsbox-dokku-install.log"
  rm -rf "${tmp:?}"
  note "$(dokku version) · $(docker --version)"
fi
if command -v dokku >/dev/null 2>&1; then
  dokku domains:report --global 2>/dev/null | grep -q "$OPSBOX_DOMAIN" || dokku domains:set-global "$OPSBOX_DOMAIN" >/dev/null
  # App names plus the domain make long server names; nginx's default bucket is too small for some.
  [ -e /etc/nginx/conf.d/server_names_hash_bucket_size.conf ] || echo 'server_names_hash_bucket_size 512;' > /etc/nginx/conf.d/server_names_hash_bucket_size.conf
  # A request for a host name no app has claimed gets no answer at all, rather than the first app.
  if [ ! -e /etc/nginx/conf.d/00-default-vhost.conf ]; then
    cat > /etc/nginx/conf.d/00-default-vhost.conf <<'NGINX'
server {
    listen      80 default_server;
    listen      [::]:80 default_server;
    server_name _;
    access_log  off;
    return 444;
}
NGINX
  fi
  rm -f /etc/nginx/sites-enabled/default
  nginx -t >/dev/null 2>&1 && systemctl reload nginx || { nginx -t; die "nginx rejected its config"; }
  note "global domain $OPSBOX_DOMAIN; unknown host names are refused"
fi

say "firewall"
if [ "${OPSBOX_FIREWALL:-ufw}" = ufw ]; then
  ports=$(sshd -T 2>/dev/null | awk '/^port /{print $2}'); ports=${ports:-22}
  for p in $ports; do
    if [ -n "${OPSBOX_SSH_FROM:-}" ]; then ufw allow from "$OPSBOX_SSH_FROM" to any port "$p" proto tcp >/dev/null
    else ufw allow "$p/tcp" >/dev/null; fi
  done
  [ -z "${OPSBOX_LAN_CIDR:-}" ] || ufw allow from "$OPSBOX_LAN_CIDR" to any port 80 proto tcp >/dev/null
  ufw --force enable >/dev/null
  note "ufw on: ssh ($(echo $ports)) from ${OPSBOX_SSH_FROM:-anywhere}; port 80 from ${OPSBOX_LAN_CIDR:-nowhere (the tunnel reaches nginx on loopback)}"
else
  note "left alone (OPSBOX_FIREWALL=none)"
  warn "with no firewall, port 80 on this machine answers the console in plain HTTP to whoever can reach it, past Cloudflare. Only do this on a network of your own (docs/SECURITY.md)."
fi

say "repositories: /srv/git, group gitops"
getent group gitops >/dev/null || groupadd gitops
install -d -o root -g root -m 755 /srv/git
[ -z "${SUDO_USER:-}" ] || [ "$SUDO_USER" = root ] || usermod -aG gitops "$SUDO_USER"
git config --system init.defaultBranch main

say "opsbox commands in /usr/local/bin"
for f in "$OPSBOX_REPO"/bin/opsbox-*; do install -o root -g root -m 755 "$f" "/usr/local/bin/$(basename "$f")"; done
install -d -o root -g root -m 755 /usr/local/share/opsbox
rm -rf /usr/local/share/opsbox/template
cp -r "$OPSBOX_REPO/template" /usr/local/share/opsbox/template
# The setup steps a person runs again later (a new token, the password, backups): `opsbox-setup`
# runs this copy, which every kit install renews, so they do not grow old with this checkout.
rm -rf /usr/local/share/opsbox/install
cp -r "$OPSBOX_REPO/install" /usr/local/share/opsbox/install
chown -R root:root /usr/local/share/opsbox/install
git -C "$OPSBOX_REPO" rev-parse --short=7 HEAD > /usr/local/share/opsbox/VERSION 2>/dev/null || echo unknown > /usr/local/share/opsbox/VERSION
install -d -o root -g root -m 755 /var/lib/opsbox /var/lib/opsbox/blessed /var/lib/opsbox/canary
note "$(ls /usr/local/bin/opsbox-* | xargs -n1 basename | tr '\n' ' ')"

say "base done. Next: install/20-tunnel.sh (docs/HUMAN-STEPS.md step 2) and install/30-agent.sh"
