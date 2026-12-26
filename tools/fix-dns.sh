#!/bin/bash
# fix-dns.sh - make every Linux server use dns1 (192.168.1.3) and dns2 (192.168.1.4)
#
#   ./fix-dns.sh                 show what would change (changes nothing)
#   ./fix-dns.sh --apply         make the changes
#   ./fix-dns.sh --apply grafana.woeper.be 192.168.1.16     only these servers
#
# Without server names it uses the console's Updates > Server list, like check-dns.sh.
# Run it on dns1 as root. Other servers are reached over ssh as root.
#
# What it changes, per server:
#  - netplan (/etc/netplan/*.yaml): the "nameservers: addresses:" list
#  - /etc/systemd/resolved.conf: a DNS= line, if one is set
#  - /etc/network/interfaces: dns-nameservers lines (Debian without netplan)
#  - /etc/resolv.conf, only when it is a plain file (not managed by systemd-resolved)
# Every changed file is first copied to <file>.bak-fixdns-<date>. netplan files are
# checked with "netplan generate" before they are applied, and put back if that fails.
# IP addresses, gateways and everything else stay as they are.
# On dns1 and dns2 the result is: the server itself (127.0.0.1) first, then the other DC.

DNS1=192.168.1.3
DNS2=192.168.1.4
APPLY=0
[ "$1" = "--apply" ] && { APPLY=1; shift; }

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
MYIP=$(hostname -I | awk '{print $1}')
if [ $# -gt 0 ]; then HOSTS="$*"
elif L=$(list_hosts) && [ -n "$L" ]; then HOSTS=$(echo "$L" | sed "s/^LOCAL$/$MYIP/" | tr "\n" " ")
else HOSTS="$DNS1 $DNS2 192.168.1.5"; fi
MYIPS=" $(hostname -I 2>/dev/null) 127.0.0.1 localhost $(hostname) $(hostname -f 2>/dev/null) "

read -r -d '' FIXER <<'PY'
import glob, os, re, shutil, subprocess, sys, time
want = sys.argv[1].split(","); apply = sys.argv[2] == "1"
stamp = time.strftime("%Y%m%d-%H%M%S")
changed, notes, netplan_changed = [], [], []

def backup(p):
    shutil.copy2(p, "%s.bak-fixdns-%s" % (p, stamp))

def write(p, text):
    st = os.stat(p)
    backup(p)
    with open(p, "w") as f:
        f.write(text)
    os.chmod(p, st.st_mode & 0o7777)

def fix_netplan(path):
    lines = open(path).read().split("\n")
    out, i, hit = [], 0, False
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^(\s*)nameservers:\s*$", line)
        out.append(line); i += 1
        if not m:
            continue
        ind = len(m.group(1))
        while i < len(lines):
            l = lines[i]
            if l.strip() and (len(l) - len(l.lstrip())) <= ind:
                break
            a = re.match(r"^(\s*)addresses:\s*(.*)$", l)
            if a:
                old = a.group(2).strip()
                olds = re.findall(r"[0-9a-fA-F:.]+", old) if old else []
                i += 1
                if not old:  # block list
                    while i < len(lines) and re.match(r"^\s*-\s*\S", lines[i]) and (len(lines[i]) - len(lines[i].lstrip())) > len(a.group(1)):
                        olds += re.findall(r"[0-9a-fA-F:.]+", lines[i]); i += 1
                if olds != want:
                    hit = True
                    out.append("%saddresses: [%s]" % (a.group(1), ", ".join(want)))
                    notes.append("%s: nameservers %s -> %s" % (path, ", ".join(olds) or "(empty)", ", ".join(want)))
                else:
                    out.append(l if old else "%saddresses: [%s]" % (a.group(1), ", ".join(want)))
                continue
            out.append(l); i += 1
    return hit, "\n".join(out)

found_source = False
for p in sorted(glob.glob("/etc/netplan/*.yaml")):
    try:
        txt = open(p).read()
    except OSError:
        continue
    if "nameservers:" not in txt:
        continue
    found_source = True
    hit, new = fix_netplan(p)
    if hit:
        changed.append(p); netplan_changed.append((p, new))

rc = "/etc/systemd/resolved.conf"
if os.path.exists(rc):
    t = open(rc).read()
    m = re.search(r"^DNS=(.*)$", t, re.M)
    if m and m.group(1).strip():
        found_source = True
        cur = m.group(1).split()
        if cur != want:
            notes.append("%s: DNS=%s -> %s" % (rc, " ".join(cur), " ".join(want)))
            changed.append(rc)
            if apply:
                write(rc, t[:m.start()] + "DNS=" + " ".join(want) + t[m.end():])

ni = "/etc/network/interfaces"
if os.path.exists(ni) and not glob.glob("/etc/netplan/*.yaml"):
    t = open(ni).read()
    if re.search(r"^\s*dns-nameservers", t, re.M):
        found_source = True
        new = re.sub(r"^(\s*)dns-nameservers.*$", lambda m: m.group(1) + "dns-nameservers " + " ".join(want), t, flags=re.M)
        if new != t:
            notes.append("%s: dns-nameservers -> %s" % (ni, " ".join(want)))
            changed.append(ni)
            if apply:
                write(ni, new)

resolv = "/etc/resolv.conf"
if os.path.exists(resolv) and not os.path.islink(resolv):
    t = open(resolv).read()
    cur = re.findall(r"^nameserver\s+(\S+)", t, re.M)
    if cur and cur != ["127.0.0.53"]:
        found_source = True
    if cur and cur != ["127.0.0.53"] and cur != want:
        body = [l for l in t.split("\n") if not l.startswith("nameserver")]
        while body and body[-1] == "":
            body.pop()
        new = "\n".join(["nameserver " + w for w in want] + body) + "\n"
        notes.append("%s: nameserver %s -> %s" % (resolv, " ".join(cur), " ".join(want)))
        changed.append(resolv)
        if apply:
            write(resolv, new)

if apply and netplan_changed:
    for p, new in netplan_changed:
        write(p, new)
    g = subprocess.run(["netplan", "generate"], capture_output=True, text=True)
    if g.returncode != 0:
        for p, _ in netplan_changed:
            shutil.copy2("%s.bak-fixdns-%s" % (p, stamp), p)
        print("ERROR netplan rejected the change, files put back: " + (g.stderr or g.stdout).strip().splitlines()[-1])
        sys.exit(3)
    # apply a moment later in its own unit, so this ssh session can finish cleanly
    if subprocess.run(["systemd-run", "--on-active=2", "--collect", "/usr/sbin/netplan", "apply"], capture_output=True).returncode != 0:
        subprocess.Popen(["sh", "-c", "sleep 2; netplan apply"], start_new_session=True)

if apply and "/etc/systemd/resolved.conf" in changed and not netplan_changed:
    subprocess.run(["systemctl", "restart", "systemd-resolved"])

for n in notes:
    print("CHANGE " + n)
if not notes:
    print("OK" if found_source else "NOSOURCE")
PY

G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; B=$'\e[1m'; N=$'\e[0m'
[ $APPLY = 0 ] && echo "${Y}${B}Dry run: nothing is changed. Run with --apply to make these changes.${N}" && echo
todo=0; failed=0

for h in $HOSTS; do
  # what this server should use
  if [ "$h" = "$DNS1" ] || { [[ "$MYIPS" == *" $h "* ]] && [ "$MYIP" = "$DNS1" ]; }; then WANT="127.0.0.1,$DNS2"
  elif [ "$h" = "$DNS2" ] || { [[ "$MYIPS" == *" $h "* ]] && [ "$MYIP" = "$DNS2" ]; }; then WANT="127.0.0.1,$DNS1"
  else WANT="$DNS1,$DNS2"; fi

  if [[ "$MYIPS" == *" $h "* ]]; then
    out=$(echo "$FIXER" | python3 - "$WANT" "$APPLY" 2>&1); rc=$?
  else
    out=$(echo "$FIXER" | ssh -o BatchMode=yes -o ConnectTimeout=6 -o StrictHostKeyChecking=accept-new root@"$h" python3 - "$WANT" "$APPLY" 2>&1); rc=$?
  fi
  echo "${B}$h${N}  (should use: ${WANT//,/, })"
  if [ $rc = 255 ]; then echo "  ${R}✗ cannot log in over ssh${N}: $(echo "$out" | tail -1)"; echo "    run once on this server: ssh-copy-id root@$h"; failed=$((failed+1))
  elif echo "$out" | grep -q "^ERROR"; then echo "  ${R}✗ $(echo "$out" | grep '^ERROR' | cut -c7-)${N}"; failed=$((failed+1))
  elif echo "$out" | grep -q "^CHANGE"; then
    echo "$out" | grep "^CHANGE" | cut -c8- | sed "s/^/  ${Y}→${N} /"
    todo=$((todo+1)); [ $APPLY = 1 ] && echo "  ${G}✓ changed${N} (backup: *.bak-fixdns-*)"
  elif echo "$out" | grep -q "^OK"; then echo "  ${G}✓ already correct${N}"
  elif echo "$out" | grep -q "^NOSOURCE"; then echo "  ${G}✓ gets its DNS servers from DHCP (dns1 hands out ${DNS1} and ${DNS2})${N}"
  else echo "  ${R}✗ unexpected answer:${N} $(echo "$out" | tail -2)"; failed=$((failed+1)); fi
  echo
done

if [ $APPLY = 0 ]; then
  [ $todo -gt 0 ] && echo "${B}$todo server(s) would be changed.${N} Run: ./fix-dns.sh --apply" || echo "${G}${B}Nothing to change.${N}"
else
  echo "${B}$todo server(s) changed${N}$([ $failed -gt 0 ] && echo ", $failed failed"). Waiting 10 seconds, then checking..."
  sleep 10
  [ -x ./check-dns.sh ] && ./check-dns.sh $HOSTS | tail -n +1
fi
