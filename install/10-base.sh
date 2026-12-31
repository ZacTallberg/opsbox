#!/usr/bin/env bash
# Step 1: the box itself. Settings file, packages, Docker and dokku, the firewall, the repository
# directory and the opsbox-* commands. Idempotent: run it again after changing a setting.
#
#   sudo install/10-base.sh --domain example.com [--agent claude|gemini|chatgpt] [--model ID]
#                           [--operator NAME (you sign in with it)] [--agent-user NAME (its Linux account)]
#                           [--time-zone Area/City] [--lan-cidr 192.168.0.0/24] [--ssh-from CIDR]
#                           [--firewall ufw|none] [--skip-dokku]
#   sudo install/10-base.sh --image     for a machine image: all of the above that needs no domain (no
#                                       settings file, global domain or firewall yet). On a machine made
#                                       from the image, the run with --domain does the rest.
#
# Options only matter on the first run (they seed /etc/opsbox/opsbox.env); afterwards edit that file.
# Docker and dokku come from their own package repositories, signed with keys pinned in
# install/pins.lock: nothing is downloaded that is not checked against that file (docs/ADR/K010).
. "$(dirname "$0")/lib.sh"
need_root
DOMAIN="" AI_ARG="" OPERATOR_ARG="" AGENT_ARG="" MODEL_ARG="" TZ_ARG="" LAN_ARG="" SSH_ARG="" FW_ARG="" SKIP_DOKKU=0 IMAGE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN=$2; shift ;; --agent) AI_ARG=$2; shift ;; --operator) OPERATOR_ARG=$2; shift ;; --agent-user) AGENT_ARG=$2; shift ;;
    --model) MODEL_ARG=$2; shift ;; --time-zone) TZ_ARG=$2; shift ;; --lan-cidr) LAN_ARG=$2; shift ;;
    --ssh-from) SSH_ARG=$2; shift ;; --firewall) FW_ARG=$2; shift ;; --skip-dokku) SKIP_DOKKU=1 ;;
    --image) IMAGE=1 ;;
    -h|--help) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown option $1" ;;
  esac
  shift
done
DOKKU_VERSION=$(pin dokku version)
if [ "$IMAGE" = 1 ]; then
  [ -z "$DOMAIN$AI_ARG$OPERATOR_ARG$AGENT_ARG$MODEL_ARG$TZ_ARG$LAN_ARG$SSH_ARG$FW_ARG" ] \
    || die "--image takes no settings: they belong to each machine, and its run with --domain writes them"
  [ ! -e "$CONF" ] || die "$CONF exists, so this machine is set up already: run this without --image"
fi

say "settings file"
install -d -o root -g root -m 755 /etc/opsbox
if [ "$IMAGE" = 1 ]; then
  note "none yet (--image): the run with --domain on each machine made from this image writes $CONF"
elif [ ! -e "$CONF" ]; then
  [ -n "$DOMAIN" ] || die "first run: pass --domain <your domain> (the name your apps will live under)"
  printf '%s' "$DOMAIN" | grep -Eq '^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$' || die "'$DOMAIN' does not look like a domain name"
  agent_facts "${AI_ARG:-claude}" || exit 1
  [ -z "$MODEL_ARG" ] || agent_model --model "$MODEL_ARG" >/dev/null || exit 1
  install -o root -g root -m 644 "$OPSBOX_REPO/install/opsbox.env.example" "$CONF"
  set_conf OPSBOX_AGENT "$AI"; set_conf OPSBOX_MODEL "$AI_MODEL"; set_conf OPSBOX_FALLBACK_MODEL "$AI_SPARE"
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
if [ "$IMAGE" = 0 ]; then
  load_conf
  [ "$(echo "$AGENT" | tr -d 'a-z0-9_-')" = "" ] || die "OPSBOX_AGENT_USER must be lowercase letters, digits, - or _"
  if getent group "$AGENT" >/dev/null && ! id "$AGENT" >/dev/null 2>&1; then
    die "a group named '$AGENT' exists with no such user; choose another OPSBOX_AGENT_USER in $CONF"
  fi
  [ -z "$AI_ARG" ] || [ "$AI_ARG" = "$AI" ] || warn "this box is set to $AI_LABEL already: sudo opsbox-setup agent use $AI_ARG moves it"
  note "domain $OPSBOX_DOMAIN · console https://$HOST · agent $AI_LABEL ($AI_PROG), as the account $AGENT · operator sign-in '$OPERATOR'"
fi

say "packages"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
apt-get update -qq
apt-get install -y -qq ca-certificates curl wget git tmux acl jq rsync restic sqlite3 zstd python3 python3-websockets ufw >/dev/null
note "$(tmux -V) · $(git --version) · python3-websockets $(python3 -c 'import websockets; print(websockets.__version__)')"

if [ "$SKIP_DOKKU" = 1 ]; then
  say "dokku: skipped (--skip-dokku)"
elif command -v dokku >/dev/null 2>&1; then
  say "dokku: already installed ($(dokku version))"
else
  say "Docker and dokku $DOKKU_VERSION from their signed package repositories (this takes a few minutes)"
  listeners=$( (ss -ltnH 2>/dev/null || true) | awk '{print $4}' | grep -E ':(80|443)$' || true)
  [ -z "$listeners" ] || die "something already listens on port 80 or 443 ($listeners). dokku installs nginx there; see docs/INSTALL.md 'A machine that is already in use'"
  # dokku's own installer (bootstrap.sh) would do these steps, but it runs get.docker.com's script
  # unchecked and takes dokku's signing key from the web as it finds it. Here both keys are the
  # pinned files, and apt checks every package against them.
  # shellcheck disable=SC1091
  . /etc/os-release
  case "${ID:-}:${VERSION_CODENAME:-}" in
    ubuntu:jammy|ubuntu:noble|debian:bullseye|debian:bookworm|debian:trixie) dist=$VERSION_CODENAME ;;
    ubuntu:?*) dist=noble ;;      # dokku publishes for these releases only; its installer falls back the same way
    debian:?*) dist=bookworm ;;
    *) die "Docker and dokku are installed here on Ubuntu or Debian; this is ${PRETTY_NAME:-a system that does not say what it is}" ;;
  esac
  log=/var/log/opsbox-dokku-install.log; : > "$log"
  step() { "$@" >> "$log" 2>&1 || die "the Docker and dokku install stopped at '$*': read $log"; }
  if [ "$ID" = ubuntu ]; then
    # Some of dokku's dependencies (parallel, dos2unix) are in Ubuntu's universe component.
    command -v add-apt-repository >/dev/null || step apt-get install -y -qq --no-install-recommends software-properties-common
    step add-apt-repository -y universe
  fi
  install -d -o root -g root -m 755 /etc/apt/keyrings
  if ! command -v docker >/dev/null 2>&1; then
    fetch_pinned docker-apt-key /etc/apt/keyrings/docker.asc || exit 1
    chmod 644 /etc/apt/keyrings/docker.asc
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" > /etc/apt/sources.list.d/docker.list
  fi
  fetch_pinned dokku-apt-key /etc/apt/keyrings/dokku.asc || exit 1
  chmod 644 /etc/apt/keyrings/dokku.asc
  echo "deb [signed-by=/etc/apt/keyrings/dokku.asc] https://packagecloud.io/dokku/dokku/$ID/ $dist main" > /etc/apt/sources.list.d/dokku.list
  step apt-get update -qq
  # Docker CE as get.docker.com would install it: the newest release in Docker's signed repository.
  command -v docker >/dev/null 2>&1 || step apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  # No web installer, virtual hosts on, the domain as the global name: `dokku apps:create x` is x.<domain>.
  # An image has no domain yet: box.invalid stands in until the run with --domain on its machine.
  if [ "$IMAGE" = 1 ]; then dokku_host=box.invalid; else dokku_host=$OPSBOX_DOMAIN; fi
  echo "dokku dokku/web_config boolean false"            | debconf-set-selections
  echo "dokku dokku/vhost_enable boolean true"           | debconf-set-selections
  echo "dokku dokku/hostname string $dokku_host"         | debconf-set-selections
  echo "dokku dokku/skip_key_file boolean true"          | debconf-set-selections
  # Every app here builds from its own Dockerfile. herokuish, which dokku recommends for apps without
  # one, is left out: installing it pulls a 1 GB build image by its tag, not by its digest.
  step apt-get install -y -qq "dokku=$DOKKU_VERSION" herokuish-
  touch /etc/opsbox/nginx-is-ours   # what it listens on is this kit's to set (below)
  step dokku plugin:install-dependencies --core
  note "$(dokku version) · $(docker --version)"
fi
if command -v dokku >/dev/null 2>&1; then
  if [ "$IMAGE" = 1 ]; then
    note "global domain: none yet (--image)"
  else
    dokku domains:report --global 2>/dev/null | grep -q "$OPSBOX_DOMAIN" || dokku domains:set-global "$OPSBOX_DOMAIN" >/dev/null
    # A machine made from an image carries the stand-in name until now.
    [ "$(cat /home/dokku/HOSTNAME 2>/dev/null)" != box.invalid ] || echo "$OPSBOX_DOMAIN" > /home/dokku/HOSTNAME
    note "global domain $OPSBOX_DOMAIN"
  fi
  # App names plus the domain make long server names; nginx's default bucket is too small for some.
  [ -e /etc/nginx/conf.d/server_names_hash_bucket_size.conf ] || echo 'server_names_hash_bucket_size 512;' > /etc/nginx/conf.d/server_names_hash_bucket_size.conf
  # The tunnel runs on this machine, so nginx listens on this machine's own address and on no network,
  # unless OPSBOX_LAN_CIDR opens it to one. A dokku that was here before the kit keeps its own setting.
  how=reload v4=0.0.0.0 v6=:: ; [ -n "${OPSBOX_LAN_CIDR:-}" ] || { v4=127.0.0.1; v6=::1; }
  if [ -e /etc/opsbox/nginx-is-ours ]; then
    if [ "$(dokku nginx:report --global --nginx-global-bind-address-ipv4 2>/dev/null)" != "$v4" ]; then
      dokku nginx:set --global bind-address-ipv4 "$v4" >/dev/null
      dokku nginx:set --global bind-address-ipv6 "$v6" >/dev/null
      rm -f /etc/nginx/conf.d/00-default-vhost.conf
      how=restart   # a reload cannot swap every address for one of them
      [ -z "$(dokku --quiet apps:list 2>/dev/null)" ] || dokku proxy:build-config --all >/dev/null
    fi
  else v4=0.0.0.0 v6=::; fi
  # A request for a host name no app has claimed gets no answer at all, rather than the first app.
  if [ ! -e /etc/nginx/conf.d/00-default-vhost.conf ]; then
    cat > /etc/nginx/conf.d/00-default-vhost.conf <<NGINX
server {
    listen      $v4:80 default_server;
    listen      [$v6]:80 default_server;
    server_name _;
    access_log  off;
    return 444;
}
NGINX
  fi
  rm -f /etc/nginx/sites-enabled/default
  nginx -t >/dev/null 2>&1 && systemctl $how nginx || { nginx -t; die "nginx rejected its config"; }
  note "nginx listens on $v4 · unknown host names are refused"
fi

say "firewall"
if [ "$IMAGE" = 1 ]; then
  note "not yet (--image): the run with --domain on each machine turns it on, with that machine's settings"
elif [ "${OPSBOX_FIREWALL:-ufw}" = ufw ]; then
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
  [ "${v4:-0.0.0.0}" = 127.0.0.1 ] || warn "with no firewall, port 80 on this machine answers the console in plain HTTP to whoever can reach it, past Cloudflare. Only do this on a network of your own (docs/SECURITY.md)."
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
# The tools that open a page read pins.lock and browser.Dockerfile from here too.
rm -rf /usr/local/share/opsbox/install
cp -r "$OPSBOX_REPO/install" /usr/local/share/opsbox/install
chown -R root:root /usr/local/share/opsbox/install
install -d -o root -g root -m 755 /usr/local/lib/opsbox
install -o root -g root -m 644 "$OPSBOX_REPO/kit/agents.sh" /usr/local/lib/opsbox/agents.sh
install -o root -g root -m 755 "$OPSBOX_REPO/kit/agent-bridge.py" /usr/local/lib/opsbox/agent-bridge.py
git -C "$OPSBOX_REPO" rev-parse --short=7 HEAD > /usr/local/share/opsbox/VERSION 2>/dev/null || echo unknown > /usr/local/share/opsbox/VERSION
install -d -o root -g root -m 755 /var/lib/opsbox /var/lib/opsbox/blessed /var/lib/opsbox/canary
note "$(ls /usr/local/bin/opsbox-* | xargs -n1 basename | tr '\n' ' ')"

if [ "$IMAGE" = 1 ]; then
  say "base done for an image. On each machine made from it: sudo install/10-base.sh --domain <domain> finishes this step"
else
  say "base done. Next: install/20-tunnel.sh (docs/HUMAN-STEPS.md step 2) and install/30-agent.sh"
fi
