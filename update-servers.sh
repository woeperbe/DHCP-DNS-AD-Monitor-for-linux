#!/usr/bin/env bash
# =============================================================================
#  Update the DHCP/DNS Manager console on several servers at once.
#
#  Usage: from a git clone of this repository (git pull first), or from the
#  folder that contains kea-manager.zip:
#     bash update-servers.sh                       # default: 192.168.1.3 192.168.1.4
#     bash update-servers.sh 192.168.1.3 192.168.1.4
#     ZIP=/path/kea-manager.zip bash update-servers.sh dns1 dns2
#     PORT=80 bash update-servers.sh      # also move the web console to port 80 (all servers together)
#
#  Only the console program is replaced (/opt/kea-manager) and the console
#  service is restarted.  DHCP (Kea) and DNS (BIND), their configuration,
#  zones, leases and settings are not touched and keep running.
# =============================================================================
set -uo pipefail

SERVERS=("$@")
[[ ${#SERVERS[@]} -eq 0 ]] && SERVERS=(192.168.1.3 192.168.1.4)
SSH_USER="${SSH_USER:-root}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ZIP="${ZIP:-}"
PORT="${PORT:-}"
for z in "$ZIP" "$PWD/kea-manager.zip" "$HERE/../kea-manager.zip" "$HERE/kea-manager.zip"; do
  [[ -n "$z" && -f "$z" ]] && { ZIP="$z"; break; }
done
if [[ ! -f "$ZIP" && -f "$HERE/app/kea_manager.py" ]]; then
  # running from a git clone: pack the current files the same way as the zip
  B=$(mktemp -d); mkdir -p "$B/kea-manager"
  cp -r "$HERE/app" "$HERE"/*.sh "$HERE/README.md" "$B/kea-manager/"
  [[ -d "$HERE/tools" ]] && cp -r "$HERE/tools" "$B/kea-manager/"
  find "$B" -name __pycache__ -prune -exec rm -rf {} +
  (cd "$B" && python3 -m zipfile -c kea-manager.zip kea-manager) && ZIP="$B/kea-manager.zip"
fi
[[ -f "$ZIP" ]] || { echo "kea-manager.zip not found. Run this from the repository folder, put the zip next to this script, or set ZIP=/path/kea-manager.zip"; exit 1; }

ok()   { printf '\e[32m%s\e[0m\n' "$*"; }
bad()  { printf '\e[31m%s\e[0m\n' "$*"; }

# The update itself, run as root on each server.  $1 = path of the zip there.
read -r -d '' REMOTE <<'EOS'
set -e
ZIP="$1"; NEWPORT="${2:-}"
[ "$(id -u)" = 0 ] || SUDO=sudo
if [ -n "$NEWPORT" ]; then
  CUR=$(python3 -c "import json;print(json.load(open('/etc/kea-manager/manager.json')).get('port',8067))" 2>/dev/null || echo 8067)
  if [ "$NEWPORT" != "$CUR" ] && ss -ltnH "sport = :$NEWPORT" | grep -q .; then
    echo "Port $NEWPORT is already in use on this server:"; ss -ltnpH "sport = :$NEWPORT"; exit 5
  fi
fi
[ -d /opt/kea-manager ] || { echo "DHCP/DNS Manager is not installed here - run install.sh first."; exit 2; }
T=$(mktemp -d)
python3 -m zipfile -e "$ZIP" "$T"
SRC="$T/kea-manager"
[ -f "$SRC/app/kea_manager.py" ] || { echo "The zip does not contain kea-manager/app."; exit 3; }
python3 -m py_compile "$SRC/app/kea_manager.py" "$SRC/app/dns_manager.py" "$SRC/app/win_import.py" "$SRC/app/ad_users.py" "$SRC/app/sysstatus.py" "$SRC/app/updates.py"
STAMP=$(date +%Y%m%d-%H%M%S)
${SUDO:-} mkdir -p /var/lib/kea-manager/program-backups
${SUDO:-} tar -czf /var/lib/kea-manager/program-backups/kea-manager-$STAMP.tgz -C /opt kea-manager
${SUDO:-} cp -r "$SRC/app/." /opt/kea-manager/
${SUDO:-} find /opt/kea-manager -name __pycache__ -prune -exec rm -rf {} +
${SUDO:-} cp "$SRC"/*.sh "$SRC"/README.md /opt/kea-manager/ 2>/dev/null || true
if [ -n "$NEWPORT" ]; then ${SUDO:-} python3 /opt/kea-manager/kea_manager.py set-port "$NEWPORT"; fi
${SUDO:-} systemctl restart kea-manager
sleep 2
if systemctl is-active --quiet kea-manager; then
  P=$(python3 -c "import json;print(json.load(open('/etc/kea-manager/manager.json')).get('port',8067))" 2>/dev/null)
  echo "OK version $(grep -m1 '^APP_VERSION' /opt/kea-manager/kea_manager.py | cut -d'"' -f2)  -  console on port $P"
else
  echo "FAILED - console did not start; restoring the previous version"
  ${SUDO:-} rm -rf /opt/kea-manager && ${SUDO:-} tar -xzf /var/lib/kea-manager/program-backups/kea-manager-$STAMP.tgz -C /opt
  ${SUDO:-} systemctl restart kea-manager
  journalctl -u kea-manager -n 15 --no-pager
  exit 4
fi
rm -rf "$T"
EOS

# addresses of this machine, to update it without ssh
LOCAL_IPS=" $(hostname -I 2>/dev/null) 127.0.0.1 localhost $(hostname) $(hostname -f 2>/dev/null) "

# one ssh connection per server: you type the password (if any) only once
SSH_OPTS=(-o ControlMaster=auto -o ControlPath=/tmp/km-update-%r@%h:%p -o ControlPersist=60 -o ConnectTimeout=10)

echo "Updating DHCP/DNS Manager on: ${SERVERS[*]}"
echo "Package: $ZIP"
echo
FAILED=0
for h in "${SERVERS[@]}"; do
  printf '%-18s ' "$h"
  if [[ "$LOCAL_IPS" == *" $h "* ]]; then
    out=$(bash -c "$REMOTE" _ "$ZIP" "$PORT" 2>&1); rc=$?
  else
    if ! scp -q "${SSH_OPTS[@]}" "$ZIP" "$SSH_USER@$h:/tmp/kea-manager-update.zip"; then
      bad "cannot copy the package (ssh $SSH_USER@$h)"; FAILED=1; continue
    fi
    out=$(ssh "${SSH_OPTS[@]}" "$SSH_USER@$h" "bash -s -- /tmp/kea-manager-update.zip $PORT" <<<"$REMOTE" 2>&1); rc=$?
    ssh "${SSH_OPTS[@]}" "$SSH_USER@$h" "rm -f /tmp/kea-manager-update.zip" >/dev/null 2>&1
  fi
  if [[ $rc -eq 0 ]]; then ok "$(echo "$out" | tail -1)"; else bad "update failed"; echo "$out" | sed 's/^/      /'; FAILED=1; fi
done
echo
[[ $FAILED -eq 0 ]] && ok "All servers updated. Reload the console in your browser (F5)." || bad "Some servers were not updated - see above."
exit $FAILED
