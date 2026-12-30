#!/usr/bin/env bash
# Step 2: the Cloudflare tunnel. cloudflared on this box dials out to Cloudflare; Cloudflare sends
# every request for <anything>.<domain> down that connection to nginx on this box, and dokku's nginx
# picks the app by host name. No inbound port is opened and the box's address is never published.
#
#   sudo install/20-tunnel.sh install          install cloudflared (no account needed yet)
#   sudo install/20-tunnel.sh login            HUMAN: prints a link; they pick the domain and click Authorize
#   sudo install/20-tunnel.sh create           make the tunnel, its DNS record and its service, start it
#   sudo install/20-tunnel.sh token            the other way in: a tunnel made in the dashboard; reads its token
#                                              from the terminal (hidden), never from the command line
#   sudo install/20-tunnel.sh route <name>     add a DNS record for one host name (OPSBOX_DNS=per-app, or an extra domain)
#   sudo install/20-tunnel.sh verify           is the tunnel connected, and does the public name reach this box
#
# What each of these needs from a person, click by click, is in docs/HUMAN-STEPS.md step 2.
. "$(dirname "$0")/lib.sh"
need_root
cmd="${1:-}"; shift || true
# `install` needs no settings, so a machine image can carry cloudflared (10-base.sh --image).
if [ "$cmd" != install ] || [ -e "$CONF" ]; then load_conf; fi
CF=/etc/cloudflared
NAME="${OPSBOX_TUNNEL_NAME:-opsbox}"
# cloudflared keeps the account certificate where its login put it; as root that is /root/.cloudflared.
export TUNNEL_ORIGIN_CERT="${TUNNEL_ORIGIN_CERT:-/root/.cloudflared/cert.pem}"

# The .deb pinned in install/pins.lock, by its sha256: installed when cloudflared is missing or older
# than the pin, never moved back to an older one (docs/ADR/K010).
install_cloudflared() {
  local arch want have t
  arch=$(dpkg --print-architecture)
  want=$(pin "cloudflared-$arch" version) || die "there is no cloudflared pinned for $arch"
  have=$(cloudflared --version 2>/dev/null | awk '{print $3}' || true)
  if [ -n "$have" ] && ! dpkg --compare-versions "$have" lt "$want"; then note "cloudflared: $(cloudflared --version)"; return; fi
  say "installing cloudflared $want, checked against its sha256"
  t=$(mktemp -d); chmod 755 "$t"
  fetch_pinned "cloudflared-$arch" "$t/cloudflared.deb" || exit 1
  chmod 644 "$t/cloudflared.deb"
  DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y -qq "$t/cloudflared.deb" >/dev/null
  rm -rf "${t:?}"
  note "cloudflared: $(cloudflared --version)"
  [ -z "$have" ] || ! systemctl is-active -q cloudflared 2>/dev/null \
    || note "the tunnel running now keeps cloudflared $have until: sudo systemctl restart cloudflared"
}

write_unit() {
  cat > /etc/systemd/system/cloudflared.service <<UNIT
[Unit]
Description=cloudflared tunnel ($NAME -> nginx on this box)
After=network-online.target
Wants=network-online.target

[Service]
TimeoutStartSec=15
Type=notify
ExecStart=$(command -v cloudflared) --no-autoupdate --config $CF/config.yml tunnel run
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable -q cloudflared.service
  systemctl restart cloudflared.service
}

write_config() {  # $1 = tunnel id
  [ ! -e "$CF/config.yml" ] || cp "$CF/config.yml" "$CF/config.yml.bak-$(date +%s)"
  cat > "$CF/config.yml" <<YML
# Written by install/20-tunnel.sh. Every name under the domain goes to nginx on this box; dokku's
# nginx picks the app by host name and refuses names no app has claimed.
tunnel: $1
credentials-file: $CF/$1.json
protocol: auto
loglevel: info
ingress:
  - hostname: "*.$OPSBOX_DOMAIN"
    service: http://127.0.0.1:80
    originRequest:
      connectTimeout: 30s
  - service: http_status:404
YML
  chmod 644 "$CF/config.yml"
  cloudflared tunnel --config "$CF/config.yml" ingress validate >/dev/null || die "cloudflared rejected $CF/config.yml"
}

verify() {
  say "tunnel"
  systemctl is-active -q cloudflared.service || die "cloudflared.service is not running: journalctl -u cloudflared -n 40"
  n=$(journalctl -u cloudflared --since "-10min" --no-pager 2>/dev/null | grep -c "Registered tunnel connection" || true)
  note "service active; connections registered in the last 10 minutes: $n"
  say "the public name"
  # The console's front page carries its build stamp; the same stamp through Cloudflare proves the whole path.
  local_stamp=$(curl -s -m 10 -H "Host: $HOST" -H "X-Forwarded-Proto: https" http://127.0.0.1/ | grep -o 'build-[0-9a-f]*' | head -1 || true)
  seen=$(mktemp)
  code=$(curl -s -m 20 -o "$seen" -w '%{http_code}' "https://$HOST/" || true)
  pub_stamp=$(grep -o 'build-[0-9a-f]*' "$seen" 2>/dev/null | head -1 || true); rm -f "$seen"
  if [ -n "$local_stamp" ] && [ "$pub_stamp" = "$local_stamp" ]; then
    note "https://$HOST/ serves $pub_stamp, the same build nginx serves here: the tunnel reaches this box"
    set_conf OPSBOX_TUNNEL 1
    return 0
  fi
  if [ -z "$local_stamp" ]; then
    # Before the console is installed no app claims the name, and nginx closes the connection (444).
    # Cloudflare reports that as 502 or 520; a tunnel that is not connected reports 530 or 1033.
    case "$code" in
      502|520) note "https://$HOST/ answers $code: Cloudflare reached this box and nginx refused the unclaimed name. That is right before step 4."
               set_conf OPSBOX_TUNNEL 1; return 0 ;;
    esac
  fi
  warn "https://$HOST/ answered ${code:-nothing} (stamp here: ${local_stamp:-none}, public: ${pub_stamp:-none})"
  note "530 or error 1033: the tunnel is not connected.  DNS error: the *.$OPSBOX_DOMAIN record is missing or the domain's"
  note "nameservers are not Cloudflare's yet.  403 with a Cloudflare page: a security rule or Access policy is in front."
  note "docs/CLOUDFLARE.md 'When the public name does not answer' walks through each."
  return 1
}

case "$cmd" in
  install) install_cloudflared ;;
  login)
    install_cloudflared
    if [ -s "$TUNNEL_ORIGIN_CERT" ]; then note "already logged in ($TUNNEL_ORIGIN_CERT exists); remove it to log in again"; exit 0; fi
    human "open the link below in a browser signed in to Cloudflare, choose $OPSBOX_DOMAIN, click Authorize. This command finishes by itself."
    cloudflared tunnel login
    [ -s "$TUNNEL_ORIGIN_CERT" ] || die "no certificate was written; run this again"
    chmod 600 "$TUNNEL_ORIGIN_CERT"
    note "logged in: this box may now create tunnels and DNS records for the chosen domain" ;;
  create)
    install_cloudflared
    [ -s "$TUNNEL_ORIGIN_CERT" ] || die "not logged in to Cloudflare yet: sudo install/20-tunnel.sh login"
    install -d -o root -g root -m 755 "$CF"
    id=$(cloudflared tunnel list --name "$NAME" --output json 2>/dev/null | jq -r '.[0].id // empty')
    if [ -z "$id" ]; then
      say "creating tunnel '$NAME'"
      cloudflared tunnel create "$NAME" >/dev/null
      id=$(cloudflared tunnel list --name "$NAME" --output json | jq -r '.[0].id // empty')
      [ -n "$id" ] || die "the tunnel was not created"
    else
      note "tunnel '$NAME' exists ($id)"
    fi
    if [ ! -s "$CF/$id.json" ]; then
      [ -s "/root/.cloudflared/$id.json" ] || die "the credentials of tunnel $id are not on this box (it was created elsewhere). Delete it in the dashboard or set OPSBOX_TUNNEL_NAME to a new name in $CONF, then run this again"
      install -o root -g root -m 600 "/root/.cloudflared/$id.json" "$CF/$id.json"
    fi
    write_config "$id"
    say "DNS"
    if [ "${OPSBOX_DNS:-wildcard}" = wildcard ]; then
      if cloudflared tunnel route dns --overwrite-dns "$id" "*.$OPSBOX_DOMAIN" 2>&1 | tail -1; then :; else
        warn "could not add the wildcard record"
        human "in the Cloudflare dashboard: $OPSBOX_DOMAIN > DNS > Records > Add record: type CNAME, name *, target $id.cfargotunnel.com, proxied (orange cloud)."
      fi
    else
      cloudflared tunnel route dns --overwrite-dns "$id" "$HOST" 2>&1 | tail -1
    fi
    write_unit
    sleep 6
    verify || true ;;
  token)
    install_cloudflared
    human "paste the tunnel token from the dashboard (Zero Trust > Networks > Tunnels > your tunnel > Install connector). It will not be shown."
    read -r -s -p "token: " tok; echo
    [ "${#tok}" -gt 40 ] || die "that does not look like a tunnel token"
    systemctl disable -q --now cloudflared.service 2>/dev/null || true
    cloudflared service uninstall >/dev/null 2>&1 || true
    # The token goes into a file only root reads and reaches cloudflared in its environment: never on
    # a command line or in a unit file, where every account on the box could read it.
    install -d -o root -g root -m 755 "$CF"
    ( umask 077; printf 'TUNNEL_TOKEN=%s\n' "$tok" > "$CF/tunnel-token.env" )
    chown root:root "$CF/tunnel-token.env"; chmod 600 "$CF/tunnel-token.env"
    unset tok
    cat > /etc/systemd/system/cloudflared.service <<UNIT
[Unit]
Description=cloudflared tunnel (run by its token -> nginx on this box)
After=network-online.target
Wants=network-online.target

[Service]
TimeoutStartSec=15
Type=notify
EnvironmentFile=$CF/tunnel-token.env
ExecStart=$(command -v cloudflared) --no-autoupdate tunnel run
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload
    systemctl enable -q cloudflared.service
    systemctl restart cloudflared.service
    note "connector installed. In the dashboard the tunnel needs a public hostname: *.$OPSBOX_DOMAIN -> http://localhost:80"
    sleep 6
    verify || true ;;
  route)
    name="${1:?usage: 20-tunnel.sh route <host name>}"
    [ -s "$TUNNEL_ORIGIN_CERT" ] || die "not logged in to Cloudflare on this box (install/20-tunnel.sh login); add the record in the dashboard instead"
    id=$(awk '/^tunnel:/ {print $2}' "$CF/config.yml")
    cloudflared tunnel route dns --overwrite-dns "$id" "$name" ;;
  verify) verify ;;
  *) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
