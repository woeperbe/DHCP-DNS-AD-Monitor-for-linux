"""
Active Directory Users and Computers backend for kea-manager.

Works on a Samba AD domain controller: reads the directory straight from the
local sam.ldb with ldbsearch, and changes it with ldbmodify / ldbrename /
ldbdel / samba-tool. Every change goes through Samba's own database modules,
so it replicates to the other DCs like any change made with Windows tools.
"""
import base64
import os
import re
import subprocess
import time

SMB_CONF = "/etc/samba/smb.conf"


class AdError(Exception):
    pass


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _smbconf():
    out = {}
    try:
        with open(SMB_CONF) as f:
            sect = ""
            for line in f:
                line = line.strip()
                if not line or line[0] in "#;":
                    continue
                if line.startswith("["):
                    sect = line.strip("[]").lower()
                    continue
                if sect == "global" and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip().lower()] = v.strip()
    except OSError:
        pass
    return out


def _conf():
    c = _smbconf()
    priv = c.get("private dir", "/var/lib/samba/private")
    return {
        "realm": c.get("realm", "").lower(),
        "netbios": c.get("workgroup", "").upper(),
        "role": c.get("server role", "").lower(),
        "sam": os.path.join(priv, "sam.ldb"),
    }


def is_dc():
    c = _conf()
    return "domain controller" in c["role"] and os.path.exists(c["sam"])


def domain_dn():
    realm = _conf()["realm"]
    if not realm:
        raise AdError("This server has no Samba AD realm configured.")
    return ",".join("DC=" + p for p in realm.split("."))


def _run(cmd, inp=None, timeout=60):
    try:
        p = subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise AdError("%s is not installed on this server." % cmd[0])
    except subprocess.TimeoutExpired:
        raise AdError("%s took too long." % cmd[0])
    if p.returncode != 0:
        msg = (p.stderr or p.stdout or "").strip()
        msg = "\n".join(l for l in msg.splitlines() if "setproctitle" not in l and "insecure" not in l.lower())
        raise AdError(_friendly(msg) or "%s failed" % cmd[0])
    return p.stdout


def _friendly(msg):
    m = msg
    if "check_password_restrictions" in m or "password is too short" in m.lower() or "complexity" in m.lower():
        return ("The password does not meet the domain's password rules: at least 7 characters, "
                "with three of: uppercase, lowercase, digits, symbols, and not containing the user name.")
    if "Entry already exists" in m or "already exists" in m:
        return "An object with that name already exists."
    if "ERR_NO_SUCH_OBJECT" in m or "No such object" in m:
        return "The object no longer exists. Press F5 to refresh."
    if "ERR_NOT_ALLOWED_ON_NON_LEAF" in m or "non-leaf" in m.lower() or "Subtree_Delete" in m:
        return "This container is not empty. Move or delete the objects in it first."
    for line in m.splitlines():
        if line.startswith("ERROR"):
            return line.replace("ERROR:", "").replace("ERROR", "").strip(" :")
    return m.splitlines()[-1] if m else m


def _check_dn(dn):
    if not isinstance(dn, str) or not dn or dn.startswith("-") or "\n" in dn or "\r" in dn:
        raise AdError("Invalid object path.")
    if not dn.lower().endswith(domain_dn().lower()):
        raise AdError("The object is outside this domain.")
    return dn


NAME_RE = re.compile(r"^[^\-\s\"/\\\[\]:;|=,+*?<>@][^\"/\\\[\]:;|=,+*?<>@]{0,63}$")


def _check_name(n, what="name"):
    if not isinstance(n, str) or not NAME_RE.match(n.strip()) or n.strip() != n:
        raise AdError("Invalid %s: avoid spaces at the start or end and the characters \" / \\ [ ] : ; | = , + * ? < > @" % what)
    return n


def _rdn_value(v):
    out = ""
    for i, ch in enumerate(v):
        if ch in ',+"\\<>;=' or (ch == "#" and i == 0) or (ch == " " and i in (0, len(v) - 1)):
            out += "\\" + ch
        else:
            out += ch
    return out


def _ldif_val(attr, v):
    v = str(v)
    if v and all(32 <= ord(c) < 127 for c in v) and v[0] not in " :<" and v[-1] != " ":
        return "%s: %s\n" % (attr, v)
    return "%s:: %s\n" % (attr, base64.b64encode(v.encode()).decode())


def _sam():
    return _conf()["sam"]


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------
ATTRS = ["objectClass", "name", "cn", "distinguishedName", "sAMAccountName", "userPrincipalName",
         "givenName", "sn", "initials", "displayName", "description", "mail", "telephoneNumber",
         "title", "department", "company", "physicalDeliveryOfficeName", "streetAddress", "l",
         "userAccountControl", "lockoutTime", "accountExpires", "pwdLastSet", "lastLogonTimestamp",
         "memberOf", "member", "groupType", "primaryGroupID", "dNSHostName", "operatingSystem",
         "operatingSystemVersion", "whenCreated", "whenChanged", "isCriticalSystemObject",
         "showInAdvancedViewOnly", "managedBy", "homeDirectory", "homeDrive", "scriptPath",
         "profilePath", "badPwdCount"]
MULTI = {"objectclass", "memberof", "member"}


def _parse_ldif(text):
    recs, cur, lines = [], None, []
    for raw in text.splitlines():
        if raw.startswith(" ") and lines:
            lines[-1] += raw[1:]
            continue
        lines.append(raw)
    for line in lines:
        if line.startswith("#"):
            continue
        if not line.strip():
            if cur:
                recs.append(cur)
            cur = None
            continue
        m = re.match(r"^([A-Za-z0-9;\-]+)(::?) ?(.*)$", line)
        if not m:
            continue
        k, sep, v = m.group(1), m.group(2), m.group(3)
        if sep == "::":
            try:
                v = base64.b64decode(v).decode("utf-8", "replace")
            except Exception:
                v = ""
        k = k.split(";")[0].lower()
        if k == "dn":
            if cur:
                recs.append(cur)
            cur = {"dn": v}
            continue
        if cur is None:
            continue
        if k in MULTI:
            cur.setdefault(k, []).append(v)
        else:
            cur[k] = v
    if cur:
        recs.append(cur)
    return recs


def search(base, scope="one", flt="(objectClass=*)", attrs=None):
    out = _run(["ldbsearch", "-H", _sam(), "-b", base, "-s", scope, flt] + (attrs or ATTRS))
    return _parse_ldif(out)


FILETIME_NEVER = (0, 9223372036854775807)


def _ft(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    if n in FILETIME_NEVER:
        return None
    return int(n / 10_000_000 - 11644473600)


def _gt(v):
    m = re.match(r"(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)", v or "")
    if not m:
        return None
    import calendar
    return calendar.timegm(tuple(int(x) for x in m.groups()) + (0, 0, 0))


def _kind(r):
    oc = [x.lower() for x in r.get("objectclass", [])]
    if "computer" in oc:
        return "computer"
    if "user" in oc:
        return "user"
    if "group" in oc:
        return "group"
    if "organizationalunit" in oc:
        return "ou"
    if "builtindomain" in oc:
        return "builtin"
    if "foreignsecurityprincipal" in oc:
        return "fsp"
    if "container" in oc or "msds-quotacontainer" in oc:
        return "container"
    return oc[-1] if oc else "object"


def _uac(r):
    try:
        return int(r.get("useraccountcontrol", "0"))
    except ValueError:
        return 0


def _gtype(r):
    try:
        g = int(r.get("grouptype", "0"))
    except ValueError:
        g = 0
    g &= 0xFFFFFFFF
    scope = "Domain local" if g & 0x4 else "Universal" if g & 0x8 else "Global" if g & 0x2 else "Builtin local" if g & 0x1 else ""
    return scope, ("Security" if g & 0x80000000 else "Distribution")


def summary(r):
    k = _kind(r)
    uac = _uac(r)
    s = {"dn": r["dn"], "name": r.get("name") or r.get("cn") or r["dn"].split(",")[0].split("=", 1)[-1],
         "kind": k, "description": r.get("description", ""),
         "critical": r.get("iscriticalsystemobject", "").upper() == "TRUE"}
    if k in ("user", "computer"):
        lock = _ft(r.get("lockouttime")) if r.get("lockouttime", "0") != "0" else None
        s.update({"sam": r.get("samaccountname", ""), "disabled": bool(uac & 0x2),
                  "locked": bool(lock), "dc": bool(uac & 0x2000)})
    if k == "user":
        s.update({"upn": r.get("userprincipalname", ""), "mail": r.get("mail", ""),
                  "display": r.get("displayname", "")})
    if k == "computer":
        s.update({"dns": r.get("dnshostname", ""), "os": r.get("operatingsystem", ""),
                  "osver": r.get("operatingsystemversion", "")})
    if k == "group":
        sc, ty = _gtype(r)
        s.update({"sam": r.get("samaccountname", ""), "scope": sc, "gtype": ty})
    return s


def _visible(r):
    return r.get("showinadvancedviewonly", "").upper() != "TRUE"


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
def api_overview(app_version, hostname, fqdn):
    c = _conf()
    o = {"app_version": app_version, "hostname": hostname, "fqdn": fqdn, "is_dc": is_dc(),
         "realm": c["realm"], "netbios": c["netbios"]}
    if not o["is_dc"]:
        o["error_msg"] = "This server is not a Samba Active Directory domain controller."
        return o
    o["domain_dn"] = domain_dn()
    try:
        dcs = search("OU=Domain Controllers," + o["domain_dn"], "one", "(objectClass=computer)", ["dNSHostName", "name"])
        o["dcs"] = sorted(r.get("dnshostname") or r.get("name", "") for r in dcs)
    except AdError:
        o["dcs"] = []
    return o


def api_tree():
    base = domain_dn()
    recs = search(base, "sub",
                  "(&(|(objectClass=organizationalUnit)(objectClass=container)(objectClass=builtinDomain))"
                  "(!(showInAdvancedViewOnly=TRUE)))",
                  ["objectClass", "name", "description", "showInAdvancedViewOnly", "isCriticalSystemObject"])
    out = []
    for r in recs:
        if r["dn"].lower() == base.lower() or not _visible(r):
            continue
        parent = _parent(r["dn"])
        out.append({"dn": r["dn"], "name": r.get("name", ""), "kind": _kind(r), "parent": parent,
                    "description": r.get("description", ""),
                    "critical": r.get("iscriticalsystemobject", "").upper() == "TRUE"})
    return {"domain_dn": base, "containers": out}


def api_list(dn):
    _check_dn(dn)
    recs = search(dn, "one")
    return {"dn": dn, "items": [summary(r) for r in recs if _visible(r)]}


def api_search(q, kind=""):
    q = (q or "").strip()
    if not q or len(q) > 64:
        raise AdError("Type a name to search for.")
    base = {"user": "(&(objectClass=user)(!(objectClass=computer)))", "group": "(objectClass=group)"}.get(
        kind, "(|(objectClass=user)(objectClass=group))")
    if q == "*":
        flt = base
    else:
        v = _esc_f(q)
        flt = "(&%s(|(name=*%s*)(sAMAccountName=*%s*)(displayName=*%s*)(mail=*%s*)(description=*%s*)))" % ((base,) + (v,) * 5)
    recs = search(domain_dn(), "sub", flt)
    return {"items": [summary(r) for r in recs if _visible(r)][:1000]}


def api_object(dn):
    _check_dn(dn)
    recs = search(dn, "base")
    if not recs:
        raise AdError("The object no longer exists. Press F5 to refresh.")
    r = recs[0]
    s = summary(r)
    uac = _uac(r)
    s["attrs"] = {k: r.get(k.lower(), "") for k in
                  ["givenName", "sn", "initials", "displayName", "description", "mail", "telephoneNumber",
                   "title", "department", "company", "physicalDeliveryOfficeName", "streetAddress", "l",
                   "homeDirectory", "homeDrive", "scriptPath", "profilePath", "userPrincipalName",
                   "sAMAccountName", "dNSHostName", "operatingSystem", "operatingSystemVersion"]}
    s["never_expires_pwd"] = bool(uac & 0x10000)
    s["account_expires"] = _ft(r.get("accountexpires"))
    s["pwd_last_set"] = r.get("pwdlastset", "")
    s["must_change"] = r.get("pwdlastset", "x") == "0"
    s["last_logon"] = _ft(r.get("lastlogontimestamp"))
    s["created"] = _gt(r.get("whencreated"))
    s["changed"] = _gt(r.get("whenchanged"))
    s["bad_pwd"] = r.get("badpwdcount", "0")
    names = {}

    def nm(d):
        if d not in names:
            names[d] = d.split(",")[0].split("=", 1)[-1].replace("\\", "")
        return names[d]
    s["member_of"] = sorted(({"dn": d, "name": nm(d)} for d in r.get("memberof", [])), key=lambda x: x["name"].lower())
    s["members"] = sorted(({"dn": d, "name": nm(d)} for d in r.get("member", [])), key=lambda x: x["name"].lower())
    if s["kind"] == "group":
        s["scope"], s["gtype"] = _gtype(r)
    pg = r.get("primarygroupid")
    if pg:
        try:
            dsid = search(domain_dn(), "base", "(objectClass=*)", ["objectSid"])[0].get("objectsid", "")
            g = search(domain_dn(), "sub", "(objectSid=%s-%d)" % (dsid, int(pg)), ["name"]) if dsid.startswith("S-") else []
            s["primary_group"] = g[0].get("name", "") if g else ""
        except (AdError, ValueError):
            s["primary_group"] = ""
    return s


# ---- changes --------------------------------------------------------------
def _modify(dn, changes):
    """changes: list of (op, attr, [values]) with op in replace/add/delete"""
    _check_dn(dn)
    ldif = _ldif_val("dn", dn) + "changetype: modify\n"
    for op, attr, vals in changes:
        ldif += "%s: %s\n" % (op, attr)
        for v in vals:
            ldif += _ldif_val(attr, v)
        ldif += "-\n"
    _run(["ldbmodify", "-H", _sam()], inp=ldif)


EDITABLE = {"givenName", "sn", "initials", "displayName", "description", "mail", "telephoneNumber",
            "title", "department", "company", "physicalDeliveryOfficeName", "streetAddress", "l",
            "homeDirectory", "homeDrive", "scriptPath", "profilePath"}


def _rel(container_dn):
    base = domain_dn()
    if container_dn.lower() == base.lower():
        return ""
    return container_dn[: -(len(base) + 1)]


def _guard_delete(dn):
    r = search(dn, "base", "(objectClass=*)", ["isCriticalSystemObject", "userAccountControl", "objectClass", "systemFlags"])
    if not r:
        raise AdError("The object no longer exists.")
    r = r[0]
    if r.get("iscriticalsystemobject", "").upper() == "TRUE":
        raise AdError("This is a built-in object that Active Directory needs. It cannot be deleted.")
    try:
        if int(r.get("systemflags", "0")) & 0x80000000:
            raise AdError("This object is protected from deletion.")
    except ValueError:
        pass
    if _uac(r) & 0x2000:
        raise AdError("This is a domain controller. Demote it with samba-tool domain demote instead.")


def api_op(b):
    op = b.get("op", "")
    st = ["samba-tool"]
    H = ["-H", _sam()]
    if op == "user-create":
        sam = _check_name(b.get("sam", ""), "user logon name")
        pw = b.get("password", "")
        if not pw or "\n" in pw:
            raise AdError("Enter a password.")
        cdn = _check_dn(b.get("container") or "CN=Users," + domain_dn())
        cmd = st + ["user", "create", sam, pw] + H
        for k, opt in (("given", "--given-name"), ("sn", "--surname"), ("initials", "--initials"),
                       ("mail", "--mail-address"), ("description", "--description"),
                       ("phone", "--telephone-number")):
            v = (b.get(k) or "").strip()
            if v:
                if "\n" in v or v.startswith("-"):
                    raise AdError("Invalid value for %s." % k)
                cmd.append("%s=%s" % (opt, v))
        rel = _rel(cdn)
        if rel and rel.lower() != "cn=users":
            cmd.append("--userou=" + rel)
        if b.get("must_change"):
            cmd.append("--must-change-at-next-login")
        _run(cmd)
        r = search(domain_dn(), "sub", "(sAMAccountName=%s)" % _esc_f(sam), ["userAccountControl", "distinguishedName"])
        if r:
            dn = r[0]["dn"]
            ch = []
            disp = (b.get("display") or "").strip()
            if disp:
                ch.append(("replace", "displayName", [disp]))
            uac = _uac(r[0])
            nu = uac
            if b.get("never_expires"):
                nu |= 0x10000
            if b.get("disabled"):
                nu |= 0x2
            if nu != uac:
                ch.append(("replace", "userAccountControl", [str(nu)]))
            if ch:
                _modify(dn, ch)
            return {"dn": dn}
        return {}
    if op == "user-password":
        dn = _check_dn(b.get("dn", ""))
        sam = _sam_of(dn)
        pw = b.get("password", "")
        if not pw or "\n" in pw:
            raise AdError("Enter a password.")
        cmd = st + ["user", "setpassword", sam, "--newpassword=" + pw] + H
        if b.get("must_change"):
            cmd.append("--must-change-at-next-login")
        _run(cmd)
        if b.get("unlock"):
            _modify(dn, [("replace", "lockoutTime", ["0"])])
        return {}
    if op in ("enable", "disable"):
        dn = _check_dn(b.get("dn", ""))
        r = search(dn, "base", "(objectClass=*)", ["userAccountControl"])
        if not r:
            raise AdError("The object no longer exists.")
        uac = _uac(r[0])
        if op == "disable" and uac & 0x2000:
            raise AdError("A domain controller account cannot be disabled.")
        nu = (uac | 0x2) if op == "disable" else (uac & ~0x2)
        if nu != uac:
            _modify(dn, [("replace", "userAccountControl", [str(nu)])])
        return {}
    if op == "unlock":
        _modify(_check_dn(b.get("dn", "")), [("replace", "lockoutTime", ["0"])])
        return {}
    if op == "modify":
        dn = _check_dn(b.get("dn", ""))
        ch = []
        for k, v in (b.get("attrs") or {}).items():
            if k not in EDITABLE:
                raise AdError("Attribute %s cannot be changed here." % k)
            v = (v or "").strip()
            if "\n" in v:
                raise AdError("Line breaks are not allowed in %s." % k)
            ch.append(("replace", k, [v] if v else []))
        acct = b.get("account")
        if acct:
            r = search(dn, "base", "(objectClass=*)", ["userAccountControl"])
            uac = _uac(r[0]) if r else 0
            nu = uac
            nu = (nu | 0x10000) if acct.get("never_expires") else (nu & ~0x10000)
            nu = (nu | 0x2) if acct.get("disabled") else (nu & ~0x2)
            if nu & 0x2000 and nu & 0x2:
                raise AdError("A domain controller account cannot be disabled.")
            if nu != uac:
                ch.append(("replace", "userAccountControl", [str(nu)]))
            if acct.get("must_change") is not None:
                if acct["must_change"]:
                    if nu & 0x10000:
                        raise AdError("'User must change password at next logon' cannot be combined with 'Password never expires'.")
                    ch.append(("replace", "pwdLastSet", ["0"]))
                elif b.get("was_must_change"):
                    ch.append(("replace", "pwdLastSet", ["-1"]))
            if "expires" in acct:
                e = acct["expires"]
                ft = "9223372036854775807" if not e else str(int((int(e) + 11644473600) * 10_000_000))
                ch.append(("replace", "accountExpires", [ft]))
            if acct.get("unlock"):
                ch.append(("replace", "lockoutTime", ["0"]))
        if ch:
            _modify(dn, ch)
        return {}
    if op == "members-add" or op == "members-remove":
        gdn = _check_dn(b.get("group", ""))
        dns_ = [_check_dn(d) for d in b.get("members", [])]
        if not dns_:
            return {}
        cur = search(gdn, "base", "(objectClass=group)", ["member"])
        if not cur:
            raise AdError("The group no longer exists.")
        have = {d.lower() for d in cur[0].get("member", [])}
        if op == "members-add":
            todo = [d for d in dns_ if d.lower() not in have]
            if todo:
                _modify(gdn, [("add", "member", todo)])
        else:
            todo = [d for d in dns_ if d.lower() in have]
            if todo:
                _modify(gdn, [("delete", "member", todo)])
        return {}
    if op == "group-create":
        name = _check_name(b.get("name", ""), "group name")
        cdn = _check_dn(b.get("container") or "CN=Users," + domain_dn())
        cmd = st + ["group", "add", name] + H
        scope = b.get("scope", "Global")
        if scope not in ("Global", "Domain", "Universal"):
            raise AdError("Invalid group scope.")
        cmd.append("--group-scope=" + scope)
        gt = b.get("gtype", "Security")
        if gt not in ("Security", "Distribution"):
            raise AdError("Invalid group type.")
        cmd.append("--group-type=" + gt)
        d = (b.get("description") or "").strip()
        if d:
            if "\n" in d or d.startswith("-"):
                raise AdError("Invalid description.")
            cmd.append("--description=" + d)
        rel = _rel(cdn)
        if rel and rel.lower() != "cn=users":
            cmd.append("--groupou=" + rel)
        _run(cmd)
        return {}
    if op == "ou-create":
        name = _check_name(b.get("name", ""), "name")
        parent = _check_dn(b.get("container") or domain_dn())
        dn = "OU=%s,%s" % (_rdn_value(name), parent)
        ldif = _ldif_val("dn", dn) + "objectClass: organizationalUnit\n" + _ldif_val("ou", name)
        d = (b.get("description") or "").strip()
        if d:
            ldif += _ldif_val("description", d)
        _run(["ldbadd", "-H", _sam()], inp=ldif)
        return {"dn": dn}
    if op == "delete":
        out = []
        for dn in b.get("dns", []):
            _check_dn(dn)
            _guard_delete(dn)
            _run(["ldbdel", "-H", _sam(), dn])
            out.append(dn)
        return {"deleted": out}
    if op == "move":
        target = _check_dn(b.get("target", ""))
        for dn in b.get("dns", []):
            _check_dn(dn)
            r = search(dn, "base", "(objectClass=*)", ["isCriticalSystemObject"])
            if r and r[0].get("iscriticalsystemobject", "").upper() == "TRUE" and _kind(r[0]) in ("container", "builtin"):
                raise AdError("Built-in containers cannot be moved.")
            rdn = _split_rdn(dn)
            if target.lower() == _parent(dn).lower():
                continue
            if target.lower().endswith(dn.lower()):
                raise AdError("An object cannot be moved into itself.")
            _run(["ldbrename", "-H", _sam(), dn, rdn + "," + target])
        return {}
    if op == "rename":
        dn = _check_dn(b.get("dn", ""))
        name = _check_name(b.get("name", ""), "name")
        rdn = _split_rdn(dn)
        attr = rdn.split("=", 1)[0]
        if attr.upper() not in ("CN", "OU"):
            raise AdError("This object cannot be renamed.")
        new = "%s=%s,%s" % (attr, _rdn_value(name), _parent(dn))
        _run(["ldbrename", "-H", _sam(), dn, new])
        return {"dn": new}
    raise AdError("Unknown operation.")


def _split_rdn(dn):
    # first RDN, honouring escaped commas
    i = 0
    while i < len(dn):
        if dn[i] == "\\":
            i += 2
            continue
        if dn[i] == ",":
            return dn[:i]
        i += 1
    return dn


def _parent(dn):
    return dn[len(_split_rdn(dn)) + 1:]


def _esc_f(v):
    return re.sub(r"([\\*()\x00])", lambda m: "\\%02x" % ord(m.group(1)), v)


def _sam_of(dn):
    r = search(dn, "base", "(objectClass=*)", ["sAMAccountName"])
    if not r or not r[0].get("samaccountname"):
        raise AdError("The account no longer exists.")
    s = r[0]["samaccountname"]
    if s.startswith("-"):
        raise AdError("Unsupported account name.")
    return s
