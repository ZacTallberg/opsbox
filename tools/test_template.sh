#!/usr/bin/env bash
# The app template as opsbox-app-new fills it in: the image builds, the front page carries the build
# stamp `ship` looks for, /health/ answers, and NOINDEX=1 keeps search engines out (docs/SITES.md).
#   tools/test_template.sh <template/app>
set -uo pipefail
src="$1"; bad=0; t="$(mktemp -d)"; tag="opsbox-template-check:$$"; name="opsbox-template-check-$$"
D() { if [ "$(id -u)" = 0 ] || docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
trap 'D rm -f "$name" "$name-quiet" >/dev/null 2>&1; D rmi -f "$tag" >/dev/null 2>&1; find "$t" -depth -delete 2>/dev/null' EXIT
cp -r "$src" "$t/app"
find "$t/app" -type f \( -name '*.py' -o -name '*.md' -o -name '*.html' -o -name 'Dockerfile' \) -print0 \
  | xargs -0 sed -i -e 's|__APP_UPPER__|DEMO|g' -e 's|__APP__|demo|g' -e 's|__DOMAIN__|check.test|g' -e 's|__ABOUT__|A demo.|g' \
      -e 's|__OPS_HOST__|ops.check.test|g' -e 's|__OPERATOR__|operator|g'
echo abc1234 > "$t/app/app/build_sha.txt"
out="$(D build -q -t "$tag" "$t/app" 2>&1)" || { echo "FAIL the template's image builds: $out"; exit 1; }
port=$((20000 + $$ % 20000))
ask() { curl -s -m 5 -D - -H 'Host: demo.check.test' -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$1$2"; }
# Each setting gets a container and a port of its own: nothing is stopped and started again in between.
up() {  # <name> <port> [docker run options]
  local n="$1" p="$2"; shift 2
  D run -d --name "$n" -p "127.0.0.1:$p:5000" -e SECRET_KEY=check-check-check -e PORT=5000 "$@" "$tag" >/dev/null || return 1
  for _ in $(seq 1 40); do ask "$p" /health/ 2>/dev/null | grep -q '"status"' && return 0; sleep 1; done; return 1; }
up "$name" "$port" || { echo "FAIL the template's app starts: $(D logs "$name" 2>&1 | tail -5)"; exit 1; }
check "the front page carries the build stamp" "$(ask "$port" / | grep -q 'content="build-abc1234"' && echo ok)"
check "search engines are welcome unless told otherwise" "$(ask "$port" /robots.txt | grep -q '^Allow: /' && ! ask "$port" / | grep -qi '^x-robots-tag' && echo ok)" "$(ask "$port" /robots.txt | tail -3)"
up "$name-quiet" "$((port + 1))" -e NOINDEX=1 || { echo "FAIL the template's app starts with NOINDEX=1: $(D logs "$name-quiet" 2>&1 | tail -5)"; exit 1; }
check "with NOINDEX=1 every answer and robots.txt keep them out" "$(ask "$((port + 1))" /robots.txt | grep -q '^Disallow: /' && ask "$((port + 1))" / | grep -qi '^x-robots-tag: noindex' && echo ok)" "$(ask "$((port + 1))" / | head -12)"
exit $bad
