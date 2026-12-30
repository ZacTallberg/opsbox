# Downloads pinned by their own sha256 (docs/ADR/K010). Sourced by install/lib.sh and by the opsbox-*
# tools that run a browser. It only defines functions: sourcing it changes nothing else in the shell.
#   pin NAME [version|sha256|source|made|image]   one field of NAME's line in pins.lock
#                                                 (image: source@sha256:digest, the only way an image is named)
#   fetch_pinned NAME FILE                        NAME's file at FILE, only if its sha256 is the pinned one
#   browser_image                                 the name of the browser image, made on this machine if missing
OPSBOX_PINS="${OPSBOX_PINS:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/pins.lock}"

pin() {
  local f
  case "${2:-version}" in
    version) f=2 ;; sha256) f=3 ;; source) f=4 ;; made) f=5 ;; image) f=0 ;;
    *) printf 'pin: there is no field "%s"\n' "$2" >&2; return 2 ;;
  esac
  awk -v n="$1" -v f="$f" '/^[[:space:]]*(#|$)/ { next }
    $1 == n { found = 1; print (f == 0 ? $4 "@sha256:" $3 : $f); exit }
    END { if (!found) exit 1 }' "$OPSBOX_PINS" \
    || { printf 'FATAL: %s is not pinned in %s\n' "$1" "$OPSBOX_PINS" >&2; return 1; }
}

# The file goes to FILE.part first and becomes FILE only once its sha256 is the pinned one; a file that
# differs by one byte is deleted, and FILE is left as it was.
fetch_pinned() {
  local name=$1 dest=$2 url want got part
  url=$(pin "$name" source) || return 1
  want=$(pin "$name" sha256) || return 1
  printf '%s' "$want" | grep -Eqx '[0-9a-f]{64}' \
    || { printf 'FATAL: %s has no sha256 in %s, so it is not downloaded\n' "$name" "$OPSBOX_PINS" >&2; return 1; }
  part="$dest.part.$$"
  rm -f "$part"
  if ! curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 --connect-timeout 20 -o "$part" "$url"; then
    rm -f "$part"
    printf 'FATAL: %s: the download from %s failed\n' "$name" "$url" >&2
    return 1
  fi
  # macOS has shasum; a Linux box has sha256sum. (This file also runs on the person's own computer.)
  got=$({ if command -v sha256sum >/dev/null 2>&1; then sha256sum "$part"; else shasum -a 256 "$part"; fi; } | cut -d' ' -f1)
  if [ "$got" != "$want" ]; then
    rm -f "$part"
    printf 'FATAL: %s: the file from %s is not the one pinned (its sha256 is %s; install/pins.lock says %s). It was deleted and nothing was installed from it.\n' \
      "$name" "$url" "$got" "$want" >&2
    return 1
  fi
  mv -f "$part" "$dest"
}

opsbox_docker() { if [ "$(id -u)" = 0 ] || docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }

# Every tool that opens a page runs it in this image: Microsoft's Playwright image by digest, with its
# Python package installed by hash (browser.Dockerfile, browser-requirements.lock). The name carries a
# hash of both files, so a moved pin makes a new image instead of reusing the old one.
browser_image() {
  local dir v tag
  dir=$(dirname "$OPSBOX_PINS")
  v=$(pin image-browser version) || return 1
  [ -r "$dir/browser.Dockerfile" ] && [ -r "$dir/browser-requirements.lock" ] \
    || { printf 'FATAL: %s has no browser.Dockerfile or browser-requirements.lock\n' "$dir" >&2; return 1; }
  tag="opsbox-pagecheck:$v-$(cat "$dir/browser.Dockerfile" "$dir/browser-requirements.lock" | sha256sum | cut -c1-12)"
  if ! opsbox_docker image inspect "$tag" >/dev/null 2>&1; then
    tar -C "$dir" -c browser.Dockerfile browser-requirements.lock \
      | opsbox_docker build -q -f browser.Dockerfile -t "$tag" - >/dev/null \
      || { printf 'FATAL: the browser image %s could not be made\n' "$tag" >&2; return 1; }
  fi
  printf '%s\n' "$tag"
}
