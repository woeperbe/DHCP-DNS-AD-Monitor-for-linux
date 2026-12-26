"""
Import of a Windows Server DHCP export (PowerShell: Export-DhcpServer -File x.xml -Leases).
Parses the XML into the console's "scope" model so it can be previewed and applied.
"""
import ipaddress
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# Option codes Kea knows as standard DHCPv4 options and that make sense to carry over
# (code -> Kea option name).  Other codes are reported and skipped.
KNOWN = {
    2: "time-offset", 3: "routers", 4: "time-servers", 5: "name-servers", 6: "domain-name-servers",
    7: "log-servers", 9: "lpr-servers", 12: "host-name", 15: "domain-name", 19: "ip-forwarding",
    23: "default-ip-ttl", 26: "interface-mtu", 28: "broadcast-address", 31: "perform-router-discovery",
    33: "static-routes", 35: "arp-cache-timeout", 37: "default-tcp-ttl", 40: "nis-domain", 41: "nis-servers",
    42: "ntp-servers", 44: "netbios-name-servers", 45: "netbios-dd-server", 46: "netbios-node-type",
    47: "netbios-scope", 66: "tftp-server-name", 67: "boot-file-name", 69: "smtp-server", 70: "pop-server",
    119: "domain-search", 121: "classless-static-route", 150: None,
}
SILENT_SKIP = {1, 51, 58, 59, 81}          # mask, lease/T1/T2 (Kea derives these), FQDN
NOTES = {252: "Option 252 (WPAD proxy auto-config) is a Microsoft custom option; add it under Server/Scope Options as a custom option if you need it.",
         150: "Option 150 (TFTP server address, Cisco phones) is not a standard Kea option; add it as a custom option if you need it.",
         43: "Option 43 (vendor specific info) needs a vendor definition in Kea; add it manually if you need it."}


class ImportError_(Exception):
    pass


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _child(el, name):
    name = name.lower()
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _children(el, name):
    name = name.lower()
    return [c for c in el if _local(c.tag) == name]


def _text(el, name, default=""):
    c = _child(el, name) if el is not None else None
    return (c.text or "").strip() if c is not None and c.text else default


def parse_timespan(s):
    """'8.00:00:00' / '00:30:00' / '1.12:00:00' / 'Infinite' -> seconds."""
    s = (s or "").strip()
    if not s:
        return None
    if s.lower() in ("infinite", "unlimited"):
        return 4294967295
    m = re.fullmatch(r"(?:(\d+)\.)?(\d+):(\d+):(\d+)(?:\.\d+)?", s)
    if not m:
        return None
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def norm_client_id(cid):
    h = re.sub(r"[^0-9a-fA-F]", "", cid or "").lower()
    if len(h) == 14 and h.startswith("01"):     # hardware type 1 + MAC
        h = h[2:]
    if len(h) == 12:
        return ":".join(h[i:i + 2] for i in range(0, 12, 2)), None
    if h:
        return "", ":".join(h[i:i + 2] for i in range(0, len(h), 2))
    return "", None


def parse_options(container, where, notes):
    """Read <OptionValues><OptionValue> list -> Kea option-data entries."""
    out = []
    ov = _child(container, "OptionValues") if container is not None else None
    if ov is None:
        return out
    for o in _children(ov, "OptionValue"):
        try:
            code = int(_text(o, "OptionId"))
        except ValueError:
            continue
        if _text(o, "VendorClass") or _text(o, "UserClass") or _text(o, "PolicyName"):
            notes.append("%s: option %d for a vendor/user class or policy was skipped." % (where, code))
            continue
        vals = [(v.text or "").strip() for v in _children(o, "Value") if (v.text or "").strip()]
        if code in SILENT_SKIP or not vals:
            continue
        name = KNOWN.get(code)
        if not name:
            notes.append("%s: %s" % (where, NOTES.get(code, "option %d is not a standard option Kea knows and was skipped." % code)))
            continue
        if code == 46:      # node type: Windows writes 0x8
            vals = [str(int(vals[0], 0))]
        if code == 119:
            vals = [", ".join(vals)]
        out.append({"code": code, "name": name, "data": ", ".join(vals)})
    return out


def parse_dhcp_export(text):
    text = text.lstrip("\ufeff")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ImportError_("This is not a valid Windows DHCP export file (%s)." % e)
    v4 = None
    for el in root.iter():
        if _local(el.tag) == "ipv4":
            v4 = el
            break
    if v4 is None:
        raise ImportError_("No IPv4 section found. Create the file on the Windows server with:\n"
                           "Export-DhcpServer -File C:\\dhcp.xml -Leases")
    notes = []
    server_options = parse_options(v4, "Server options", notes)
    scopes = []
    sc_parent = _child(v4, "Scopes")
    for s in (_children(sc_parent, "Scope") if sc_parent is not None else []):
        sid = _text(s, "ScopeId")
        name = _text(s, "Name") or sid
        try:
            mask = _text(s, "SubnetMask")
            net = ipaddress.ip_network("%s/%s" % (sid, mask), strict=False)
            start, end = _text(s, "StartRange"), _text(s, "EndRange")
            ipaddress.IPv4Address(start); ipaddress.IPv4Address(end)
        except ValueError as e:
            notes.append("Scope %s skipped: %s" % (sid, e))
            continue
        where = "Scope %s" % sid
        lo, hi = int(ipaddress.IPv4Address(start)), int(ipaddress.IPv4Address(end))
        excl = []
        ex = _child(s, "ExclusionRanges")
        for r in (_children(ex, "IPRange") if ex is not None else []):
            a, b = _text(r, "StartRange"), _text(r, "EndRange") or _text(r, "StartRange")
            try:
                ai, bi = int(ipaddress.IPv4Address(a)), int(ipaddress.IPv4Address(b))
            except ValueError:
                continue
            ai, bi = max(ai, lo), min(bi, hi)
            if ai > bi:
                notes.append("%s: exclusion %s - %s is outside the range and was skipped." % (where, a, b))
                continue
            excl.append([str(ipaddress.IPv4Address(ai)), str(ipaddress.IPv4Address(bi))])
        res, macs, ips = [], set(), set()
        rp = _child(s, "Reservations")
        for r in (_children(rp, "Reservation") if rp is not None else []):
            ip = _text(r, "IPAddress")
            mac, cid = norm_client_id(_text(r, "ClientId"))
            rname = _text(r, "Name")
            try:
                if ipaddress.IPv4Address(ip) not in net:
                    raise ValueError
            except ValueError:
                notes.append("%s: reservation %s (%s) is not in the subnet and was skipped." % (where, rname, ip))
                continue
            key = mac or cid
            if not key:
                notes.append("%s: reservation %s has no client ID and was skipped." % (where, ip))
                continue
            if key in macs or ip in ips:
                notes.append("%s: duplicate reservation %s (%s) was skipped." % (where, ip, key))
                continue
            macs.add(key); ips.add(ip)
            ropts = parse_options(r, "Reservation %s" % ip, notes)
            extra = {}
            if cid:
                extra["client-id"] = cid
            if ropts:
                extra["option-data"] = ropts
            res.append({"ip": ip, "mac": mac, "name": rname.split(".")[0] if rname else "",
                        "description": _text(r, "Description"), "extra": extra})
        leases = []
        lp = _child(s, "Leases")
        now = datetime.now(timezone.utc).timestamp()
        for l in (_children(lp, "Lease") if lp is not None else []):
            state = _text(l, "AddressState").lower()
            if state and not state.startswith("active"):
                continue
            ip = _text(l, "IPAddress")
            mac, cid = norm_client_id(_text(l, "ClientId"))
            exp = _text(l, "LeaseExpiryTime")
            ts = None
            if exp:
                try:
                    e = exp.replace("Z", "+00:00")
                    e = re.sub(r"(\.\d{6})\d+", r"\1", e)
                    d = datetime.fromisoformat(e)
                    if d.tzinfo is None:
                        d = d.astimezone()   # Windows writes local time
                    ts = int(d.timestamp())
                except ValueError:
                    ts = None
            if ip in ips:
                continue            # reserved clients get their address anyway
            if not mac or (ts is not None and ts < now):
                continue
            leases.append({"ip": ip, "mac": mac, "hostname": _text(l, "HostName"), "expires": ts})
        lease = parse_timespan(_text(s, "LeaseDuration"))
        state = _text(s, "State").lower()
        scopes.append({
            "key": sid,
            "scope": {"name": name, "description": _text(s, "Description"), "start": start, "end": end,
                      "mask": str(net.netmask), "exclusions": excl, "lease": lease,
                      "active": not state.startswith("inactive"),
                      "options": parse_options(s, where, notes), "reservations": res},
            "subnet": str(net),
            "leases": leases,
        })
    if not scopes:
        notes.append("The file contains no IPv4 scopes.")
    return {"server_options": server_options, "scopes": scopes, "notes": notes}
