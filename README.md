# DHCP, DNS & AD Monitor for Linux

A web console that manages a **DHCP server (ISC Kea)**, a **DNS server (BIND 9)** and a **Samba Active Directory domain** on Ubuntu. It looks and works like the Windows Server consoles: **DHCP**, **DNS Manager** and **Active Directory Users and Computers**, with a tree on the left, lists on the right, right-click menus, wizards and property sheets. On top of that it has a **System Status** control panel, an **Updates** page for apt updates on all your servers, and a dark mode.

Console buttons: `DHCP | DNS | AD | Status | Updates`

- **DHCP**: scopes, pools, exclusions, reservations, leases, options, statistics, failover between two servers, import from Windows
- **DNS**: zones, records, subdomain folders, secondary zones and zone transfers, conditional forwarders, Active Directory-integrated zones, import from Windows
- **AD**: users, groups, organizational units, password resets, enable/disable/unlock, group membership, search
- **Status**: services, disks, time, AD replication, SYSVOL, DNS serials, DHCP failover and domain member servers at a glance
- **Updates**: apt update / upgrade / restart for an editable list of servers (through the console or over ssh)

Plain Python 3 standard library, no extra packages; it talks to Kea, BIND and Samba with their own tools.

An example of a complete setup: two domain controllers with DHCP failover and a Samba file server.

![System schematic](docs/system-schematic.png)

The full page with explanations, failure scenarios, ports and backups: [docs/system-schematic.html](https://htmlpreview.github.io/?https://github.com/woeperbe/DHCP-DNS-AD-Monitor-for-linux/blob/main/docs/system-schematic.html).

It runs on the server itself. You open it from any browser on your network.

## Install

On the Ubuntu server (24.04 or 26.04):

```bash
git clone https://github.com/woeperbe/DHCP-DNS-AD-Monitor-for-linux.git
cd DHCP-DNS-AD-Monitor-for-linux
sudo bash install.sh
```

To update later: `git pull`, then `./update-servers.sh` (see below).

The installer:

1. installs `kea-dhcp4-server`, `kea-dhcp-ddns-server` and `bind9`
2. asks which network interface DHCP should serve and which upstream DNS servers to forward to (your router is the default)
3. writes a clean starter config. Your old files are kept as `*.orig-<date>`.
4. creates a secure key so DHCP can register clients in DNS
5. asks for a console password and starts everything

Then browse to **`http://<server-ip>`** (port 80; if another web server already uses port 80, the installer picks 8067 instead).

> **Before you go live:** give the server a **static IP address** (netplan), and **switch off the DHCP server in your router**. Only one DHCP server should answer on a network.

## Quick start (same steps as on Windows)

**DNS console** (switch at the top: `DHCP | DNS`)
1. Right-click **Forward Lookup Zones** › *New Zone…* › Primary › name `home.lan` › *Allow only secure dynamic updates*.
2. Right-click **Reverse Lookup Zones** › *New Zone…* › Network ID `192.168.1`. Choose secure updates here too.
3. Add records yourself with right-click on a zone › *New Host (A or AAAA)…*. Tick *Create associated pointer (PTR) record* to fill in the reverse zone as well.

**DHCP console**
1. Right-click **IPv4** › *New Scope…*. The wizard asks for name, range, exclusions, lease duration, router, DNS domain/servers, and whether to activate. Enter **this server's IP** as the DNS server.
2. **IPv4 › Properties › DNS tab** › *Enable DNS dynamic updates*, domain `home.lan`. DHCP clients then appear in the DNS zone automatically.

## Active Directory zones (Samba AD DC)

When the server is a Samba AD domain controller linked to BIND (`--dns-backend=BIND9_DLZ`), the AD zones, such as `woeper.lan` and `_msdcs.woeper.lan`, appear under Forward Lookup Zones as **Active Directory-Integrated Primary**, with the familiar folders (`_sites`, `_tcp`, `dc`, `gc`…). You can view, add, edit and delete A, AAAA, CNAME, MX, NS, PTR, TXT and SRV records. They're written straight into AD through `samba-tool` using the DC's machine account. The SOA and the zone itself are maintained by Samba.

The console reads AD zones by zone transfer from the server itself. For this it adds `dns zone transfer clients allow = 127.0.0.1, ::1` to `/etc/samba/smb.conf`, which only allows the server itself. After that line has been added, restart named once.

## Active Directory Users and Computers (AD button)

On a Samba AD domain controller, the **AD** button in the title bar opens a console like Windows' *Active Directory Users and Computers*:

- Browse the domain: Builtin, Computers, Domain Controllers, Users and your own organizational units.
- **New** user, group or organizational unit (right-click a container, or the toolbar buttons).
- Right-click a user: **Reset Password**, **Disable/Enable Account**, **Unlock Account**, **Add to a group**, **Move**, **Rename**, **Delete**, **Properties** (General, Account, Profile, Organization, Member Of, Object).
- Groups: edit members and "member of"; computers: description, OS and groups.
- **Find** (magnifier) searches names, logon names, e-mail and descriptions.

Changes are written on the DC the console runs on and replicate to the other DC automatically. Built-in objects (Administrator, krbtgt, Domain Admins, domain controllers) cannot be deleted from the console.

## System Status (Status button)

The **Status** button opens a control panel that checks every server in the console, and the connections between them, every minute:

- **Servers**: console reachable, services (Samba AD, BIND, Kea DHCP, DHCP-DDNS, chrony), disks, memory, load, clock offset, last AD backup.
- **Connections**: AD content identical on both DCs, replication partners without failures, SYSVOL copy identical, DNS secondary zones on the same serial as the primary, DHCP failover state and config sync, clocks in step, console versions equal.
- **Domain members**: member servers (wprsvr1) reachable with file sharing answering, and every workstation's machine password age (an old one means the PC lost its trust with the domain).

Green = OK, orange = warning, red = problem. Click a server tile for its details.

## Updates (Updates button)

The **Updates** button installs Ubuntu package updates on your servers.

- **Install updates**: per server the number of waiting updates (and how many are security updates), whether a restart is needed, and buttons **Check**, **Install updates**, **Restart** and **Log** (live output). **Install updates on all servers, one at a time** does them in turn, the console's own server last, and stops if one fails.
- **Server list**: add, remove and reorder the servers. Servers running this console (dns1, dns2) are reached through their console; other Ubuntu/Debian servers (wprsvr1) over ssh as root from the console's server. Allow that once with `ssh-copy-id root@wprsvr1.woeper.lan` on dns1, then press **Test**.

Install updates runs `apt update`, `apt upgrade` (with new packages) and `apt autoremove`, keeping existing configuration files. Each job runs in its own systemd unit, so it keeps going when packages restart services or the page is closed. Release upgrades (e.g. to Ubuntu 26.04) are never done here. The list is stored in /etc/kea-manager/updates.json.

## Dark mode

Click the moon / sun icon at the top right (next to Sign out) to switch between light and dark, or choose **View › Theme**: Light, Dark, or *Same as Windows / browser* (the default, follows your system setting). The choice is remembered per browser.

## Subdomain folders

As in Windows DNS Manager, records like `outside.sensor` appear as `outside` inside a **sensor** folder under the zone, both in the tree and in the list. Folders nest (`_msdcs › dc › _tcp`). Right-click a folder to create records directly in that subdomain, or to delete the whole subdomain. A record with the folder's own name shows as *(same as parent folder)*.

## Updating both servers at once

Put the new `kea-manager.zip` on DNS1 (e.g. in `/root`) and run:

```bash
cd /root && python3 -m zipfile -e kea-manager.zip . && bash kea-manager/update-servers.sh 192.168.1.3 192.168.1.4
```

The script updates the server it runs on directly and the others over SSH (as root; set `SSH_USER=` for another account with sudo). It replaces only the console program and restarts the console service. Kea and BIND keep running, and configuration, zones and leases aren't touched. It keeps a backup of the previous program in `/var/lib/kea-manager/program-backups/` and puts it back automatically if the new version doesn't start. Run `ssh-copy-id root@192.168.1.4` once so you don't have to type a password each time.

To move the web console to another port at the same time (for example from 8067 to 80), run it on all servers together:

```bash
PORT=80 bash kea-manager/update-servers.sh 192.168.1.3 192.168.1.4
```

This checks that the port is free on each server first, and updates the addresses the servers saved for each other (failover partner, added servers).

For a brand-new server, use `install.sh` instead.

## Moving from a Windows server

You can import your existing Windows DHCP and DNS setup in one go.

**DHCP:** on the Windows server, open PowerShell as Administrator and run:

```powershell
Export-DhcpServer -File C:\dhcp-export.xml -Leases
```

In the console, right-click the server or **IPv4** › *Import from Windows DHCP…*, then choose the file. A preview lists every scope with its reservations, options and leases, and any problems. Tick what you want and click **Import**. Scopes, exclusions, reservations (including their own options), scope and server options, lease durations, active/inactive state and the current leases come across, so clients keep their addresses.

Not imported: options tied to a vendor or user class or to a policy, failover settings, and Microsoft-only options such as 252 (WPAD). The preview lists every item that won't come across. Scopes that overlap an existing scope are left unticked.

**DNS:** on the Windows server, export each zone (Command Prompt as Administrator):

```
dnscmd /ZoneExport corp.lan corp.lan.dns
dnscmd /ZoneExport 1.168.192.in-addr.arpa 1.168.192.in-addr.arpa.dns
```

The files appear in `C:\Windows\System32\dns\`. In the DNS console, right-click **Forward Lookup Zones** › *Import Zones from Windows…* and select all the files at once. Aging stamps and WINS records are removed automatically. By default this server replaces the Windows server as the zone's name server. Forwarders aren't part of a zone export, so set them under server › *Properties* › *Forwarders*.

**After importing, stop the Windows DHCP service** (and later DNS), so two servers don't hand out addresses at the same time.

## Several servers in one console

As on Windows (*Add Server…* in DHCP, *Connect to DNS Server…* in DNS Manager), one console can show several servers side by side in the tree:

- Your **failover partner appears automatically**.
- Add any other server running DHCP/DNS Manager with right-click **DHCP** (or **DNS**) › *Add Server…*. Enter its address and console password. The password is used once; after that the servers use a generated key.
- Everything you do under a server's branch (scopes, leases, zones, records, service start/stop, logs) runs on that server. You only need to sign in to one console.
- An unreachable server shows a red mark and "cannot connect". It reappears when it's back (F5).
- Right-click an added server › *Remove from Console* removes it from the list only. Nothing changes on that server.

## DHCP failover (two servers)

This works like Windows DHCP Failover. Two servers share their leases continuously and keep the same scopes, options and reservations. If one stops, the other serves every client.

1. Install this package on the second server as well (`sudo bash install.sh`) and choose a console password there. Give both servers a static IP.
2. On the first server, right-click **IPv4** › *Configure Failover…*. Enter the second server's IP and its console password.
3. Choose **Load balance** (both answer, 50/50) or **Hot standby** (this server answers, the partner takes over only when it's down), and set the takeover delay (default 60 s).

What happens:

- The partner receives all scopes, reservations and options from this server (its own scopes are replaced), plus the DHCP→DNS key.
- From then on, a change made on **either** console is copied to the other automatically. *Replicate Now* forces a copy.
- Leases are shared continuously by Kea's high-availability module, which also synchronizes existing leases at startup.
- Deleting a lease on one server also deletes it on the partner.
- If a server is unreachable for longer than the takeover delay, the other one enters *Partner down* and serves everyone. When the first one comes back, they resynchronize and return to normal automatically.
- The partner's DHCP→DNS registrations go to the server that holds the dynamic zones.
- Status is shown under IPv4 › Properties › **Failover** and in the status bar.
- **Delete Failover** removes the relationship and, as on Windows, removes the scopes from the partner.

The servers talk on TCP port **8001** (lease sync) and the console port (**80**). If `ufw` is active, both ports are opened automatically for the partner only. This traffic isn't encrypted, so use it on your own network.

A secondary zone in the DNS console shows its records (read-only) and a banner: **In sync** (same serial as the master), **Out of date**, or **Cannot reach the master**, plus the recent transfer log. Right-click it for **Transfer from Master** (check for changes now) and **Reload from Master** (fetch the whole zone again). On the master, the zone's *Zone Transfers* tab lists the recent transfers and notifies. Under **Global Logs** you'll find *DNS Events* and *DHCP DNS Updates*, both with a search box.

For DNS redundancy, use secondary zones on the second server (DNS console › New Zone › *Secondary zone*, and allow zone transfers on the primary).

## What you can do

| DHCP console | DNS console |
|---|---|
| Scopes: create (wizard), edit, activate/deactivate, delete | Forward & reverse zones (wizard), primary or secondary |
| Address pool, exclusion ranges | Host (A/AAAA), Alias (CNAME), MX, PTR, TXT, SRV, NS, CAA |
| Address leases: view, delete, **Add to Reservation** | Auto-create / update PTR records |
| Reservations (name, IP, MAC, description) | SOA properties, name servers, zone transfers & notify |
| Scope and server options (router, DNS, domain, NTP, WINS, PXE boot, static routes, custom codes…) | Dynamic updates: secure (DHCP only) / nonsecure / none |
| Server bindings (interfaces), default lease, authoritative | Conditional forwarders |
| DNS dynamic update settings (DHCP → DNS) | Server: forwarders, listen interfaces, recursion, DNSSEC validation |
| Statistics (server and per scope, % in use) | Clear cache, update server data files, nslookup tool |
| Start / Stop / **Pause** / Resume / Restart service | Start / Stop / Restart, DNS event log |
| Service log, backup & restore (auto-backup before each change) | Zone file backups before each change |

Keyboard: **F5** refresh · **Delete** · **Enter** = Properties · arrow keys in the tree · Ctrl-click to select several rows. **Export List** (toolbar) saves the current list as CSV.

## Safety

- Before applying, every DHCP change goes through Kea's `config-test`, and every DNS change goes through `named-checkzone` / `named-checkconf`. If the server rejects it, nothing changes and the console shows the error.
- Before every change the previous configuration is copied to `/var/lib/kea-manager/backups/` (DHCP: restore from *server › Backup…*; DNS: `zones/`).
- Dynamic zones are frozen and thawed around edits, so DHCP-registered records are never lost.
- The console needs a password. After 8 wrong attempts it blocks logins for 5 minutes. The connection is plain HTTP, so use it **only on your home network**. For HTTPS, put `"tls_cert"` and `"tls_key"` paths in `/etc/kea-manager/manager.json`.

## Files

| What | Where |
|---|---|
| Console program | `/opt/kea-manager/` (service `kea-manager`) |
| Console settings, password | `/etc/kea-manager/manager.json` |
| DNS zone list & server settings | `/etc/kea-manager/dns.json` |
| Kea DHCP config | `/etc/kea/kea-dhcp4.conf` |
| Kea DHCP-DDNS config (generated) | `/etc/kea/kea-dhcp-ddns.conf` |
| BIND zones config (generated) | `/etc/bind/named.conf.kea-manager`, `/etc/bind/named.conf.options` |
| Zone files | `/var/lib/bind/db.<zone>` |
| DHCP↔DNS key | `/etc/bind/dhcp-ddns.key` |
| Leases | `/var/lib/kea/kea-leases4.csv` |

Useful commands:

```bash
sudo kea-manager set-password          # change the console password
sudo systemctl restart kea-manager     # restart the console
journalctl -u kea-dhcp4-server -f      # watch DHCP live
journalctl -u named -f                 # watch DNS live
```

## Differences from Windows

- **Deactivating a scope** stops new addresses from being handed out. Clients with a reservation still get their reserved address.
- There's no DHCP failover, no policies, no IPv6 scopes and no Active Directory-integrated zones. DNS zones are standard primary/secondary.

## Extra tools (tools/)

Run these on the first DNS server as root. Without arguments they use the servers in the console's **Updates › Server list**; other servers are reached over ssh as root (`ssh-copy-id root@<server>` once).

- **`tools/check-dns.sh`**: checks that every Linux server uses your two DNS servers (and only those), finds the domain controllers and resolves internet names. `./check-dns.sh 192.168.1.5` checks one server.
- **`tools/fix-dns.sh`**: corrects the DNS servers on those machines (netplan, systemd-resolved, `/etc/network/interfaces` or a plain resolv.conf), with a backup of every changed file. Without `--apply` it only shows what it would change.

The addresses 192.168.1.3 / 192.168.1.4 at the top of both scripts are the DNS servers; change them for your network.

## Uninstall

`sudo bash uninstall.sh` removes the console only. DHCP and DNS keep running with their current configuration.

## License

MIT, see [LICENSE](LICENSE).
