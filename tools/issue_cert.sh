#!/usr/bin/env bash
# Issues the web dashboard's HTTPS certificate from the owner's own small CA and installs
# it on the Pi. Either on the Pi itself (what install.sh does), or from another computer
# that keeps the CA:
#
#   sudo tools/issue_cert.sh --local [ip]     on the Pi; the CA lives in /etc/einkweb/ca
#   tools/issue_cert.sh <ssh-host> [ip]       elsewhere; the CA lives in ~/.local/share/einkweb-ca
#
# The certificate names come from the Pi itself: its hostname, <hostname>.local and its
# current IPv4 address (or the given ip).
#
# The first run creates the CA (EINKWEB_CA_DIR overrides where). Its key stays there;
# only the CA certificate, the Pi's certificate and the Pi's key go to /etc/einkweb. The CA may only vouch for the Pi's names and the home subnet (name
# constraints), so even a stolen CA key cannot fake other websites on your devices.
# Run again before the certificate expires (820 days; Apple accepts at most 825) or when
# the Pi's address changes: devices keep trusting the same CA, nothing to reinstall.
set -euo pipefail

if [ $# -lt 1 ]; then
    echo "Usage: sudo tools/issue_cert.sh --local [ip]   or   tools/issue_cert.sh <ssh-host> [ip]" >&2
    exit 2
fi
HOST=$1
INSTALL=${EINKWEB_INSTALL:-yes}  # "no": only make the files (tests; then names come from $HOST)
on_pi() {  # run a command on the Pi: here, or over ssh
    if [ "$HOST" = "--local" ]; then bash -c "$1"; else ssh "$HOST" "$1"; fi
}
if [ "$INSTALL" = "no" ]; then
    PI_NAME=$HOST
    IP=${2:-}
else
    PI_NAME=$(on_pi hostname)
    IP=${2:-$(on_pi "hostname -I" | tr ' ' '\n' | grep -m1 -E '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$' || true)}
fi
NAMES=${EINKWEB_NAMES:-"$PI_NAME $PI_NAME.local"}
if [ "$HOST" = "--local" ]; then
    [ "$(id -u)" = 0 ] || { echo "Run it with sudo." >&2; exit 1; }
    CA_DIR=${EINKWEB_CA_DIR:-/etc/einkweb/ca}
else
    CA_DIR=${EINKWEB_CA_DIR:-$HOME/.local/share/einkweb-ca}
fi
CA_NAME=${EINKWEB_CA_NAME:-"Home dashboard $PI_NAME"}  # the name devices show; the installer uses the language's
CA_DAYS=3650
LEAF_DAYS=820

if [[ ! ${IP:-} =~ ^([0-9]+\.[0-9]+\.[0-9]+)\.[0-9]+$ ]]; then
    echo "No IPv4 address for $PI_NAME; pass it as the second argument." >&2
    exit 1
fi
SUBNET="${BASH_REMATCH[1]}.0/255.255.255.0"

umask 077
mkdir -p "$CA_DIR"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

if [ ! -e "$CA_DIR/ca.key" ]; then
    constraints="critical"
    for name in $NAMES; do constraints+=",permitted;DNS:$name"; done
    constraints+=",permitted;IP:$SUBNET"
    cat > "$WORK/ca.cnf" <<EOF
[req]
distinguished_name = dn
x509_extensions = ca
prompt = no
[dn]
CN = $CA_NAME
[ca]
basicConstraints = critical,CA:TRUE,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
nameConstraints = $constraints
EOF
    openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$CA_DIR/ca.key"
    openssl req -x509 -new -config "$WORK/ca.cnf" -key "$CA_DIR/ca.key" -sha256 -days "$CA_DAYS" -out "$CA_DIR/ca.crt"
    echo "Created the CA in $CA_DIR (only for: $NAMES, $SUBNET). Keep ca.key private;"
    echo "if it is lost, the next run makes a new CA that every device must install again."
fi

san="IP:$IP"
for name in $NAMES; do san+=",DNS:$name"; done
cat > "$WORK/leaf.ext" <<EOF
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = $san
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
EOF
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$WORK/tls.key"
openssl req -new -key "$WORK/tls.key" -subj "/CN=$HOST" -out "$WORK/tls.csr"
openssl x509 -req -in "$WORK/tls.csr" -CA "$CA_DIR/ca.crt" -CAkey "$CA_DIR/ca.key" -set_serial "0x$(openssl rand -hex 16)" \
    -days "$LEAF_DAYS" -sha256 -extfile "$WORK/leaf.ext" -out "$WORK/tls.crt" 2>/dev/null
openssl verify -CAfile "$CA_DIR/ca.crt" -purpose sslserver -verify_ip "$IP" "$WORK/tls.crt" >/dev/null
for name in $NAMES; do
    openssl verify -CAfile "$CA_DIR/ca.crt" -purpose sslserver -verify_hostname "$name" "$WORK/tls.crt" >/dev/null
done
echo "Certificate for $san, valid until $(openssl x509 -in "$WORK/tls.crt" -noout -enddate | cut -d= -f2)."

if [ "$INSTALL" = "no" ]; then
    cp "$WORK/tls.crt" "$WORK/tls.key" "$CA_DIR/"
    exit 0
fi

SUDO=sudo
[ "$HOST" = "--local" ] && SUDO=
on_pi 'getent group einkweb >/dev/null' || { echo "Install the dashboard on $PI_NAME first (group einkweb)." >&2; exit 1; }
on_pi "$SUDO install -d -m 750 -o root -g einkweb /etc/einkweb"
put() {  # put <local file> <name on the Pi> <mode>
    on_pi "$SUDO sh -c 'umask 077; cat > /etc/einkweb/$2.new && chown root:einkweb /etc/einkweb/$2.new && chmod $3 /etc/einkweb/$2.new && mv /etc/einkweb/$2.new /etc/einkweb/$2'" < "$1"
}
put "$CA_DIR/ca.crt" ca.crt 644
put "$WORK/tls.crt" tls.crt 644
put "$WORK/tls.key" tls.key 640
on_pi "if systemctl is-active --quiet einkweb; then $SUDO systemctl restart einkweb; fi"
echo "Installed on $PI_NAME:/etc/einkweb."
