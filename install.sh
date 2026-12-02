#!/bin/bash
# Installs or updates the e-ink display and its web dashboard on this Raspberry Pi.
#
#   sudo ./install.sh                 first install and every update (same command)
#   sudo ./install.sh --reconfigure   ask the questions again (language, country, panel)
#   sudo ./install.sh --panel-test    only find out which panel is connected
#
# Works on every Raspberry Pi with Raspberry Pi OS 12 (bookworm) or newer, from the Zero
# to the Pi 5: the model is detected, nothing to choose. Settings live in
# /etc/default/einkdisplay; a re-run keeps them and only asks for what is missing.
# Without a terminal (e.g. from deploy.sh) nothing is asked and defaults apply.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
SETTINGS=/etc/default/einkdisplay
APP=/opt/ePaperScreenDriver
WEB=/opt/einkweb
STATE=/var/lib/einkdisplay
TLS=/etc/einkweb
PACKAGES="python3-pil python3-psutil python3-spidev python3-lgpio fonts-dejavu-core avahi-daemon avahi-utils libnss-mdns openssl"

RECONFIGURE=no
PANEL_TEST_ONLY=no
for arg in "$@"; do
    case "$arg" in
        --reconfigure) RECONFIGURE=yes ;;
        --panel-test) PANEL_TEST_ONLY=yes ;;
        *) echo "Usage: sudo ./install.sh [--reconfigure | --panel-test]" >&2; exit 2 ;;
    esac
done
INTERACTIVE=no
[ -t 0 ] && [ -t 1 ] && INTERACTIVE=yes

say() { printf '\n== %s\n' "$*"; }
fail() { echo "Error: $*" >&2; exit 1; }

get_setting() { [ -e "$SETTINGS" ] && sed -n "s/^$1=//p" "$SETTINGS" | tail -1 || true; }
set_setting() {
    if grep -q "^$1=" "$SETTINGS"; then
        sed -i "s|^$1=.*|$1=$2|" "$SETTINGS"
    else
        printf '%s=%s\n' "$1" "$2" >> "$SETTINGS"
    fi
}
# ask <question> <default> <allowed values...>: prints the answer
ask() {
    local question=$1 default=$2 answer
    shift 2
    while true; do
        read -r -p "$question [$default]: " answer </dev/tty
        answer=${answer:-$default}
        for allowed in "$@"; do [ "$answer" = "$allowed" ] && { echo "$answer"; return; }; done
        echo "Please answer one of: $*" >/dev/tty
    done
}

# --- 1. This Pi ---------------------------------------------------------------------
[ "$(id -u)" = 0 ] || fail "run it with sudo: sudo ./install.sh"
MODEL=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || true)
case "$MODEL" in
    "Raspberry Pi"*) ;;
    *) fail "this is not a Raspberry Pi (model: ${MODEL:-unknown})" ;;
esac
. /etc/os-release
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
    || fail "needs Python 3.11 or newer: Raspberry Pi OS 12 (bookworm) or newer"
echo "$MODEL, ${PRETTY_NAME:-Linux}, Python $(python3 -c 'import platform; print(platform.python_version())')"

# --- 2. Packages and SPI --------------------------------------------------------------
missing=$(for package in $PACKAGES; do dpkg -s "$package" >/dev/null 2>&1 || echo "$package"; done)
if [ -n "$missing" ]; then
    say "Installing packages: $(echo $missing)"
    apt-get update -q
    # shellcheck disable=SC2086
    apt-get install -y -q $missing
fi
if [ ! -e /dev/spidev0.0 ]; then
    say "Turning on SPI (the panel's connection)"
    raspi-config nonint do_spi 0
    sleep 1
    [ -e /dev/spidev0.0 ] || fail "SPI is on, but needs a restart: sudo reboot, then run sudo ./install.sh again"
fi

# --- 3. Users and folders -------------------------------------------------------------
# The display runs as einkdisplay (SPI/GPIO through their groups) and owns the device
# tokens; the web dashboard runs as einkweb and reads only the hour summaries.
if ! id einkdisplay >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir "$STATE" --shell /usr/sbin/nologin einkdisplay
fi
if ! id einkweb >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /var/lib/einkweb --shell /usr/sbin/nologin einkweb
fi
usermod -aG einkdisplay einkweb
install -d -m 700 -o einkdisplay -g einkdisplay "$STATE"
chown -R einkdisplay:einkdisplay "$STATE"
find "$STATE" -maxdepth 1 -type f -exec chmod 600 {} +
chmod 750 "$STATE"
install -d -m 750 -o einkdisplay -g einkdisplay "$STATE/history"
install -d -m 755 -o einkweb -g einkweb /var/lib/einkweb
install -d -m 750 -o root -g einkweb "$TLS"
[ -d /dev/shm/einkdisplay ] && chown -R einkdisplay:einkdisplay /dev/shm/einkdisplay

# --- 4. Settings: language, country, panel ----------------------------------------------
[ -e "$SETTINGS" ] || install -m 644 "$SRC/systemd/einkdisplay.example" "$SETTINGS"

panel_test() {  # finds the panel by showing a test image per driver; sets EINK_PANEL
    say "Which panel is connected? A panel cannot tell, so you look: each driver shows a test image."
    systemctl stop eInkDisplay.service 2>/dev/null || true
    local key
    for key in $(cd "$SRC/ePaperScreenDriver" && python3 -c 'from panels import PANELS; print(" ".join(PANELS))'); do
        echo "Showing the test image with driver $key (takes up to 10 s)..."
        if ! (cd "$SRC/ePaperScreenDriver" && timeout 60 python3 panel_test.py "$key"); then
            echo "Driver $key did not finish; trying the next one."
            continue
        fi
        if [ "$(ask "Does the screen now show \"Test $key\" sharply, black on white? (y/n)" n y n)" = y ]; then
            set_setting EINK_PANEL "$key"
            echo "Panel: $key"
            return 0
        fi
    done
    echo "No driver showed the test image. Check the wiring and the HAT's switches, then run:"
    echo "  sudo ./install.sh --panel-test"
    return 1
}

if [ "$PANEL_TEST_ONLY" = yes ]; then
    [ "$INTERACTIVE" = yes ] || fail "the panel test needs a terminal to answer in"
    panel_test || exit 1
    systemctl start eInkDisplay.service 2>/dev/null || true
    exit 0
fi

if [ "$INTERACTIVE" = yes ]; then
    languages=$(cd "$SRC/lang" && ls *.json | sed 's/\.json$//' | tr '\n' ' ')
    language=$(get_setting EINK_LANGUAGE)
    if [ -z "$language" ] || [ "$RECONFIGURE" = yes ]; then
        say "Language of the screen and the dashboard"
        # shellcheck disable=SC2086
        set_setting EINK_LANGUAGE "$(ask "Language ($languages)" "${language:-en}" $languages)"
    fi
    country=$(get_setting EINK_COUNTRY)
    if [ -z "$country" ] || [ "$RECONFIGURE" = yes ]; then
        say "Country: names the meter's two tariffs; BE also shows the capacity tariff (monthly peak)"
        set_setting EINK_COUNTRY "$(ask "Country (BE, NL, none)" "${country:-none}" BE NL none)"
    fi
    if [ -z "$(get_setting EINK_PANEL)" ] || [ "$RECONFIGURE" = yes ]; then
        panel_test || true
    fi
fi

# --- 5. HTTPS certificate ---------------------------------------------------------------
# A small CA of this Pi's own, allowed to vouch only for this Pi's names and the home
# subnet. Renewed here when it is about to expire or the Pi's address changed.
IP=$(hostname -I | tr ' ' '\n' | grep -m1 -E '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$' || true)
needs_cert=no
if [ ! -e "$TLS/tls.crt" ] || [ ! -e "$TLS/tls.key" ]; then
    needs_cert=yes
elif ! openssl x509 -in "$TLS/tls.crt" -noout -checkend $((30 * 86400)) >/dev/null \
    || { [ -n "$IP" ] && ! openssl x509 -in "$TLS/tls.crt" -noout -ext subjectAltName | grep -q "IP Address:$IP\$\|IP Address:$IP,"; }; then
    needs_cert=renew
fi
if [ "$needs_cert" != no ]; then
    if [ "$needs_cert" = renew ] && [ ! -e "$TLS/ca/ca.key" ]; then
        echo "Note: the HTTPS certificate expires soon or does not name $IP; its CA is kept on"
        echo "another computer, so renew it there with tools/issue_cert.sh."
    else
        say "Making the HTTPS certificate"
        ca_name=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["ca_name"])' \
            "$SRC/lang/$(get_setting EINK_LANGUAGE | grep . || echo en).json" 2>/dev/null || echo "Home dashboard")
        EINKWEB_CA_NAME="$ca_name $(hostname)" "$SRC/tools/issue_cert.sh" --local
    fi
fi

# --- 6. The display -------------------------------------------------------------------
# A copy next to the old one; the old one comes back if the new one does not stay up.
install_dir() {  # install_dir <from> <to>: the program and its language files
    rm -rf "$2.new"
    cp -r "$1" "$2.new"
    cp -r "$SRC/lang" "$2.new/lang"
    find "$2.new" -name __pycache__ -prune -exec rm -rf {} +
    rm -f "$2.new/preview.png"
}
swap_in() {  # swap_in <dir> <unit name>
    rm -rf "$1.prev"
    [ -d "$1" ] && mv "$1" "$1.prev"
    mv "$1.new" "$1"
    local unit=/etc/systemd/system/$2
    if ! cmp -s "$SRC/systemd/$2" "$unit"; then
        [ -e "$unit" ] && cp "$unit" "$unit.prev"
        install -m 644 "$SRC/systemd/$2" "$unit"
        systemctl daemon-reload
    fi
}
roll_back() {  # roll_back <dir> <unit name>
    journalctl -u "$2" -n 20 --no-pager >&2
    systemctl stop "$2" || true
    rm -rf "$1"
    if [ -d "$1.prev" ]; then
        mv "$1.prev" "$1"
        if [ -e "/etc/systemd/system/$2.prev" ]; then
            mv "/etc/systemd/system/$2.prev" "/etc/systemd/system/$2"
            systemctl daemon-reload
        fi
        systemctl start "$2"
    else
        systemctl disable --quiet "$2"
    fi
}

say "Installing the display"
install_dir "$SRC/ePaperScreenDriver" "$APP"
systemctl stop eInkDisplay.service 2>/dev/null || true
swap_in "$APP" eInkDisplay.service
systemctl enable --quiet eInkDisplay.service
systemctl start eInkDisplay.service
# healthy = the same process still runs 30 s after the start (no crash and restart)
sleep 5
first_pid=$(systemctl show -p MainPID --value eInkDisplay.service)
sleep 25
last_pid=$(systemctl show -p MainPID --value eInkDisplay.service)
if [ "$first_pid" = 0 ] || [ "$first_pid" != "$last_pid" ]; then
    echo "The display did not stay up; the previous version is back." >&2
    roll_back "$APP" eInkDisplay.service
    exit 1
fi
echo "Display running."

# --- 7. The web dashboard ---------------------------------------------------------------
say "Installing the web dashboard"
install_dir "$SRC/web" "$WEB"
systemctl stop einkweb.service 2>/dev/null || true
swap_in "$WEB" einkweb.service
ln -sfn "$WEB/set_password.py" /usr/local/bin/einkweb-password
systemctl enable --quiet einkweb.service
systemctl start einkweb.service
port=$(get_setting EINKWEB_HTTPS_PORT)
up=no
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    sleep 2
    # the login page over TLS, checked against our CA (the certificate names the Pi, not 127.0.0.1)
    if python3 -c "
import ssl, sys, urllib.request
context = ssl.create_default_context(cafile='$TLS/ca.crt')
context.check_hostname = False
sys.exit(urllib.request.urlopen('https://127.0.0.1:${port:-443}/login', timeout=5, context=context).status != 200)" 2>/dev/null; then
        up=yes
        break
    fi
done
if [ "$up" = no ]; then
    echo "The web dashboard did not answer; the previous version is back." >&2
    roll_back "$WEB" einkweb.service
    exit 1
fi
echo "Web dashboard running."

if [ ! -e "$TLS/auth.json" ]; then
    if [ "$INTERACTIVE" = yes ]; then
        say "Dashboard password (at least 8 characters)"
        "$WEB/set_password.py"
    else
        echo "No dashboard password yet: run 'sudo einkweb-password' on the Pi."
    fi
fi

name=$(hostname)
https=":${port:-443}"
[ "$https" = ":443" ] && https=""
say "Done"
echo "Dashboard:    https://$name.local$https   (or https://${IP:-<address>}$https)"
echo "Certificate:  http://$name.local/certificaat   once per phone or computer, so the browser trusts the dashboard"
echo "Pairing:      new HomeWizard devices appear on the screen; press each device's button"
echo "Settings:     $SETTINGS (then: sudo systemctl restart eInkDisplay einkweb)"
