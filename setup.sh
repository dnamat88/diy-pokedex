#!/usr/bin/env bash
# diy-pokedex setup. Run it from the clone, as your normal user (not root):
#
#   ./setup.sh [--accept-terms] [--preset free|paid] [--language en|fr|it]
#              [--reconfigure] [--non-interactive]
#   ./setup.sh --uninstall
#
# --accept-terms     accept the disclaimer and API terms without being asked
# --preset           how Scans are recognised: free (Cloudflare) or paid (OpenAI)
# --language         the Active Language at boot: en, fr or it
# --reconfigure      change the preset, credentials or Language
# --non-interactive  ask nothing: answers from the flags, credentials from the
#                    environment (CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID,
#                    or OPENAI_API_KEY)
# --uninstall        remove the service, the polkit rule, the env file and,
#                    if you agree, the data directory (Dex, Voices, cache)
#
# This bootstrap checks the prerequisites, installs the apt packages and the
# Python venv, then hands off to `python -m pokedex setup`, which does the rest.
# It uses sudo only for system steps. Rerunning it is safe: finished steps are
# skipped. After `git pull`, rerunning it is also the upgrade.

set -euo pipefail
cd "$(dirname "$0")"

MIN_FREE_KB=$((2 * 1024 * 1024)) # about 2 GB: packages, venv, Voices, Dex
CHECK_URL=https://pypi.org/simple/
# A compiler and Python headers: gpiod and spidev have no aarch64 wheels and
# build during pip install. picamera2 comes only from apt; the Speaker runs aplay;
# polkitd reads the rule that lets the service power off.
APT_PACKAGES=(python3-venv python3-dev build-essential python3-picamera2 alsa-utils polkitd)
VENV=.venv
LOCK=requirements.lock
LOCK_STAMP=$VENV/.requirements.lock.sha256 # the lock last installed into the venv

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
    sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
    exit 0
fi

# Uninstalling needs no prerequisites, packages or internet: only the venv.
for arg in "$@"; do
    if [[ $arg == --uninstall ]]; then
        [[ $(id -u) -ne 0 ]] || {
            echo "✘ Uninstall: run ./setup.sh --uninstall as your normal user, not as root" >&2
            exit 1
        }
        [[ -x $VENV/bin/python ]] || {
            echo "✘ Uninstall: no $VENV here, so setup never got far enough to install anything" >&2
            exit 1
        }
        exec "$VENV/bin/python" -m pokedex setup --uninstall
    fi
done

retry="./setup.sh${*:+ $*}"
phase=""
phase_started=0
finished=() # "Name=seconds", handed to the setup command for its summary

start() {
    phase=$1
    phase_started=$SECONDS
    printf '\n── %s\n' "$phase"
}

finish() {
    finished+=("$phase=$((SECONDS - phase_started))")
    printf '✔ %s (%d s)\n' "$phase" "$((SECONDS - phase_started))"
}

ok() { printf '  ✔ %s\n' "$*"; }

fail() {
    printf '✘ %s: %s\n' "$phase" "$*" >&2
    printf 'Setup stopped in phase %s. Fix the cause above, then run: %s\n' "$phase" "$retry" >&2
    exit 1
}

start Prerequisites
[[ $(id -u) -ne 0 ]] ||
    fail "run ./setup.sh as your normal user, not as root or with sudo; it asks for sudo itself"
arch=$(dpkg --print-architecture 2>/dev/null || echo unknown)
[[ $arch == arm64 ]] ||
    fail "this OS is $arch, not 64-bit: flash Raspberry Pi OS Lite (64-bit) with Raspberry Pi Imager"
ok "64-bit OS"
command -v python3.13 >/dev/null ||
    fail "Python 3.13 not found: flash the current Raspberry Pi OS Lite (64-bit), which has it"
ok "Python 3.13"
python3.13 -c "import urllib.request; urllib.request.urlopen('$CHECK_URL', timeout=15)" \
    >/dev/null 2>&1 ||
    fail "no internet (pypi.org cannot be reached): check the Wi-Fi with sudo nmtui"
ok "internet"
free_kb=$(df -Pk "$HOME" | awk 'NR == 2 { print $4 }')
((${free_kb:-0} >= MIN_FREE_KB)) ||
    fail "only $((${free_kb:-0} / 1024)) MB free; setup needs about 2 GB: free some space"
ok "$((free_kb / 1024 / 1024)) GB free"
finish

start Packages
missing=()
for package in "${APT_PACKAGES[@]}"; do
    status=$(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true)
    [[ $status == "install ok installed" ]] || missing+=("$package")
done
if ((${#missing[@]})); then
    printf '  Installing %s (sudo may ask for your password)\n' "${missing[*]}"
    sudo apt-get update ||
        fail "apt-get update failed: check the internet"
    sudo apt-get install -y --no-install-recommends "${missing[@]}" ||
        fail "apt-get install ${missing[*]} failed: see the apt messages above"
    ok "installed ${missing[*]}"
else
    ok "apt packages already installed"
fi
finish

start Python
if [[ ! -x $VENV/bin/python ]] ||
    ! grep -qs '^include-system-site-packages = true' "$VENV/pyvenv.cfg"; then
    # System site packages: picamera2 comes from apt, not from the lock.
    python3.13 -m venv --system-site-packages "$VENV" ||
        fail "could not create the venv in $VENV"
    rm -f "$LOCK_STAMP"
    ok "venv created in $VENV"
fi
wanted=$(sha256sum "$LOCK" | cut -d' ' -f1)
if [[ $(cat "$LOCK_STAMP" 2>/dev/null || true) != "$wanted" ]]; then
    # --no-warn-conflicts: pip would also check the system packages the venv sees
    # (Raspberry Pi OS ships some with unmet dependencies, e.g. python3-typeshed)
    # and print a red ERROR about them. The lock itself is resolved and hash-pinned.
    "$VENV/bin/pip" install --require-hashes --no-warn-conflicts -r "$LOCK" ||
        fail "pip install failed: see the messages above"
    echo "$wanted" >"$LOCK_STAMP"
    ok "Python packages installed from $LOCK"
else
    ok "Python packages already match $LOCK"
fi
finish

export POKEDEX_BOOTSTRAP="${finished[*]}"
exec "$VENV/bin/python" -m pokedex setup "$@"
