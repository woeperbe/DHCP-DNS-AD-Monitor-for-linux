"""
Package updates for the Status console.

Each job runs in its own transient systemd unit (systemd-run), so it keeps
going when apt restarts services, including kea-manager itself. The output
goes to a log file that the console polls. Member servers without a console
(wprsvr1) are updated over ssh from this server, with root's ssh key.
"""
import os
import re
import shlex
import socket
import subprocess
import time

import ad_users as ad

LOG_DIR = "/var/log/kea-manager"
ENV = "DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a NEEDRESTART_SUSPEND=1"
APT_OPTS = "-y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=accept-new"]

INFO_SH = r"""
c=$(/usr/lib/update-notifier/apt-check 2>&1 >/dev/null | tail -1)
case "$c" in *\;*) ;; *) c="$(apt list --upgradable 2>/dev/null | grep -c upgradable);?";; esac
echo "COUNTS=$c"
[ -f /var/run/reboot-required ] && echo "REBOOT=1" || echo "REBOOT=0"
[ -f /var/run/reboot-required.pkgs ] && echo "RPKGS=$(sort -u /var/run/reboot-required.pkgs | tr '\n' ' ')"
echo "STAMP=$(stat -c %Y /var/lib/apt/periodic/update-success-stamp 2>/dev/null || stat -c %Y /var/lib/apt/lists 2>/dev/null)"
echo "UPTIME=$(cut -d. -f1 /proc/uptime)"
systemctl is-enabled samba-ad-dc >/dev/null 2>&1 && echo "DC=1" || echo "DC=0"
. /etc/os-release 2>/dev/null; echo "OS=$PRETTY_NAME"
echo "LIST=$(apt list --upgradable 2>/dev/null | tail -n +2 | cut -d/ -f1 | head -80 | tr '\n' ' ')"
pgrep -x apt-get >/dev/null || pgrep -x apt >/dev/null || pgrep -x dpkg >/dev/null || pgrep -f '[u]nattended-upgrade' >/dev/null && echo "BUSY=1" || echo "BUSY=0"
"""

SCRIPTS = {
    "refresh": "%s apt-get update" % ENV,
    "upgrade": "%s apt-get update && %s apt-get %s --with-new-pkgs upgrade && %s apt-get %s autoremove"
               % (ENV, ENV, APT_OPTS, ENV, APT_OPTS),
}

_cache = {}
LIST_FILE = "/etc/kea-manager/updates.json"
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,252}$")


class UpdError(Exception):
    pass


def _safe(target):
    return re.sub(r"[^A-Za-z0-9]", "_", target)[:60]


def member_hosts():
    """dNSHostName of non-DC domain computers that look like servers."""
    if not ad.is_dc():
        return []
    recs = ad.search(ad.domain_dn(), "sub",
                     "(&(objectClass=computer)(!(userAccountControl:1.2.840.113556.1.4.803:=8192)))",
                     ["dNSHostName", "operatingSystem", "name"])
    out = []
    for r in recs:
        osn = r.get("operatingsystem", "")
        if re.search(r"windows", osn, re.I) and not re.search(r"server", osn, re.I):
            continue
        h = r.get("dnshostname") or r.get("name", "")
        if h:
            out.append(h.lower())
    return sorted(out)


def load_list(console_servers):
    """Saved list, or a default: every console server plus the domain's member servers."""
    import json
    try:
        with open(LIST_FILE) as f:
            return {"servers": json.load(f).get("servers", []), "saved": True}
    except (OSError, ValueError):
        pass
    out = [{"name": s["name"].split(".")[0], "via": "console", "id": s["id"]} for s in console_servers]
    try:
        for h in member_hosts():
            out.append({"name": h.split(".")[0], "via": "ssh", "host": h})
    except Exception:
        pass
    return {"servers": out, "saved": False}


def save_list(servers, console_ids):
    import json
    clean, seen = [], set()
    for s in servers:
        name = str(s.get("name", "")).strip()[:64]
        via = s.get("via")
        if not name:
            raise UpdError("Every server needs a name.")
        if via == "console":
            sid = s.get("id", "")
            if sid not in console_ids:
                raise UpdError("%s: that console server no longer exists." % name)
            key = "c:" + sid
            item = {"name": name, "via": "console", "id": sid}
        elif via == "ssh":
            host = str(s.get("host", "")).strip().lower()
            if not HOST_RE.match(host):
                raise UpdError("%s: enter a valid host name or IP address." % name)
            key = "s:" + host
            item = {"name": name, "via": "ssh", "host": host}
        else:
            raise UpdError("%s: choose how to connect." % name)
        if key in seen:
            raise UpdError("%s is in the list twice." % name)
        seen.add(key)
        clean.append(item)
    os.makedirs(os.path.dirname(LIST_FILE), exist_ok=True)
    tmp = LIST_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"servers": clean}, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, LIST_FILE)
    return {"servers": clean, "saved": True}


def ssh_hosts():
    import json
    try:
        with open(LIST_FILE) as f:
            return {s.get("host", "").lower() for s in json.load(f).get("servers", []) if s.get("via") == "ssh"}
    except (OSError, ValueError):
        return set(member_hosts())


def test_ssh(host):
    host = (host or "").strip().lower()
    if not HOST_RE.match(host):
        raise UpdError("Enter a valid host name or IP address.")
    p = _sshrun(["root@" + host, "hostname; . /etc/os-release; echo $PRETTY_NAME; command -v apt-get >/dev/null && echo APT"], timeout=30)
    if p.returncode == 255:
        err = (p.stderr or "").strip().splitlines()
        e = err[-1] if err else "no answer"
        hint = ""
        if "Permission denied" in e:
            hint = " The ssh key of this server is not accepted yet. On %s, run once:  ssh-copy-id root@%s" % (socket.gethostname(), host)
        elif "resolve" in e.lower():
            hint = " The name cannot be found in DNS."
        raise UpdError("ssh to %s failed: %s.%s" % (host, e, hint))
    lines = p.stdout.strip().splitlines()
    if "APT" not in lines:
        raise UpdError("%s answers, but it has no apt (not Debian/Ubuntu)." % host)
    return {"ok": True, "hostname": lines[0] if lines else host, "os": lines[1] if len(lines) > 1 else ""}


def check_target(target):
    if target == "local":
        return target
    if target.startswith("ssh:"):
        host = target[4:].lower()
        if not HOST_RE.match(host) or host not in ssh_hosts():
            raise UpdError("%s is not in the update server list." % host)
        return target
    raise UpdError("Unknown target.")


def _sshrun(args, **kw):
    try:
        return subprocess.run(SSH + args, capture_output=True, text=True, **kw)
    except FileNotFoundError:
        raise UpdError("The ssh client is not installed on %s. Install it with: apt install openssh-client" % socket.gethostname())


def _wrap(target, script):
    if target == "local":
        return script
    return " ".join(shlex.quote(x) for x in SSH + ["root@" + target[4:], script])


def info(target, fresh=False):
    check_target(target)
    c = _cache.get(target)
    if c and not fresh and time.time() - c["at"] < 300:
        return c["data"]
    if target == "local":
        p = subprocess.run(["sh", "-c", INFO_SH], capture_output=True, text=True, timeout=60)
    else:
        p = _sshrun(["root@" + target[4:], INFO_SH], timeout=60)
        if p.returncode == 255:
            err = (p.stderr or "").strip().splitlines()
            raise UpdError("ssh to %s failed: %s. On %s, run once: ssh-copy-id root@%s"
                           % (target[4:], err[-1] if err else "no answer", socket.gethostname(), target[4:]))
    d = {"target": target, "at": int(time.time())}
    for line in p.stdout.splitlines():
        k, _, v = line.partition("=")
        if k == "COUNTS":
            a, _, b = v.partition(";")
            d["pending"] = int(a) if a.strip().isdigit() else None
            d["security"] = int(b) if b.strip().isdigit() else None
        elif k == "REBOOT":
            d["reboot"] = v.strip() == "1"
        elif k == "RPKGS":
            d["reboot_pkgs"] = v.split()
        elif k == "STAMP":
            d["last_refresh"] = int(v) if v.strip().isdigit() else None
        elif k == "DC":
            d["dc"] = v.strip() == "1"
        elif k == "UPTIME":
            d["uptime"] = int(v) if v.strip().isdigit() else None
        elif k == "OS":
            d["os"] = v.strip()
        elif k == "LIST":
            d["packages"] = v.split()
        elif k == "BUSY":
            d["apt_busy"] = v.strip() == "1"
    d["job"] = job(target)
    _cache[target] = {"at": time.time(), "data": d}
    return d


def _log(target):
    return os.path.join(LOG_DIR, "apt-%s.log" % _safe(target))


def job(target):
    path = _log(target)
    if not os.path.exists(path):
        return None
    try:
        with open(path, errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    head = text.splitlines()[0] if text else ""
    m = re.search(r"__RC=(\d+)", text)
    st = os.stat(path)
    j = {"action": head.split()[1] if head.startswith("##") and len(head.split()) > 1 else "",
         "started": int(re.search(r"started=(\d+)", head).group(1)) if "started=" in head else int(st.st_mtime),
         "finished": int(st.st_mtime) if m else None,
         "running": m is None, "rc": int(m.group(1)) if m else None,
         "log": "\n".join(l for l in text.splitlines()[1:] if not l.startswith("__RC="))[-12000:]}
    if j["running"] and time.time() - st.st_mtime > 3600:
        j["running"] = False
        j["rc"] = -1
        j["log"] += "\n(no output for an hour - the job seems to have stopped)"
    return j


def start(target, action):
    check_target(target)
    if action not in SCRIPTS:
        raise UpdError("Unknown action.")
    j = job(target)
    if j and j["running"]:
        raise UpdError("An update job is already running on this server.")
    os.makedirs(LOG_DIR, exist_ok=True)
    path = _log(target)
    now = int(time.time())
    with open(path, "w") as f:
        f.write("## %s started=%d target=%s\n" % (action, now, target))
    cmd = '( %s ) >> %s 2>&1; echo "__RC=$?" >> %s' % (_wrap(target, SCRIPTS[action]), shlex.quote(path), shlex.quote(path))
    unit = "kea-manager-apt-%s-%d" % (_safe(target), now)
    r = subprocess.run(["systemd-run", "--no-block", "--collect", "--unit=" + unit,
                        "--property=Type=oneshot", "/bin/sh", "-c", cmd], capture_output=True, text=True)
    if r.returncode != 0:
        # no systemd (container): run detached
        subprocess.Popen(["/bin/sh", "-c", cmd], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _cache.pop(target, None)
    return {"started": now}


def reboot(target):
    check_target(target)
    j = job(target)
    if j and j["running"]:
        raise UpdError("Wait until the update job has finished.")
    if target == "local":
        r = subprocess.run(["systemd-run", "--on-active=5", "--collect", "/bin/systemctl", "reboot"], capture_output=True, text=True)
        if r.returncode != 0:
            raise UpdError("Could not schedule the restart: %s" % (r.stderr or r.stdout).strip())
    else:
        p = _sshrun(["root@" + target[4:], "systemd-run --on-active=3 --collect /bin/systemctl reboot"], timeout=30)
        if p.returncode != 0:
            raise UpdError("Restart of %s failed: %s" % (target[4:], (p.stderr or p.stdout).strip().splitlines()[-1:] or "ssh error"))
    _cache.pop(target, None)
    return {"ok": True}
