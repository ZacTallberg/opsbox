#!/usr/bin/env bash
# The app template as opsbox-app-new fills it in: the image builds, the front page carries the build
# stamp `ship` looks for, /health/ answers, and NOINDEX=1 keeps search engines out (docs/SITES.md).
#   tools/test_template.sh <template/app>
set -uo pipefail
src="$1"; bad=0; t="$(mktemp -d)"; tag="opsbox-template-check:$$"; name="opsbox-template-check-$$"
D() { if [ "$(id -u)" = 0 ] || docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }
check() { if [ "$2" = ok ]; then echo "ok   $1"; else echo "FAIL $1 ${3:-}"; bad=1; fi; }
trap 'D rm -f "$name" >/dev/null 2>&1; D rmi -f "$tag" >/dev/null 2>&1; find "$t" -depth -delete 2>/dev/null' EXIT
cp -r "$src" "$t/app"
find "$t/app" -type f \( -name '*.py' -o -name '*.md' -o -name '*.html' -o -name 'Dockerfile' \) -print0 \
  | xargs -0 sed -i -e 's|__APP_UPPER__|DEMO|g' -e 's|__APP__|demo|g' -e 's|__DOMAIN__|check.test|g' -e 's|__ABOUT__|A demo.|g' \
      -e 's|__OPS_HOST__|ops.check.test|g' -e 's|__OPERATOR__|operator|g'
echo abc1234 > "$t/app/app/build_sha.txt"
out="$(D build -q -t "$tag" "$t/app" 2>&1)" || { echo "FAIL the template's image builds: $out"; exit 1; }
port=$((20000 + $$ % 20000))
ask() { curl -s -m 5 -D - -H 'Host: demo.check.test' -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$port$1"; }
up() { D rm -f "$name" >/dev/null 2>&1; D run -d --name "$name" -p "127.0.0.1:$port:5000" -e SECRET_KEY=check-check-check -e PORT=5000 "$@" "$tag" >/dev/null
       for _ in $(seq 1 30); do ask /health/ 2>/dev/null | grep -q '"status"' && return 0; sleep 1; done; return 1; }
up || { echo "FAIL the template's app starts: $(D logs "$name" 2>&1 | tail -5)"; exit 1; }
check "the front page carries the build stamp" "$(ask / | grep -q 'content="build-abc1234"' && echo ok)"
check "search engines are welcome unless told otherwise" "$(ask /robots.txt | grep -q '^Allow: /' && ! ask / | grep -qi '^x-robots-tag' && echo ok)" "$(ask /robots.txt | tail -3)"
up -e NOINDEX=1
check "with NOINDEX=1 every answer and robots.txt keep them out" "$(ask /robots.txt | grep -q '^Disallow: /' && ask / | grep -qi '^x-robots-tag: noindex' && echo ok)" "$(ask / | head -12)"
exit $bad
