"""
System status checks for the Status console.

local_status() reports on the server it runs on: services, resources, time,
AD (replication partners, a digest of the directory and of SYSVOL so two DCs
can be compared), DNS zone serials, DHCP failover and the AD backup.
member_status() checks the domain's member computers from this DC.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import ad_users as ad

UNITS = [("samba-ad-dc", "Samba AD DC"), ("named", "BIND DNS"), ("kea-dhcp4-server", "Kea DHCPv4"),
         ("kea-dhcp-ddns-server", "Kea DHCP-DDNS"), ("kea-manager", "Web console"), ("chrony", "Time (chrony)"),
         ("smbd", "Samba file server"), ("winbind", "Winbind")]
SYSVOL = "/var/lib/samba/sysvol"
BACKUP_DIR = "/var/backups/samba"


def _run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def _proc_running(names):
    try:
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    with open("/proc/%s/comm" % pid) as f:
                        if f.read().strip() in names:
                            return True
                except OSError:
                    pass
    except OSError:
        pass
    return False


PROC = {"samba-ad-dc": ("samba",), "named": ("named",), "kea-dhcp4-server": ("kea-dhcp4",),
        "kea-dhcp-ddns-server": ("kea-dhcp-ddns",), "chrony": ("chronyd",), "smbd": ("smbd",),
        "winbind": ("winbindd",), "kea-manager": ("python3",)}


def services():
    out = []
    rc, files, _ = _run(["systemctl", "list-unit-files", "--no-legend", "--type=service"])
    have = {l.split()[0].rsplit(".", 1)[0]: l.split()[1] for l in files.splitlines() if l.split()} if rc == 0 else {}
    for unit, label in UNITS:
        if have and unit not in have:
            continue
        state = "unknown"
        rc, o, _ = _run(["systemctl", "is-active", unit])
        if o.strip():
            state = o.strip()
        enabled = have.get(unit, "")
        if state not in ("active", "inactive", "failed", "activating"):
            # no systemd (e.g. a container): look at the process list
            state = "active" if _proc_running(PROC.get(unit, (unit,))) else "inactive"
        if enabled == "masked":
            continue
        out.append({"unit": unit, "label": label, "state": state, "enabled": enabled})
    return out


def resources():
    r = {}
    try:
        with open("/proc/uptime") as f:
            r["uptime"] = int(float(f.read().split()[0]))
    except OSError:
        pass
    try:
        r["load"] = [round(x, 2) for x in os.getloadavg()]
        r["cpus"] = os.cpu_count() or 1
    except OSError:
        pass
    try:
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                mem[k] = int(v.split()[0]) * 1024
        r["mem_total"] = mem.get("MemTotal")
        r["mem_used"] = mem.get("MemTotal", 0) - mem.get("MemAvailable", 0)
    except OSError:
        pass
    disks = []
    for mnt in ("/", "/var", "/srv", "/srv/data"):
        try:
            if mnt != "/" and not os.path.ismount(mnt):
                continue
            u = shutil.disk_usage(mnt)
            disks.append({"mount": mnt, "total": u.total, "used": u.used})
        except OSError:
            pass
    r["disks"] = disks
    return r


def timeinfo():
    t = {"epoch": time.time()}
    rc, o, _ = _run(["chronyc", "-n", "tracking"], 5)
    if rc == 0:
        for line in o.splitlines():
            k, _, v = line.partition(":")
            k, v = k.strip(), v.strip()
            if k == "System time":
                m = re.match(r"([\d.]+) seconds (slow|fast)", v)
                if m:
                    t["offset"] = float(m.group(1)) * (-1 if m.group(2) == "slow" else 1)
            elif k == "Leap status":
                t["leap"] = v
            elif k == "Reference ID":
                t["ref"] = v.split("(")[-1].rstrip(")") if "(" in v else v
            elif k == "Stratum":
                t["stratum"] = v
    else:
        t["chrony"] = "not available"
    return t


def _nt(v):
    try:
        return int(time.mktime(time.strptime(" ".join(v.split()[:5]), "%a %b %d %H:%M:%S %Y")))
    except (ValueError, TypeError):
        return None


def ad_info():
    if not ad.is_dc():
        return None
    a = {"realm": ad._conf()["realm"]}
    base = ad.domain_dn()
    # digest of the directory: objects, password changes and group sizes
    try:
        recs = ad.search(base, "sub", "(|(objectClass=user)(objectClass=group)(objectClass=organizationalUnit))",
                         ["pwdLastSet", "member", "objectClass"])
        h = hashlib.sha256()
        n = {"user": 0, "computer": 0, "group": 0, "ou": 0}
        for r in sorted(recs, key=lambda r: r["dn"].lower()):
            h.update(("%s|%s|%d\n" % (r["dn"].lower(), r.get("pwdlastset", ""), len(r.get("member", [])))).encode())
            k = ad._kind(r)
            if k in n:
                n[k] += 1
        a["digest"] = h.hexdigest()[:16]
        a["counts"] = n
    except ad.AdError as e:
        a["digest_error"] = str(e)
    # replication partners
    rc, o, e = _run(["samba-tool", "drs", "showrepl", "--json"], 25)
    if rc != 0:
        rc, o, e = _run(["samba-tool", "drs", "showrepl", "--json", "127.0.0.1"], 25)
    if rc == 0:
        try:
            j = json.loads(o[o.index("{"):])
            parts = {}
            for x in j.get("repsFrom", []):
                dsa = x.get("DSA", "").split("\\")[-1]
                p = parts.setdefault(dsa, {"dc": dsa, "ncs": 0, "failures": 0, "last_success": None, "oldest_success": None, "last_error": ""})
                p["ncs"] += 1
                p["failures"] = max(p["failures"], int(x.get("consecutive failures", 0) or 0))
                ls = _nt(x.get("last success", ""))
                if ls and (not p["last_success"] or ls > p["last_success"]):
                    p["last_success"] = ls
                if not p["oldest_success"] or (ls or 0) < p["oldest_success"]:
                    p["oldest_success"] = ls or 0
                res = x.get("last attempt message", "") or x.get("result", "")
                if x.get("consecutive failures"):
                    p["last_error"] = res
            a["inbound"] = sorted(parts.values(), key=lambda p: p["dc"])
        except (ValueError, KeyError) as ex:
            a["repl_error"] = "Could not read replication status: %s" % ex
    else:
        a["repl_error"] = (e or o).strip().splitlines()[-1] if (e or o).strip() else "samba-tool drs showrepl failed"
    # SYSVOL digest
    try:
        h = hashlib.sha256()
        files = 0
        newest = 0
        for root, dirs, fs in os.walk(SYSVOL):
            dirs.sort()
            for f in sorted(fs):
                p = os.path.join(root, f)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                files += 1
                newest = max(newest, st.st_mtime)
                h.update(("%s|%d|%d\n" % (os.path.relpath(p, SYSVOL), st.st_size, int(st.st_mtime))).encode())
        a["sysvol"] = {"files": files, "digest": h.hexdigest()[:16], "newest": int(newest)}
    except OSError as ex:
        a["sysvol"] = {"error": str(ex)}
    # backup
    bk = sorted(glob.glob(os.path.join(BACKUP_DIR, "samba-backup-*.tar.bz2")), key=os.path.getmtime)
    a["backup"] = {"last": int(os.path.getmtime(bk[-1])), "size": os.path.getsize(bk[-1]), "count": len(bk)} if bk else None
    return a


def zone_serials(zones):
    out = []

    def one(z):
        rc, o, _ = _run(["dig", "+short", "+time=2", "+tries=1", "SOA", z["name"], "@127.0.0.1"], 6)
        f = o.split()
        return {"name": z["name"], "kind": z.get("kind"), "serial": int(f[2]) if rc == 0 and len(f) >= 7 and f[2].isdigit() else None}
    with ThreadPoolExecutor(8) as ex:
        out = list(ex.map(one, [z for z in zones if z.get("kind") != "forward"]))
    return out


def local_status(hostname, fqdn, app_version, dhcp_service, failover, dns_zones):
    t0 = time.time()
    st = {"hostname": hostname, "fqdn": fqdn, "app_version": app_version,
          "services": services(), "resources": resources(), "time": timeinfo(),
          "dhcp": {"service": dhcp_service, "failover": failover}}
    try:
        st["dns"] = {"zones": zone_serials(dns_zones)}
    except Exception as e:
        st["dns"] = {"error": str(e)}
    try:
        st["ad"] = ad_info()
    except Exception as e:
        st["ad"] = {"error": str(e)}
    st["took"] = round(time.time() - t0, 2)
    st["time"]["epoch_end"] = time.time()
    return st


def _tcp(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def member_status():
    if not ad.is_dc():
        return {"members": []}
    base = ad.domain_dn()
    recs = ad.search(base, "sub", "(&(objectClass=computer)(!(userAccountControl:1.2.840.113556.1.4.803:=8192)))",
                     ["name", "dNSHostName", "operatingSystem", "pwdLastSet", "lastLogonTimestamp", "userAccountControl"])
    now = time.time()

    def one(r):
        name = r.get("name", "")
        host = r.get("dnshostname") or name
        osn = r.get("operatingsystem", "")
        m = {"name": name, "host": host, "os": osn, "disabled": bool(ad._uac(r) & 2),
             "server": bool(re.search(r"server|samba|linux|ubuntu", osn, re.I)) or not osn,
             "pwd_age_days": None, "last_logon": ad._ft(r.get("lastlogontimestamp"))}
        pls = ad._ft(r.get("pwdlastset"))
        if pls:
            m["pwd_age_days"] = round((now - pls) / 86400, 1)
        try:
            socket.setdefaulttimeout(2)
            m["ip"] = socket.gethostbyname(host)
        except OSError:
            m["ip"] = None
        finally:
            socket.setdefaulttimeout(None)
        if m["ip"]:
            m["smb"] = _tcp(m["ip"], 445)
            m["reachable"] = m["smb"] or _tcp(m["ip"], 135) or _tcp(m["ip"], 22) or _tcp(m["ip"], 3389)
        else:
            m["smb"] = m["reachable"] = False
        return m
    with ThreadPoolExecutor(12) as ex:
        mem = list(ex.map(one, recs))
    return {"members": sorted(mem, key=lambda m: (not m["server"], m["name"].lower()))}
