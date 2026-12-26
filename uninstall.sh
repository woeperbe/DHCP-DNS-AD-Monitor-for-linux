#!/usr/bin/env bash
# Removes the DHCP/DNS Manager web console.
# Kea DHCP and BIND keep running with their current configuration.
set -e
[[ $EUID -eq 0 ]] || { echo "Please run as root: sudo ./uninstall.sh"; exit 1; }
systemctl disable --now kea-manager 2>/dev/null || true
rm -f /etc/systemd/system/kea-manager.service /usr/local/bin/kea-manager
systemctl daemon-reload
rm -rf /opt/kea-manager
echo "Web console removed."
echo "Kept: /etc/kea-manager (settings), /var/lib/kea-manager/backups, and the running DHCP/DNS configuration."
echo "To also return BIND to its original options:  sudo cp /etc/bind/named.conf.options.orig /etc/bind/named.conf.options && sudo systemctl restart named"
