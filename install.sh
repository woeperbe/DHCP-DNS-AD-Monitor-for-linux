#!/usr/bin/env bash
# =============================================================================
#  DHCP/DNS Manager - installer for Ubuntu (24.04 / 26.04)
#  Installs ISC Kea DHCPv4 + Kea DHCP-DDNS + BIND 9 and the web console.
#  Run as root:   sudo bash install.sh
# =============================================================================
set -euo pipefail

APP_DIR=/opt/kea-manager
CONF_DIR=/etc/kea-manager
PORT=80
HERE="$(cd "$(dirname "$0")" && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"

c_ok()   { printf '\e[32m%s\e[0m\n' "$*"; }
c_warn() { printf '\e[33m%s\e[0m\n' "$*"; }
c_err()  { printf '\e[31m%s\e[0m\n' "$*" >&2; }
ask()    { local q="$1" d="${2:-}" a=""; if [[ -t 0 || -r /dev/tty ]]; then read -r -p "$q${d:+ [$d]}: " a </dev/tty 2>/dev/null || true; fi; echo "${a:-$d}"; }

[[ $EUID -eq 0 ]] || { c_err "Please run as root: sudo bash install.sh"; exit 1; }
[[ -f "$HERE/app/kea_manager.py" ]] || { c_err "Run this script from the unpacked kea-manager folder."; exit 1; }

echo "=============================================================="
echo "  DHCP/DNS Manager installer"
echo "=============================================================="

if ss -ltnH "sport = :$PORT" 2>/dev/null | grep -q . && ! systemctl is-active --quiet kea-manager 2>/dev/null; then
  c_warn "Port $PORT is used by another program (web server?) - the console will use port 8067 instead."
  PORT=8067
fi
[[ -f $CONF_DIR/manager.json ]] && PORT=$(python3 -c "import json;print(json.load(open('$CONF_DIR/manager.json')).get('port',8067))" 2>/dev/null || echo $PORT)

# ----------------------------------------------------------------- packages --
echo "[1/8] Installing packages (Kea DHCP, Kea DHCP-DDNS, BIND 9)..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq kea-dhcp4-server kea-dhcp-ddns-server bind9 bind9-utils bind9-dnsutils python3 iproute2 >/dev/null
# lease/statistics hooks are a separate package on some releases
apt-get install -y -qq kea-hooks >/dev/null 2>&1 || true
c_ok "   packages installed"

KEA_VER="$(kea-dhcp4 -v 2>/dev/null | head -1)"
echo "   Kea $KEA_VER, $(named -v)"
LOGKEY=output_options
if [[ "$(printf '%s\n2.5\n' "${KEA_VER%.*}" | sort -V | head -1)" == "2.5" ]]; then LOGKEY=output-options; fi

HOOKS_DIR="$(dirname "$(find /usr/lib /usr/lib64 -name 'libdhcp_lease_cmds.so' 2>/dev/null | head -1)" 2>/dev/null || true)"
LEASE_HOOK=""
if [[ -n "$HOOKS_DIR" && -f "$HOOKS_DIR/libdhcp_lease_cmds.so" ]]; then
  LEASE_HOOK="$HOOKS_DIR/libdhcp_lease_cmds.so"
  c_ok "   lease commands hook: $LEASE_HOOK"
else
  c_warn "   lease commands hook not found - leases will be read from the lease file and cannot be deleted from the console."
fi

# service names
svc_exists() { systemctl list-unit-files "$1.service" >/dev/null 2>&1 && systemctl list-unit-files "$1.service" | grep -q "^$1"; }
DHCP_SVC=kea-dhcp4-server
D2_SVC=kea-dhcp-ddns-server
BIND_SVC=named; svc_exists named || BIND_SVC=bind9

# ---------------------------------------------------------------- interface --
echo
echo "[2/8] Network interface"
echo "   Interfaces with an IPv4 address:"
ip -4 -o addr show | awk '$2!="lo"{printf "     %-12s %s\n",$2,$4}'
DEF_IF="$(ip -4 route show default 2>/dev/null | awk '{print $5; exit}')"
DEF_IF="${DEF_IF:-$(ip -4 -o addr show | awk '$2!="lo"{print $2; exit}')}"
IFACE="$(ask "   Interface the DHCP server should serve" "$DEF_IF")"
SRV_IP="$(ip -4 -o addr show dev "$IFACE" | awk '{print $4}' | head -1 | cut -d/ -f1)"
GW="$(ip -4 route show default 2>/dev/null | awk '{print $3; exit}')"
if ip -4 addr show dev "$IFACE" | grep -q dynamic; then
  c_warn "   WARNING: $IFACE gets its own address from DHCP. A DHCP/DNS server should have a fixed (static) IP address."
  c_warn "            Configure a static address in /etc/netplan/ before you rely on this server."
fi
c_warn "   Remember: switch OFF the DHCP server in your router, so only one DHCP server answers on the network."

# --------------------------------------------------------------- TSIG key ----
echo
echo "[3/8] Creating the DHCP->DNS update key..."
KEYFILE=/etc/bind/dhcp-ddns.key
if [[ ! -f $KEYFILE ]]; then
  tsig-keygen -a hmac-sha256 dhcp-ddns > $KEYFILE
fi
chown root:bind $KEYFILE; chmod 640 $KEYFILE
c_ok "   $KEYFILE"

# ------------------------------------------------------------- Kea DHCPv4 ---
echo
echo "[4/8] Configuring Kea DHCPv4..."
KCONF=/etc/kea/kea-dhcp4.conf
WRITE_KEA=1
if [[ -f $KCONF ]] && grep -q '"kea-manager"' $KCONF; then
  echo "   Existing configuration was made by this console - keeping it."
  WRITE_KEA=0
elif [[ -f $KCONF ]] && grep -q '"subnet4"' $KCONF && ! grep -q '192.0.2.0/24' $KCONF; then
  a="$(ask "   An existing Kea configuration was found. Replace it with a clean starter configuration? (y/n)" "n")"
  [[ "$a" =~ ^[Yy] ]] || WRITE_KEA=0
fi
if [[ $WRITE_KEA == 1 ]]; then
  SAVED=""; [[ -f $KCONF ]] && cp -a $KCONF "$KCONF.orig-$STAMP" && SAVED=" (previous saved as $KCONF.orig-$STAMP)"
  HOOKJSON=""
  [[ -n "$LEASE_HOOK" ]] && HOOKJSON="\"hooks-libraries\": [ { \"library\": \"$LEASE_HOOK\" } ],"
  cat > $KCONF <<EOF
{
  "Dhcp4": {
    "interfaces-config": { "interfaces": [ "$IFACE" ] },
    "control-socket": { "socket-type": "unix", "socket-name": "/run/kea/kea4-ctrl-socket" },
    "lease-database": { "type": "memfile", "persist": true, "lfc-interval": 3600, "name": "/var/lib/kea/kea-leases4.csv" },
    "expired-leases-processing": { "reclaim-timer-wait-time": 10, "flush-reclaimed-timer-wait-time": 25, "hold-reclaimed-time": 3600, "max-reclaim-leases": 100, "max-reclaim-time": 250, "unwarned-reclaim-cycles": 5 },
    "valid-lifetime": 691200,
    "calculate-tee-times": true,
    "authoritative": true,
    "dhcp-ddns": { "enable-updates": false },
    $HOOKJSON
    "option-data": [],
    "subnet4": [],
    "loggers": [ { "name": "kea-dhcp4", "$LOGKEY": [ { "output": "stdout" } ], "severity": "INFO" } ]
  }
}
EOF
  chown root:_kea $KCONF 2>/dev/null || true; chmod 640 $KCONF
  if ! kea-dhcp4 -t $KCONF >/tmp/kea-test.log 2>&1; then
    c_err "   Kea rejected the starter configuration:"; tail -5 /tmp/kea-test.log; exit 1
  fi
  c_ok "   written $KCONF$SAVED"
fi
mkdir -p /var/lib/kea; chown _kea:_kea /var/lib/kea 2>/dev/null || true

# ------------------------------------------------------------------- BIND ----
echo
echo "[5/8] Configuring BIND 9 DNS server..."
FWD="$(ask "   Upstream DNS servers to forward internet names to (space separated)" "${GW:-1.1.1.1} 1.1.1.1")"
[[ -f /etc/bind/named.conf.options && ! -f /etc/bind/named.conf.options.orig ]] && cp -a /etc/bind/named.conf.options /etc/bind/named.conf.options.orig
touch /etc/bind/named.conf.kea-manager; chown root:bind /etc/bind/named.conf.kea-manager
grep -q 'named.conf.kea-manager' /etc/bind/named.conf.local || echo 'include "/etc/bind/named.conf.kea-manager";' >> /etc/bind/named.conf.local
mkdir -p $CONF_DIR
if [[ ! -f $CONF_DIR/dns.json ]]; then
  FWD_JSON="$(printf '"%s",' $FWD | sed 's/,$//')"
  cat > $CONF_DIR/dns.json <<EOF
{ "server": { "listen": ["any"], "listen_v6": true, "forwarders": [ $FWD_JSON ], "forward_only": false,
              "recursion": true, "allow_recursion": ["localhost", "localnets"], "dnssec": "auto" },
  "zones": [] }
EOF
  chmod 600 $CONF_DIR/dns.json
fi
c_ok "   BIND configured"

# -------------------------------------------------------------------- app ----
echo
echo "[6/8] Installing the web console to $APP_DIR..."
mkdir -p $APP_DIR /var/lib/kea-manager/backups
cp -r "$HERE/app/." $APP_DIR/
chmod 755 $APP_DIR/kea_manager.py
cat > /usr/local/bin/kea-manager <<EOF
#!/bin/sh
exec /usr/bin/python3 $APP_DIR/kea_manager.py "\$@"
EOF
chmod 755 /usr/local/bin/kea-manager
if [[ ! -f $CONF_DIR/manager.json ]]; then
  cat > $CONF_DIR/manager.json <<EOF
{
    "listen": "0.0.0.0",
    "port": $PORT,
    "kea_service": "$DHCP_SVC",
    "bind_service": "$BIND_SVC",
    "d2_service": "$D2_SVC"
}
EOF
  chmod 600 $CONF_DIR/manager.json
fi
if ! grep -q password_hash $CONF_DIR/manager.json; then
  echo "   Choose a password for the web console (at least 6 characters)."
  until /usr/local/bin/kea-manager set-password </dev/tty; do :; done
fi
/usr/local/bin/kea-manager apply-dns
named-checkconf || { c_err "   BIND configuration check failed"; exit 1; }

cat > /etc/systemd/system/kea-manager.service <<EOF
[Unit]
Description=DHCP/DNS Manager web console
After=network-online.target $DHCP_SVC.service $BIND_SVC.service
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 $APP_DIR/kea_manager.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

# --------------------------------------------------------------- services ----
echo
echo "[7/8] Starting services..."
systemctl daemon-reload
for s in $BIND_SVC $D2_SVC $DHCP_SVC kea-manager; do
  systemctl enable "$s" >/dev/null 2>&1 || true
  systemctl restart "$s"
  sleep 1
  if systemctl is-active --quiet "$s"; then c_ok "   $s running"; else c_warn "   $s did not start - check: journalctl -u $s"; fi
done

# --------------------------------------------------------------- firewall ----
echo
echo "[8/8] Firewall"
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  ufw allow 67/udp comment 'DHCP' >/dev/null
  ufw allow 53 comment 'DNS' >/dev/null
  ufw allow $PORT/tcp comment 'DHCP/DNS Manager' >/dev/null
  c_ok "   ufw: opened 67/udp, 53, $PORT/tcp"
else
  echo "   ufw not active - nothing to do"
fi

echo
echo "=============================================================="
c_ok "  Done! Open the console in a browser:"
echo "      http://${SRV_IP:-<server-ip>}:$PORT"
echo
echo "  Next steps:"
echo "   1. DNS console: create a forward zone (e.g. home.lan) and a reverse"
echo "      zone for your network, both with 'Secure only' dynamic updates."
echo "   2. DHCP console: right-click IPv4 > New Scope. Use ${SRV_IP:-this server}"
echo "      as the DNS server option so clients use your new DNS server."
echo "   3. DHCP console: IPv4 > Properties > DNS tab > enable dynamic updates."
echo "   4. Turn off the DHCP server in your router."
echo "=============================================================="
