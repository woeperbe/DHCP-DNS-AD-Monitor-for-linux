#!/bin/bash
# check-dns.sh - check that every Linux server uses dns1 (192.168.1.3) and dns2 (192.168.1.4) for DNS
#
# Run it on dns1 as root:   ./check-dns.sh
#   Without arguments it checks the servers in the console's Updates > Server list
#   (/etc/kea-manager/updates.json); without that list: 192.168.1.3 .4 .5.
# Only some servers:        ./check-dns.sh 192.168.1.5 grafana.woeper.be
#
# Other servers are reached over ssh as root (the same key that update-servers.sh
# and the Updates page use; set it up once with: ssh-copy-id root@<server>).

list_hosts() {
  python3 - <<'PY' 2>/dev/null
import json, urllib.parse
try:
    lst = json.load(open("/etc/kea-manager/updates.json"))["servers"]
except Exception:
    raise SystemExit(1)
try:
    cfg = json.load(open("/etc/kea-manager/manager.json"))
except Exception:
    cfg = {}
urls = {e.get("id"): e.get("url") for e in cfg.get("servers", [])}
urls["partner"] = (cfg.get("failover") or {}).get("peer_url")
for s in lst:
    if s.get("via") == "ssh":
        print(s["host"])
    elif s.get("id") == "local":
        print("LOCAL")
    elif urls.get(s.get("id")):
        print(urllib.parse.urlparse(urls[s["id"]]).hostname)
PY
}
if [ $# -gt 0 ]; then HOSTS="$*"
elif L=$(list_hosts) && [ -n "$L" ]; then HOSTS=$(echo "$L" | sed "s/^LOCAL$/$(hostname -I | awk '{print $1}')/" | tr "\n" " "); echo "Servers from the console's Updates server list: $HOSTS"; echo
else HOSTS="192.168.1.3 192.168.1.4 192.168.1.5"; fi
WANT1=192.168.1.3
WANT2=192.168.1.4
DOMAIN=woeper.lan

# This part runs on each server. It prints KEY=value lines.
REMOTE='
echo "NAME=$(hostname)"
if command -v resolvectl >/dev/null 2>&1 && resolvectl status >/dev/null 2>&1; then
  echo "MODE=systemd-resolved"
  echo "DNS=$(resolvectl dns 2>/dev/null | grep -v "^Global" | sed "s/^[^:]*://" | tr " " "\n" | grep -v "^$" | sort -u | tr "\n" " ")"
  echo "GLOBAL=$(resolvectl dns 2>/dev/null | grep "^Global" | sed "s/^[^:]*://")"
  echo "SEARCH=$(resolvectl domain 2>/dev/null | sed "s/^[^:]*://" | tr " " "\n" | grep -v "^$" | sort -u | tr "\n" " ")"
else
  echo "MODE=resolv.conf"
fi
RF=/etc/resolv.conf
grep -q "^nameserver 127.0.0.53" /etc/resolv.conf 2>/dev/null && [ -f /run/systemd/resolve/resolv.conf ] && RF=/run/systemd/resolve/resolv.conf && echo "STUB=1"
echo "RESOLV=$(grep -E "^nameserver" $RF 2>/dev/null | awk "{print \$2}" | tr "\n" " ")"
echo "RSEARCH=$(grep -E "^(search|domain)" /etc/resolv.conf 2>/dev/null | cut -d" " -f2- | tr "\n" " ")"
r=$(getent hosts dns1.'"$DOMAIN"' | awk "{print \$1}" | head -1); echo "LOOKUP=$r"
if command -v host >/dev/null 2>&1; then
  host -W 3 -t SRV _ldap._tcp.'"$DOMAIN"' >/dev/null 2>&1 && echo "SRV=ok" || echo "SRV=fail"
  host -W 3 www.google.com >/dev/null 2>&1 && echo "INET=ok" || echo "INET=fail"
else
  getent hosts www.google.com >/dev/null 2>&1 && echo "INET=ok" || echo "INET=fail"
  echo "SRV=skip"
fi
'

G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; B=$'\e[1m'; N=$'\e[0m'
problems=0
MYIPS=" $(hostname -I 2>/dev/null) 127.0.0.1 localhost $(hostname) $(hostname -f 2>/dev/null) "

for h in $HOSTS; do
  if [[ "$MYIPS" == *" $h "* ]]; then
    out=$(bash -c "$REMOTE" 2>/dev/null)
  else
    out=$(ssh -o BatchMode=yes -o ConnectTimeout=6 -o StrictHostKeyChecking=accept-new root@"$h" "$REMOTE" 2>&1)
    if [ $? -eq 255 ]; then
      echo "${B}$h${N}"
      echo "  ${R}✗ cannot log in over ssh${N}: $(echo "$out" | tail -1)"
      echo "    run once on this server: ssh-copy-id root@$h"
      echo; problems=$((problems+1)); continue
    fi
  fi
  get(){ echo "$out" | grep "^$1=" | head -1 | cut -d= -f2-; }
  name=$(get NAME); mode=$(get MODE)
  if [ -z "$name" ]; then echo "${B}$h${N}"; echo "  ${R}✗ no answer${N}: $(echo "$out" | tail -1)"; echo; problems=$((problems+1)); continue; fi
  if [ "$mode" = "systemd-resolved" ]; then servers="$(get DNS) $(get GLOBAL)"; search=$(get SEARCH)
  else servers=$(get RESOLV); search=$(get RSEARCH); fi
  servers=$(echo $servers | tr " " "\n" | grep -v "^$" | sort -u | tr "\n" " ")

  [ "$(get STUB)" = 1 ] && mode="$mode (systemd-resolved stub)"
  echo "${B}$name${N} ($h) - $mode"
  echo "  DNS servers: ${servers:-none}"
  bad=0
  has1=0; has2=0; other=""
  for s in $servers; do
    case "$s" in
      $WANT1) has1=1 ;;
      $WANT2) has2=1 ;;
      127.0.0.1|::1) [[ "$h" == "$WANT1" || "$h" == "$WANT2" ]] && { [[ "$h" == "$WANT1" ]] && has1=1 || has2=1; } || other="$other $s" ;;
      *) other="$other $s" ;;
    esac
  done
  if [ $has1 = 1 ] && [ $has2 = 1 ] && [ -z "$other" ]; then echo "  ${G}✓ uses dns1 and dns2${N}"
  else
    bad=1
    [ $has1 = 0 ] && echo "  ${R}✗ dns1 ($WANT1) is missing${N}"
    [ $has2 = 0 ] && echo "  ${R}✗ dns2 ($WANT2) is missing${N}"
    [ -n "$other" ] && echo "  ${Y}! also asks other servers:$other${N} - they don't know woeper.lan, so lookups can fail at random"
  fi
  [[ " $search " == *" $DOMAIN "* ]] && echo "  ${G}✓ search domain $DOMAIN${N}" || echo "  · no search domain $DOMAIN (only matters if you use short names like 'dns1' on this server)"
  case "$(get SRV)" in ok) echo "  ${G}✓ finds the domain controllers (SRV _ldap._tcp.$DOMAIN)${N}";; fail) echo "  ${R}✗ cannot find the domain controllers (SRV _ldap._tcp.$DOMAIN)${N}"; bad=1;; esac
  [ "$(get INET)" = ok ] && echo "  ${G}✓ resolves internet names${N}" || { echo "  ${R}✗ cannot resolve internet names${N}"; bad=1; }
  [ $bad = 1 ] && problems=$((problems+1))
  echo
done

if [ $problems = 0 ]; then echo "${G}${B}All servers use dns1 and dns2 correctly.${N}"
else
  echo "${R}${B}$problems server(s) need attention.${N}"
  echo "Fix on such a server (netplan, Ubuntu): in /etc/netplan/*.yaml set"
  echo "      nameservers:"
  echo "        addresses: [$WANT1, $WANT2]"
  echo "        search: [$DOMAIN]"
  echo "  then run: netplan apply"
fi
