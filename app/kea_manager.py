#!/usr/bin/env python3
"""
Kea DHCP Manager - a web console for ISC Kea DHCPv4 that looks and works
like the Microsoft Windows Server "DHCP" management console.

Runs on the DHCP server itself (as root), talks to kea-dhcp4 over its local
control socket, and serves a single-page web UI.  Python standard library only.
"""
import base64
import copy
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
import http.cookiejar
import glob
from datetime import datetime

import dns_manager as dns
import ad_users as ad
import sysstatus
import updates
import win_import

APP_VERSION = "1.8.0"
CONF_PATH = os.environ.get("KEA_MANAGER_CONF", "/etc/kea-manager/manager.json")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
UC_KEY = "kea-manager"          # key we use inside Kea "user-context"
INFINITE = 4294967295           # Kea "unlimited" lifetime

DEFAULTS = {
    "listen": "0.0.0.0",
    "port": 8067,
    "password_hash": "",
    "kea_config": "/etc/kea/kea-dhcp4.conf",
    "kea_socket": "/run/kea/kea4-ctrl-socket",
    "kea_binary": "/usr/sbin/kea-dhcp4",
    "kea_service": "kea-dhcp4-server",
    "lease_file": "/var/lib/kea/kea-leases4.csv",
    "backup_dir": "/var/lib/kea-manager/backups",
    "keep_backups": 50,
    "tls_cert": "",
    "tls_key": "",
    "session_hours": 12,
}

CFG = dict(DEFAULTS)
LOCK = threading.RLock()
SESSIONS = {}           # token -> expiry
LOGIN_FAILS = {}        # ip -> [count, first_ts]


def load_settings():
    if os.path.exists(CONF_PATH):
        with open(CONF_PATH) as f:
            CFG.update(json.load(f))
    dns.setup(CFG)


# --------------------------------------------------------------------------
# Password hashing (PBKDF2)
# --------------------------------------------------------------------------
def hash_password(pw):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200000)
    return "pbkdf2$200000$%s$%s" % (base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def check_password(pw, stored):
    try:
        _, it, salt, dk = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt), int(it))
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except Exception:
        return False


# --------------------------------------------------------------------------
# Kea control socket
# --------------------------------------------------------------------------
class KeaError(Exception):
    pass


def kea_cmd(command, arguments=None, timeout=10):
    msg = {"command": command}
    if arguments is not None:
        msg["arguments"] = arguments
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(CFG["kea_socket"])
    except OSError as e:
        s.close()
        raise KeaError("Cannot connect to the DHCP service (%s). Is it running?" % e.strerror)
    try:
        s.sendall(json.dumps(msg).encode())
        buf = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
            try:
                resp = json.loads(buf.decode())
                break
            except ValueError:
                continue
        else:
            pass
    finally:
        s.close()
    try:
        resp = json.loads(buf.decode())
    except ValueError:
        raise KeaError("Invalid response from Kea")
    if isinstance(resp, list):
        resp = resp[0]
    return resp


def kea_ok(command, arguments=None):
    r = kea_cmd(command, arguments)
    if r.get("result") not in (0, 3):    # 3 = empty
        raise KeaError(r.get("text", "Kea command %s failed" % command))
    return r


def kea_running():
    try:
        kea_cmd("version-get", timeout=3)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------
# Config file handling (Kea allows comments in JSON)
# --------------------------------------------------------------------------
def strip_json_comments(text):
    out, i, n = [], 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1]); i += 2; continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True; out.append(c); i += 1; continue
        if c == "#" or text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        out.append(c); i += 1
    return "".join(out)


def read_config_file():
    with open(CFG["kea_config"]) as f:
        return json.loads(strip_json_comments(f.read()))


def get_config():
    """Return full config dict {"Dhcp4": {...}} - live if Kea runs, else from file."""
    if kea_running():
        r = kea_ok("config-get")
        return {"Dhcp4": r["arguments"]["Dhcp4"]}, True
    return read_config_file(), False


def backup_current_file(tag="auto"):
    d = CFG["backup_dir"]
    os.makedirs(d, exist_ok=True)
    if os.path.exists(CFG["kea_config"]):
        name = "kea-dhcp4-%s-%s.conf" % (datetime.now().strftime("%Y%m%d-%H%M%S"), tag)
        shutil.copy2(CFG["kea_config"], os.path.join(d, name))
    files = sorted(f for f in os.listdir(d) if f.startswith("kea-dhcp4-"))
    for f in files[:-int(CFG["keep_backups"])]:
        try:
            os.remove(os.path.join(d, f))
        except OSError:
            pass


def write_config_file(cfg):
    path = CFG["kea_config"]
    st = os.stat(path) if os.path.exists(path) else None
    tmp = path + ".kea-manager.tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=4)
        f.write("\n")
    if st:
        os.chmod(tmp, st.st_mode & 0o7777)
        try:
            os.chown(tmp, st.st_uid, st.st_gid)
        except PermissionError:
            pass
    os.replace(tmp, path)


def test_config_offline(cfg):
    path = os.path.join(os.path.dirname(CFG["kea_config"]), ".kea-manager-test.conf")
    with open(path, "w") as f:
        json.dump(cfg, f, indent=4)
    try:
        p = subprocess.run([CFG["kea_binary"], "-t", path], capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            msg = (p.stdout + p.stderr).strip().splitlines()
            raise KeaError("Configuration rejected: " + (msg[-1] if msg else "unknown error"))
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def clean_for_set(cfg):
    d = copy.deepcopy(cfg["Dhcp4"])
    d.pop("hash", None)
    return {"Dhcp4": d}


def apply_config(cfg, tag="change"):
    """Validate, activate and persist a new configuration."""
    cfg = clean_for_set(cfg)
    with LOCK:
        if kea_running():
            r = kea_cmd("config-test", cfg)
            if r.get("result") != 0:
                raise KeaError(r.get("text", "Configuration rejected"))
            r = kea_cmd("config-set", cfg)
            if r.get("result") != 0:
                raise KeaError(r.get("text", "Configuration rejected"))
            backup_current_file(tag)
            write_config_file(cfg)
        else:
            test_config_offline(cfg)
            backup_current_file(tag)
            write_config_file(cfg)


# --------------------------------------------------------------------------
# Mapping between Kea subnets and "Microsoft style" scopes
# --------------------------------------------------------------------------
def ip2i(s):
    return int(ipaddress.IPv4Address(s.strip()))


def i2ip(i):
    return str(ipaddress.IPv4Address(i))


def parse_pool(p):
    p = p["pool"] if isinstance(p, dict) else p
    p = p.strip()
    if "/" in p and "-" not in p:
        net = ipaddress.ip_network(p, strict=False)
        return int(net.network_address), int(net.broadcast_address)
    a, b = p.split("-")
    return ip2i(a), ip2i(b)


def subtract_ranges(start, end, excl):
    """Return list of (s,e) covering start..end minus exclusion ranges."""
    ranges = [(start, end)]
    for xs, xe in sorted(excl):
        nr = []
        for s, e in ranges:
            if xe < s or xs > e:
                nr.append((s, e)); continue
            if xs > s:
                nr.append((s, xs - 1))
            if xe < e:
                nr.append((xe + 1, e))
        ranges = nr
    return ranges


def subnet_to_scope(sn):
    uc = (sn.get("user-context") or {}).get(UC_KEY, {})
    net = ipaddress.ip_network(sn["subnet"], strict=False)
    pools = [parse_pool(p) for p in sn.get("pools", [])]
    if uc.get("start"):
        start, end = uc["start"], uc["end"]
        excl = uc.get("exclusions", [])
        active = uc.get("active", True)
    elif pools:
        ps = sorted(pools)
        start, end = i2ip(ps[0][0]), i2ip(ps[-1][1])
        excl = [[i2ip(ps[i][1] + 1), i2ip(ps[i + 1][0] - 1)]
                for i in range(len(ps) - 1) if ps[i + 1][0] > ps[i][1] + 1]
        active = True
    else:
        hosts = list(net.hosts())
        start, end = (str(hosts[0]), str(hosts[-1])) if hosts else (str(net.network_address),) * 2
        excl, active = [], False
    res = []
    for r in sn.get("reservations", []):
        extra = {k: v for k, v in r.items() if k not in ("hw-address", "ip-address", "hostname", "user-context")}
        res.append({
            "ip": r.get("ip-address", ""),
            "mac": r.get("hw-address", "") or r.get("client-id", ""),
            "name": r.get("hostname", ""),
            "description": (r.get("user-context") or {}).get("description", ""),
            "extra": extra,
        })
    return {
        "id": sn["id"],
        "subnet": str(net),
        "mask": str(net.netmask),
        "prefix": net.prefixlen,
        "name": uc.get("name", ""),
        "description": uc.get("description", ""),
        "start": start,
        "end": end,
        "exclusions": excl,
        "active": active,
        "lease": sn.get("valid-lifetime"),
        "options": sn.get("option-data", []),
        "reservations": res,
    }


def validate_scope(sc):
    try:
        start, end = ip2i(sc["start"]), ip2i(sc["end"])
        net = ipaddress.ip_network("%s/%s" % (sc["start"], sc.get("mask") or sc.get("prefix")), strict=False)
    except (ValueError, KeyError) as e:
        raise KeaError("Invalid IP address or subnet mask (%s)" % e)
    if start > end:
        raise KeaError("The start IP address must be lower than the end IP address.")
    lo, hi = int(net.network_address), int(net.broadcast_address)
    if not (lo <= start <= hi and lo <= end <= hi):
        raise KeaError("The start and end addresses must be in the same subnet (%s)." % net)
    if net.prefixlen < 31 and (start == lo or end == hi):
        raise KeaError("The range cannot include the subnet or broadcast address.")
    excl = []
    for x in sc.get("exclusions", []):
        xs, xe = ip2i(x[0]), ip2i(x[1] or x[0])
        if xs > xe or xs < start or xe > end:
            raise KeaError("Exclusion %s - %s is not inside the scope range." % (x[0], x[1]))
        excl.append([i2ip(xs), i2ip(xe)])
    seen_ip, seen_mac = set(), set()
    for r in sc.get("reservations", []):
        try:
            rip = ip2i(r["ip"])
        except (ValueError, KeyError):
            raise KeaError("Reservation '%s' has an invalid IP address." % r.get("name", ""))
        if not lo < rip < hi:
            raise KeaError("Reserved address %s is not in this scope's subnet." % r["ip"])
        if r["ip"] in seen_ip:
            raise KeaError("The address %s is reserved twice." % r["ip"])
        mac = norm_mac(r.get("mac", ""))
        if not mac and not r.get("extra", {}).get("client-id"):
            raise KeaError("Reservation %s needs a MAC address." % r["ip"])
        if mac in seen_mac and mac:
            raise KeaError("MAC address %s is reserved twice in this scope." % mac)
        seen_ip.add(r["ip"]); seen_mac.add(mac)
    return net, start, end, excl


def norm_mac(m):
    h = re.sub(r"[^0-9a-fA-F]", "", m or "")
    if len(h) != 12:
        return (m or "").strip().lower()
    return ":".join(h[i:i + 2] for i in range(0, 12, 2)).lower()


def scope_to_subnet(sc, existing=None):
    net, start, end, excl = validate_scope(sc)
    sn = copy.deepcopy(existing) if existing else {}
    sn["id"] = sc["id"]
    sn["subnet"] = str(net)
    active = bool(sc.get("active", True))
    rngs = subtract_ranges(start, end, [(ip2i(a), ip2i(b)) for a, b in excl])
    # keep pool-level settings of pools that still exist
    old_pools = {p.get("pool", "").replace(" ", ""): p for p in (existing or {}).get("pools", []) if isinstance(p, dict)}
    pools = []
    if active:
        for s, e in rngs:
            key = "%s-%s" % (i2ip(s), i2ip(e))
            p = copy.deepcopy(old_pools.get(key, {}))
            p["pool"] = "%s - %s" % (i2ip(s), i2ip(e))
            pools.append(p)
    sn["pools"] = pools
    if sc.get("lease") in (None, ""):
        sn.pop("valid-lifetime", None)
    else:
        sn["valid-lifetime"] = int(sc["lease"])
        for k in ("min-valid-lifetime", "max-valid-lifetime", "renew-timer", "rebind-timer"):
            sn.pop(k, None)
    sn["option-data"] = clean_options(sc.get("options", []))
    res = []
    for r in sc.get("reservations", []):
        e = dict(r.get("extra") or {})
        mac = norm_mac(r.get("mac", ""))
        if mac and "client-id" not in e:
            e["hw-address"] = mac
        e["ip-address"] = r["ip"].strip()
        if r.get("name"):
            e["hostname"] = r["name"].strip()
        if r.get("description"):
            e["user-context"] = {"description": r["description"]}
        res.append(e)
    sn["reservations"] = res
    uc = sn.get("user-context") or {}
    uc[UC_KEY] = {
        "name": sc.get("name", ""), "description": sc.get("description", ""),
        "start": i2ip(start), "end": i2ip(end), "exclusions": excl, "active": active,
    }
    sn["user-context"] = uc
    return sn


def clean_options(opts):
    out = []
    for o in opts:
        o = {k: v for k, v in o.items() if v is not None}
        if "code" in o and o["code"] != "":
            o["code"] = int(o["code"])
        o.setdefault("space", "dhcp4")
        if not o.get("name") and "code" not in o:
            continue
        out.append(o)
    return out


def all_subnets(d4):
    """Yield (container_list, subnet) for top-level and shared-network subnets."""
    for sn in d4.get("subnet4", []):
        yield d4["subnet4"], sn
    for shn in d4.get("shared-networks", []):
        for sn in shn.get("subnet4", []):
            yield shn["subnet4"], sn


def find_subnet(d4, sid):
    for lst, sn in all_subnets(d4):
        if sn.get("id") == sid:
            return lst, sn
    return None, None


# --------------------------------------------------------------------------
# Leases
# --------------------------------------------------------------------------
_lease_cmds_ok = None


def get_leases(subnet_id=None):
    global _lease_cmds_ok
    if kea_running() and _lease_cmds_ok is not False:
        args = {"subnets": [subnet_id]} if subnet_id is not None else None
        r = kea_cmd("lease4-get-all", args)
        if r.get("result") == 2 and "not supported" in r.get("text", "").lower():
            _lease_cmds_ok = False
        elif r.get("result") in (0, 3):
            _lease_cmds_ok = True
            out = []
            for l in r.get("arguments", {}).get("leases", []):
                out.append({
                    "ip": l["ip-address"], "mac": l.get("hw-address", ""),
                    "hostname": l.get("hostname", ""), "subnet_id": l.get("subnet-id"),
                    "expires": (l.get("cltt", 0) + l.get("valid-lft", 0)) if l.get("valid-lft", 0) != INFINITE else None,
                    "state": l.get("state", 0), "client_id": l.get("client-id", ""),
                })
            return out, "live"
        else:
            raise KeaError(r.get("text", "lease4-get-all failed"))
    return read_lease_file(subnet_id), "file"


def read_lease_file(subnet_id=None):
    import csv
    path = CFG["lease_file"]
    leases = {}
    files = [path + ".2", path + ".1", path]
    for fn in files:
        if not os.path.exists(fn):
            continue
        with open(fn, newline="") as f:
            for row in csv.DictReader(f):
                try:
                    leases[row["address"]] = row
                except KeyError:
                    continue
    now = time.time()
    out = []
    for ip, row in leases.items():
        try:
            vl = int(row.get("valid_lifetime", 0)); exp = int(row.get("expire", 0))
            sid = int(row.get("subnet_id", 0))
        except ValueError:
            continue
        if vl == 0 or (exp < now and vl != INFINITE):
            continue
        if subnet_id is not None and sid != subnet_id:
            continue
        out.append({"ip": ip, "mac": row.get("hwaddr", ""), "hostname": (row.get("hostname") or "").replace("&#x2c", ","),
                    "subnet_id": sid, "expires": None if vl == INFINITE else exp,
                    "state": int(row.get("state", 0) or 0), "client_id": row.get("client_id", "")})
    return out


# --------------------------------------------------------------------------
# Statistics, service, system
# --------------------------------------------------------------------------
def get_stats():
    if not kea_running():
        return {}
    r = kea_cmd("statistic-get-all")
    out = {}
    for k, v in (r.get("arguments") or {}).items():
        if isinstance(v, list) and v and isinstance(v[0], list):
            out[k] = v[0][0]
    return out


def sh(cmd, timeout=30):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


PAUSED = {"value": False}


def service_info():
    info = {"name": CFG["kea_service"], "state": "unknown", "since": None, "running": False,
            "paused": PAUSED["value"], "version": None, "uptime": None}
    try:
        rc, out = sh(["systemctl", "show", CFG["kea_service"], "-p", "ActiveState,ActiveEnterTimestamp,SubState"])
        for line in out.splitlines():
            k, _, v = line.partition("=")
            if k == "ActiveState": info["state"] = v
            if k == "ActiveEnterTimestamp": info["since"] = v or None
    except Exception:
        pass
    try:
        r = kea_cmd("version-get", timeout=3)
        info["running"] = True
        info["version"] = r.get("text")
        st = kea_cmd("status-get", timeout=3)
        if st.get("result") == 0:
            info["uptime"] = st["arguments"].get("uptime")
    except Exception:
        info["running"] = False
        if info["state"] == "active":
            info["state"] = "active (no control socket)"
    return info


def system_interfaces():
    out = []
    try:
        rc, txt = sh(["ip", "-j", "addr"])
        for it in json.loads(txt):
            addrs = [a["local"] + "/" + str(a["prefixlen"]) for a in it.get("addr_info", []) if a.get("family") == "inet"]
            out.append({"name": it["ifname"], "addresses": addrs, "mac": it.get("address", ""),
                        "up": "UP" in it.get("flags", [])})
    except Exception:
        pass
    return out


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
def overview():
    cfg, live = get_config()
    d4 = cfg["Dhcp4"]
    scopes = []
    for _, sn in all_subnets(d4):
        try:
            scopes.append(subnet_to_scope(sn))
        except Exception as e:
            scopes.append({"id": sn.get("id"), "subnet": sn.get("subnet"), "error": str(e)})
    scopes.sort(key=lambda s: ipaddress.ip_network(s["subnet"], strict=False) if s.get("subnet") else ipaddress.ip_network("0.0.0.0/32"))
    return {
        "hostname": socket.gethostname(),
        "fqdn": socket.getfqdn(),
        "app_version": APP_VERSION,
        "live": live,
        "service": service_info(),
        "server": {
            "interfaces": d4.get("interfaces-config", {}).get("interfaces", []),
            "lease": d4.get("valid-lifetime", 7200),
            "authoritative": d4.get("authoritative", False),
            "options": d4.get("option-data", []),
            "ddns": dns.ddns_from_dhcp(d4),
        },
        "failover": failover_status(),
        "scopes": scopes,
    }


def mutate(fn, tag):
    with LOCK:
        cfg, _ = get_config()
        res = fn(cfg["Dhcp4"])
        apply_config(cfg, tag)
    push_async()
    return res


def api_create_scope(body):
    def fn(d4):
        ids = [sn.get("id", 0) for _, sn in all_subnets(d4)]
        body["id"] = max(ids + [0]) + 1
        new_net = ipaddress.ip_network("%s/%s" % (body["start"], body["mask"]), strict=False)
        for _, sn in all_subnets(d4):
            if ipaddress.ip_network(sn["subnet"], strict=False).overlaps(new_net):
                raise KeaError("The scope overlaps the existing scope %s." % sn["subnet"])
        d4.setdefault("subnet4", []).append(scope_to_subnet(body))
        return {"id": body["id"]}
    return mutate(fn, "newscope")


def api_update_scope(sid, body):
    def fn(d4):
        lst, sn = find_subnet(d4, sid)
        if sn is None:
            raise KeaError("Scope not found")
        body["id"] = sid
        lst[lst.index(sn)] = scope_to_subnet(body, sn)
        return {"id": sid}
    return mutate(fn, "scope%d" % sid)


def api_delete_scope(sid):
    def fn(d4):
        lst, sn = find_subnet(d4, sid)
        if sn is None:
            raise KeaError("Scope not found")
        lst.remove(sn)
        return {}
    return mutate(fn, "delscope%d" % sid)


def api_update_server(body):
    def fn(d4):
        if "interfaces" in body:
            d4.setdefault("interfaces-config", {})["interfaces"] = body["interfaces"]
        if "lease" in body and body["lease"] not in (None, ""):
            d4["valid-lifetime"] = int(body["lease"])
            for k in ("min-valid-lifetime", "max-valid-lifetime", "renew-timer", "rebind-timer"):
                d4.pop(k, None)
            d4["calculate-tee-times"] = True
        if "authoritative" in body:
            d4["authoritative"] = bool(body["authoritative"])
        if "options" in body:
            d4["option-data"] = clean_options(body["options"])
        if "ddns" in body:
            dns.ddns_to_dhcp(d4, body["ddns"])
        return {}
    if body.get("ddns", {}).get("enabled"):
        dns.d2_enable(True)      # DDNS daemon must be up before Kea sends to it
    return mutate(fn, "server")


def api_leases(sid):
    leases, source = get_leases(sid)
    cfg, _ = get_config()
    _, sn = find_subnet(cfg["Dhcp4"], sid)
    resv = {r.get("ip-address"): r for r in (sn or {}).get("reservations", [])}
    out = []
    seen = set()
    for l in leases:
        r = resv.get(l["ip"])
        l["type"] = "Reservation" if r else "DHCP"
        if r:
            l["description"] = (r.get("user-context") or {}).get("description", "")
            if not l["hostname"]:
                l["hostname"] = r.get("hostname", "")
        seen.add(l["ip"])
        out.append(l)
    for ip, r in resv.items():
        if ip not in seen:
            out.append({"ip": ip, "mac": r.get("hw-address", ""), "hostname": r.get("hostname", ""),
                        "expires": "inactive", "type": "Reservation (inactive)", "subnet_id": sid,
                        "description": (r.get("user-context") or {}).get("description", "")})
    out.sort(key=lambda x: ip2i(x["ip"]))
    return {"leases": out, "source": source}


def api_delete_lease(ip):
    if not kea_running():
        raise KeaError("The DHCP service must be running to delete leases.")
    r = kea_cmd("lease4-del", {"ip-address": ip})
    if r.get("result") not in (0, 3):
        raise KeaError(r.get("text", "Delete failed"))
    f = fo()
    if f.get("enabled"):
        try:
            Peer(f["peer_url"]).call("POST", "/api/failover/lease-del", {"ip": ip}, key=f["secret"], timeout=8)
        except KeaError:
            pass
    return {}


def api_service(action):
    svc = CFG["kea_service"]
    if action in ("start", "stop", "restart"):
        rc, out = sh(["systemctl", action, svc], timeout=60)
        PAUSED["value"] = False
        if rc != 0:
            raise KeaError(out.strip() or "systemctl %s failed" % action)
        time.sleep(1)
    elif action == "pause":
        kea_ok("dhcp-disable", {"origin": "user"})
        PAUSED["value"] = True
    elif action == "resume":
        kea_ok("dhcp-enable", {"origin": "user"})
        PAUSED["value"] = False
    elif action == "reload":
        kea_ok("config-reload")
    else:
        raise KeaError("Unknown action")
    return service_info()


def api_log(lines=300):
    rc, out = sh(["journalctl", "-u", CFG["kea_service"], "-n", str(int(lines)), "--no-pager", "-o", "short-iso"])
    return {"log": out}


def api_import_preview(body):
    try:
        data = win_import.parse_dhcp_export(body.get("xml", ""))
    except win_import.ImportError_ as e:
        raise KeaError(str(e))
    cfg, _ = get_config()
    existing = [(ipaddress.ip_network(sn["subnet"], strict=False), sn) for _, sn in all_subnets(cfg["Dhcp4"])]
    for sc in data["scopes"]:
        net = ipaddress.ip_network(sc["subnet"])
        clash = [str(n) for n, _ in existing if n.overlaps(net)]
        sc["conflict"] = ("Overlaps the existing scope %s" % clash[0]) if clash else ""
        try:
            validate_scope(dict(sc["scope"], id=0))
            sc["error"] = ""
        except KeaError as e:
            sc["error"] = str(e)
    return data


def api_import_apply(body):
    try:
        data = win_import.parse_dhcp_export(body.get("xml", ""))
    except win_import.ImportError_ as e:
        raise KeaError(str(e))
    wanted = set(body.get("scopes", []))
    picked = [s for s in data["scopes"] if s["key"] in wanted]
    created = {}

    def fn(d4):
        ids = [sn.get("id", 0) for _, sn in all_subnets(d4)]
        nid = max(ids + [0])
        for sc in picked:
            net = ipaddress.ip_network(sc["subnet"])
            for _, sn in all_subnets(d4):
                if ipaddress.ip_network(sn["subnet"], strict=False).overlaps(net):
                    raise KeaError("Scope %s overlaps the existing scope %s. Untick it or delete the existing scope first." % (sc["subnet"], sn["subnet"]))
            nid += 1
            model = dict(sc["scope"], id=nid)
            d4.setdefault("subnet4", []).append(scope_to_subnet(model))
            created[sc["key"]] = nid
        if body.get("server_options"):
            have = {o.get("code") for o in d4.get("option-data", [])}
            opts = list(d4.get("option-data", []))
            for o in data["server_options"]:
                if o["code"] in have:
                    opts = [x for x in opts if x.get("code") != o["code"]]
                opts.append(o)
            d4["option-data"] = clean_options(opts)
        return {}

    if not picked and not body.get("server_options"):
        raise KeaError("Nothing selected to import.")
    mutate(fn, "import")
    report = {"scopes": len(picked), "reservations": sum(len(s["scope"]["reservations"]) for s in picked),
              "leases": 0, "lease_errors": 0}
    if body.get("leases") and picked:
        if not kea_running():
            report["lease_note"] = "The DHCP service is not running, so leases were not imported."
        else:
            for sc in picked:
                lifetime = sc["scope"].get("lease") or 691200
                for l in sc["leases"]:
                    args = {"ip-address": l["ip"], "hw-address": l["mac"], "subnet-id": created[sc["key"]]}
                    if l.get("hostname"):
                        args["hostname"] = l["hostname"]
                    if l.get("expires"):
                        vl = max(60, min(int(lifetime), int(l["expires"] - time.time())))
                        args["valid-lft"] = vl
                        args["expire"] = int(l["expires"])
                    r = kea_cmd("lease4-add", args)
                    if r.get("result") == 0:
                        report["leases"] += 1
                    else:
                        report["lease_errors"] += 1
                        report.setdefault("lease_note", r.get("text", ""))
    return report


def api_backups():
    d = CFG["backup_dir"]
    if not os.path.isdir(d):
        return {"backups": []}
    files = sorted((f for f in os.listdir(d) if f.startswith("kea-dhcp4-")), reverse=True)
    return {"backups": [{"name": f, "size": os.path.getsize(os.path.join(d, f)),
                         "time": os.path.getmtime(os.path.join(d, f))} for f in files]}


def api_restore(body):
    if "backup" in body:
        name = os.path.basename(body["backup"])
        path = os.path.join(CFG["backup_dir"], name)
        with open(path) as f:
            cfg = json.loads(strip_json_comments(f.read()))
    else:
        cfg = body["config"]
        if isinstance(cfg, str):
            cfg = json.loads(strip_json_comments(cfg))
    if "Dhcp4" not in cfg:
        raise KeaError("This file is not a Kea DHCPv4 configuration (no \"Dhcp4\" section).")
    if fo().get("enabled"):
        apply_ha(cfg["Dhcp4"], fo())       # keep the failover relationship
    apply_config(cfg, "restore")
    push_async()
    return {}


def api_backup_now():
    backup_current_file("manual")
    return api_backups()


# --------------------------------------------------------------------------
# Failover (Kea High Availability hook) + configuration replication
# --------------------------------------------------------------------------
HA_PORT = 8001
REPL_KEYS = ["subnet4", "shared-networks", "option-data", "option-def", "client-classes", "reservations",
             "host-reservation-identifiers", "valid-lifetime", "min-valid-lifetime", "max-valid-lifetime",
             "renew-timer", "rebind-timer", "calculate-tee-times", "t1-percent", "t2-percent", "authoritative",
             "dhcp-ddns", "ddns-send-updates", "ddns-qualifying-suffix", "ddns-override-client-update",
             "ddns-override-no-update", "ddns-replace-client-name", "ddns-generated-prefix"]
SYNC = {"last": None, "error": "", "pending": False}
PUSH_LOCK = threading.Lock()
HA_STATES = {
    "load-balancing": "Normal - load balancing", "hot-standby": "Normal - hot standby",
    "partner-down": "Partner down - this server serves all clients", "waiting": "Waiting for partner",
    "syncing": "Synchronizing leases", "ready": "Ready", "communication-recovery": "Communication interrupted",
    "terminated": "Terminated (clocks differ too much)", "backup": "Backup", "in-maintenance": "In maintenance",
    "partner-in-maintenance": "Partner in maintenance", "passive-backup": "Passive backup",
}


def fo():
    return CFG.get("failover") or {}


def save_settings(updates):
    data = {}
    if os.path.exists(CONF_PATH):
        with open(CONF_PATH) as f:
            data = json.load(f)
    for k, v in updates.items():
        if v is None:
            data.pop(k, None)
            CFG.pop(k, None)
        else:
            data[k] = v
            CFG[k] = v
    tmp = CONF_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=4)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONF_PATH)


def hooks_dir(d4=None):
    for h in (d4 or {}).get("hooks-libraries", []):
        lib = h.get("library", "")
        if "/" in lib and os.path.exists(os.path.join(os.path.dirname(lib), "libdhcp_ha.so")):
            return os.path.dirname(lib)
    for p in glob.glob("/usr/lib*/**/kea/hooks/libdhcp_ha.so", recursive=True):
        return os.path.dirname(p)
    return None


def ha_hook_params(f):
    mode = f["mode"]
    me_role = f["role"]
    peer_role = ("secondary" if me_role == "primary" else "primary") if mode == "load-balancing" \
        else ("standby" if me_role == "primary" else "primary")
    return {"high-availability": [{
        "this-server-name": f["this_name"],
        "mode": mode,
        "heartbeat-delay": 10000,
        "max-response-delay": int(f.get("takeover", 60)) * 1000,
        "max-ack-delay": 5000,
        "max-unacked-clients": 0,
        "sync-timeout": 60000,
        "multi-threading": {"enable-multi-threading": True, "http-dedicated-listener": True,
                            "http-listener-threads": 0, "http-client-threads": 0},
        "peers": [
            {"name": f["this_name"], "url": "http://%s:%d/" % (f["this_ip"], HA_PORT), "role": me_role, "auto-failover": True},
            {"name": f["peer_name"], "url": "http://%s:%d/" % (f["peer_ip"], HA_PORT), "role": peer_role, "auto-failover": True},
        ]}]}


def remove_ha(d4):
    d4["hooks-libraries"] = [h for h in d4.get("hooks-libraries", []) if "libdhcp_ha" not in h.get("library", "")]


def apply_ha(d4, f):
    hd = hooks_dir(d4)
    if not hd:
        raise KeaError("The Kea high-availability module (libdhcp_ha.so) is not installed on this server.")
    remove_ha(d4)
    libs = d4.setdefault("hooks-libraries", [])
    if not any("libdhcp_lease_cmds" in h.get("library", "") for h in libs):
        libs.insert(0, {"library": os.path.join(hd, "libdhcp_lease_cmds.so")})
    libs.append({"library": os.path.join(hd, "libdhcp_ha.so"), "parameters": ha_hook_params(f)})
    mt = d4.setdefault("multi-threading", {})
    mt["enable-multi-threading"] = True


class Peer:
    """Talks to the partner server's DHCP/DNS Manager."""
    def __init__(self, url):
        self.url = url.rstrip("/")
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE      # partners often use self-signed certificates
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), urllib.request.HTTPSHandler(context=ctx))

    def call(self, method, path, body=None, key=None, timeout=30):
        h = {"Content-Type": "application/json", "X-Requested-With": "kea-manager"}
        if key:
            h["X-Failover-Key"] = key
        data = json.dumps(body).encode() if body is not None else (b"{}" if method != "GET" else None)
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=h)
        try:
            with self.opener.open(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read() or b"{}").get("error", "")
            except ValueError:
                msg = ""
            raise KeaError("Partner server: %s" % (msg or "HTTP %d" % e.code))
        except (urllib.error.URLError, OSError) as e:
            raise KeaError("Cannot reach the partner server at %s (%s)." % (self.url, getattr(e, "reason", e)))

    def login(self, password):
        self.call("POST", "/api/login", {"password": password})


def peer_url_from(address, port):
    a = address.strip()
    if a.startswith("http://") or a.startswith("https://"):
        return a.rstrip("/")
    return "http://%s:%d" % (a, int(port or 80))


def local_ips():
    out = []
    for it in system_interfaces():
        for a in it["addresses"]:
            if not a.startswith("127."):
                out.append(a)
    return out


def best_local_ip(peer_ip):
    try:
        pip = ipaddress.IPv4Address(socket.gethostbyname(peer_ip))
        for a in local_ips():
            if pip in ipaddress.ip_interface(a).network:
                return a.split("/")[0]
    except (OSError, ValueError):
        pass
    ips = [a.split("/")[0] for a in local_ips()]
    return ips[0] if ips else dns.primary_ipv4()


def failover_info():
    d4 = get_config()[0]["Dhcp4"]
    f = fo()
    return {"hostname": socket.gethostname(), "fqdn": socket.getfqdn(), "ips": [a.split("/")[0] for a in local_ips()],
            "kea_running": kea_running(), "ha_available": bool(hooks_dir(d4)), "app_version": APP_VERSION,
            "scopes": len(list(all_subnets(d4))), "failover": bool(f.get("enabled")), "instance_id": instance_id(),
            "partner": f.get("peer_name") if f.get("enabled") else None}


def instance_id():
    if not CFG.get("instance_id"):
        save_settings({"instance_id": secrets.token_hex(8)})
    return CFG["instance_id"]


def ddns_zone_list():
    try:
        return [z["name"] for z in dns.load_model()["zones"] if z["kind"] == "primary" and z.get("dynamic", "none") != "none"]
    except Exception:
        return []


def repl_payload():
    cfg, _ = get_config()
    d4 = cfg["Dhcp4"]
    return {"config": {k: d4[k] for k in REPL_KEYS if k in d4}, "ddns_zones": ddns_zone_list()}


def apply_repl(payload):
    with LOCK:
        cfg, _ = get_config()
        d4 = cfg["Dhcp4"]
        conf = payload.get("config", {})
        for k in REPL_KEYS:
            if k in conf:
                d4[k] = conf[k]
            else:
                d4.pop(k, None)
        apply_config(cfg, "replicated")
    f = dict(fo())
    if f.get("peer_ddns_zones") != payload.get("ddns_zones", []):
        f["peer_ddns_zones"] = payload.get("ddns_zones", [])
        save_settings({"failover": f})
    try:
        if conf.get("dhcp-ddns", {}).get("enable-updates"):
            dns.d2_enable(True)
        else:
            dns.sync_d2(dns.load_model())
    except Exception:
        pass


def push_now():
    f = fo()
    if not f.get("enabled"):
        return
    try:
        Peer(f["peer_url"]).call("POST", "/api/failover/sync", repl_payload(), key=f["secret"], timeout=60)
        SYNC["last"] = time.time()
        SYNC["error"] = ""
    except KeaError as e:
        SYNC["error"] = str(e)
        raise


def _push_worker():
    if not PUSH_LOCK.acquire(blocking=False):
        return
    try:
        while SYNC["pending"]:
            SYNC["pending"] = False
            time.sleep(0.5)
            try:
                push_now()
            except KeaError:
                pass
    finally:
        PUSH_LOCK.release()
    if SYNC["pending"]:
        _push_worker()


def push_async():
    if not fo().get("enabled"):
        return
    SYNC["pending"] = True
    threading.Thread(target=_push_worker, daemon=True).start()


def ufw_allow(peer_ip, console_port):
    if not shutil.which("ufw"):
        return
    rc, out = sh(["ufw", "status"])
    if "Status: active" not in out:
        return
    for port in (HA_PORT, int(console_port)):
        sh(["ufw", "allow", "from", peer_ip, "to", "any", "port", str(port), "proto", "tcp"])


def write_tsig(alg, secret):
    path = CFG.get("tsig_key_file", "/etc/bind/dhcp-ddns.key")
    if not os.path.isdir(os.path.dirname(path)):
        return
    with open(path, "w") as fh:
        fh.write('key "%s" {\n\talgorithm %s;\n\tsecret "%s";\n};\n' % (CFG.get("tsig_key_name", "dhcp-ddns"), alg, secret))
    os.chmod(path, 0o640)
    try:
        shutil.chown(path, "root", "bind")
    except Exception:
        pass
    try:
        m = dns.load_model()
        dns.apply_bind_conf(m)
        dns.sync_d2(m)
    except Exception:
        pass


def failover_status():
    f = fo()
    if not f.get("enabled"):
        return {"enabled": False}
    st = {"enabled": True, "mode": f["mode"], "role": f["role"], "this_name": f["this_name"], "peer_name": f["peer_name"],
          "this_ip": f["this_ip"], "peer_ip": f["peer_ip"], "peer_url": f["peer_url"], "takeover": f.get("takeover", 60),
          "last_sync": SYNC["last"], "sync_error": SYNC["error"], "local_state": None, "partner_state": None,
          "in_touch": None}
    try:
        r = kea_cmd("status-get", timeout=3)
        ha = (r.get("arguments") or {}).get("high-availability") or []
        if ha:
            sv = ha[0].get("ha-servers", {})
            st["local_state"] = sv.get("local", {}).get("state")
            rem = sv.get("remote", {})
            st["partner_state"] = rem.get("last-state")
            st["in_touch"] = rem.get("in-touch")
            st["communication_interrupted"] = rem.get("communication-interrupted")
    except Exception:
        pass
    for k in ("local_state", "partner_state"):
        if st[k]:
            st[k + "_text"] = HA_STATES.get(st[k], st[k])
    return st


def api_failover_probe(b):
    p = Peer(peer_url_from(b["address"], b.get("port")))
    p.login(b.get("password", ""))
    info = p.call("GET", "/api/failover/info")
    if info.get("failover"):
        raise KeaError("%s is already in a failover relationship with %s. Delete that relationship first." % (info["hostname"], info.get("partner")))
    if info.get("instance_id") == instance_id():
        raise KeaError("That address is this server itself. Enter the address of the second server.")
    addr = b["address"].split("://")[-1].split(":")[0].split("/")[0]
    try:
        peer_ip = socket.gethostbyname(addr)
    except OSError:
        peer_ip = info["ips"][0] if info["ips"] else addr
    info["peer_ip"] = peer_ip
    info["my_ip"] = best_local_ip(peer_ip)
    info["my_ips"] = [a.split("/")[0] for a in local_ips()]
    info["ha_available_here"] = bool(hooks_dir(get_config()[0]["Dhcp4"]))
    return info


def api_failover_create(b):
    if fo().get("enabled"):
        raise KeaError("This server already has a failover relationship.")
    mode = b.get("mode", "load-balancing")
    if mode not in ("load-balancing", "hot-standby"):
        raise KeaError("Unknown failover mode.")
    my_ip, peer_ip = b["my_ip"].strip(), b["peer_ip"].strip()
    ipaddress.IPv4Address(my_ip); ipaddress.IPv4Address(peer_ip)
    takeover = max(10, min(3600, int(b.get("takeover", 60))))
    url = peer_url_from(b["address"], b.get("port"))
    p = Peer(url)
    p.login(b.get("password", ""))
    info = p.call("GET", "/api/failover/info")
    me = re.sub(r"[^A-Za-z0-9\-]", "-", socket.gethostname().split(".")[0]) or "server1"
    peer = re.sub(r"[^A-Za-z0-9\-]", "-", info["hostname"].split(".")[0]) or "server2"
    if peer == me:
        me, peer = me + "-1", peer + "-2"
    secret = secrets.token_urlsafe(32)
    scheme = "https" if CFG.get("tls_cert") else "http"
    mine = {"enabled": True, "mode": mode, "role": "primary", "this_name": me, "peer_name": peer,
            "this_ip": my_ip, "peer_ip": peer_ip, "takeover": takeover, "peer_url": url, "secret": secret}
    theirs = {"enabled": True, "mode": mode, "role": "secondary" if mode == "load-balancing" else "standby",
              "this_name": peer, "peer_name": me, "this_ip": peer_ip, "peer_ip": my_ip, "takeover": takeover,
              "peer_url": "%s://%s:%s" % (scheme, my_ip, CFG["port"]), "secret": secret}
    alg, tsec = dns.key_secret()
    body = {"settings": theirs, **repl_payload(), "tsig": {"algorithm": alg, "secret": tsec} if tsec else None}
    p.call("POST", "/api/failover/peer-setup", body, timeout=90)
    try:
        save_settings({"failover": mine})
        with LOCK:
            cfg, _ = get_config()
            apply_ha(cfg["Dhcp4"], mine)
            apply_config(cfg, "failover")
        ufw_allow(peer_ip, urllib.parse.urlparse(url).port or 8067)
    except Exception:
        save_settings({"failover": None})
        try:
            p.call("POST", "/api/failover/peer-remove", {"keep_scopes": True}, key=secret)
        except KeaError:
            pass
        raise
    SYNC["last"] = time.time(); SYNC["error"] = ""
    return failover_status()


def api_failover_peer_setup(b):
    if fo().get("enabled"):
        raise KeaError("This server already has a failover relationship.")
    f = b["settings"]
    with LOCK:
        cfg, _ = get_config()
        d4 = cfg["Dhcp4"]
        conf = b.get("config", {})
        for k in REPL_KEYS:
            if k in conf:
                d4[k] = conf[k]
            else:
                d4.pop(k, None)
        apply_ha(d4, f)
        apply_config(cfg, "failover-partner")
    f["peer_ddns_zones"] = b.get("ddns_zones", [])
    save_settings({"failover": f})
    if b.get("tsig"):
        write_tsig(b["tsig"]["algorithm"], b["tsig"]["secret"])
    try:
        if b.get("config", {}).get("dhcp-ddns", {}).get("enable-updates"):
            dns.d2_enable(True)
        else:
            dns.sync_d2(dns.load_model())
    except Exception:
        pass
    ufw_allow(f["peer_ip"], urllib.parse.urlparse(f["peer_url"]).port or 8067)
    SYNC["last"] = time.time(); SYNC["error"] = ""
    return {}


def _drop_failover(keep_scopes):
    with LOCK:
        cfg, _ = get_config()
        d4 = cfg["Dhcp4"]
        remove_ha(d4)
        if not keep_scopes:
            d4["subnet4"] = []
            d4.pop("shared-networks", None)
        apply_config(cfg, "failover-removed")
    save_settings({"failover": None})
    try:
        dns.sync_d2(dns.load_model())
    except Exception:
        pass


def api_failover_remove(b):
    f = fo()
    if not f.get("enabled"):
        raise KeaError("There is no failover relationship.")
    warn = ""
    try:
        Peer(f["peer_url"]).call("POST", "/api/failover/peer-remove", {"keep_scopes": False}, key=f["secret"])
    except KeaError as e:
        warn = ("The partner could not be reached (%s). Remove its scopes there yourself, or it will keep "
                "handing out the same addresses." % e)
    _drop_failover(keep_scopes=True)
    return {"warning": warn}


# --------------------------------------------------------------------------
# Several servers in one console (Windows "Add Server..." / "Connect to DNS Server...")
# --------------------------------------------------------------------------
def _khash(k):
    return hashlib.sha256(k.encode()).hexdigest()


def console_key_ok(k):
    if not k:
        return False
    h = _khash(k)
    for e in CFG.get("console_keys", []):
        if hmac.compare_digest(e.get("hash", ""), h):
            return True
    f = fo()
    return bool(f.get("enabled") and hmac.compare_digest(k, f.get("secret", "")))


def api_servers_link(b):
    """Called (logged in with the password) by another console that wants to manage this server."""
    key = secrets.token_urlsafe(32)
    keys = [e for e in CFG.get("console_keys", []) if e.get("by") != b.get("by")]
    keys.append({"hash": _khash(key), "by": b.get("by", "?"), "created": int(time.time())})
    save_settings({"console_keys": keys})
    return {"key": key, "hostname": socket.gethostname(), "fqdn": socket.getfqdn()}


def server_list():
    fq = socket.getfqdn()
    out = [{"id": "local", "name": fq if not fq.startswith("localhost") else socket.gethostname(), "url": None, "kind": "local"}]
    urls = set()
    for e in CFG.get("servers", []):
        out.append({"id": e["id"], "name": e["name"], "url": e["url"], "kind": "added"})
        urls.add(e["url"])
    f = fo()
    if f.get("enabled") and f.get("peer_url") not in urls:
        out.append({"id": "partner", "name": f.get("peer_name", "partner"), "url": f["peer_url"], "kind": "partner"})
    return out


def server_entry(sid):
    if sid == "partner":
        f = fo()
        if f.get("enabled"):
            return {"url": f["peer_url"], "key": f["secret"]}
    for e in CFG.get("servers", []):
        if e["id"] == sid:
            return e
    raise KeaError("Unknown server.")


def api_servers_add(b):
    url = peer_url_from(b["address"], b.get("port"))
    p = Peer(url)
    p.login(b.get("password", ""))
    info = p.call("GET", "/api/failover/info")
    if info.get("instance_id") == instance_id():
        raise KeaError("That is this server itself.")
    r = p.call("POST", "/api/servers/link", {"by": socket.gethostname() + "/" + instance_id()})
    servers = [e for e in CFG.get("servers", []) if e["url"] != url]
    sid = "s" + secrets.token_hex(4)
    nm = r.get("fqdn") or ""
    servers.append({"id": sid, "name": nm if nm and not nm.startswith("localhost") else r["hostname"], "url": url, "key": r["key"]})
    save_settings({"servers": servers})
    return {"servers": server_list(), "id": sid}


def api_servers_remove(sid):
    servers = [e for e in CFG.get("servers", []) if e["id"] != sid]
    if len(servers) == len(CFG.get("servers", [])):
        raise KeaError("That server cannot be removed from the console.")
    save_settings({"servers": servers})
    return {"servers": server_list()}


def proxy_remote(handler, method, sid, rest, query):
    e = server_entry(sid)
    url = e["url"].rstrip("/") + "/api/" + rest + (("?" + query) if query else "")
    n = int(handler.headers.get("Content-Length") or 0)
    data = handler.rfile.read(n) if n else (b"{}" if method != "GET" else None)
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Content-Type": "application/json", "X-Requested-With": "kea-manager", "X-Console-Key": e["key"]})
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
    try:
        r = urllib.request.urlopen(req, timeout=90, context=ctx)
        code, body, hdrs = r.status, r.read(), r.headers
    except urllib.error.HTTPError as err:
        code, body, hdrs = err.code, err.read(), err.headers
        if code == 401:
            body = json.dumps({"error": "The server %s no longer accepts this console. Remove it and add it again." % e.get("name", "")}).encode()
            code = 502
    except (urllib.error.URLError, OSError) as err:
        code, body, hdrs = 502, json.dumps({"error": "Cannot connect to %s (%s)." % (e["url"], getattr(err, "reason", err))}).encode(), {}
    handler.send_response(code)
    handler.send_header("Content-Type", hdrs.get("Content-Type", "application/json") if hdrs else "application/json")
    if hdrs and hdrs.get("Content-Disposition"):
        handler.send_header("Content-Disposition", hdrs.get("Content-Disposition"))
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def key_ok(handler):
    f = fo()
    k = handler.headers.get("X-Failover-Key", "")
    return bool(f.get("enabled") and k and hmac.compare_digest(k, f.get("secret", "")))


# --------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------
class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "KeaManager/" + APP_VERSION

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def send_json(self, obj, code=200, headers=None):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def authed(self):
        if console_key_ok(self.headers.get("X-Console-Key", "")):
            return True
        c = self.headers.get("Cookie", "")
        m = re.search(r"kmsess=([A-Za-z0-9_\-]+)", c)
        if not m:
            return False
        exp = SESSIONS.get(m.group(1))
        if not exp or exp < time.time():
            SESSIONS.pop(m.group(1), None)
            return False
        return True

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20 * 1024 * 1024:
            raise KeaError("Request too large")
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw.decode() or "{}")

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def do_DELETE(self):
        self.route("DELETE")

    def route(self, method):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        qs = urllib.parse.parse_qs(url.query)
        try:
            if not path.startswith("/api/"):
                return self.static(path)
            if method != "GET":
                # CSRF guard: require our custom header on state-changing calls
                if self.headers.get("X-Requested-With") != "kea-manager":
                    return self.send_json({"error": "Bad request"}, 400)
            if path == "/api/login" and method == "POST":
                return self.login()
            if path == "/api/session":
                return self.send_json({"authenticated": self.authed()})
            if path in ("/api/failover/sync", "/api/failover/lease-del", "/api/failover/peer-remove") and method == "POST":
                if not key_ok(self):
                    return self.send_json({"error": "Failover key rejected - the relationship may have been deleted on this server."}, 403)
                b = self.body()
                if path == "/api/failover/sync":
                    apply_repl(b)
                    SYNC["last"] = time.time(); SYNC["error"] = ""
                elif path == "/api/failover/lease-del":
                    try:
                        kea_cmd("lease4-del", {"ip-address": b["ip"]})
                    except KeaError:
                        pass
                else:
                    _drop_failover(keep_scopes=bool(b.get("keep_scopes")))
                return self.send_json({})
            if not self.authed():
                return self.send_json({"error": "Not logged in"}, 401)
            if path == "/api/logout":
                c = re.search(r"kmsess=([A-Za-z0-9_\-]+)", self.headers.get("Cookie", ""))
                if c: SESSIONS.pop(c.group(1), None)
                return self.send_json({}, headers={"Set-Cookie": "kmsess=; Path=/; Max-Age=0"})
            m = re.fullmatch(r"/api/scopes/(\d+)(/leases)?", path)
            if path == "/api/overview" and method == "GET":
                return self.send_json(overview())
            if path == "/api/stats" and method == "GET":
                return self.send_json({"stats": get_stats(), "service": service_info()})
            if path == "/api/interfaces":
                return self.send_json({"interfaces": system_interfaces()})
            if path == "/api/scopes" and method == "POST":
                return self.send_json(api_create_scope(self.body()))
            if m and not m.group(2) and method == "PUT":
                return self.send_json(api_update_scope(int(m.group(1)), self.body()))
            if m and not m.group(2) and method == "DELETE":
                return self.send_json(api_delete_scope(int(m.group(1))))
            if m and m.group(2) and method == "GET":
                return self.send_json(api_leases(int(m.group(1))))
            lm = re.fullmatch(r"/api/leases/([0-9.]+)", path)
            if lm and method == "DELETE":
                return self.send_json(api_delete_lease(lm.group(1)))
            rm = re.fullmatch(r"/api/remote/([A-Za-z0-9]+)/(.+)", path)
            if rm:
                if self.headers.get("X-Console-Key"):
                    return self.send_json({"error": "Relaying through more than one server is not allowed."}, 400)
                return proxy_remote(self, method, rm.group(1), rm.group(2), url.query)
            if path == "/api/servers" and method == "GET":
                return self.send_json({"servers": server_list()})
            if path == "/api/servers" and method == "POST":
                return self.send_json(api_servers_add(self.body()))
            if path == "/api/servers/link" and method == "POST":
                return self.send_json(api_servers_link(self.body()))
            dm = re.fullmatch(r"/api/servers/([A-Za-z0-9]+)", path)
            if dm and method == "DELETE":
                return self.send_json(api_servers_remove(dm.group(1)))
            if path == "/api/failover/info":
                return self.send_json(failover_info())
            if path == "/api/failover/status":
                return self.send_json(failover_status())
            if path == "/api/failover/probe" and method == "POST":
                return self.send_json(api_failover_probe(self.body()))
            if path == "/api/failover/create" and method == "POST":
                return self.send_json(api_failover_create(self.body()))
            if path == "/api/failover/peer-setup" and method == "POST":
                return self.send_json(api_failover_peer_setup(self.body()))
            if path == "/api/failover/remove" and method == "POST":
                return self.send_json(api_failover_remove(self.body()))
            if path == "/api/failover/replicate" and method == "POST":
                push_now()
                return self.send_json(failover_status())
            if path == "/api/server" and method == "PUT":
                return self.send_json(api_update_server(self.body()))
            sm = re.fullmatch(r"/api/service/(\w+)", path)
            if sm and method == "POST":
                return self.send_json(api_service(sm.group(1)))
            if path == "/api/log":
                return self.send_json(api_log(int(qs.get("lines", ["300"])[0])))
            if path == "/api/backups" and method == "GET":
                return self.send_json(api_backups())
            if path == "/api/backups" and method == "POST":
                return self.send_json(api_backup_now())
            if path == "/api/import/preview" and method == "POST":
                return self.send_json(api_import_preview(self.body()))
            if path == "/api/import/apply" and method == "POST":
                return self.send_json(api_import_apply(self.body()))
            if path == "/api/restore" and method == "POST":
                return self.send_json(api_restore(self.body()))
            if path == "/api/status/local" and method == "GET":
                try:
                    zones = dns.api_overview().get("zones", [])
                except Exception:
                    zones = []
                fq = socket.getfqdn()
                return self.send_json(sysstatus.local_status(socket.gethostname(), socket.gethostname() if fq.startswith("localhost") else fq,
                                                             APP_VERSION, service_info(), failover_status(), zones))
            if path.startswith("/api/updates/"):
                sub = path[len("/api/updates/"):]
                q = lambda k: (qs.get(k) or [""])[0]
                try:
                    if sub == "hosts" and method == "GET":
                        return self.send_json({"members": updates.member_hosts()})
                    if sub == "servers" and method == "GET":
                        return self.send_json(updates.load_list(server_list()))
                    if sub == "servers" and method == "POST":
                        return self.send_json(updates.save_list(self.body().get("servers", []), {x["id"] for x in server_list()}))
                    if sub == "test" and method == "POST":
                        return self.send_json(updates.test_ssh(self.body().get("host", "")))
                    if sub == "info" and method == "GET":
                        return self.send_json(updates.info(q("target") or "local", q("fresh") == "1"))
                    if sub == "job" and method == "GET":
                        updates.check_target(q("target") or "local")
                        return self.send_json({"job": updates.job(q("target") or "local")})
                    if sub == "run" and method == "POST":
                        b = self.body()
                        t, a = b.get("target", "local"), b.get("action", "")
                        return self.send_json(updates.reboot(t) if a == "reboot" else updates.start(t, a))
                except (updates.UpdError, ad.AdError) as e:
                    return self.send_json({"error": str(e)}, 400)
                except subprocess.TimeoutExpired:
                    return self.send_json({"error": "The server took too long to answer."}, 504)
                return self.send_json({"error": "Not found"}, 404)
            if path == "/api/status/members" and method == "GET":
                return self.send_json(sysstatus.member_status())
            if path.startswith("/api/ad/"):
                return self.ad_route(method, path[len("/api/ad/"):], qs)
            if path.startswith("/api/dns/"):
                return self.dns_route(method, path[len("/api/dns/"):], qs)
            if path == "/api/config/download":
                cfg, _ = get_config()
                data = json.dumps(clean_for_set(cfg), indent=4).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Disposition", 'attachment; filename="kea-dhcp4-%s-%s.json"'
                                 % (socket.gethostname(), datetime.now().strftime("%Y%m%d-%H%M")))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            return self.send_json({"error": "Not found"}, 404)
        except (KeaError, dns.DnsError, ad.AdError) as e:
            return self.send_json({"error": str(e)}, 400)
        except ValueError as e:
            return self.send_json({"error": str(e)}, 400)
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self.send_json({"error": "%s: %s" % (type(e).__name__, e)}, 500)

    def ad_route(self, method, p, qs):
        q = lambda k: (qs.get(k) or [""])[0]
        if p == "overview" and method == "GET":
            fq = socket.getfqdn()
            return self.send_json(ad.api_overview(APP_VERSION, socket.gethostname(),
                                                  socket.gethostname() if fq.startswith("localhost") else fq))
        if not ad.is_dc():
            raise ad.AdError("This server is not a Samba Active Directory domain controller.")
        if p == "tree" and method == "GET":
            return self.send_json(ad.api_tree())
        if p == "list" and method == "GET":
            return self.send_json(ad.api_list(q("dn")))
        if p == "object" and method == "GET":
            return self.send_json(ad.api_object(q("dn")))
        if p == "search" and method == "GET":
            return self.send_json(ad.api_search(q("q"), q("kind")))
        if p == "op" and method == "POST":
            return self.send_json(ad.api_op(self.body()))
        return self.send_json({"error": "Not found"}, 404)

    def dns_route(self, method, p, qs):
        zm = re.fullmatch(r"zones/([A-Za-z0-9_.\-]+)(/records)?", p)
        if p == "overview" and method == "GET":
            return self.send_json(dns.api_overview())
        if p == "zones" and method == "POST":
            return self.send_json(dns.api_create_zone(self.body()))
        if zm and not zm.group(2):
            if method == "GET":
                return self.send_json(dns.api_zone(zm.group(1)))
            if method == "PUT":
                return self.send_json(dns.api_update_zone(zm.group(1), self.body()))
            if method == "DELETE":
                return self.send_json(dns.api_delete_zone(zm.group(1)))
        if zm and zm.group(2) and method == "POST":
            return self.send_json(dns.api_records(zm.group(1), self.body()))
        if p == "server" and method == "PUT":
            return self.send_json(dns.api_server_update(self.body()))
        sm = re.fullmatch(r"service/([\w:.\-]+)", p)
        if sm and method == "POST":
            return self.send_json(dns.api_service(sm.group(1)))
        if p == "log":
            return self.send_json(dns.api_log(int(qs.get("lines", ["300"])[0]), qs.get("src", ["dns"])[0]))
        if p == "test" and method == "POST":
            return self.send_json(dns.api_test(self.body()))
        if p == "stats":
            return self.send_json(dns.api_stats())
        if p == "import/preview" and method == "POST":
            return self.send_json(dns.api_import_preview(self.body()))
        if p == "import/apply" and method == "POST":
            return self.send_json(dns.api_import_apply(self.body()))
        return self.send_json({"error": "Not found"}, 404)

    def login(self):
        ip = self.client_address[0]
        f = LOGIN_FAILS.get(ip, [0, time.time()])
        if time.time() - f[1] > 300:
            f = [0, time.time()]
        if f[0] >= 8:
            return self.send_json({"error": "Too many failed attempts. Wait 5 minutes."}, 429)
        b = self.body()
        if CFG["password_hash"] and check_password(b.get("password", ""), CFG["password_hash"]):
            LOGIN_FAILS.pop(ip, None)
            tok = secrets.token_urlsafe(32)
            SESSIONS[tok] = time.time() + 3600 * float(CFG["session_hours"])
            secure = "; Secure" if CFG.get("tls_cert") else ""
            return self.send_json({"ok": True}, headers={
                "Set-Cookie": "kmsess=%s; Path=/; HttpOnly; SameSite=Strict%s" % (tok, secure)})
        f[0] += 1
        LOGIN_FAILS[ip] = f
        time.sleep(1)
        return self.send_json({"error": "Wrong password."}, 401)

    def static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        full = os.path.normpath(os.path.join(STATIC_DIR, path.lstrip("/")))
        if not full.startswith(STATIC_DIR) or not os.path.isfile(full):
            self.send_response(404); self.end_headers(); return
        ctype = {".html": "text/html; charset=utf-8", ".js": "application/javascript", ".css": "text/css",
                 ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}.get(os.path.splitext(full)[1], "application/octet-stream")
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    load_settings()
    if len(sys.argv) > 1 and sys.argv[1] == "set-password":
        import getpass
        pw = sys.argv[2] if len(sys.argv) > 2 else getpass.getpass("New console password: ")
        if len(pw) < 6:
            print("Password must be at least 6 characters."); sys.exit(1)
        data = {}
        if os.path.exists(CONF_PATH):
            with open(CONF_PATH) as f:
                data = json.load(f)
        data["password_hash"] = hash_password(pw)
        os.makedirs(os.path.dirname(CONF_PATH), exist_ok=True)
        with open(CONF_PATH, "w") as f:
            json.dump(data, f, indent=4)
        os.chmod(CONF_PATH, 0o600)
        print("Password saved to %s" % CONF_PATH)
        return
    if len(sys.argv) > 2 and sys.argv[1] == "set-port":
        new = int(sys.argv[2])
        if not 1 <= new <= 65535:
            print("Invalid port."); sys.exit(1)
        data = {}
        if os.path.exists(CONF_PATH):
            with open(CONF_PATH) as f:
                data = json.load(f)
        old = int(data.get("port", DEFAULTS["port"]))
        if new != old:
            t = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            t.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                t.bind((data.get("listen", "0.0.0.0"), new))
            except OSError:
                rc, who = sh(["ss", "-ltnpH", "sport = :%d" % new])
                print("Port %d is already used by another program:\n%s" % (new, who.strip()))
                sys.exit(1)
            finally:
                t.close()

        def fix(u):
            # partners/added servers are assumed to move to the same port together
            pu = urllib.parse.urlparse(u)
            if pu.port == old or (pu.port is None and old == 80):
                return "%s://%s:%d" % (pu.scheme, pu.hostname, new)
            return u
        data["port"] = new
        if data.get("failover", {}).get("peer_url"):
            data["failover"]["peer_url"] = fix(data["failover"]["peer_url"])
        for e in data.get("servers", []):
            e["url"] = fix(e["url"])
        tmp = CONF_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=4)
        os.chmod(tmp, 0o600)
        os.replace(tmp, CONF_PATH)
        if shutil.which("ufw"):
            rc, out = sh(["ufw", "status"])
            if "Status: active" in out:
                sh(["ufw", "allow", "%d/tcp" % new])
        print("Console port set to %d (was %d)." % (new, old))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "apply-dns":
        m = dns.load_model()
        dns.save_model(m)
        if dns.ad_zones() and dns.ensure_ad_xfr():
            print("Samba: allowed this server to read the AD zones (smb.conf updated; restart named).")
        dns.apply_bind_conf(m)
        dns.sync_d2(m, restart=False)
        print("DNS configuration written.")
        return
    if not CFG["password_hash"]:
        print("No password set. Run: kea-manager set-password", file=sys.stderr)
        sys.exit(1)
    srv = Server((CFG["listen"], int(CFG["port"])), Handler)
    scheme = "http"
    if CFG.get("tls_cert") and CFG.get("tls_key"):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CFG["tls_cert"], CFG["tls_key"])
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        scheme = "https"
    print("Kea DHCP Manager %s listening on %s://%s:%s" % (APP_VERSION, scheme, CFG["listen"], CFG["port"]), file=sys.stderr)
    srv.serve_forever()


if __name__ == "__main__":
    main()
