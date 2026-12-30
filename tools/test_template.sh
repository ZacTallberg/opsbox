#!/usr/bin/env bash
# The app template as opsbox-app-new fills it in: the image builds, its own tests pass in it, the front
# page carries the build stamp `ship` looks for, /health/ answers, NOINDEX=1 keeps search engines out
# (docs/SITES.md), and, when opsbox-try is named and a browser may be used, the operator arrives
# signed in through a pass made the way the console makes one (docs/ADR/K003).
#   tools/test_template.sh <template/app> [bin/opsbox-try]
set -uo pipefail
# A pipe into grep is read to its end (never `grep -q`, which leaves at the first match: the command
# still writing then dies of the closed pipe, and pipefail counts a page that was right as a failure).
gq() { grep "$@" >/dev/null; }
src="$1"; bad=0; t="$(mktemp -d)"; tag="opsbox-template-check:$$"; name="opsbox-template-check-$$"
D() { if [ "$(id -u)" = 0 ] || docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
trap 'D rm -f "$name" "$name-quiet" "$name-sso" >/dev/null 2>&1; D rmi -f "$tag" "$tag-moved" >/dev/null 2>&1; find "$t" -depth -delete 2>/dev/null' EXIT
cp -r "$src" "$t/app"
find "$t/app" -type f \( -name '*.py' -o -name '*.md' -o -name '*.html' -o -name 'Dockerfile' \) -print0 \
  | xargs -0 sed -i -e 's|__APP_TITLE__|Demo|g' -e 's|__APP_UPPER__|DEMO|g' -e 's|__APP__|demo|g' -e 's|__DOMAIN__|check.test|g' -e 's|__ABOUT__|A demo.|g' \
      -e 's|__OPS_HOST__|ops.check.test|g' -e 's|__OPERATOR__|operator|g'
echo abc1234 > "$t/app/app/build_sha.txt"
out="$(D build -q -t "$tag" "$t/app" 2>&1)" || { echo "FAIL the template's image builds: $out"; exit 1; }
# A package named in requirements.txt and not in its lock stops the build, rather than making an app
# that starts without it (the image installs from the lock alone: docs/ADR/K010).
cp -r "$t/app" "$t/moved" && echo 'requests' >> "$t/moved/requirements.txt"
out="$(D build -q -t "$tag-moved" "$t/moved" 2>&1)"; rc=$?
check "a package added to requirements.txt and not to its lock stops the build, which says how to make the lock" \
  "$([ "$rc" != 0 ] && gq opsbox-pin-requirements <<<"$out" && echo ok)" "rc=$rc $(tail -3 <<<"$out")"
check "the tests the template is born with pass in its image" "$(D run --rm -e DEBUG=1 "$tag" python manage.py test >"$t/tests.out" 2>&1 && echo ok)" "$(tail -5 "$t/tests.out" 2>/dev/null)"
port=$((20000 + $$ % 20000))
ask() { curl -s -m 5 -D - -H 'Host: demo.check.test' -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$1$2"; }
# Each setting gets a container and a port of its own: nothing is stopped and started again in between.
up() {  # <name> <port> [docker run options]
  local n="$1" p="$2"; shift 2
  D run -d --name "$n" -p "127.0.0.1:$p:5000" -e SECRET_KEY=check-check-check -e PORT=5000 "$@" "$tag" >/dev/null || return 1
  for _ in $(seq 1 40); do ask "$p" /health/ 2>/dev/null | gq '"status"' && return 0; sleep 1; done; return 1; }
up "$name" "$port" || { echo "FAIL the template's app starts: $(D logs "$name" 2>&1 | tail -5)"; exit 1; }
check "the front page carries the build stamp" "$(ask "$port" / | gq 'content="build-abc1234"' && echo ok)"
look() {  # the stylesheet the front page names, a typeface it names, the icon and the manifest, as served
  local home css sheet font; home=$(ask "$port" /); css=$(printf '%s' "$home" | grep -o '/static/app/app\.[0-9a-f]*\.css' | head -1)
  [ -n "$css" ] || return 1; sheet=$(ask "$port" "$css"); font=$(printf '%s' "$sheet" | grep -o 'fonts/inter\.[0-9a-f]*\.woff2' | head -1)
  [[ "$sheet" == *@font-face* && -n "$font" && "$home" == *"<h1>Demo</h1>"* ]] || return 1
  [[ "$(ask "$port" "/static/app/$font" | head -c 600 | tr -d '\r')" == *$'\n'[Cc]ontent-[Tt]ype:\ font/woff2* ]] || return 1
  [[ "$(ask "$port" /icon.svg)" == *"<svg"* && "$(ask "$port" /manifest.webmanifest)" == *'"display": "standalone"'* ]]; }
check "every app is born with its look: the stylesheet, its typefaces, a home-screen icon and its title" "$(look && echo ok)"
check "search engines are welcome unless told otherwise" "$(ask "$port" /robots.txt | gq '^Allow: /' && ! ask "$port" / | gq -i '^x-robots-tag' && echo ok)" "$(ask "$port" /robots.txt | tail -3)"
up "$name-quiet" "$((port + 1))" -e NOINDEX=1 || { echo "FAIL the template's app starts with NOINDEX=1: $(D logs "$name-quiet" 2>&1 | tail -5)"; exit 1; }
check "with NOINDEX=1 every answer and robots.txt keep them out" "$(ask "$((port + 1))" /robots.txt | gq '^Disallow: /' && ask "$((port + 1))" / | gq -i '^x-robots-tag: noindex' && echo ok)" "$(ask "$((port + 1))" / | head -12)"
try="${2:-}"
if [ -n "$try" ] && [ "${SKIP_BROWSER:-0}" != 1 ]; then
  key=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
  up "$name-sso" "$((port + 2))" -e SSO_KEY="$key" -e OPERATOR_USERNAME=operator || { echo "FAIL the template's app starts with a sign-in key: $(D logs "$name-sso" 2>&1 | tail -5)"; exit 1; }
  mkdir -p "$t/try"
  cat > "$t/try/arrive.py" <<'PY'
from box import Box
with Box() as box:
    me = box.phone(owner="demo")
    print("OWNER:", box.words(me, 300))
    box.shot(me, "owner")
    guest = box.phone()
    guest.goto("https://demo.check.test/")
    print("GUEST:", box.words(guest, 300))
    print("ADDRESS:", me.url)
    print("COOKIES:", " ".join(sorted(c["name"] + ("" if c["domain"] == "demo.check.test" else "@" + c["domain"])
                                      for c in me.context.cookies() if "session" in c["name"] or "csrf" in c["name"])))
PY
  out="$(OPSBOX_TRY_DOMAIN=check.test OPSBOX_TRY_OPERATOR=operator OPSBOX_TRY_NGINX_PORT=$((port + 2)) OPSBOX_TRY_KEY_DEMO="$key" \
        bash "$try" "$t/try/arrive.py" --out "$t/try/out" 2>&1)"; code=$?
  check "opsbox-try: the operator arrives signed in at the app's own https address" "$([ "$code" = 0 ] && printf '%s' "$out" | gq 'OWNER:.*Signed in as operator' && printf '%s' "$out" | gq 'ADDRESS: https://demo.check.test/' && echo ok)" "$out"
  check "opsbox-try: the app's sign-in is a __Host- cookie of its own host, which no other app can set (docs/ADR/K012)" "$(printf '%s' "$out" | grep '^COOKIES:' | gq -E '^COOKIES:( __Host-csrftoken)? __Host-sessionid$' && echo ok)" "$(printf '%s' "$out" | grep '^COOKIES:')"
  check "opsbox-try: somebody else is not signed in, and a picture is left to look at" "$(printf '%s' "$out" | grep 'GUEST:' | grep -vq 'Signed in' && [ -s "$t/try/out/01-owner.png" ] && echo ok)" "$out"
  cat > "$t/try/wrongkey.py" <<'PY'
from box import Box
with Box() as box:
    box.phone(owner="demo")
PY
  out="$(OPSBOX_TRY_DOMAIN=check.test OPSBOX_TRY_OPERATOR=operator OPSBOX_TRY_NGINX_PORT=$((port + 2)) OPSBOX_TRY_KEY_DEMO="$(printf '%064d' 7)" \
        bash "$try" "$t/try/wrongkey.py" --out "$t/try/out2" 2>&1)"; code=$?
  check "opsbox-try: a pass signed with another key is refused by the app, and the trial fails" "$([ "$code" != 0 ] && printf '%s' "$out" | gq 'refused the operator' && echo ok)" "$out"
fi
# The starting look, the message form and word to the owner (docs/ADR/0034).
css="$(ask "$port" / | grep -o '/static/app/app[^"]*\.css' | head -1)"
check "the starting page wears the template's one stylesheet" "$([ -n "$css" ] && ask "$port" "$css" | gq -- '--accent' && echo ok)" "$css"
out="$(D exec -i "$name" python manage.py shell <<'PY' 2>&1
import glob, json
from django.test import Client
from app.models import Message
c = Client(HTTP_HOST="demo.check.test")
form = {"name": "Ada", "contact": "ada@example.com", "body": "Can you come Tuesday?", "page": "/contact/"}
r = c.post("/message/", form, secure=True)
left = [json.load(open(f)) for f in glob.glob("/app/tell-owner/*.json")]
print("SENT", r.status_code, b"Thank you" in r.content, Message.objects.count(), [n["title"] for n in left])
r2 = c.post("/message/", dict(form, website="http://spam"), secure=True)
print("ROBOT", r2.status_code, Message.objects.count())
r3 = c.post("/message/", {"name": "", "contact": "", "body": ""}, secure=True)
print("EMPTY", r3.status_code, Message.objects.count())
for _ in range(6):
    r4 = c.post("/message/", form, secure=True)
print("LIMIT", r4.status_code, Message.objects.count())
print("INBOX", c.get("/inbox/", secure=True).status_code)
print("HASHED", all("@" not in m.sender and len(m.sender) == 32 for m in Message.objects.all()))
PY
)"
check "a message sent through the form is kept and the owner's phone is told" "$(grep -q "^SENT 200 True 1 \['New message from Ada'\]" <<<"$out" && echo ok)" "$out"
check "a robot that fills the hidden field is told yes and nothing is kept; an empty form is refused" "$(grep -q '^ROBOT 200 1' <<<"$out" && grep -q '^EMPTY 400 1' <<<"$out" && echo ok)" "$out"
check "one visitor cannot flood the owner: the sixth message in an hour is refused" "$(grep -q '^LIMIT 429 5' <<<"$out" && echo ok)" "$out"
check "the inbox is the owner's alone, and no visitor's address is kept" "$(grep -q '^INBOX 302' <<<"$out" && grep -q '^HASHED True' <<<"$out" && echo ok)" "$out"
exit $bad
