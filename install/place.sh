#!/usr/bin/env bash
# Find a place for the box, starting from the computer the person has. docs/WHERE.md is the guide.
#   bash install/place.sh                     look at this computer and say what fits; changes nothing
#   bash install/place.sh vm [--cpus N] [--memory GB] [--disk GB]
#                                             a sealed Ubuntu machine inside this Mac, Linux or Windows computer
#   bash install/place.sh ssh user@host [port]   another machine, or a rented server
#   bash install/place.sh here                this machine itself becomes the box
#   bash install/place.sh awake               Windows only: keep its Linux running while someone is signed in
# Each one can be run again. After it, install/on-box '<command>' runs a command on the box.
# It runs on the person's own computer, so it keeps to what macOS's bash 3.2 and BSD tools have.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
home="$HOME/.opsbox"; state="${OPSBOX_PLACE:-$home/place}"
# shellcheck disable=SC1091
. "$repo/install/pins.sh"
say() { printf '\n==> %s\n' "$*"; }
row() { printf '%-18s %s\n' "$1" "$2"; }
human() { printf '\nHUMAN STEP: %s\n' "$*"; }
die() { printf '\nFATAL: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

# --- this computer -------------------------------------------------------------------------------
case "$(uname -m)" in arm64|aarch64) arch=arm64; march=aarch64 ;; x86_64|amd64) arch=amd64; march=x86_64 ;; *) arch=$(uname -m); march=$arch ;; esac
os=linux; name=""; version=""; battery=no; screen=no
if [ "$(uname -s)" = Darwin ]; then
  os=mac; version=$(sw_vers -productVersion); name="macOS $version"; screen=yes
  # An Intel shell on an Apple chip says x86_64: the machine is what counts.
  if [ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" = 1 ]; then arch=arm64; march=aarch64; fi
  mem=$(( $(sysctl -n hw.memsize) / 1073741824 )); cpus=$(sysctl -n hw.ncpu)
  if pmset -g batt 2>/dev/null | grep -q InternalBattery; then battery=yes; fi
else
  # shellcheck disable=SC1091
  name=$(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-Linux}")
  mem=$(awk '/MemTotal/ { printf "%d", $2 / 1048576 + 0.5 }' /proc/meminfo); cpus=$(nproc)
  for b in /sys/class/power_supply/BAT*; do [ ! -e "$b" ] || battery=yes; done
  [ ! -e /etc/systemd/system/display-manager.service ] || screen=yes
  if grep -qi microsoft /proc/version 2>/dev/null; then os=windows; screen=yes; fi
fi
free=$(df -Pk "$HOME" | awk 'NR == 2 { printf "%d", $4 / 1048576 }')

# Can a virtual machine run here? Says why not.
vm_why() {
  case "$arch" in amd64|arm64) ;; *) echo "this kind of processor ($arch) is not one the kit is made for"; return ;; esac
  if [ "$os" = mac ]; then
    local major=${version%%.*} minor; minor=$(printf '%s' "$version" | cut -d. -f2)
    if [ "$major" -lt 13 ] || { [ "$major" = 13 ] && [ "${minor:-0}" -lt 5 ]; }; then echo "it needs macOS 13.5 or newer"; return; fi
  elif [ ! -e /dev/kvm ]; then
    if [ "$os" = windows ]; then echo "Windows is not lending its virtualisation to WSL (/dev/kvm is missing): Windows 11 does so by default, Windows 10 does not"
    else echo "the processor's virtualisation is off (/dev/kvm is missing): it is a setting in the BIOS, or this machine is itself a virtual one"; fi
    return
  fi
  if [ "$mem" -lt 7 ]; then
    if [ "$os" = windows ]; then echo "WSL has $mem GB of memory and 7 is the least: memory=8GB under [wsl2] in %UserProfile%\\.wslconfig gives it more, if the computer has 16"
    else echo "it has $mem GB of memory, and 8 is the least for a box beside everything else"; fi
    return
  fi
  if [ "$free" -lt 30 ]; then echo "it has $free GB of disk free, and 30 is the least"; fi
}

look() {
  local why; why=$(vm_why)
  row "this computer" "$name on $arch$([ "$os" != windows ] || echo ', inside Windows (WSL)')"
  row "kind" "$(if [ "$battery" = yes ]; then echo 'a laptop'; elif [ "$screen" = yes ]; then echo 'somebody'\''s own computer'; else echo 'a server: nobody signs in at a screen here'; fi)"
  row "size" "$cpus processors, $mem GB of memory, $free GB of disk free"
  row "a sealed machine" "${why:-can run inside it}"
  row "place chosen" "$([ -r "$state" ] && "$repo/install/on-box" --where || echo 'none yet')"
  echo
  if [ "$os" = linux ] && [ "$battery" = no ] && [ "$screen" = no ]; then
    echo "RECOMMENDED: this machine itself. bash install/place.sh here"
    [ "$mem" -ge 4 ] && [ "$free" -ge 25 ] || echo "It is small for that: 4 GB of memory and 25 GB of free disk are the least."
    case "$name" in "Ubuntu 24.04"*) ;; *)
      if [ -z "$why" ]; then echo "BETTER, since it is not Ubuntu 24.04: a sealed one inside it. bash install/place.sh vm"
      else echo "It is not Ubuntu 24.04: read docs/WHERE.md, \"Another Linux\", first."; fi ;;
    esac
  elif [ -z "$why" ]; then
    echo "RECOMMENDED: a sealed Ubuntu machine inside this computer. bash install/place.sh vm"
    echo "What the agent on the box can do then ends at that machine's edge: it cannot see this computer's files."
    echo "SAY THIS FIRST: apps on it are offline whenever this computer sleeps or is off. For sites other"
    echo "people use, a spare machine that stays on, or a rented server, is the better place: bash install/place.sh ssh user@host"
  elif [ "$os" = windows ]; then
    echo "RECOMMENDED: another machine, or a rented server. bash install/place.sh ssh user@host"
    echo "It can also go straight into this Ubuntu (bash install/place.sh here), but that is no wall: the"
    echo "agent has root there, and root in WSL can reach this computer's own files. docs/WHERE.md, \"Windows\"."
  else
    echo "RECOMMENDED: another machine, or a rented server. bash install/place.sh ssh user@host"
  fi
}

chosen() {   # chosen kind=.. host=.. ...
  mkdir -p "$(dirname "$state")"; chmod 700 "$(dirname "$state")"
  printf '%s\n' "$@" > "$state"
}
ready() {
  say "the kit goes to the box"
  "$repo/install/on-box" --send
  say "what is there"
  "$repo/install/on-box" 'bash install/00-preflight.sh'
  printf '\nThe box is %s.\nRun every step of docs/INSTALL.md on it with: install/on-box '\''<command>'\''\n' "$("$repo/install/on-box" --where)"
}

# --- a sealed machine inside this one ------------------------------------------------------------
vm() {
  local why c m d; why=$(vm_why)
  [ -z "$why" ] || die "a sealed machine cannot run here: $why"
  c=$(( cpus / 2 )); [ "$c" -ge 2 ] || c=2; [ "$c" -le 4 ] || c=4
  m=$(( mem / 2 )); [ "$m" -ge 4 ] || m=4; [ "$m" -le 8 ] || m=8
  d=$(( free - 15 )); [ "$d" -le 60 ] || d=60
  while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || die "$1 needs a number"
    case "$2" in *[!0-9]*|"") die "$1 needs a whole number" ;; esac
    case "$1" in --cpus) c=$2 ;; --memory) m=$2 ;; --disk) d=$2 ;; *) die "vm takes --cpus, --memory and --disk" ;; esac
    shift 2
  done
  if [ "$os" != mac ]; then
    if ! have "qemu-system-$march" || ! have qemu-img; then
      local get="your package manager's qemu, with its UEFI firmware"
      if have apt-get; then [ "$arch" = arm64 ] && get="sudo apt-get install -y qemu-system-arm qemu-efi-aarch64 qemu-utils" || get="sudo apt-get install -y qemu-system-x86 ovmf qemu-utils"
      elif have dnf; then get="sudo dnf install -y qemu-kvm qemu-img edk2-ovmf"
      elif have pacman; then get="sudo pacman -S --needed qemu-base edk2-ovmf"
      elif have zypper; then get="sudo zypper install -y qemu qemu-tools qemu-ovmf-x86_64"; fi
      case "$get" in sudo*) if sudo -n true 2>/dev/null; then say "qemu, which runs the machine"; have apt-get && sudo -n apt-get update -qq; $get; fi ;; esac
      have "qemu-system-$march" || { human "in a terminal of your own: $get"; echo "Then: bash install/place.sh vm"; exit 3; }
    fi
    if [ ! -r /dev/kvm ] || [ ! -w /dev/kvm ]; then
      if sudo -n true 2>/dev/null; then sudo -n usermod -aG kvm "$(id -un)"; else human "in a terminal of your own: sudo usermod -aG kvm $(id -un)"; fi
      die "this account may not use the processor's virtualisation until it signs in again. $([ "$os" = windows ] && echo 'In PowerShell: wsl --shutdown, then open Ubuntu again' || echo 'Sign out and in'), start Claude Code again in ~/opsbox, and run: bash install/place.sh vm"
    fi
  fi

  local plat=linux v dir lima
  [ "$os" != mac ] || plat=macos
  v=$(pin "lima-$plat-$arch"); dir="$home/lima-$v"; lima="$dir/bin/limactl"
  if [ ! -x "$lima" ]; then
    say "Lima $v, which makes and runs the machine (into $dir; nothing is installed on the system)"
    mkdir -p "$dir"
    fetch_pinned "lima-$plat-$arch" "$home/lima.tar.gz"
    tar -xzf "$home/lima.tar.gz" -C "$dir"; rm -f "$home/lima.tar.gz"
  fi
  if ! "$lima" list -q 2>/dev/null | grep -qx opsbox; then
    say "an Ubuntu 24.04 machine: $c processors, $m GB of memory, up to $d GB of disk"
    machine "$c" "$m" "$d" > "$home/machine.yaml"
    "$lima" create --tty=false --name=opsbox "$home/machine.yaml"
  fi
  if [ "$("$lima" list --format '{{.Status}}' opsbox)" != Running ]; then
    say "starting it (the first time downloads Ubuntu, about 600 MB)"
    "$lima" start --tty=false --timeout 30m opsbox
  fi
  # By itself after a restart. On Linux a user's services wait for a sign-in unless they are told not to.
  if "$lima" autostart enable opsbox >/dev/null 2>&1; then
    [ "$os" = mac ] || loginctl enable-linger 2>/dev/null || sudo -n loginctl enable-linger "$(id -un)" 2>/dev/null || true
    echo "It starts by itself when this computer does$([ "$os" = mac ] && echo ', once somebody signs in')."
  else
    echo "WARN: it will not start by itself after a restart: $lima start opsbox"
  fi
  chosen kind=vm "host=lima-opsbox" "config=$("$lima" list --format '{{.Dir}}' opsbox)/ssh.config" "lima=$lima"
  ready
  [ "$os" != windows ] || printf '\nNow: bash install/place.sh awake   (Windows stops its Linux when nothing holds it open)\n'
}

# What the machine is. Three lines keep it sealed: no folder of this computer is inside it (mounts), no
# port of it is opened on this computer (portForwards: Lima's default would put the box's relay and
# console ports on this computer's 127.0.0.1, past the box's own rule about which account may use
# them), and it is not given this person's keys (ssh).
machine() {
  cat <<YAML
minimumLimaVersion: 2.0.0
images:
- location: "$(pin "ubuntu-disk-$arch" source)"
  arch: "$march"
  digest: "sha256:$(pin "ubuntu-disk-$arch" sha256)"
arch: "$march"
cpus: $1
memory: "${2}GiB"
disk: "${3}GiB"
mounts: []
containerd: {system: false, user: false}
portForwards:
- guestIP: 0.0.0.0
  guestIPMustBeZero: false
  proto: any
  ignore: true
ssh: {loadDotSSHPubKeys: false, forwardAgent: false, forwardX11: false}
user: {name: owner, comment: "The box's owner", uid: 1000, home: /home/owner}
YAML
}

# --- another machine -----------------------------------------------------------------------------
other() {
  local host=${1:-} port=${2:-} o=()
  [ -n "$host" ] || die "which machine? bash install/place.sh ssh user@host [port]"
  case "$host" in -*) die "that is not a machine's name: $host" ;; esac
  [ -z "$port" ] || o=(-p "$port")
  local err; mkdir -p "$home"
  if ! err=$(ssh -o BatchMode=yes -o ConnectTimeout=20 ${o[@]+"${o[@]}"} "$host" true 2>&1); then
    printf '%s\n' "$err"
    human "this computer cannot sign in to $host by itself yet. In a terminal of your own:"
    [ -n "$(ls "$HOME"/.ssh/id_*.pub 2>/dev/null)" ] || echo "    ssh-keygen -t ed25519          (Enter at each question)"
    echo "    ssh-copy-id ${port:+-p $port }$host"
    echo "It shows the machine's fingerprint the first time, and asks for its password once."
    exit 3
  fi
  if ! ssh -o BatchMode=yes ${o[@]+"${o[@]}"} "$host" '[ "$(id -u)" = 0 ] || sudo -n true' >/dev/null 2>&1; then
    human "the account on $host needs sudo without a password while the install runs. In a terminal of your own:"
    echo "    ssh -t ${port:+-p $port }$host 'echo \"\$(id -un) ALL=(ALL) NOPASSWD:ALL\" | sudo tee /etc/sudoers.d/opsbox-install'"
    echo "The last step of the install takes that away again."
    exit 3
  fi
  chosen kind=ssh "host=$host" "port=$port"
  ready
}

# --- Windows: its Linux stops when no window holds it --------------------------------------------
awake() {
  [ "$os" = windows ] || die "only Windows needs this"
  local distro=${WSL_DISTRO_NAME:-}
  [ -n "$distro" ] || die "WSL did not say what this Linux is called (WSL_DISTRO_NAME): run it from its own terminal"
  have reg.exe || die "Windows' own programs cannot be started from here (interop is off in /etc/wsl.conf)"
  local run="conhost.exe --headless wsl.exe -d $distro --exec sleep infinity"
  (cd /mnt/c 2>/dev/null || true; reg.exe add 'HKCU\Software\Microsoft\Windows\CurrentVersion\Run' /v opsbox /t REG_SZ /d "$run" /f >/dev/null)
  echo "From the next sign-in to Windows, $distro starts by itself and stays running."
  echo "For now, keep this window open. To undo it: reg.exe delete 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run' /v opsbox /f"
  echo "Windows still sleeps when it is told to: Settings, System, Power."
}

case "${1:-look}" in
  look) look ;;
  vm) shift; vm "$@" ;;
  ssh) shift; other "$@" ;;
  here)
    [ "$os" != mac ] || die "macOS cannot be the box itself: bash install/place.sh vm"
    [ "$(ps -p 1 -o comm= 2>/dev/null)" = systemd ] || die "the box needs systemd$([ "$os" != windows ] || echo ': put systemd=true under [boot] in /etc/wsl.conf, then wsl --shutdown in PowerShell')"
    chosen kind=here
    ready ;;
  awake) awake ;;
  machine) shift; machine "${1:-2}" "${2:-4}" "${3:-40}" ;;
  *) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
