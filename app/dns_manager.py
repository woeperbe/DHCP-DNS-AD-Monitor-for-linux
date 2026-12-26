"""
DNS part of the manager: drives BIND 9 (named) the way Windows "DNS Manager"
does - forward/reverse zones, records, SOA, name servers, zone transfers,
forwarders, conditional forwarders, cache, service control - and keeps the
Kea DHCP-DDNS daemon in sync so DHCP clients are registered in DNS.
"""
import copy
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime

CFG = {}            # filled by kea_manager (shared settings dict)
LOCK = threading.RLock()

DNS_DEFAULTS = {
    "dns_model": "/etc/kea-manager/dns.json",
    "bind_conf_dir": "/etc/bind",
    "bind_zone_conf": "/etc/bind/named.conf.kea-manager",
    "bind_options_conf": "/etc/bind/named.conf.options",
    "bind_zone_dir": "/var/lib/bind",
    "bind_service": "named",
    "bind_user": "bind",
    "tsig_key_file": "/etc/bind/dhcp-ddns.key",
    "tsig_key_name": "dhcp-ddns",
    "d2_config": "/etc/kea/kea-dhcp-ddns.conf",
    "d2_service": "kea-dhcp-ddns-server",
    "d2_binary": "/usr/sbin/kea-dhcp-ddns",
}

SAMBA_DLZ_CONF = "/var/lib/samba/bind-dns/named.conf"
SAMBA_KEYTAB = "/var/lib/samba/bind-dns/dns.keytab"


def ad_zones():
    """Zones served by a Samba AD DC through BIND's DLZ module (the AD realm and _msdcs)."""
    if not os.path.exists(SAMBA_DLZ_CONF):
        return set()
    try:
        with open("/etc/samba/smb.conf") as f:
            m = re.search(r"^\s*realm\s*=\s*(\S+)", f.read(), re.M | re.I)
        if m:
            r = m.group(1).lower().rstrip(".")
            return {r, "_msdcs." + r}
    except OSError:
        pass
    return set()


# --------------------------------------------------------------------------
# Active Directory-integrated zones (Samba AD DC through BIND DLZ)
# --------------------------------------------------------------------------
AD_TYPES = {"A", "AAAA", "CNAME", "MX", "NS", "PTR", "TXT", "SRV"}


def samba_tool():
    return shutil.which("samba-tool") or "/usr/bin/samba-tool"


def ensure_ad_xfr():
    """Let only this server read AD zones by zone transfer (Samba denies all by default).
    Returns True if smb.conf was changed (named must then be restarted)."""
    path = "/etc/samba/smb.conf"
    try:
        txt = open(path).read()
    except OSError:
        return False
    if re.search(r"^\s*dns zone transfer clients allow\s*=", txt, re.M | re.I):
        return False
    new = re.sub(r"(^\[global\][^\n]*\n)", "\\1\tdns zone transfer clients allow = 127.0.0.1, ::1\n", txt, count=1, flags=re.M | re.I)
    if new == txt:
        return False
    shutil.copy2(path, path + ".before-kea-manager")
    with open(path, "w") as f:
        f.write(new)
    return True


def ad_read(zone, _retry=True):
    rc, out = run(["dig", "@127.0.0.1", zone, "AXFR", "+noall", "+answer", "+time=5", "+tries=1"], timeout=30)
    if "Transfer failed" in out or rc != 0 or not out.strip():
        if _retry and ensure_ad_xfr():
            run(["systemctl", "restart", CFG["bind_service"]], timeout=60)
            time.sleep(3)
            return ad_read(zone, False)
        raise DnsError("Cannot read the Active Directory zone %s. Check that /etc/samba/smb.conf contains "
                       "'dns zone transfer clients allow = 127.0.0.1' and restart named." % zone)
    origin = zone + "."
    recs, seen_soa = [], False
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 5 or parts[2] != "IN":
            continue
        name, ttl, _, typ, data = parts
        if typ == "SOA":
            if seen_soa:
                continue
            seen_soa = True
        if name == origin:
            rel = "@"
        elif name.endswith("." + origin):
            rel = name[:-len(origin) - 1]
        else:
            continue
        recs.append({"name": rel, "ttl": int(ttl), "type": typ, "data": " ".join(data.split()) if typ != "TXT" else data.strip()})
    return recs


def ad_args(r):
    """Record (zone-file style data) -> samba-tool dns add/delete arguments."""
    t, d = r["type"], r["data"].strip()
    if t not in AD_TYPES:
        raise DnsError("Record type %s is not supported in Active Directory zones." % t)
    if t in ("CNAME", "NS", "PTR"):
        d = d.rstrip(".")
    elif t == "MX":
        f = d.split()
        d = "%s %s" % (f[1].rstrip("."), f[0])
    elif t == "SRV":
        f = d.split()
        d = "%s %s %s %s" % (f[3].rstrip("."), f[2], f[0], f[1])
    return [r["name"] or "@", t, d]


def ad_change(zone, op, r):
    rc, out = run([samba_tool(), "dns", op, "127.0.0.1", zone] + ad_args(r) + ["-P"], timeout=60)
    if rc != 0:
        msg = [l for l in out.splitlines() if l.strip() and "WARNING" not in l]
        raise DnsError("Samba could not %s the record %s %s: %s" % (op, r["name"], r["type"], (msg[-1] if msg else out)[:300]))


RECORD_TYPES = ["A", "AAAA", "CNAME", "MX", "NS", "PTR", "TXT", "SRV", "CAA"]
TARGET_TYPES = {"CNAME", "NS", "PTR"}


class DnsError(Exception):
    pass


def setup(cfg):
    global CFG
    CFG = cfg
    for k, v in DNS_DEFAULTS.items():
        CFG.setdefault(k, v)


def run(cmd, timeout=30, input=None):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


# --------------------------------------------------------------------------
# Model (/etc/kea-manager/dns.json)
# --------------------------------------------------------------------------
def default_model():
    return {"server": {"listen": ["any"], "listen_v6": True, "forwarders": [], "forward_only": False,
                       "recursion": True, "allow_recursion": ["localhost", "localnets"], "dnssec": "auto"},
            "zones": []}


def load_model():
    if os.path.exists(CFG["dns_model"]):
        with open(CFG["dns_model"]) as f:
            m = json.load(f)
        d = default_model()
        d["server"].update(m.get("server", {}))
        d["zones"] = m.get("zones", [])
        return d
    return default_model()


def save_model(m):
    os.makedirs(os.path.dirname(CFG["dns_model"]), exist_ok=True)
    tmp = CFG["dns_model"] + ".tmp"
    with open(tmp, "w") as f:
        json.dump(m, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CFG["dns_model"])


def find_zone(m, name):
    name = norm_zone(name)
    for z in m["zones"]:
        if z["name"] == name:
            return z
    return None


def norm_zone(n):
    n = (n or "").strip().lower().rstrip(".")
    if not n or not re.fullmatch(r"[a-z0-9_]([a-z0-9_\-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_\-]*[a-z0-9_])?)*", n):
        raise DnsError("'%s' is not a valid DNS name." % n)
    return n


def is_reverse(name):
    return name.endswith(".in-addr.arpa") or name.endswith(".ip6.arpa")


def zone_file(z):
    return os.path.join(CFG["bind_zone_dir"], "db." + z["name"])


# --------------------------------------------------------------------------
# BIND helpers
# --------------------------------------------------------------------------
def bind_running():
    rc, _ = run(["rndc", "status"], timeout=8)
    return rc == 0


def rndc(*args):
    rc, out = run(["rndc"] + list(args), timeout=30)
    if rc != 0:
        raise DnsError("rndc %s: %s" % (" ".join(args), out))
    return out


def server_info():
    rc, ver = run(["named", "-v"])
    info = {"service": CFG["bind_service"], "running": bind_running(), "version": ver if rc == 0 else None,
            "state": "unknown", "since": None}
    rc, out = run(["systemctl", "show", CFG["bind_service"], "-p", "ActiveState,ActiveEnterTimestamp"])
    for line in out.splitlines():
        k, _, v = line.partition("=")
        if k == "ActiveState": info["state"] = v
        if k == "ActiveEnterTimestamp": info["since"] = v or None
    return info


def key_secret():
    try:
        with open(CFG["tsig_key_file"]) as f:
            t = f.read()
        alg = re.search(r'algorithm\s+"?([\w\-]+)"?\s*;', t)
        sec = re.search(r'secret\s+"([^"]+)"', t)
        return (alg.group(1) if alg else "hmac-sha256"), sec.group(1)
    except Exception:
        return None, None


def q(s):
    return '"%s"' % s.replace('"', '')


def addr_list(items):
    return " ".join("%s;" % i for i in items) if items else "none;"


def render_zone_conf(m):
    out = ["// Managed by DHCP/DNS Manager - changes made here are overwritten.", ""]
    has_key = os.path.exists(CFG["tsig_key_file"])
    if has_key:
        out.append('include "%s";' % CFG["tsig_key_file"])
        out.append("")
    kn = CFG["tsig_key_name"]
    adz = ad_zones()
    if adz:
        out.append("// Active Directory zones (%s) come from Samba through DLZ" % ", ".join(sorted(adz)))
        out.append('include "%s";' % SAMBA_DLZ_CONF)
        out.append("")
    for z in sorted(m["zones"], key=lambda z: z["name"]):
        if z["name"] in adz:
            out.append("// zone %s skipped: it is now an Active Directory zone served by Samba" % z["name"])
            continue
        if z["kind"] == "primary":
            lines = ["type primary;", 'file "%s";' % zone_file(z)]
            dyn = z.get("dynamic", "none")
            if dyn == "secure" and has_key:
                lines.append('allow-update { key "%s"; };' % kn)
            elif dyn == "nonsecure":
                lines.append('allow-update { %s localhost; localnets; };' % (('key "%s";' % kn) if has_key else ""))
            tr = z.get("transfer", "none")
            if tr == "any":
                lines.append("allow-transfer { any; };")
            elif tr == "list":
                lines.append("allow-transfer { %s };" % addr_list(z.get("transfer_list", [])))
            else:
                lines.append("allow-transfer { none; };")
            if z.get("notify_list"):
                lines.append("also-notify { %s };" % addr_list(z["notify_list"]))
            lines.append("notify %s;" % ("yes" if z.get("notify", tr != "none") else "no"))
        elif z["kind"] == "secondary":
            lines = ["type secondary;", 'file "/var/cache/bind/db.%s";' % z["name"],
                     "primaries { %s };" % addr_list(z.get("primaries", []))]
        elif z["kind"] == "forward":
            lines = ["type forward;", "forward only;", "forwarders { %s };" % addr_list(z.get("forwarders", []))]
        else:
            continue
        out.append('zone "%s" {' % z["name"])
        out += ["    " + l for l in lines]
        out.append("};")
        out.append("")
    return "\n".join(out)


def render_options(m):
    s = m["server"]
    listen = s.get("listen") or ["any"]
    out = ["// Managed by DHCP/DNS Manager - changes made here are overwritten.", "options {",
           '    directory "/var/cache/bind";',
           "    listen-on { %s };" % addr_list(listen),
           "    listen-on-v6 { %s };" % ("any;" if s.get("listen_v6", True) else "none;")]
    if s.get("forwarders"):
        out.append("    forwarders { %s };" % addr_list(s["forwarders"]))
        out.append("    forward %s;" % ("only" if s.get("forward_only") else "first"))
    out.append("    recursion %s;" % ("yes" if s.get("recursion", True) else "no"))
    if s.get("recursion", True):
        out.append("    allow-recursion { %s };" % addr_list(s.get("allow_recursion") or ["localhost", "localnets"]))
    out.append("    allow-query { any; };")
    out.append("    dnssec-validation %s;" % ("auto" if s.get("dnssec", "auto") == "auto" else "no"))
    # private names reached through conditional forwarders (e.g. woeper.lan) can never validate
    # against the public internet: exclude them, so DNSSEC can stay on for everything else
    priv = sorted({z["name"] for z in m.get("zones", []) if z.get("kind") == "forward"})
    if s.get("dnssec", "auto") == "auto" and priv:
        out.append("    validate-except { %s };" % " ".join('"%s";' % n for n in priv))
    if os.path.exists(SAMBA_KEYTAB):
        out.append('    tkey-gssapi-keytab "%s";   // Samba AD: secure (Kerberos) dynamic updates' % SAMBA_KEYTAB)
        out.append("    minimal-responses yes;")
    out.append("};")
    return "\n".join(out) + "\n"


def write_file(path, text, owner=None, mode=0o644):
    tmp = path + ".km.tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    if owner:
        try:
            shutil.chown(tmp, "root", owner)
        except Exception:
            pass
    os.replace(tmp, path)


def apply_bind_conf(m):
    """Write named config files, check them, and tell named to pick them up."""
    paths = [CFG["bind_zone_conf"], CFG["bind_options_conf"]]
    old = {}
    for p in paths:
        old[p] = open(p).read() if os.path.exists(p) else None
    write_file(CFG["bind_zone_conf"], render_zone_conf(m), owner="bind")
    write_file(CFG["bind_options_conf"], render_options(m), owner="bind")
    rc, out = run(["named-checkconf", os.path.join(CFG["bind_conf_dir"], "named.conf")])
    if rc != 0:
        for p, t in old.items():
            if t is None:
                os.remove(p)
            else:
                write_file(p, t, owner="bind")
        raise DnsError("BIND rejected the configuration: " + out)
    if bind_running():
        rndc("reconfig")


# --------------------------------------------------------------------------
# Zone file read / write
# --------------------------------------------------------------------------
def secondary_file(z):
    return "/var/cache/bind/db.%s" % z["name"]


def read_records(z):
    """Return list of records {name, ttl, type, data} (names relative, '@' = apex)."""
    sec = z.get("kind") == "secondary"
    path = secondary_file(z) if sec else zone_file(z)
    if not os.path.exists(path):
        return []
    if not sec and z.get("dynamic", "none") != "none" and bind_running():
        try:
            rndc("sync", z["name"])
        except DnsError:
            pass
    rc, out = 1, ""
    # secondary copies are stored by BIND in its binary "raw" format
    for fmt in (("raw", "text") if sec else ("text",)):
        rc, out = run(["named-compilezone", "-f", fmt, "-F", "text", "-s", "full", "-o", "-", z["name"], path])
        if rc == 0:
            break
    if rc != 0:
        raise DnsError("Cannot read zone %s: %s" % (z["name"], out))
    origin = z["name"] + "."
    recs = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 5 or parts[2] != "IN":
            continue
        name, ttl, _, typ, data = parts
        if name == origin:
            rel = "@"
        elif name.endswith("." + origin):
            rel = name[:-len(origin) - 1]
        else:
            rel = name
        recs.append({"name": rel, "ttl": int(ttl), "type": typ, "data": data.strip()})
    return recs


def new_serial(old):
    today = int(datetime.now().strftime("%Y%m%d")) * 100
    return max(old + 1, today) % 4294967296


def render_zone_file(z, recs):
    out = ["; Zone %s - managed by DHCP/DNS Manager" % z["name"], "$ORIGIN %s." % z["name"], ""]
    soa = [r for r in recs if r["type"] == "SOA"]
    rest = [r for r in recs if r["type"] != "SOA"]
    order = {"NS": 0, "MX": 1}
    rest.sort(key=lambda r: (r["name"] != "@", r["name"], order.get(r["type"], 5), r["type"]))
    for r in soa + rest:
        out.append("%-30s %7d IN %-6s %s" % (r["name"], int(r["ttl"]), r["type"], r["data"]))
    return "\n".join(out) + "\n"


def check_zone_text(zone, text):
    tmp = "/tmp/km-zone-%s-%d" % (zone, os.getpid())
    with open(tmp, "w") as f:
        f.write(text)
    try:
        rc, out = run(["named-checkzone", "-k", "fail", "-n", "fail", zone, tmp])
    finally:
        os.remove(tmp)
    if rc != 0:
        msgs = [l for l in out.splitlines() if not l.startswith("zone ") or "error" in l.lower()]
        raise DnsError("The zone data is not valid: " + "; ".join(msgs[-3:] or [out]))


def write_zone(z, recs, bump=True):
    """Safely replace the contents of a primary zone and load it into named."""
    if bump:
        for r in recs:
            if r["type"] == "SOA":
                f = r["data"].split()
                f[2] = str(new_serial(int(f[2])))
                r["data"] = " ".join(f)
    text = render_zone_file(z, recs)
    check_zone_text(z["name"], text)
    path = zone_file(z)
    running = bind_running()
    dynamic = z.get("dynamic", "none") != "none"
    frozen = False
    if running and dynamic and os.path.exists(path):
        try:
            rndc("freeze", z["name"]); frozen = True
        except DnsError:
            pass
    try:
        if os.path.exists(path):
            bdir = os.path.join(CFG["backup_dir"], "zones")
            os.makedirs(bdir, exist_ok=True)
            shutil.copy2(path, os.path.join(bdir, "db.%s.%s" % (z["name"], datetime.now().strftime("%Y%m%d-%H%M%S"))))
            files = sorted(f for f in os.listdir(bdir) if f.startswith("db.%s." % z["name"]))
            for f in files[:-30]:
                os.remove(os.path.join(bdir, f))
        jnl = path + ".jnl"
        write_file(path, text, owner=CFG["bind_user"], mode=0o664)
        try:
            shutil.chown(path, CFG["bind_user"], CFG["bind_user"])
        except Exception:
            pass
        if not frozen and os.path.exists(jnl) and not running:
            os.remove(jnl)   # stale journal would override our edit on next start
    finally:
        if running:
            if frozen:
                rndc("thaw", z["name"])
            else:
                try:
                    rndc("reload", z["name"])
                except DnsError:
                    pass


def get_soa(recs):
    for r in recs:
        if r["type"] == "SOA":
            f = r["data"].split()
            return {"primary": f[0], "email": f[1], "serial": int(f[2]), "refresh": int(f[3]),
                    "retry": int(f[4]), "expire": int(f[5]), "minimum": int(f[6]), "ttl": r["ttl"]}
    return None


# --------------------------------------------------------------------------
# Record validation
# --------------------------------------------------------------------------
LABEL = r"(\*|[A-Za-z0-9_]([A-Za-z0-9_\-]{0,61}[A-Za-z0-9_])?)"


def fqdn(t, zone):
    t = t.strip()
    if not t:
        raise DnsError("A target host name is required.")
    if t == "@":
        return zone + "."
    if not t.endswith("."):
        # single label = host in this zone (like Windows "Browse"), dotted = FQDN
        t = ("%s.%s." % (t, zone)) if "." not in t else t + "."
    if not re.fullmatch(r"([A-Za-z0-9_*]([A-Za-z0-9_\-]*[A-Za-z0-9_])?\.)+", t):
        raise DnsError("'%s' is not a valid host name." % t)
    return t


def clean_record(r, zone):
    name = (r.get("name") or "@").strip()
    if name in ("", "@", "(same as parent folder)"):
        name = "@"
    elif name.endswith("."):
        if name.lower() == zone + ".":
            name = "@"
        elif name.lower().endswith("." + zone + "."):
            name = name[:-len(zone) - 2]
        else:
            raise DnsError("The name %s is outside the zone %s." % (name, zone))
    if name != "@" and not re.fullmatch(LABEL + r"(\." + LABEL + r")*", name):
        raise DnsError("'%s' is not a valid record name." % name)
    typ = (r.get("type") or "").upper()
    if typ not in RECORD_TYPES:
        raise DnsError("Record type %s is not supported." % typ)
    ttl = int(r.get("ttl") or 3600)
    if not 0 <= ttl <= 2147483647:
        raise DnsError("The TTL is not valid.")
    d = r.get("data")
    if typ == "A":
        try:
            data = str(ipaddress.IPv4Address(str(d).strip()))
        except ValueError:
            raise DnsError("'%s' is not a valid IPv4 address." % d)
    elif typ == "AAAA":
        try:
            data = str(ipaddress.IPv6Address(str(d).strip()))
        except ValueError:
            raise DnsError("'%s' is not a valid IPv6 address." % d)
    elif typ in TARGET_TYPES:
        data = fqdn(str(d), zone)
    elif typ == "MX":
        pref, host = int(d["preference"]), fqdn(d["host"], zone)
        if not 0 <= pref <= 65535: raise DnsError("Mail server priority must be 0-65535.")
        data = "%d %s" % (pref, host)
    elif typ == "SRV":
        vals = [int(d[k]) for k in ("priority", "weight", "port")]
        if any(not 0 <= v <= 65535 for v in vals): raise DnsError("Priority, weight and port must be 0-65535.")
        data = "%d %d %d %s" % (vals[0], vals[1], vals[2], fqdn(d["target"], zone))
    elif typ == "TXT":
        text = str(d).replace("\\", "\\\\").replace('"', '\\"')
        if not text:
            raise DnsError("The text cannot be empty.")
        data = " ".join('"%s"' % text[i:i + 250] for i in range(0, len(text), 250))
    elif typ == "CAA":
        flags, tag, val = int(d.get("flags", 0)), d["tag"].strip(), d["value"].strip().replace('"', "")
        if tag not in ("issue", "issuewild", "iodef"): raise DnsError("CAA tag must be issue, issuewild or iodef.")
        data = '%d %s "%s"' % (flags, tag, val)
    return {"name": name, "ttl": ttl, "type": typ, "data": data}


def rec_key(r):
    return "%s|%s|%s" % (r["name"].lower(), r["type"], r["data"].lower())


# --------------------------------------------------------------------------
# Helpers for reverse zones / PTR
# --------------------------------------------------------------------------
def reverse_name_for(ip):
    return ipaddress.ip_address(ip).reverse_pointer


def reverse_zone_for(m, ip):
    rp = reverse_name_for(ip)
    best = None
    for z in m["zones"]:
        if z["kind"] == "primary" and (rp == z["name"] or rp.endswith("." + z["name"])):
            if not best or len(z["name"]) > len(best["name"]):
                best = z
    return best, rp


def primary_ipv4():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 53))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# --------------------------------------------------------------------------
# DHCP-DDNS (kea-dhcp-ddns) config
# --------------------------------------------------------------------------
def kea_logger_key():
    """Kea >= 2.5 spells it output-options; older releases need output_options."""
    try:
        rc, v = run([CFG["d2_binary"], "-v"], timeout=10)
        parts = [int(x) for x in re.findall(r"\d+", v)[:2]]
        if parts and (parts[0], parts[1] if len(parts) > 1 else 0) >= (2, 5):
            return "output-options"
    except Exception:
        pass
    return "output_options"


def render_d2(m):
    alg, secret = key_secret()
    kn = CFG["tsig_key_name"]
    fwd, rev = [], []
    for z in m["zones"]:
        if z["kind"] != "primary" or z.get("dynamic", "none") == "none":
            continue
        dom = {"name": z["name"] + ".", "dns-servers": [{"ip-address": "127.0.0.1", "port": 53}]}
        if secret:
            dom["key-name"] = kn
        (rev if is_reverse(z["name"]) else fwd).append(dom)
    have = {d["name"] for d in fwd + rev}

    def add(name, servers):
        if name + "." in have or not servers:
            return
        dom = {"name": name + ".", "dns-servers": [{"ip-address": ip, "port": 53} for ip in servers]}
        if secret:
            dom["key-name"] = kn
        (rev if is_reverse(name) else fwd).append(dom)
        have.add(name + ".")
    # secondary copies here: send updates to their primary server
    for z in m["zones"]:
        if z["kind"] == "secondary":
            add(z["name"], z.get("primaries", []))
    # DHCP failover partner holds the dynamic zones: send updates there
    f = CFG.get("failover") or {}
    if f.get("enabled"):
        for name in f.get("peer_ddns_zones", []):
            add(name, [f["peer_ip"]])
    d2 = {"DhcpDdns": {
        "ip-address": "127.0.0.1", "port": 53001,
        "control-socket": {"socket-type": "unix", "socket-name": "/run/kea/kea-ddns-ctrl-socket"},
        "tsig-keys": [{"name": kn, "algorithm": alg.upper(), "secret": secret}] if secret else [],
        "forward-ddns": {"ddns-domains": fwd},
        "reverse-ddns": {"ddns-domains": rev},
        "loggers": [{"name": "kea-dhcp-ddns", kea_logger_key(): [{"output": "stdout"}], "severity": "INFO"}],
    }}
    return d2


def sync_d2(m, restart=True):
    """Regenerate kea-dhcp-ddns config from the dynamic zones."""
    path = CFG["d2_config"]
    if not os.path.isdir(os.path.dirname(path)):
        return
    d2 = render_d2(m)
    text = json.dumps(d2, indent=4) + "\n"
    old = open(path).read() if os.path.exists(path) else None
    if old == text:
        return
    write_file(path, text, owner="_kea", mode=0o640)
    if os.path.exists(CFG["d2_binary"]):
        rc, out = run([CFG["d2_binary"], "-t", path])
        if rc != 0:
            if old is not None:
                write_file(path, old, owner="_kea", mode=0o640)
            raise DnsError("DHCP-DNS update service rejected its configuration: " + (out.splitlines()[-1] if out else "unknown error"))
    if restart:
        rc, active = run(["systemctl", "is-active", CFG["d2_service"]])
        if active.strip() == "active":
            run(["systemctl", "restart", CFG["d2_service"]], timeout=60)


# --------------------------------------------------------------------------
# API functions
# --------------------------------------------------------------------------
def api_overview():
    m = load_model()
    zones = []
    for z in m["zones"]:
        e = dict(z)
        e["reverse"] = is_reverse(z["name"])
        e["file"] = zone_file(z) if z["kind"] == "primary" else None
        zones.append(e)
    for name in sorted(ad_zones()):
        zones.append({"name": name, "kind": "ad", "reverse": is_reverse(name), "dynamic": "secure"})
    zones.sort(key=lambda z: z["name"])
    alg, sec = key_secret()
    return {"server": m["server"], "zones": zones, "info": server_info(), "hostname": socket.gethostname(),
            "fqdn": socket.getfqdn(), "tsig_key": bool(sec), "primary_ip": primary_ipv4(), "ad_zones": sorted(ad_zones())}


def api_zone(name):
    if norm_zone(name) in ad_zones():
        zn = norm_zone(name)
        recs = ad_read(zn)
        return {"name": zn, "kind": "ad", "reverse": is_reverse(zn), "dynamic": "secure", "records": recs, "soa": get_soa(recs)}
    m = load_model()
    z = find_zone(m, name)
    if not z:
        raise DnsError("Zone not found")
    out = dict(z)
    out["reverse"] = is_reverse(z["name"])
    if z["kind"] in ("primary", "secondary"):
        recs = read_records(z)
        out["records"] = recs
        out["soa"] = get_soa(recs)
    else:
        out["records"] = []
    if z["kind"] == "secondary":
        out["sync"] = secondary_status(z, out["soa"])
    if z["kind"] == "primary":
        out["transfers"] = zone_log(z["name"], ("transfer of", "notif", "AXFR", "IXFR", "zone transfer"))
    return out


def zone_log(zone, words, n=8):
    rc, out = run(["journalctl", "-u", CFG["bind_service"], "-n", "3000", "--no-pager", "-o", "short-iso"], timeout=20)
    key = "'%s/IN'" % zone
    lines = [l for l in out.splitlines() if (key in l or " %s/IN" % zone in l or "zone %s/" % zone in l)
             and any(w.lower() in l.lower() for w in words)]
    return lines[-n:]


def secondary_status(z, soa):
    st = {"local_serial": soa["serial"] if soa else None, "master": None, "master_serial": None, "error": ""}
    for ip in z.get("primaries", []):
        rc, out = run(["dig", "@" + ip, z["name"], "SOA", "+short", "+time=3", "+tries=1"], timeout=10)
        f = out.split()
        if rc == 0 and len(f) >= 7 and f[2].isdigit():
            st["master"], st["master_serial"] = ip, int(f[2])
            break
        st["error"] = out.strip().splitlines()[-1] if out.strip() else "no answer"
    if st["master_serial"] is None:
        st["state"] = "master-unreachable"
    elif st["local_serial"] is None:
        st["state"] = "never-transferred"
    elif st["local_serial"] >= st["master_serial"]:
        st["state"] = "in-sync"
    else:
        st["state"] = "out-of-date"
    st["log"] = zone_log(z["name"], ("transfer of", "refresh", "notify", "expired", "refused", "failure"))
    return st


def api_create_zone(b):
    with LOCK:
        m = load_model()
        kind = b.get("kind", "primary")
        if b.get("network"):     # reverse zone from network id like 192.168.1
            parts = [p for p in b["network"].strip().split(".") if p != ""]
            if not 1 <= len(parts) <= 3 or not all(p.isdigit() and int(p) < 256 for p in parts):
                raise DnsError("The network ID must be the first 1 to 3 octets, e.g. 192.168.1")
            name = ".".join(reversed(parts)) + ".in-addr.arpa"
        else:
            name = norm_zone(b.get("name"))
        if find_zone(m, name):
            raise DnsError("The zone %s already exists." % name)
        if name in ad_zones():
            raise DnsError("%s is an Active Directory zone served by Samba; manage it with the AD tools." % name)
        z = {"name": name, "kind": kind}
        if kind == "primary":
            z["dynamic"] = b.get("dynamic", "none")
            z["transfer"] = "none"
        elif kind == "secondary":
            z["primaries"] = [str(ipaddress.ip_address(x)) for x in b.get("primaries", [])]
            if not z["primaries"]:
                raise DnsError("Enter at least one primary server IP address.")
        elif kind == "forward":
            z["forwarders"] = [str(ipaddress.ip_address(x)) for x in b.get("forwarders", [])]
            if not z["forwarders"]:
                raise DnsError("Enter at least one IP address of a DNS server to forward to.")
        else:
            raise DnsError("Unknown zone type")
        if kind == "primary":
            host = socket.gethostname().split(".")[0].lower()
            rev = is_reverse(name)
            if rev:
                fwd = [x for x in m["zones"] if x["kind"] == "primary" and not is_reverse(x["name"])]
                ns = "%s.%s." % (host, fwd[0]["name"]) if fwd else (socket.getfqdn().rstrip(".") + ".")
            else:
                ns = "%s.%s." % (host, name)
            email = "hostmaster.%s." % (name if not rev else ns.split(".", 1)[1].rstrip(".") or "localhost")
            recs = [{"name": "@", "ttl": 3600, "type": "SOA",
                     "data": "%s %s %d 900 600 86400 3600" % (ns, email, new_serial(0))},
                    {"name": "@", "ttl": 3600, "type": "NS", "data": ns}]
            if not rev:
                recs.append({"name": host, "ttl": 3600, "type": "A", "data": primary_ipv4()})
            path = zone_file(z)
            if os.path.exists(path):
                os.rename(path, path + ".old-%d" % int(time.time()))
            if os.path.exists(path + ".jnl"):
                os.remove(path + ".jnl")
            write_zone(z, recs, bump=False)
        m["zones"].append(z)
        try:
            apply_bind_conf(m)
        except Exception:
            m["zones"].remove(z)
            raise
        save_model(m)
        sync_d2(m)
        return {"name": name}


def api_update_zone(name, b):
    with LOCK:
        m = load_model()
        z = find_zone(m, name)
        if not z:
            raise DnsError("Zone not found")
        old = copy.deepcopy(z)
        if z["kind"] == "primary":
            for k in ("dynamic", "transfer", "notify"):
                if k in b:
                    z[k] = b[k]
            if "transfer_list" in b:
                z["transfer_list"] = [str(ipaddress.ip_address(x)) for x in b["transfer_list"]]
            if "notify_list" in b:
                z["notify_list"] = [str(ipaddress.ip_address(x)) for x in b["notify_list"]]
        if z["kind"] == "forward" and "forwarders" in b:
            z["forwarders"] = [str(ipaddress.ip_address(x)) for x in b["forwarders"]]
            if not z["forwarders"]:
                raise DnsError("Enter at least one forwarder.")
        if z["kind"] == "secondary" and "primaries" in b:
            z["primaries"] = [str(ipaddress.ip_address(x)) for x in b["primaries"]]
        # dynamic zones need freeze/thaw around config change
        if z["kind"] == "primary" and ("soa" in b or "ns" in b):
            recs = read_records(z)
            if "soa" in b:
                s = b["soa"]
                for r in recs:
                    if r["type"] == "SOA":
                        f = r["data"].split()
                        serial = max(int(s.get("serial", f[2])), int(f[2]))
                        r["data"] = "%s %s %d %d %d %d %d" % (
                            fqdn(s["primary"], z["name"]), fqdn(s["email"].replace("@", "."), z["name"]),
                            serial, int(s["refresh"]), int(s["retry"]), int(s["expire"]), int(s["minimum"]))
                        r["ttl"] = int(s.get("ttl", r["ttl"]))
            if "ns" in b:
                recs = [r for r in recs if not (r["type"] == "NS" and r["name"] == "@")]
                if not b["ns"]:
                    raise DnsError("A zone needs at least one name server.")
                for n in b["ns"]:
                    recs.append({"name": "@", "ttl": 3600, "type": "NS", "data": fqdn(n, z["name"])})
            if old.get("dynamic", "none") != "none" and bind_running():
                write_zone(old, recs)
            else:
                write_zone(z, recs)
        going_static = old.get("kind") == "primary" and old.get("dynamic", "none") != "none" and z.get("dynamic", "none") == "none"
        frozen = False
        if going_static and bind_running():
            try:
                rndc("freeze", z["name"]); frozen = True   # merges the journal into the zone file
            except DnsError:
                pass
        try:
            apply_bind_conf(m)
        finally:
            if frozen:
                try:
                    rndc("thaw", z["name"])
                except DnsError:
                    pass
        save_model(m)
        sync_d2(m)
        return {}


def api_delete_zone(name):
    with LOCK:
        m = load_model()
        z = find_zone(m, name)
        if not z:
            raise DnsError("Zone not found")
        m["zones"].remove(z)
        apply_bind_conf(m)
        save_model(m)
        if z["kind"] == "primary":
            path = zone_file(z)
            bdir = os.path.join(CFG["backup_dir"], "zones")
            os.makedirs(bdir, exist_ok=True)
            for p in (path, path + ".jnl"):
                if os.path.exists(p):
                    shutil.move(p, os.path.join(bdir, os.path.basename(p) + ".deleted-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
        sync_d2(m)
        return {}


def api_records(name, b):
    """b = {"add":[rec...], "delete":[rec...], "ptr": bool}  (replace = delete + add)"""
    with LOCK:
        m = load_model()
        if norm_zone(name) in ad_zones():
            return ad_records(norm_zone(name), b, m)
        z = find_zone(m, name)
        if not z or z["kind"] != "primary":
            raise DnsError("Records can only be changed in a primary zone.")
        recs = read_records(z)
        keys = {rec_key(r) for r in recs}
        for d in b.get("delete", []):
            k = rec_key({"name": d["name"], "type": d["type"], "data": d["data"]})
            if d["type"] == "SOA":
                raise DnsError("The SOA record cannot be deleted.")
            if k not in keys:
                raise DnsError("The record %s %s no longer exists. Refresh and try again." % (d["name"], d["type"]))
            recs = [r for r in recs if rec_key(r) != k]
            keys.discard(k)
        added = []
        for a in b.get("add", []):
            r = clean_record(a, z["name"])
            if rec_key(r) in keys:
                raise DnsError("The record %s %s %s already exists." % (r["name"], r["type"], r["data"]))
            names_here = [x for x in recs if x["name"].lower() == r["name"].lower()]
            if r["type"] == "CNAME" and names_here:
                raise DnsError("An alias (CNAME) cannot have the same name as another record ('%s')." % r["name"])
            if any(x["type"] == "CNAME" for x in names_here):
                raise DnsError("'%s' is already an alias (CNAME); it cannot have other records." % r["name"])
            recs.append(r); keys.add(rec_key(r)); added.append(r)
        write_zone(z, recs)
        msgs = []
        if b.get("ptr"):
            for r in added:
                if r["type"] not in ("A", "AAAA"):
                    continue
                rz, rp = reverse_zone_for(m, r["data"])
                if not rz:
                    msgs.append("No reverse lookup zone exists for %s, so the pointer (PTR) record was not created." % r["data"])
                    continue
                host = (z["name"] + ".") if r["name"] == "@" else "%s.%s." % (r["name"], z["name"])
                rrecs = read_records(rz)
                rel = "@" if rp == rz["name"] else rp[:-len(rz["name"]) - 1]
                rrecs = [x for x in rrecs if not (x["type"] == "PTR" and x["name"] == rel)]
                rrecs.append({"name": rel, "ttl": r["ttl"], "type": "PTR", "data": host})
                write_zone(rz, rrecs)
        return {"messages": msgs}


def api_server_update(b):
    with LOCK:
        m = load_model()
        s = m["server"]
        if "forwarders" in b:
            s["forwarders"] = [str(ipaddress.ip_address(x)) for x in b["forwarders"]]
        for k in ("forward_only", "recursion", "listen_v6"):
            if k in b:
                s[k] = bool(b[k])
        if "dnssec" in b:
            s["dnssec"] = "auto" if b["dnssec"] in (True, "auto") else "no"
        if "listen" in b:
            l = b["listen"] or ["any"]
            s["listen"] = ["any"] if "any" in l else [str(ipaddress.IPv4Address(x)) for x in l]
        if "allow_recursion" in b:
            ar = [x.strip() for x in b["allow_recursion"] if x.strip()]
            for x in ar:
                if x not in ("any", "localhost", "localnets", "none"):
                    ipaddress.ip_network(x, strict=False)
            s["allow_recursion"] = ar or ["localhost", "localnets"]
        apply_bind_conf(m)
        save_model(m)
        return {}


def api_service(action):
    svc = CFG["bind_service"]
    if action in ("start", "stop", "restart"):
        rc, out = run(["systemctl", action, svc], timeout=60)
        if rc != 0:
            raise DnsError(out or "systemctl failed")
        time.sleep(1)
    elif action == "flush":
        rndc("flush")
    elif action.startswith("refresh:") or action.startswith("retransfer:"):
        cmd, zone = action.split(":", 1)
        z = find_zone(load_model(), zone)
        if not z or z["kind"] != "secondary":
            raise DnsError("This only works on a secondary zone.")
        rndc(cmd, z["name"])
        time.sleep(2)
    elif action == "reload":
        rndc("reload")
    else:
        raise DnsError("Unknown action")
    return server_info()


def api_log(lines=300, src="dns"):
    svc = CFG["d2_service"] if src == "ddns" else CFG["bind_service"]
    rc, out = run(["journalctl", "-u", svc, "-n", str(int(lines)), "--no-pager", "-o", "short-iso"])
    return {"log": out}


def api_test(b):
    name = b.get("name", "").strip()
    typ = (b.get("type") or "A").upper()
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name) or typ not in RECORD_TYPES + ["SOA", "ANY"]:
        raise DnsError("Enter a valid name and record type.")
    if re.fullmatch(r"[0-9.]+", name) and typ == "PTR":
        name = reverse_name_for(name)
    rc, out = run(["dig", "@127.0.0.1", name, typ, "+noall", "+answer", "+comments", "+stats", "+time=3", "+tries=1"], timeout=15)
    return {"output": out}


def api_stats():
    if not bind_running():
        return {"running": False}
    path = "/var/cache/bind/named.stats"
    try:
        if os.path.exists(path):
            os.remove(path)
        rndc("stats")
        txt = open(path).read() if os.path.exists(path) else ""
    except Exception as e:
        txt = str(e)
    rc, status = run(["rndc", "status"])
    return {"running": True, "status": status, "stats": txt[-20000:]}


# ---- DHCP side: dynamic DNS settings inside Kea dhcp4 config ----
def ddns_from_dhcp(d4):
    dd = d4.get("dhcp-ddns", {})
    return {"enabled": bool(dd.get("enable-updates")) and d4.get("ddns-send-updates", True),
            "suffix": d4.get("ddns-qualifying-suffix", ""),
            "override": bool(d4.get("ddns-override-client-update", False)),
            "replace": d4.get("ddns-replace-client-name", "never") != "never",
            "discard": True}


def ddns_to_dhcp(d4, s):
    if s.get("enabled"):
        d4["dhcp-ddns"] = {"enable-updates": True, "server-ip": "127.0.0.1", "server-port": 53001}
        d4["ddns-send-updates"] = True
        suf = (s.get("suffix") or "").strip().rstrip(".")
        if suf:
            norm_zone(suf)
        d4["ddns-qualifying-suffix"] = suf + "." if suf else ""
        d4["ddns-override-client-update"] = bool(s.get("override"))
        d4["ddns-override-no-update"] = bool(s.get("override"))
        d4["ddns-replace-client-name"] = "when-not-present" if s.get("replace") else "never"
        d4["ddns-generated-prefix"] = "dhcp"
    else:
        d4["dhcp-ddns"] = {"enable-updates": False}
        d4["ddns-send-updates"] = False


def d2_enable(on):
    svc = CFG["d2_service"]
    if on:
        sync_d2(load_model(), restart=False)
        run(["systemctl", "enable", svc], timeout=60)
        run(["systemctl", "restart", svc], timeout=60)


# --------------------------------------------------------------------------
# Import of Windows DNS zone exports (dnscmd /ZoneExport or Export-DnsServerZone)
# --------------------------------------------------------------------------
IMPORT_TYPES = set(RECORD_TYPES) | {"SOA"}


def clean_windows_zone(text):
    """Remove Windows-only syntax: [AGE:nnn] aging stamps, WINS/WINSR records."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    text = re.sub(r"\[AGE:\d+\]", "", text)
    out, skipped = [], 0
    for line in text.split("\n"):
        code = line.split(";", 1)[0]
        if re.search(r"(^|\s)(WINS|WINSR|WKS|ATMA)(\s|$)", code, re.I):
            skipped += 1
            continue
        out.append(line)
    return "\n".join(out), skipped


def guess_zone_name(filename, text):
    m = re.search(r"Database file\s+\S+\s+for\s+(\S+)\s+zone", text, re.I)
    if m and m.group(1).lower() not in ("cache", "root"):
        return m.group(1).lower().rstrip(".")
    m = re.search(r"^\$ORIGIN\s+(\S+)", text, re.M | re.I)
    if m:
        return m.group(1).lower().rstrip(".")
    n = os.path.basename(filename or "").lower()
    n = re.sub(r"\.(dns|zone|txt|db)$", "", n)
    n = re.sub(r"^db\.", "", n)
    return n


def parse_zone_text(zone, text):
    """Normalise a zone file with BIND's own parser. Returns (records, skipped_types)."""
    tmp = "/tmp/km-import-%d-%s" % (os.getpid(), re.sub(r"[^a-z0-9.\-]", "_", zone))
    with open(tmp, "w") as f:
        f.write(text)
    try:
        rc, out = run(["named-compilezone", "-k", "ignore", "-n", "ignore", "-i", "none",
                       "-f", "text", "-F", "text", "-s", "full", "-o", "-", zone, tmp])
    finally:
        os.remove(tmp)
    if rc != 0:
        msgs = [l for l in out.splitlines() if "error" in l.lower() or "not loaded" in l.lower()]
        raise DnsError("; ".join(msgs[-3:]) or out[-300:])
    origin = zone + "."
    recs, skipped = [], {}
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 5 or parts[2] != "IN":
            continue
        name, ttl, _, typ, data = parts
        if typ not in IMPORT_TYPES:
            skipped[typ] = skipped.get(typ, 0) + 1
            continue
        if name == origin:
            rel = "@"
        elif name.endswith("." + origin):
            rel = name[:-len(origin) - 1]
        else:
            continue
        recs.append({"name": rel, "ttl": int(ttl), "type": typ, "data": data.strip()})
    return recs, skipped


def api_import_preview(b):
    m = load_model()
    out = []
    for f in b.get("files", []):
        text, wins = clean_windows_zone(f.get("text", ""))
        zone = (f.get("zone") or guess_zone_name(f.get("filename"), f.get("text", ""))).strip().lower().rstrip(".")
        e = {"filename": f.get("filename"), "zone": zone, "error": "", "counts": {}, "skipped": {}, "wins": wins,
             "exists": False, "reverse": False}
        try:
            zone = norm_zone(zone)
            e["zone"] = zone
            e["reverse"] = is_reverse(zone)
            recs, skipped = parse_zone_text(zone, text)
            if not any(r["type"] == "SOA" for r in recs):
                raise DnsError("The file has no SOA record - is it a zone file?")
            for r in recs:
                e["counts"][r["type"]] = e["counts"].get(r["type"], 0) + 1
            e["skipped"] = skipped
            ex = find_zone(m, zone)
            e["exists"] = bool(ex)
            if ex and ex["kind"] != "primary":
                e["error"] = "A %s zone with this name exists; delete it first." % ex["kind"]
            soa = get_soa(recs)
            e["windows_server"] = soa["primary"] if soa else ""
        except DnsError as err:
            e["error"] = str(err)
        out.append(e)
    return {"zones": out}


def api_import_apply(b):
    results = []
    with LOCK:
        m = load_model()
        host = socket.gethostname().split(".")[0].lower()
        for f in b.get("zones", []):
            text, _ = clean_windows_zone(f.get("text", ""))
            zone = norm_zone(f["zone"])
            if zone in ad_zones():
                raise DnsError("%s is an Active Directory zone served by Samba and cannot be imported." % zone)
            recs, _ = parse_zone_text(zone, text)
            rev = is_reverse(zone)
            if f.get("replace_ns", True):
                if rev:
                    fwd = [x for x in m["zones"] if x["kind"] == "primary" and not is_reverse(x["name"])]
                    ns = "%s.%s." % (host, fwd[0]["name"]) if fwd else (socket.getfqdn().rstrip(".") + ".")
                else:
                    ns = "%s.%s." % (host, zone)
                for r in recs:
                    if r["type"] == "SOA":
                        fl = r["data"].split()
                        fl[0] = ns
                        r["data"] = " ".join(fl)
                recs = [r for r in recs if not (r["type"] == "NS" and r["name"] == "@")]
                recs.append({"name": "@", "ttl": 3600, "type": "NS", "data": ns})
                if not rev and not any(r["name"].lower() == host and r["type"] in ("A", "CNAME") for r in recs):
                    recs.append({"name": host, "ttl": 3600, "type": "A", "data": primary_ipv4()})
            z = find_zone(m, zone)
            if z:
                if z["kind"] != "primary":
                    raise DnsError("Zone %s exists and is not a primary zone." % zone)
                if not f.get("overwrite"):
                    raise DnsError("Zone %s already exists. Tick 'Replace' to overwrite it." % zone)
                old = get_soa(read_records(z))
                for r in recs:      # keep the serial moving forward
                    if r["type"] == "SOA" and old:
                        fl = r["data"].split()
                        fl[2] = str(max(int(fl[2]), old["serial"]))
                        r["data"] = " ".join(fl)
                write_zone(z, recs)          # frozen/thawed with the zone's current setting
                if f.get("dynamic"):
                    z["dynamic"] = f["dynamic"]
                results.append({"zone": zone, "records": len(recs), "action": "replaced"})
            else:
                z = {"name": zone, "kind": "primary", "dynamic": f.get("dynamic", "secure"), "transfer": "none"}
                path = zone_file(z)
                for p in (path, path + ".jnl"):
                    if os.path.exists(p):
                        os.rename(p, p + ".old-%d" % int(time.time()))
                write_zone(z, recs)
                m["zones"].append(z)
                results.append({"zone": zone, "records": len(recs), "action": "created"})
            apply_bind_conf(m)
            save_model(m)
        sync_d2(m)
    return {"results": results}


def make_ptrs(m, zone, added, msgs):
    for r in added:
        if r["type"] not in ("A", "AAAA"):
            continue
        rz, rp = reverse_zone_for(m, r["data"])
        if not rz:
            msgs.append("No reverse lookup zone exists for %s, so the pointer (PTR) record was not created." % r["data"])
            continue
        host = (zone + ".") if r["name"] == "@" else "%s.%s." % (r["name"], zone)
        rrecs = read_records(rz)
        rel = "@" if rp == rz["name"] else rp[:-len(rz["name"]) - 1]
        rrecs = [x for x in rrecs if not (x["type"] == "PTR" and x["name"] == rel)]
        rrecs.append({"name": rel, "ttl": r["ttl"], "type": "PTR", "data": host})
        write_zone(rz, rrecs)


def ad_records(zone, b, m):
    recs = ad_read(zone)
    keys = {rec_key(r) for r in recs}
    for d in b.get("delete", []):
        if d["type"] == "SOA":
            raise DnsError("The SOA record of an Active Directory zone is managed by Samba.")
        if rec_key(d) not in keys:
            raise DnsError("The record %s %s no longer exists. Refresh and try again." % (d["name"], d["type"]))
    adds = []
    for a in b.get("add", []):
        r = clean_record(a, zone)
        if r["type"] not in AD_TYPES:
            raise DnsError("Record type %s is not supported in Active Directory zones." % r["type"])
        if rec_key(r) in keys and not any(rec_key(r) == rec_key(d) for d in b.get("delete", [])):
            raise DnsError("The record %s %s %s already exists." % (r["name"], r["type"], r["data"]))
        others = [x for x in recs if x["name"].lower() == r["name"].lower()
                  and not any(rec_key(x) == rec_key(d) for d in b.get("delete", []))]
        if r["type"] == "CNAME" and others:
            raise DnsError("An alias (CNAME) cannot have the same name as another record ('%s')." % r["name"])
        if any(x["type"] == "CNAME" for x in others):
            raise DnsError("'%s' is already an alias (CNAME); it cannot have other records." % r["name"])
        adds.append(r)
    for d in b.get("delete", []):
        ad_change(zone, "delete", d)
    for r in adds:
        ad_change(zone, "add", r)
    msgs = []
    if b.get("ptr"):
        make_ptrs(m, zone, adds, msgs)
    return {"messages": msgs}
