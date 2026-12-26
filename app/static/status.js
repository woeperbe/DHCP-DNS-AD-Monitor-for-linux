"use strict";
/* ===================================================================
   System Status console: health of every server and of the flows
   between them (AD replication, SYSVOL, DNS transfers, DHCP failover).
   =================================================================== */
Object.assign(I, {
  statRoot:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="1" y="2" width="14" height="11" rx="1.2" fill="#24313d"/><path d="M2.5 8.5h2.3l1.4-3.5 2.2 6 1.6-4 1 1.5h2.5" stroke="#4fd07a" stroke-width="1.3" fill="none"/><rect x="5" y="13.5" width="6" height="1.2" fill="#5b6570"/></svg>`,
  dash:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="1.5" y="1.5" width="6" height="6" rx="1" fill="#2b79c2"/><rect x="8.5" y="1.5" width="6" height="6" rx="1" fill="#5aa04a"/><rect x="1.5" y="8.5" width="6" height="6" rx="1" fill="#e8a317"/><rect x="8.5" y="8.5" width="6" height="6" rx="1" fill="#7d8893"/></svg>`,
  members:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="1" y="3" width="8" height="6" rx=".8" fill="#5b6570"/><rect x="2" y="4" width="6" height="4" fill="#8fc3f0"/><rect x="7" y="7" width="8" height="6" rx=".8" fill="#5b6570"/><rect x="8" y="8" width="6" height="4" fill="#8fc3f0"/></svg>`,
});

(() => { const st = document.createElement("style"); st.textContent = `
.sd{padding:14px 18px;user-select:text;max-width:1200px}
.sd h2{font-size:15px;font-weight:600;margin:18px 0 8px}
.sbn{display:flex;align-items:center;gap:12px;padding:12px 16px;border-radius:4px;color:#fff;font-size:15px}
.sbn b{font-size:18px}.sbn .t{margin-left:auto;font-size:12px;opacity:.9}
.sbn.ok{background:#1f7a3d}.sbn.warn{background:#b57600}.sbn.err{background:#b3261e}
.tiles{display:flex;flex-wrap:wrap;gap:10px}
.tile{border:1px solid #c8c8c8;background:#fff;border-radius:4px;padding:10px 12px;min-width:200px;flex:1;max-width:300px;cursor:pointer}
.tile:hover{border-color:#0078d7}
.tile .h{display:flex;align-items:center;gap:8px;font-weight:600;font-size:14px}
.tile .s{color:#555;font-size:12px;margin-top:4px;line-height:1.5}
.dot{width:11px;height:11px;border-radius:50%;flex:none;display:inline-block}
.dot.ok{background:#22a050}.dot.warn{background:#e8a317}.dot.err{background:#d0312d}.dot.info{background:#9aa4ad}
.chk{width:100%;border-collapse:collapse;background:#fff;border:1px solid #d6d6d6}
.chk td{padding:6px 10px;border-bottom:1px solid #eee;vertical-align:top}
.chk td:first-child{width:18px;padding-right:0}
.chk td.n{font-weight:600;white-space:nowrap;width:230px}
.chk td.d{color:#333}
.chk tr.err td.d{color:#9c1d17}
.bar{height:7px;background:#e6e6e6;border-radius:4px;overflow:hidden;width:140px;display:inline-block;vertical-align:middle;margin-right:6px}
.bar i{display:block;height:100%;background:#2b79c2}.bar i.w{background:#e8a317}.bar i.e{background:#d0312d}
.flowlbl{color:#555;font-weight:400}
`; document.head.appendChild(st); })();

const STC = {
  data:{}, members:null, at:null, home:"sov", busy:false, timer:null,
  get ov(){ return this.data.local || {}; },

  async load(){
    if (this.busy) return; this.busy = true;
    try {
      try { S.servers = (await api("GET","/api/servers")).servers; } catch(e){ if (e.message==="Not logged in") throw e; }
      S.srv = "local";
      const out = {};
      await Promise.all(S.servers.map(async x => {
        const t0 = Date.now()/1000;
        try { const r = await api("GET","/api/status/local",undefined,x.id); const t1 = Date.now()/1000;
          r._skew = ((r.time.epoch + r.time.epoch_end)/2) - (t0+t1)/2; r._rtt = t1-t0; out[x.id] = r; }
        catch(e){ if (e.message==="Not logged in") throw e; out[x.id] = {error:e.message}; }
      }));
      this.data = out;
      const dcId = S.servers.map(x=>x.id).find(id=>out[id] && out[id].ad && !out[id].error);
      this.members = null;
      if (dcId) { try { this.members = (await api("GET","/api/status/members",undefined,dcId)).members; } catch(e){ this.members = {error:e.message}; } }
      this.at = new Date();
      this.checks = this.evaluate();
      $("#whoHost").textContent = this.ov.fqdn || "";
      document.title = "System Status - " + (this.ov.hostname || "");
      this.statusBar();
    } finally { this.busy = false; }
    if (!this.timer) this.timer = setInterval(()=>{ if (S.console==="status" && !$(".mask") && !this.busy) refresh(true); }, 60000);
  },
  statusBar(){
    const c = this.checks || [], e = c.filter(x=>x.s==="err").length, w = c.filter(x=>x.s==="warn").length;
    $("#sbSvc").innerHTML = ico(e?"stop":w?"pauseB":"start") + (e ? `${e} problem${e>1?"s":""}` : w ? `${w} warning${w>1?"s":""}` : "All systems OK") +
      (this.at ? ` &nbsp;·&nbsp; checked ${this.at.toLocaleTimeString()}` : "");
    $("#sbTime").textContent = new Date().toLocaleTimeString();
  },
  name(sid){ const d = this.data[sid]; return (d && !d.error && d.hostname) || srvInfo(sid).name || sid; },

  /* ---------------- evaluation ---------------- */
  evaluate(){
    const C = [], add = (area, sid, n, s, d) => C.push({area, sid, n, s, d});
    const ids = S.servers.map(x=>x.id).filter(id=>this.data[id]);
    const ok = ids.filter(id=>!this.data[id].error);
    const ago = t => { const s = Math.max(0, Date.now()/1000 - t); return s<90?`${Math.round(s)} s ago`:s<5400?`${Math.round(s/60)} min ago`:s<172800?`${Math.round(s/3600)} h ago`:`${Math.round(s/86400)} days ago`; };
    const crit = {"samba-ad-dc":"err", "named":"err", "kea-dhcp4-server":"err", "kea-dhcp-ddns-server":"warn", "chrony":"warn", "kea-manager":"err", "smbd":"err", "winbind":"err"};
    for (const id of ids) {
      const d = this.data[id], nm = this.name(id);
      if (d.error) { add("server", id, "Console reachable", "err", `Cannot reach the console on ${nm}: ${d.error}. The server may be off, or its kea-manager service is stopped.`); continue; }
      add("server", id, "Console reachable", "ok", `Answered in ${(d._rtt*1000).toFixed(0)} ms (checks took ${d.took} s) · version ${d.app_version}`);
      const isDc = !!d.ad;
      for (const sv of d.services) {
        if (isDc && (sv.unit==="smbd" || sv.unit==="winbind" || sv.unit==="nmbd")) continue;
        const good = sv.state==="active";
        add("service", id, sv.label, good ? "ok" : (crit[sv.unit]||"warn"), `${sv.unit}: ${sv.state}${sv.enabled && sv.enabled!=="enabled" && sv.enabled!=="static" ? ` (start at boot: ${sv.enabled})` : ""}`);
      }
      const r = d.resources || {};
      for (const k of r.disks||[]) { const p = k.used/k.total*100;
        add("resource", id, `Disk ${k.mount}`, p>90?"err":p>80?"warn":"ok", `${p.toFixed(0)}% used · ${fmtBytes(k.total-k.used)} free of ${fmtBytes(k.total)}`); }
      if (r.mem_total) { const p = r.mem_used/r.mem_total*100; add("resource", id, "Memory", p>92?"warn":"ok", `${p.toFixed(0)}% used of ${fmtBytes(r.mem_total)}`); }
      if (r.load) add("resource", id, "CPU load", r.load[1] > (r.cpus||1)*2 ? "warn" : "ok", `${r.load.join(" / ")} (1/5/15 min) on ${r.cpus} CPU${r.cpus>1?"s":""} · up ${fmtDur(r.uptime)}`);
      const t = d.time || {};
      if (t.offset!==undefined) { const a = Math.abs(t.offset);
        add("time", id, "Clock (NTP)", a>60?"err":a>1?"warn":"ok", `${a<0.001?"<1 ms":a<1?(a*1000).toFixed(0)+" ms":a.toFixed(1)+" s"} ${t.offset<0?"behind":"ahead"} · source ${t.ref||"?"}${t.leap&&t.leap!=="Normal"?` · ${t.leap}`:""}`); }
      else add("time", id, "Clock (NTP)", "warn", "chrony is not answering, so the clock is not being checked. Kerberos logons fail when clocks drift more than 5 minutes.");
      if (isDc) {
        const a = d.ad;
        if (a.error) add("ad", id, "Directory", "err", a.error);
        if (a.repl_error) add("ad", id, "Replication status", "warn", "Could not read the replication status: " + a.repl_error);
        for (const p of a.inbound||[]) {
          const old = p.oldest_success ? Date.now()/1000 - p.oldest_success : Infinity;
          add("ad", id, `Replication from ${p.dc}`, p.failures ? "err" : old>3600 ? "warn" : "ok",
            p.failures ? `${p.failures} failed attempt${p.failures>1?"s":""} in a row. ${p.last_error||""}` :
            `${p.ncs} partitions · last success ${p.last_success?ago(p.last_success):"never"}${old>3600&&p.oldest_success?` · oldest partition ${ago(p.oldest_success)}`:""}`);
        }
        if (a.inbound && !a.inbound.length && ok.filter(x=>this.data[x].ad).length>1) add("ad", id, "Replication partners", "err", "This DC has no inbound replication partners.");
        if (a.backup) { const age = Date.now()/1000 - a.backup.last;
          add("backup", id, "AD backup", age>72*3600?"err":age>26*3600?"warn":"ok", `Last snapshot ${ago(a.backup.last)} (${fmtBytes(a.backup.size)}, ${a.backup.count} kept in /var/backups/samba)`); }
        else if (id==="local") add("backup", id, "AD backup", "warn", "No AD snapshot found in /var/backups/samba. Set up the nightly samba-tool domain backup offline job.");
      }
      if (d.dhcp?.service && !d.dhcp.service.running) add("dhcp", id, "DHCP control socket", "err", "Kea is not answering on its control socket.");
    }

    /* ---- flows between servers ---- */
    const dcs = ok.filter(id=>this.data[id].ad);
    if (dcs.length > 1) {
      const [a, ...rest] = dcs, A = this.data[a].ad;
      for (const b of rest) {
        const B = this.data[b].ad, pair = `${this.name(a)} ⇄ ${this.name(b)}`;
        if (A.digest && B.digest) add("flow", null, `AD content ${pair}`, A.digest===B.digest ? "ok" : "warn",
          A.digest===B.digest ? `Directory identical: ${A.counts.user} users, ${A.counts.group} groups, ${A.counts.computer} computers, ${A.counts.ou} OUs`
            : `The directories differ (${this.name(a)}: ${A.counts.user} users / ${A.counts.group} groups, ${this.name(b)}: ${B.counts.user} / ${B.counts.group}). A change made in the last minute may still be replicating; if this stays, check the replication rows.`);
        if (A.sysvol?.digest && B.sysvol?.digest) {
          const same = A.sysvol.digest===B.sysvol.digest;
          add("flow", null, `SYSVOL ${this.name(a)} → ${this.name(b)}`, same ? "ok" : (Math.abs(A.sysvol.newest - B.sysvol.newest) < 900 ? "warn" : "err"),
            same ? `Identical (${A.sysvol.files} files)` : `Different: ${this.name(a)} ${A.sysvol.files} files (newest ${ago(A.sysvol.newest)}), ${this.name(b)} ${B.sysvol.files} files (newest ${ago(B.sysvol.newest)}). The copy runs every 5 minutes; if this stays, check /etc/cron.d/sysvol-sync on ${this.name(a)} (it copies to ${this.name(b)} every 5 minutes).`);
        }
      }
    } else if (dcs.length===1 && ids.length>1) add("flow", null, "AD replication", "err", "Only one domain controller answered, so replication cannot be compared.");

    // DNS zones: primaries vs secondaries
    const zmap = {};
    for (const id of ok) for (const z of this.data[id].dns?.zones||[]) (zmap[z.name] ||= []).push({id, ...z});
    for (const [zn, arr] of Object.entries(zmap).sort()) {
      const prim = arr.find(z=>z.kind==="primary"), secs = arr.filter(z=>z.kind==="secondary");
      if (prim && secs.length) for (const s of secs) {
        const lbl = `Zone ${zn} ${this.name(prim.id)} → ${this.name(s.id)}`;
        if (s.serial==null) add("flow", null, lbl, "err", `${this.name(s.id)} does not answer for this zone. Use Transfer from Master in the DNS console.`);
        else add("flow", null, lbl, s.serial===prim.serial ? "ok" : "warn", s.serial===prim.serial ? `Serial ${s.serial} on both` : `Primary has serial ${prim.serial}, secondary ${s.serial}. A transfer may be pending; use Transfer from Master if this stays.`);
      }
      if (arr.every(z=>z.kind==="ad") && arr.length) {
        const dead = arr.filter(z=>z.serial==null);
        add("dns", null, `AD zone ${zn}`, dead.length ? "err" : "ok", dead.length ? `Not answering on ${dead.map(z=>this.name(z.id)).join(", ")}` : `Served by ${arr.map(z=>this.name(z.id)).join(" and ")}`);
      }
      for (const z of arr) if (z.kind==="primary" && z.serial==null) add("dns", z.id, `Zone ${zn}`, "err", `${this.name(z.id)} does not answer for this zone`);
    }

    // DHCP failover
    const good = ["hot-standby","load-balancing","backup","passive-backup"], mid = ["waiting","syncing","ready","communication-recovery"];
    for (const id of ok) {
      const f = this.data[id].dhcp?.failover; if (!f || !f.enabled) continue;
      const st = f.local_state;
      add("flow", null, `DHCP failover seen from ${this.name(id)}`, !st ? "err" : good.includes(st) ? (f.in_touch===false?"err":"ok") : st==="partner-down" ? "err" : mid.includes(st) ? "warn" : "err",
        `${this.name(id)}: ${f.local_state_text||st||"not running"} · partner: ${f.partner_state_text||f.partner_state||"unknown"}${f.in_touch===false?" · no heartbeat from partner":""}${st==="partner-down"?" · this server is handing out all addresses alone":""}`);
      if (f.sync_error) add("flow", null, `DHCP config sync from ${this.name(id)}`, "err", f.sync_error);
      else if (f.last_sync) add("flow", null, `DHCP config sync from ${this.name(id)}`, "ok", `Last pushed to the partner ${ago(f.last_sync)}`);
    }

    // clocks between servers
    if (ok.length > 1) {
      const sk = ok.map(id=>this.data[id]._skew), spread = Math.max(...sk) - Math.min(...sk);
      add("flow", null, "Clocks in step", spread>120?"err":spread>10?"warn":"ok", `Largest difference between servers ≈ ${spread<1?"<1":spread.toFixed(0)} s (measured through the console, ± network delay)`);
      const vs = [...new Set(ok.map(id=>this.data[id].app_version))];
      add("flow", null, "Console versions", vs.length>1?"warn":"ok", vs.length>1 ? `Different versions: ${ok.map(id=>this.name(id)+" "+this.data[id].app_version).join(", ")}. Run update-servers.sh.` : `All on ${vs[0]}`);
    }

    // domain members
    if (Array.isArray(this.members)) for (const m of this.members) {
      if (m.disabled) continue;
      const nm = m.name, srvr = m.server;
      if (srvr) add("member", null, nm, !m.ip ? "err" : !m.reachable ? "err" : (/samba/i.test(m.os) && !m.smb) ? "err" : (m.pwd_age_days>60?"warn":"ok"),
        !m.ip ? `No DNS record for ${m.host}` : !m.reachable ? `${m.ip} does not answer` : `${m.ip} · ${m.smb?"file sharing (SMB) answering":"no SMB"} · machine password ${m.pwd_age_days!=null?Math.round(m.pwd_age_days)+" days old":"?"}${m.pwd_age_days>60?" (should renew every 30 days; check winbind / the trust)":""}`);
      else add("member", null, nm, m.pwd_age_days>60 ? "warn" : "info",
        `${m.reachable?"Online":"Offline"}${m.ip?" · "+m.ip:""} · ${m.os||"unknown OS"}${m.pwd_age_days>60?` · machine password ${Math.round(m.pwd_age_days)} days old: the PC may have lost its trust with the domain`:""}`);
    } else if (this.members && this.members.error) add("member", null, "Domain members", "warn", this.members.error);
    return C;
  },

  /* ---------------- tree / views ---------------- */
  treeModel(){
    const worst = arr => arr.some(c=>c.s==="err") ? "down" : arr.some(c=>c.s==="warn") ? "pause" : "ok";
    const c = this.checks || [];
    const kids = [{id:"sov", label:"Overview", icon:"dash"}];
    for (const x of S.servers) if (this.data[x.id]) kids.push({id:"s:"+x.id, label:this.name(x.id), icon:"server", ov: this.data[x.id].error ? "down" : worst(c.filter(k=>k.sid===x.id))});
    kids.push({id:"flows", label:"Connections", icon:"opts", ov:worst(c.filter(k=>k.area==="flow"||k.area==="dns"))});
    if (this.members) kids.push({id:"mem", label:"Domain members", icon:"members", ov:worst(c.filter(k=>k.area==="member"))});

    return {id:"statroot", label:"System Status", icon:"statRoot", kids:[prefixTree({id:"sgrp", label:this.domain()||"Servers", icon:"domain", kids}, "local")]};
  },
  domain(){ for (const id in this.data) { const a = this.data[id].ad; if (a && a.realm) return a.realm; } return ""; },
  table(list){
    if (!list.length) return `<p class="muted">Nothing to check here.</p>`;
    const ord = {err:0, warn:1, info:2, ok:3};
    return `<table class="chk">${list.slice().sort((a,b)=>ord[a.s]-ord[b.s]).map(c=>`<tr class="${c.s}"><td><span class="dot ${c.s}" title="${c.s}"></span></td><td class="n">${esc(c.n)}</td><td class="d">${esc(c.d)}</td></tr>`).join("")}</table>`;
  },
  banner(list){
    const e = list.filter(x=>x.s==="err").length, w = list.filter(x=>x.s==="warn").length, cls = e?"err":w?"warn":"ok";
    const txt = e ? `<b>${e} problem${e>1?"s":""}</b>${w?` and ${w} warning${w>1?"s":""}`:""} need attention` : w ? `<b>${w} warning${w>1?"s":""}</b>, everything else is OK` : `<b>All systems OK</b>`;
    return `<div class="sbn ${cls}">${txt}<span class="t">Checked ${this.at?this.at.toLocaleTimeString():""} · refreshes every minute · F5 to check now</span></div>`;
  },
  async detail(){
    const c = this.checks || [];
    const id = S.sel;
    if (id==="statroot" || id==="sgrp" || id==="sov") {
      const tiles = S.servers.filter(x=>this.data[x.id]).map(x => { const d = this.data[x.id], mine = c.filter(k=>k.sid===x.id);
        const st = d.error ? "err" : mine.some(k=>k.s==="err") ? "err" : mine.some(k=>k.s==="warn") ? "warn" : "ok";
        const sv = d.error ? [] : d.services.filter(s=>!(d.ad && (s.unit==="smbd"||s.unit==="winbind")));
        return `<div class="tile" data-go="s:${esc(x.id)}"><div class="h"><span class="dot ${st}"></span>${esc(this.name(x.id))}<span class="muted" style="font-weight:400;margin-left:auto">${d.ad?"domain controller":"server"}</span></div>
          <div class="s">${d.error ? esc(d.error) : sv.map(s=>`<span class="dot ${s.state==="active"?"ok":"err"}" style="width:8px;height:8px"></span> ${esc(s.label)}`).join("<br>")}</div></div>`; });
      if (Array.isArray(this.members)) for (const m of this.members.filter(m=>m.server && !m.disabled)) {
        const k = c.find(x=>x.area==="member" && x.n===m.name);
        tiles.push(`<div class="tile" data-go="mem"><div class="h"><span class="dot ${k?k.s:"info"}"></span>${esc(m.name.toLowerCase())}<span class="muted" style="font-weight:400;margin-left:auto">member server</span></div>
          <div class="s">${esc(m.ip||"no DNS record")}<br><span class="dot ${m.reachable?"ok":"err"}" style="width:8px;height:8px"></span> ${m.reachable?"Reachable":"Not reachable"}<br><span class="dot ${m.smb?"ok":"err"}" style="width:8px;height:8px"></span> File sharing (SMB)</div></div>`);
      }
      const problems = c.filter(k=>k.s==="err"||k.s==="warn");
      return `<div class="sd">${this.banner(c)}
        <h2>Servers</h2><div class="tiles">${tiles.join("")}</div>
        <h2>Connections between the servers</h2>${this.table(c.filter(k=>k.area==="flow"))}
        ${problems.length?`<h2>Needs attention</h2>${this.table(problems.map(p=>({...p, n:(p.sid?this.name(p.sid)+": ":"")+p.n})))}`:""}</div>`;
    }
    if (id.startsWith("s:")) {
      const sid = id.slice(2), d = this.data[sid], mine = c.filter(k=>k.sid===sid);
      if (!d) return "";
      const grp = (t, areas) => { const l = mine.filter(k=>areas.includes(k.area)); return l.length ? `<h2>${t}</h2>${this.table(l)}` : ""; };
      const r = d.resources||{};
      const bars = d.error ? "" : (r.disks||[]).map(k=>{ const p=k.used/k.total*100; return `<div style="margin:3px 0"><span class="bar"><i class="${p>90?"e":p>80?"w":""}" style="width:${p.toFixed(0)}%"></i></span>${esc(k.mount)} ${p.toFixed(0)}%</div>`; }).join("");
      return `<div class="sd">${this.banner(mine)}
        ${grp("Server", ["server"])}${grp("Services", ["service"])}${grp("Active Directory", ["ad","backup"])}${grp("DHCP", ["dhcp"])}${grp("DNS", ["dns"])}
        ${grp("Time", ["time"])}${grp("Resources", ["resource"])}</div>`;
    }
    if (id==="flows") return `<div class="sd">${this.banner(c.filter(k=>k.area==="flow"||k.area==="dns"))}<h2>Connections between the servers</h2>${this.table(c.filter(k=>k.area==="flow"))}<h2>DNS</h2>${this.table(c.filter(k=>k.area==="dns"))}</div>`;
    if (id==="mem") {
      if (!Array.isArray(this.members)) return `<div class="splash">${esc(this.members?.error||"No member data")}</div>`;
      const rows = this.members.map(m=>({id:"m:"+m.name, icon:m.server?"server":"comp", ov:m.disabled?"down":(m.server&&!m.reachable)?"down":m.reachable?"ok":null,
        cells:{n:m.name, t:m.disabled?"Disabled":m.server?"Server":"Workstation", ip:m.ip||"no DNS record", r:m.reachable?"Online":"Offline", smb:m.smb?"Yes":"No",
               p:m.pwd_age_days!=null?Math.round(m.pwd_age_days)+" days":"", l:m.last_logon?fmtDate(m.last_logon):"", o:m.os||""},
        sortv:{p:m.pwd_age_days||0, l:m.last_logon||0}}));
      return listView([{k:"n",label:"Name",w:150},{k:"t",label:"Type",w:100},{k:"ip",label:"IP address",w:120},{k:"r",label:"Status",w:80},{k:"smb",label:"SMB",w:50},
        {k:"p",label:"Machine password",w:120},{k:"l",label:"Last logon",w:160},{k:"o",label:"Operating system"}], rows, {empty:"No computers are joined to the domain besides the domain controllers."});
    }
    return "";
  },
  nodeActions(id){
    return [{label:"Check now", bold:true, fn:()=>refresh()}, {label:"Export List...", fn:exportList}, {sep:true}, {label:"About System Status", fn:()=>this.about()}];
  },
  rowActions(rid){ return rid.includes("~") ? [{label:"Open", bold:true, fn:()=>select(rid)}] : [{label:"Check now", fn:()=>refresh()}]; },
  toolbar(){ return []; },
  about(){ msgBox("System Status\nChecks every server in this console and the connections between them: services, disks, time, AD replication, SYSVOL, DNS zone transfers, DHCP failover, backups and domain member computers.\n\nIt refreshes every minute while open.", "info", [{label:"OK",def:true}], "About System Status"); },
};
function fmtBytes(n){ if (n==null) return ""; const u=["B","KB","MB","GB","TB"]; let i=0; while(n>=1024&&i<4){n/=1024;i++;} return (n>=100||i===0?n.toFixed(0):n.toFixed(1))+" "+u[i]; }
function fmtDur(s){ if (!s) return "?"; const d=Math.floor(s/86400), h=Math.floor(s%86400/3600), m=Math.floor(s%3600/60); return d?`${d} d ${h} h`:h?`${h} h ${m} min`:`${m} min`; }
D.addEventListener("click", e => {
  if (S.console!=="status") return;
  const t = e.target.closest(".tile[data-go]"); if (t) return select("local~"+t.dataset.go);
});
