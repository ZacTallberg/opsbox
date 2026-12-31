#!/usr/bin/env bash
# Inside a test machine (tools/rig/rig puts it there): install the kit in the documented order with nobody at a
# terminal, then use it. Never for a computer anyone uses: it sends the model makers' addresses to a stand-in.
#   guest.sh install|fresh|update|restarted <agent> <address> <release> [<bundle>]
#     install   the kit at that release        fresh       install, then use
#     update    take that release, then use    restarted   the computer was restarted: everything came back by itself
set -euo pipefail
what=$1 agent=$2 from=${3:-} release=${4:-} bundle=${5:-}
[ -d /etc/cloud ] && [ "$(hostname)" = friendbox ] || { echo "guest.sh is for the rig's own machines" >&2; exit 2; }
exec </dev/null
cd ~
step() { # step <what a person would call it> <command...>: its lines are shown when it fails, and only those of interest when not
  local name=$1 t0 rc=0; shift; t0=$(date +%s); mkdir -p ~/out
  "$@" > ~/out/step.out 2>&1 || rc=$?
  cat ~/out/step.out >> ~/out/all.out
  if [ "$rc" = 0 ]; then echo "ok   $name ($(( $(date +%s) - t0 ))s)"; grep -E "^(WARN|HUMAN)" ~/out/step.out | sort -u | cut -c1-220 | sed 's/^/       /' || true
  else echo "FAIL $name (exit $rc, $(( $(date +%s) - t0 ))s)"; tail -40 ~/out/step.out | cut -c1-300 | sed 's/^/       /'; exit 1; fi
}

standin() { # the three makers' addresses, answered on this machine under a certificate it trusts
  sudo mkdir -p /opt/standin; sudo cp ~/standin_models.py /opt/standin/
  if [ ! -f /opt/standin/s.crt ]; then ( cd /opt/standin
    sudo openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -keyout ca.key -out ca.crt -subj "/CN=standin ca"
    sudo openssl req -newkey rsa:2048 -nodes -keyout s.key -out s.csr -subj "/CN=standin"
    printf 'subjectAltName=DNS:generativelanguage.googleapis.com,DNS:api.openai.com,DNS:api.anthropic.com\n' | sudo tee ext >/dev/null
    sudo openssl x509 -req -in s.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 3650 -extfile ext -out s.crt
    sudo cp ca.crt /usr/local/share/ca-certificates/standin.crt; sudo update-ca-certificates )
    printf '127.0.0.77 generativelanguage.googleapis.com api.openai.com api.anthropic.com\n' | sudo tee -a /etc/hosts >/dev/null
    printf '%s\n' 'import ssl, sys' 'sys.path.insert(0, "/opt/standin")' 'import standin_models as m' 'from http.server import ThreadingHTTPServer' \
      's = ThreadingHTTPServer(("127.0.0.77", 8443), m.H)' 'c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/opt/standin/s.crt", "/opt/standin/s.key")' \
      's.socket = c.wrap_socket(s.socket, server_side=True)' 's.serve_forever()' | sudo tee /opt/standin/tls.py >/dev/null
    # 443 itself stays free: the install refuses a machine where something already listens there.
    to='-d 127.0.0.77 -p tcp --dport 443 -j DNAT --to-destination 127.0.0.77:8443'
    printf "[Service]\nEnvironment=STANDIN_LOG=/opt/standin/log\nExecStartPre=/bin/sh -c 'iptables -t nat -C OUTPUT $to 2>/dev/null || iptables -t nat -A OUTPUT $to'\nExecStart=/usr/bin/python3 /opt/standin/tls.py\nRestart=always\n[Install]\nWantedBy=multi-user.target\n" | sudo tee /etc/systemd/system/standin.service >/dev/null
    sudo systemctl enable -q standin
  fi
  sudo systemctl restart standin
  for _ in $(seq 20); do curl -fsS https://api.openai.com/v1/models >/dev/null 2>&1 && return 0; sleep 0.5; done
  echo "the stand-in servers do not answer"; return 1
}

get_kit() {
  sudo apt-get update -qq; sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git
  git clone -q "$from" ~/opsbox; cd ~/opsbox
  if [ -n "$bundle" ]; then git fetch -q ~/"$bundle" HEAD; git checkout -q -B main FETCH_HEAD; own_signature
  elif [ "$release" != "$(git describe --tags --exact-match origin/main 2>/dev/null || echo main)" ]; then git checkout -q -B main "$release"; fi
  git log --oneline -1
}
own_signature() { # an unpublished version, signed as a release by a key only this machine knows
  [ -f ~/.rigkey ] || ssh-keygen -q -t ed25519 -N '' -f ~/.rigkey
  git -c user.name=rig -c user.email=rig@example.test -c gpg.format=ssh -c user.signingkey="$HOME/.rigkey" tag -f -s -m unpublished r2099.1.1 HEAD
  sudo mkdir -p /etc/opsbox; [ -s /etc/opsbox/release-signers ] || sudo install -m 644 install/release-signers /etc/opsbox/release-signers
  grep -qF "$(cut -d' ' -f2 ~/.rigkey.pub)" /etc/opsbox/release-signers || printf 'releases@opsbox namespaces="git" %s\n' "$(cut -d' ' -f1,2 ~/.rigkey.pub)" | sudo tee -a /etc/opsbox/release-signers >/dev/null
}
sign_in() { # what the person pastes, made up; kept in two parts because a box refuses a push with a line that looks like a real one
  if [ "$agent" = claude ]; then printf 'sk-ant-%s\n' oat01-stand-in-0123456789abcdefghijklmnopqrstuvwxyz0123456789 | sudo install/30-agent.sh sign-in
  else printf 'stand-in-key-0123456789abcdef\n' | sudo install/30-agent.sh sign-in key; fi
}
password() {
  [ -s ~/.pw ] || ( umask 077; head -c 18 /dev/urandom | base64 | tr -d '/+=' > ~/.pw )
  local c; c=$(sudo docker ps --format '{{.Names}}' | grep '^ops\.web' | head -1)
  printf 'from django.contrib.auth import get_user_model as g\nu,_=g().objects.get_or_create(username="friend");u.is_staff=u.is_superuser=True;u.set_password("%s");u.save()\n' "$(cat ~/.pw)" \
    | sudo docker exec -i "$c" python manage.py shell
}
install_kit() {
  step "the kit, from $([ -n "$bundle" ] && echo a bundle || echo "$from")" get_kit
  cd ~/opsbox; echo "     $(git log --oneline -1)"
  step "stand-ins for the model makers" standin
  step "00-preflight" sudo install/00-preflight.sh
  step "10-base" sudo install/10-base.sh --domain example.test --operator friend --agent "$agent"
  step "20-tunnel install" sudo install/20-tunnel.sh install
  step "30-agent install" sudo install/30-agent.sh install
  step "30-agent sign-in" sign_in
  step "30-agent verify" sudo install/30-agent.sh verify
  step "40-console" sudo env SKIP_BROWSER=1 install/40-console.sh
  step "50-extras" sudo install/50-extras.sh
}
doctor() { # nothing wrong; what waits on a person (the tunnel, a backup's place) is right on a machine nobody owns
  local out rc=0; out=$(sudo opsbox-doctor --live 2>&1) || rc=$?
  tail -1 <<<"$out"; grep -E "^0 wrong|^everything checks out" <<<"$(tail -1 <<<"$out")" >/dev/null && return 0
  printf '%s\n' "$out" | grep -vE '^ +ok '; return 1
}
an_app() { # an app from the template, live, the way the agent does it
  # shellcheck disable=SC2016
  sudo -iu opsagent bash -c 'set -e; [ -d ~/work/notes ] || opsbox-app-new notes "Shared notes for the house"; cd ~/work/notes; echo >> README.md; git commit -qam "a change"; git push -q; opsbox-app-deploy' 
  local sha; sha=$(sudo -u opsagent git -C /home/opsagent/work/notes rev-parse --short=7 HEAD)
  curl -fsS -H 'Host: notes.example.test' -H 'X-Forwarded-Proto: https' http://127.0.0.1/ | grep -q "build-$sha"
}
back() { # nobody signs in to the computer for this: both pages answer within three minutes of the start
  local h i; for h in ops notes; do
    for i in $(seq 60); do curl -fsS -o /dev/null -m 5 -H "Host: $h.example.test" -H 'X-Forwarded-Proto: https' http://127.0.0.1/ && break; sleep 3; done
    [ "$i" -lt 60 ] || { echo "$h does not answer"; return 1; }
  done
}
use() { PW=$(cat ~/.pw) python3 -u ~/drive.py "$agent" "$@"; }
names_it() { local out; out=$(sudo opsbox-update --check || true); echo "$out"; grep -q -- "--to $1" <<<"$out"; }

case "$what" in
  install) t0=$(date +%s); install_kit; step "the owner's password" password; use first chat; echo "     installed in $(( $(date +%s) - t0 ))s" ;;
  fresh)
    t0=$(date +%s); install_kit; echo "     installed in $(( $(date +%s) - t0 ))s"
    step "the owner's password" password; step "opsbox-doctor" doctor
    use chat first steps unchecked stop limit log
    step "an app made and live" an_app; step "opsbox-doctor again" doctor ;;
  update)
    standin >/dev/null 2>&1; cd ~/opsbox
    if [ -n "$bundle" ]; then
      git fetch -q ~/"$bundle" HEAD; git checkout -q -B main FETCH_HEAD; own_signature
      # The box asks its upstream: here, a folder of this machine holding the unpublished version.
      sudo rm -rf /srv/rig-upstream.git; sudo git clone -q --bare ~/opsbox /srv/rig-upstream.git; sudo chown -R opsagent: /srv/rig-upstream.git
      sudo -u opsagent git -C /home/opsagent/work/opsbox remote set-url upstream /srv/rig-upstream.git
    fi
    if [ -n "$bundle" ]; then to=$(git rev-parse HEAD); else to=$(git ls-remote "$from" "refs/tags/$release^{}" | cut -f1); fi
    [ -n "$to" ] || { echo "FAIL no release $release at $from"; exit 1; }
    step "opsbox-update --check names it" names_it "$to"
    step "opsbox-update --to ${to:0:7}" sudo opsbox-update --to "$to"
    step "opsbox-doctor" doctor
    use carried first steps stop log
    step "an app made and live" an_app ;;
  restarted)
    standin >/dev/null 2>&1
    step "the console and the app are back" back; step "opsbox-doctor" doctor
    use first ;;
  *) echo "what?" >&2; exit 2 ;;
esac
