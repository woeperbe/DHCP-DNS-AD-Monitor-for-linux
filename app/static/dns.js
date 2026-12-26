"use strict";
/* ===================================================================
   DNS Manager console (Windows "dnsmgmt.msc" look) for BIND 9.
   Uses the shared framework from index.html (S, I, ico, listView,
   dialog, msgBox, api, ...).
   =================================================================== */
Object.assign(I, {
  zone:`<svg width="16" height="16" viewBox="0 0 16 16"><path d="M1 3.5h5l1.3 1.5H15v8.5H1z" fill="#e8b54a"/><path d="M1 6h14v7.5H1z" fill="#f8d775"/><rect x="8" y="7" width="5.5" height="5.5" fill="#fff" stroke="#6d7680" stroke-width=".7"/><path d="M9 8.6h3.5M9 10h3.5M9 11.4h2.2" stroke="#2b79c2" stroke-width=".7"/></svg>`,
  fzone:`<svg width="16" height="16" viewBox="0 0 16 16"><path d="M1 3.5h5l1.3 1.5H15v8.5H1z" fill="#e8b54a"/><path d="M1 6h14v7.5H1z" fill="#f8d775"/><path d="M8 9.7h5M11 7.7l2 2-2 2" stroke="#1a7f1a" stroke-width="1.3" fill="none"/></svg>`,
  rec:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="2.5" y="1.5" width="11" height="13" fill="#fff" stroke="#7d8893"/><path d="M4.5 5h7M4.5 8h7M4.5 11h4" stroke="#2b79c2"/></svg>`,
  recSoa:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="2.5" y="1.5" width="11" height="13" fill="#fff8d8" stroke="#a08a3a"/><path d="M4.5 5h7M4.5 8h7M4.5 11h4" stroke="#a08a3a"/></svg>`,
  log:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="2" y="1.5" width="12" height="13" fill="#fff" stroke="#7d8893"/><circle cx="5.5" cy="5" r="1.3" fill="#1e70cd"/><circle cx="5.5" cy="8.5" r="1.3" fill="#e8a317"/><circle cx="5.5" cy="12" r="1.3" fill="#d0312d"/><path d="M8 5h4M8 8.5h4M8 12h4" stroke="#7d8893"/></svg>`,
  dnsRoot:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="1" y="2" width="9" height="12" rx="1" fill="#5b6570"/><rect x="2.5" y="4" width="6" height="1.6" fill="#cfd8e2"/><rect x="2.5" y="7" width="6" height="1.6" fill="#cfd8e2"/><circle cx="11.5" cy="10.5" r="3.8" fill="#2b79c2"/><path d="M7.7 10.5h7.6M11.5 6.7c-1.8 2.2-1.8 5.4 0 7.6M11.5 6.7c1.8 2.2 1.8 5.4 0 7.6" stroke="#cfe6fa" stroke-width=".7" fill="none"/></svg>`,
});

const TYPE_LABEL = {SOA:"Start of Authority (SOA)", NS:"Name Server (NS)", A:"Host (A)", AAAA:"IPv6 Host (AAAA)", CNAME:"Alias (CNAME)",
  MX:"Mail Exchanger (MX)", PTR:"Pointer (PTR)", TXT:"Text (TXT)", SRV:"Service Location (SRV)", CAA:"Certification Authority Authorization (CAA)"};
const TYPE_DESC = {
  A:"Host (A) record. Maps a DNS name to an IPv4 address.",
  AAAA:"IPv6 Host (AAAA) record. Maps a DNS name to an IPv6 address.",
  CNAME:"Alias (CNAME) record. Maps an alias name to a true or canonical domain name.",
  MX:"Mail Exchanger (MX) record. Routes mail to a mail server for the domain.",
  NS:"Name Server (NS) record. Delegates a child domain to another DNS server.",
  PTR:"Pointer (PTR) record. Maps an IP address (reverse zone) to a host name.",
  TXT:"Text (TXT) record. Holds descriptive text such as SPF or verification strings.",
  SRV:"Service Location (SRV) record. Locates servers providing a service, e.g. _sip._tcp.",
  CAA:"CAA record. Lists the certificate authorities allowed to issue certificates for the domain."};

const DNS = {
  ovs:{}, zc:{},
  get ov(){ return this.ovs[S.srv]; },
  get zones(){ return this.zc[S.srv] || (this.zc[S.srv] = {}); },
  zoneByName(n){ return this.ov.zones.find(z=>z.name===n); },
  overlay(){ return this.ov.info.running ? "ok" : "down"; },
  async load(){ await loadServers("/api/dns/overview", this.ovs); this.zc = {};
    await Promise.all(S.servers.map(async x => { const o = this.ovs[x.id]; if (!o || o.error) return;
      const zc = this.zc[x.id] = {};
      await Promise.all(o.zones.filter(z=>z.kind!=="forward").map(async z => {
        try { zc[z.name] = await api("GET","/api/dns/zones/"+encodeURIComponent(z.name), undefined, x.id); } catch(e){} })); }));
    const o = this.ovs.local || {};
    $("#whoHost").textContent = o.fqdn || ""; document.title = "DNS Manager - " + (o.hostname || ""); this.statusBar(); },
  statusBar(){ if (!this.ov || this.ov.error) { $("#sbSvc").innerHTML = ico("stop") + esc(srvInfo(S.srv).name) + ": cannot connect"; return; }
    const v=this.ov.info; $("#sbSvc").innerHTML = ico(v.running?"start":"stop") + (S.servers.length>1?esc(this.ov.hostname.toUpperCase())+" ":"") + "DNS Server: " + (v.running?"Running":"Stopped") +
      (v.version?` &nbsp;·&nbsp; ${esc(v.version.replace(/^BIND (\S+).*$/,"BIND $1"))}`:""); $("#sbTime").textContent=new Date().toLocaleTimeString(); },
  async zone(n, force){ if (force || !this.zones[n]) this.zones[n] = await api("GET","/api/dns/zones/"+encodeURIComponent(n)); return this.zones[n]; },

  /* ---------------- subdomain folders (like Windows) ---------------- */
  folderSet(z){
    const set = new Set();
    for (const r of (z && z.records) || []) {
      if (r.name==="@") continue;
      const l = r.name.split(".");
      for (let i=1; i<l.length; i++) set.add(l.slice(i).join("."));
    }
    return set;
  },
  parentPath(p){ const i=p.indexOf("."); return i<0 ? "" : p.slice(i+1); },
  childFolders(z, path, set){ set = set || this.folderSet(z); return [...set].filter(p=>this.parentPath(p)===path).sort(); },
  inFolder(r, path, set){
    if (!path) return r.name==="@" || (!r.name.includes(".") && !set.has(r.name));
    if (r.name===path) return true;
    if (!r.name.endsWith("."+path)) return false;
    const pre = r.name.slice(0, -path.length-1);
    return !pre.includes(".") && !set.has(r.name);
  },
  folderNodes(zn, path){
    const z = this.zones[zn]; if (!z) return [];
    const set = this.folderSet(z);
    const mk = p => ({id:`zf:${zn}|${p}`, label:p.split(".")[0], icon:"folder", kids:this.childFolders(z,p,set).map(mk)});
    return this.childFolders(z, path, set).map(mk);
  },
  parseZoneSel(id){ // "z:zone" or "zf:zone|path" -> [zone, path]
    const [kind, ...rest] = id.split(":"); const v = rest.join(":");
    if (kind==="zf") { const i=v.indexOf("|"); return [v.slice(0,i), v.slice(i+1)]; }
    return [v, ""];
  },

  /* ---------------- tree ---------------- */
  tree(){
    const ov=this.ov, zs=ov.zones, k=z=>({id:"z:"+z.name, label:z.name, icon:z.kind==="forward"?"fzone":"zone", ov:ov.info.running?null:"down",
      kids: z.kind==="forward" ? [] : this.folderNodes(z.name, "")});
    return {id:"dsrv", label:ov.hostname.toUpperCase(), icon:"server", ov:this.overlay(), kids:[
        {id:"fwd", label:"Forward Lookup Zones", icon:"folder", kids:zs.filter(z=>!z.reverse && z.kind!=="forward").map(k)},
        {id:"rev", label:"Reverse Lookup Zones", icon:"folder", kids:zs.filter(z=>z.reverse && z.kind!=="forward").map(k)},
        {id:"cf", label:"Conditional Forwarders", icon:"folder", kids:zs.filter(z=>z.kind==="forward").map(k)},
        {id:"glog", label:"Global Logs", icon:"folder", kids:[{id:"dlog", label:"DNS Events", icon:"log"}, {id:"ddlog", label:"DHCP DNS Updates", icon:"log"}]},
      ]};
  },

  /* ---------------- detail ---------------- */
  dispName(z, r){
    if (r.name==="@") return "(same as parent folder)";
    if (z.reverse && z.name.endsWith(".in-addr.arpa") && r.type==="PTR") {
      const oct = (r.name+"."+z.name).replace(/\.in-addr\.arpa$/,"").split(".").reverse();
      if (oct.length===4 && oct.every(o=>/^\d+$/.test(o))) return oct.join(".");
    }
    return r.name;
  },
  dispData(r){
    const f=r.data.split(/\s+/);
    if (r.type==="SOA") return `[${f[2]}], ${f[0]}, ${f[1]}`;
    if (r.type==="MX") return `[${f[0]}]  ${f.slice(1).join(" ")}`;
    if (r.type==="SRV") return `[${f[0]}][${f[1]}][${f[2]}] ${f[3]}`;
    if (r.type==="TXT") return unquoteTxt(r.data);
    return r.data;
  },
  async detail(fromCache){
    const id=S.sel, ov=this.ov, [kind, ...rest]=id.split(":"), zn=rest.join(":");
    if (id==="dnsroot") return listView([{k:"n",label:"Name",w:300}],[{id:"dsrv",icon:"server",ov:this.overlay(),cells:{n:ov.hostname.toUpperCase()}}]);
    if (id==="dsrv") return listView([{k:"n",label:"Name",w:300}],
      [["fwd","Forward Lookup Zones"],["rev","Reverse Lookup Zones"],["cf","Conditional Forwarders"],["glog","Global Logs"]].map(([i,l],n)=>({id:i,icon:"folder",cells:{n:l},sortv:{n}})));
    if (id==="fwd" || id==="rev") {
      const zs = ov.zones.filter(z=>z.kind!=="forward" && (id==="rev")===z.reverse);
      return listView([{k:"n",label:"Name",w:240},{k:"t",label:"Type",w:120},{k:"s",label:"Status",w:90},{k:"d",label:"Dynamic Updates"}],
        zs.map(z=>({id:"z:"+z.name, icon:"zone", cells:{n:z.name, t:z.kind==="ad"?"Active Directory-Integrated Primary":z.kind==="primary"?"Standard Primary":"Secondary", s:ov.info.running?"Running":"Not running",
          d:z.kind==="secondary"?"":{none:"None",secure:"Secure",nonsecure:"Nonsecure and secure"}[z.dynamic||"none"]}})),
        {empty:"Add a new zone by right-clicking this folder and choosing New Zone."});
    }
    if (id==="cf") return listView([{k:"n",label:"Name",w:240},{k:"t",label:"Type",w:120},{k:"m",label:"Master Servers"}],
      ov.zones.filter(z=>z.kind==="forward").map(z=>({id:"z:"+z.name, icon:"fzone", cells:{n:z.name,t:"Forwarder",m:(z.forwarders||[]).join(", ")}})),
      {empty:"There are no conditional forwarders. Right-click to add one."});
    if (id==="glog") return listView([{k:"n",label:"Name",w:300},{k:"d",label:"Description"}],[
      {id:"dlog",icon:"log",cells:{n:"DNS Events",d:"DNS server log: zone loads, transfers, notifies, errors"},sortv:{n:0}},
      {id:"ddlog",icon:"log",cells:{n:"DHCP DNS Updates",d:"Registrations of DHCP clients in DNS (kea-dhcp-ddns)"},sortv:{n:1}}]);
    if (id==="dlog" || id==="ddlog") {
      let t=""; try { t=(await api("GET","/api/dns/log?lines=1500"+(id==="ddlog"?"&src=ddns":""))).log; } catch(e){ t=e.message; }
      this.logText = t;
      const f = this.logFilter || "";
      setTimeout(()=>{ const pre=$("#logpre"); if(pre) pre.scrollTop=1e9; },0);
      return `<div class="row" style="padding:5px 8px;margin:0;border-bottom:1px solid #ddd;background:#fafafa">Find:
          <input type="text" id="logflt" value="${esc(f)}" style="width:260px" placeholder="e.g. woeper.be, transfer, refused">
          <span class="muted">Quick:</span>${["transfer of","refused","notify","error"].map(q=>`<a href="#" class="logq" data-q="${q}">${q}</a>`).join(" · ")}
          <span class="muted" id="logcnt" style="margin-left:auto"></span></div>
        <pre class="log" id="logpre" style="height:calc(100% - 36px);border:none;margin:0">${this.filterLog(f)}</pre>`;
    }
    if (kind==="z" || kind==="zf") {
      const [zname, path] = this.parseZoneSel(id);
      return this.zoneDetail(id, zname, path, fromCache);
    }
    return "";
  },
  async zoneDetail(id, zn, path, fromCache){
    {
      const zs = this.zoneByName(zn);
      if (!zs) return `<div class="splash">Zone not found.</div>`;
      if (zs.kind==="forward") return listView([{k:"a",label:"Property",w:220},{k:"b",label:"Value"}],
        [["Type","Conditional forwarder"],["DNS domain",zs.name],["Forwards to",(zs.forwarders||[]).join(", ")]].map(([a,b],i)=>({id:"zp:"+i,icon:"rec",cells:{a,b},sortv:{a:i}})));
      if (!fromCache || !this.zones[zn]) {
        D.innerHTML = `<div class="splash">Loading zone…</div>`;
        try { await this.zone(zn, true); } catch(e){ return `<div class="splash">${esc(e.message)}</div>`; }
        if (S.sel!==id) return null;
      }
      const z = this.zones[zn];
      const ord = {SOA:0,NS:1};
      const set = this.folderSet(z);
      const folders = this.childFolders(z, path, set).map(p=>({id:`zf:${zn}|${p}`, icon:"folder",
        cells:{n:p.split(".")[0], t:"", d:"", ts:""}, sortv:{n:"0"+p.split(".")[0], t:"", d:""}}));
      const shown = (r) => { const dn = this.dispName(z,r);
        if (/^\d+\.\d+\.\d+\.\d+$/.test(dn)) return dn;
        if (!path) return dn;
        return r.name===path ? "(same as parent folder)" : r.name.slice(0, -path.length-1); };
      const rows = folders.concat(z.records.map((r,i)=>[r,i]).filter(([r])=>this.inFolder(r, path, set)).map(([r,i])=>({id:"r:"+zn+":"+i, icon:r.type==="SOA"?"recSoa":"rec",
        cells:{n:shown(r), t:TYPE_LABEL[r.type]||r.type, d:this.dispData(r), ts:"static"},
        sortv:{n:"1"+((r.name==="@"||r.name===path)?"":"~")+(shown(r).match(/^\d+\.\d+\.\d+\.\d+$/)?String(ip2n(shown(r))).padStart(12,"0"):shown(r))+"|"+(ord[r.type]??5)}})));
      if (!S.sort[S.sel+"|"]) S.sort[S.sel+"|"]={k:"n",dir:1};
      return (z.kind==="secondary" && !path ? this.syncBanner(z) : "") + listView([{k:"n",label:"Name",w:220},{k:"t",label:"Type",w:200},{k:"d",label:"Data",w:300},{k:"ts",label:"Timestamp"}], rows);
    }
  },

  filterLog(f){
    const lines = (this.logText||"").split("\n");
    const sel = f ? lines.filter(l=>l.toLowerCase().includes(f.toLowerCase())) : lines;
    setTimeout(()=>{ const c=$("#logcnt"); if(c) c.textContent = f ? `${sel.length} of ${lines.length} lines` : `${lines.length} lines`; },0);
    return sel.map(l => { const e=esc(l); return /error|refused|fail|denied|timed out|expired/i.test(l) ? `<span style="color:#c00">${e}</span>`
      : /transfer completed|transfer status: success|zone .* loaded serial/i.test(l) ? `<span style="color:#060">${e}</span>` : e; }).join("\n");
  },
  syncBanner(z){
    const y = z.sync || {}, ms = (z.primaries||[]).join(", ");
    const [color, icon, msg] = {
      "in-sync": ["#060","ok",`In sync with the master ${esc(y.master)} — serial ${y.local_serial} on both servers.`],
      "out-of-date": ["#b36b00","pause",`Out of date: serial ${y.local_serial} here, ${y.master_serial} on the master ${esc(y.master)}. It updates automatically within the refresh interval, or right-click › Transfer from Master.`],
      "master-unreachable": ["#c00","down",`Cannot query the master ${esc(ms)} (${esc(y.error||"no answer")}).${y.local_serial!=null?` Serving the last copy received (serial ${y.local_serial}).`:""}`],
      "never-transferred": ["#c00","down",`No copy received yet from ${esc(ms)} — the master serial is ${y.master_serial}. Check that the master allows zone transfers to this server's IP (see the log below).`],
    }[y.state] || ["#444",null,"Sync status unknown."];
    return `<div style="padding:7px 10px;border-bottom:1px solid #ddd;background:#fafafa">
      <div style="color:${color};display:flex;gap:6px;align-items:center">${icon?I[icon]:""}<b>Secondary zone</b> — ${msg}</div>
      ${(y.log||[]).length?`<details style="margin-top:4px"><summary class="muted">Recent transfer log (${y.log.length})</summary><pre class="log" style="height:auto;max-height:140px;margin-top:4px">${(y.log||[]).map(esc).join("\n")}</pre></details>`:""}</div>`;
  },

  /* ---------------- actions ---------------- */
  nodeActions(id){
    const v=this.ov.info, sep={sep:true}, R={label:"Refresh",key:"refresh",fn:()=>refresh()}, E={label:"Export List...",fn:exportList};
    const [kind, ...rest]=id.split(":"), zn=rest.join(":");
    if (id==="dnsroot") return [{label:"Connect to DNS Server...",disabled:true}, sep, R, E, sep, {label:"About DNS Manager",fn:()=>this.about()}];
    if (id==="dsrv") return [
      {label:"Configure a DNS Server...", disabled:true},
      {label:"New Zone...", fn:()=>this.zoneWizard()},
      {label:"Import Zones from Windows...", fn:()=>this.importDlg()},
      {label:"Set Aging/Scavenging for All Zones...", disabled:true},
      {label:"Clear Cache", disabled:!v.running, fn:()=>this.svc("flush")},
      {label:"Update Server Data Files", disabled:!v.running, fn:()=>this.svc("reload")},
      {label:"Launch nslookup", fn:()=>this.testQuery()},
      sep,
      {label:"All Tasks", sub:[
        {label:"Start", disabled:v.running, fn:()=>this.svc("start")},
        {label:"Stop", disabled:!v.running, fn:()=>this.svc("stop")},
        {label:"Restart", fn:()=>this.svc("restart")}]},
      sep, R, E, sep, {label:"Properties", key:"props", fn:()=>this.serverProps()}];
    if (id==="fwd") return [{label:"New Zone...", bold:true, fn:()=>this.zoneWizard(false)}, {label:"Import Zones from Windows...", fn:()=>this.importDlg()}, sep, R, E];
    if (id==="rev") return [{label:"New Zone...", bold:true, fn:()=>this.zoneWizard(true)}, {label:"Import Zones from Windows...", fn:()=>this.importDlg()}, sep, R, E];
    if (id==="cf") return [{label:"New Conditional Forwarder...", bold:true, fn:()=>this.cfDlg()}, sep, R, E];
    if (id==="glog"||id==="dlog") return [R, {label:"View full log...", fn:()=>this.logDlg()}];
    if (kind==="zf") {
      const [zname, path] = this.parseZoneSel(id); const z = this.zoneByName(zname);
      if (!z) return [R];
      if (z.kind==="secondary") return [{label:"Transfer from Master", fn:()=>this.secAction(z,"refresh")}, sep, R, E];
      const items = z.reverse
        ? [{label:"New Pointer (PTR)...", fn:()=>this.recordDlg(z,"PTR",null,path)}, {label:"New Alias (CNAME)...", fn:()=>this.recordDlg(z,"CNAME",null,path)}]
        : [{label:"New Host (A or AAAA)...", fn:()=>this.recordDlg(z,"A",null,path)}, {label:"New Alias (CNAME)...", fn:()=>this.recordDlg(z,"CNAME",null,path)},
           {label:"New Mail Exchanger (MX)...", fn:()=>this.recordDlg(z,"MX",null,path)}];
      return [...items, {label:"Other New Records...", fn:()=>this.otherRecords(z,path)}, sep,
              {label:"Delete", key:"delete", fn:()=>this.deleteFolder(z, path)}, R, E];
    }
    if (kind==="z") {
      const z=this.zoneByName(zn);
      if (z.kind==="forward") return [{label:"Delete", key:"delete", fn:()=>this.deleteZone(z)}, R, sep, {label:"Properties", key:"props", fn:()=>this.cfDlg(z)}];
      if (z.kind==="ad") {
        const items = z.reverse
          ? [{label:"New Pointer (PTR)...", fn:()=>this.recordDlg(z,"PTR")}, {label:"New Alias (CNAME)...", fn:()=>this.recordDlg(z,"CNAME")}]
          : [{label:"New Host (A or AAAA)...", fn:()=>this.recordDlg(z,"A")}, {label:"New Alias (CNAME)...", fn:()=>this.recordDlg(z,"CNAME")},
             {label:"New Mail Exchanger (MX)...", fn:()=>this.recordDlg(z,"MX")}];
        return [...items, {label:"Other New Records...", fn:()=>this.otherRecords(z)}, sep, R, E, sep, {label:"Properties", key:"props", fn:()=>this.adProps(z)}];
      }
      if (z.kind==="secondary") return [
        {label:"Transfer from Master", fn:()=>this.secAction(z,"refresh")},
        {label:"Reload from Master", fn:()=>this.secAction(z,"retransfer")}, sep,
        {label:"Delete", key:"delete", fn:()=>this.deleteZone(z)}, R, E, sep, {label:"Properties", key:"props", fn:()=>this.zoneProps(z)}];
      const items = z.reverse
        ? [{label:"New Pointer (PTR)...", fn:()=>this.recordDlg(z,"PTR")}, {label:"New Alias (CNAME)...", fn:()=>this.recordDlg(z,"CNAME")}]
        : [{label:"New Host (A or AAAA)...", fn:()=>this.recordDlg(z,"A")}, {label:"New Alias (CNAME)...", fn:()=>this.recordDlg(z,"CNAME")},
           {label:"New Mail Exchanger (MX)...", fn:()=>this.recordDlg(z,"MX")}];
      return [...items, {label:"Other New Records...", fn:()=>this.otherRecords(z)}, sep,
              {label:"Delete", key:"delete", fn:()=>this.deleteZone(z)}, R, E, sep, {label:"Properties", key:"props", fn:()=>this.zoneProps(z)}];
    }
    return [R];
  },
  rowActions(rid){
    const [kind, ...rest] = rid.split(":");
    if (kind==="r") {
      const zn = rest.slice(0,-1).join(":"), z=this.zones[zn], zm=this.zoneByName(zn);
      if (zm.kind==="secondary") return [{label:"Read-only copy — edit this record on the master server", disabled:true},
        {sep:true}, {label:"Transfer from Master", fn:()=>this.secAction(zm,"refresh")}, {label:"Refresh", fn:()=>refresh()}];
      const recs = this.selectedRecords();
      const r = z.records[+rest[rest.length-1]];
      if (zm.kind==="ad" && (r.type==="SOA" || (r.type==="NS" && r.name==="@")))
        return [{label:"Properties", key:"props", bold:true, fn:()=>this.adProps(zm)}];
      if (r.type==="SOA") return [{label:"Properties", key:"props", bold:true, fn:()=>this.zoneProps(zm,1)}];
      if (r.type==="NS" && r.name==="@") return [{label:"Properties", key:"props", bold:true, fn:()=>this.zoneProps(zm,2)},
        {label:"Delete", key:"delete", fn:()=>this.deleteRecords(zm, recs)}];
      return [{label:"Properties", key:"props", bold:true, fn:()=>this.recordDlg(zm, r.type, r)}, {sep:true},
              {label:"Delete", key:"delete", fn:()=>this.deleteRecords(zm, recs)}, {sep:true}, {label:"Refresh", fn:()=>refresh()}];
    }
    if (kind==="zp") return this.nodeActions(S.sel).filter(a=>a.key==="props").map(a=>({...a,bold:true}));
    const acts = this.nodeActions(rid);
    return [{label:"Open", bold:true, fn:()=>select(rid)}, {sep:true}, ...acts.filter(a=>a.label!=="Refresh"&&a.label!=="Export List...")];
  },
  selectedRecords(){
    const [zn] = this.parseZoneSel(S.sel); const z=this.zones[zn]; if(!z) return [];
    return [...S.listSel].filter(i=>i.startsWith("r:")).map(i=>z.records[+i.split(":").pop()]).filter(Boolean);
  },
  toolbar(){
    const v=this.ov.info, [k]=S.sel.split(":");
    if (k!=="dsrv") return [];
    return ["|", ["start","Start the service",()=>this.svc("start"),v.running], ["stop","Stop the service",()=>this.svc("stop"),!v.running],
            ["restartB","Restart the service",()=>this.svc("restart"),false]];
  },

  /* ---------------- operations ---------------- */
  async recordsCall(z, body, msg){
    const r = await act("Updating zone", ()=>api("POST",`/api/dns/zones/${encodeURIComponent(z.name)}/records`, body), msg);
    if (r && r.messages && r.messages.length) await msgBox(r.messages.join("\n"),"warn","OK","DNS");
    return r;
  },
  async deleteRecords(z, recs){
    recs = recs.filter(r=>r.type!=="SOA");
    if (!recs.length) return;
    const nsApex = recs.filter(r=>r.type==="NS"&&r.name==="@").length;
    const allNs = (this.zones[z.name]?.records||[]).filter(r=>r.type==="NS"&&r.name==="@").length;
    if (nsApex && nsApex>=allNs) return msgBox("A zone must keep at least one name server (NS) record.","err");
    const what = recs.length===1 ? `the record ${this.dispName(z,recs[0])} (${recs[0].type})` : `these ${recs.length} records`;
    if (!await confirmBox(`Do you want to delete ${what} from the server?`)) return;
    await this.recordsCall(z, {delete:recs.map(r=>({name:r.name,type:r.type,data:r.data}))}, "Record deleted");
  },
  async secAction(z, how){
    await act(how==="refresh" ? "Checking the master for changes" : "Reloading the zone from the master",
      ()=>api("POST",`/api/dns/service/${how}:${encodeURIComponent(z.name)}`), how==="refresh" ? "Transfer from master requested" : "Zone reloaded from master");
  },
  async deleteFolder(z, path){
    const recs = (this.zones[z.name]?.records||[]).filter(r=>r.name===path || r.name.endsWith("."+path));
    if (!recs.length) return;
    if (!await confirmBox(`Delete the domain ${path}.${z.name} and all ${recs.length} record(s) in it?`,"warn")) return;
    await this.recordsCall(z, {delete:recs.map(r=>({name:r.name,type:r.type,data:r.data}))}, "Domain deleted");
    select("z:"+z.name, true);
  },
  async deleteZone(z){
    const kind = z.kind==="forward" ? "conditional forwarder" : "zone";
    if (!await confirmBox(`Do you want to delete the ${kind} ${z.name} from the server?${z.kind==="primary"?"\n\nThe zone file is moved to the backup folder.":""}`,"warn")) return;
    await act("Deleting "+kind, ()=>api("DELETE","/api/dns/zones/"+encodeURIComponent(z.name)), "Deleted "+z.name);
    select(z.kind==="forward"?"cf":(z.reverse?"rev":"fwd"), true);
  },
  async svc(action){
    const L={start:"Starting",stop:"Stopping",restart:"Restarting",flush:"Clearing cache",reload:"Reloading zones"};
    if (action==="stop" && !await confirmBox("Stopping the DNS server means no computer using it can resolve names.\n\nStop the service?","warn")) return;
    await act(L[action], ()=>api("POST","/api/dns/service/"+action), action==="flush"?"Cache cleared":action==="reload"?"Zones reloaded":"Done");
  },
  about(){ msgBox(`DNS Manager (DHCP/DNS Manager ${S.ov?S.ov.app_version:""})\nA Windows-style console for BIND 9.\n\nServer: ${this.ov.fqdn}\n${this.ov.info.version||"DNS server not running"}`,"info",[{label:"OK",def:true}],"About DNS Manager"); },

  /* ---------------- record dialogs ---------------- */
  async recordDlg(z, type, r0, sub){
    sub = (!r0 && sub) ? sub : "";
    const edit = !!r0;
    const zd = await this.zone(z.name);
    const relHost = h => { h=(h||"").replace(/\.$/,""); return h; };
    const f = r0 ? r0.data.split(/\s+/) : [];
    let body = "", ptrOpt = false, title = "";
    const nameField = (lbl, val, hint) => `<div>${lbl}</div><input type="text" id="rn" style="width:100%" value="${esc(val)}" ${edit?"disabled":""}>
      <div style="margin-top:8px">Fully qualified domain name (FQDN):</div><input type="text" id="rfq" style="width:100%" disabled>`;
    const ttlField = v => `<div class="row" style="margin-top:12px"><label class="l" style="width:150px">Time to live (TTL) seconds:</label><input type="number" id="rttl" min="0" value="${v??3600}" style="width:100px"> <span class="muted" id="rttlh"></span></div>`;
    const nm = r0 ? (r0.name==="@"?"":r0.name) : "";
    if (type==="A" || type==="AAAA") {
      title = edit ? `${nm||"(same as parent folder)"} Properties` : "New Host";
      body = nameField("Name (uses parent domain name if blank):", nm) +
        `<div style="margin-top:8px">IP address:</div><input type="text" id="rd" class="ipf" style="width:260px" value="${esc(r0?r0.data:"")}" placeholder="192.168.1.10 or IPv6">
         <div class="row" style="margin-top:10px"><label><input type="checkbox" id="rptr" ${edit?"":"checked"}> ${edit?"Update":"Create"} associated pointer (PTR) record</label></div>` + ttlField(r0?.ttl);
      ptrOpt = true;
    } else if (type==="CNAME") {
      title = edit ? `${nm} Properties` : "New Resource Record";
      body = nameField("Alias name (uses parent domain if left blank):", nm) +
        `<div style="margin-top:8px">Fully qualified domain name (FQDN) for target host:</div><input type="text" id="rd" style="width:100%" value="${esc(r0?r0.data:"")}">
         <div class="muted" style="margin-top:4px">A single name like "nas" means nas.${esc(z.name)}</div>` + ttlField(r0?.ttl);
    } else if (type==="MX") {
      title = edit ? `${nm||"(same as parent folder)"} Properties` : "New Resource Record";
      body = nameField("Host or child domain (uses parent domain name if left blank):", nm) +
        `<div style="margin-top:8px">Fully qualified domain name (FQDN) of mail server:</div><input type="text" id="rd" style="width:100%" value="${esc(f[1]||"")}">
         <div class="row" style="margin-top:8px"><label class="l">Mail server priority:</label><input type="number" id="rp" min="0" max="65535" value="${esc(f[0]||10)}" style="width:80px"></div>` + ttlField(r0?.ttl);
    } else if (type==="PTR") {
      title = edit ? `${this.dispName(zd,r0)} Properties` : "New Resource Record";
      const isV4 = z.name.endsWith(".in-addr.arpa");
      const prefix = isV4 ? z.name.replace(/\.in-addr\.arpa$/,"").split(".").reverse().join(".")+"." : "";
      const cur = r0 ? this.dispName(zd, r0) : prefix;
      body = (isV4 ? `<div>Host IP Address:</div><input type="text" id="rip" class="ipf" style="width:200px" value="${esc(cur)}" ${edit?"disabled":""}>`
                   : `<div>Name (relative to ${esc(z.name)}):</div><input type="text" id="rn" style="width:100%" value="${esc(nm)}" ${edit?"disabled":""}>`) +
        `<div style="margin-top:8px">Fully qualified domain name (FQDN):</div><input type="text" id="rfq" style="width:100%" disabled>
         <div style="margin-top:8px">Host name:</div><input type="text" id="rd" style="width:100%" value="${esc(r0?r0.data:"")}" placeholder="pc1.home.lan">` + ttlField(r0?.ttl);
    } else if (type==="TXT") {
      title = edit ? `${nm||"(same as parent folder)"} Properties` : "New Resource Record";
      body = nameField("Record name (uses parent domain if left blank):", nm) +
        `<div style="margin-top:8px">Text:</div><textarea id="rd" rows="5" style="width:100%">${esc(r0?unquoteTxt(r0.data):"")}</textarea>` + ttlField(r0?.ttl);
    } else if (type==="SRV") {
      title = edit ? `${nm} Properties` : "New Resource Record";
      const m = (nm||"").match(/^(_[^.]+)\.(_[^.]+)(?:\.(.*))?$/) || [];
      body = `<div class="row"><label class="l">Domain:</label><input type="text" disabled value="${esc(z.name)}" style="flex:1"></div>
        <div class="row"><label class="l">Service:</label><input type="text" id="rsv" value="${esc(m[1]||"_http")}" style="width:160px" ${edit?"disabled":""}></div>
        <div class="row"><label class="l">Protocol:</label><select id="rpr" ${edit?"disabled":""}>${["_tcp","_udp","_tls"].map(p=>`<option ${m[2]===p?"selected":""}>${p}</option>`).join("")}</select></div>
        <div class="row"><label class="l">Priority:</label><input type="number" id="rpri" value="${esc(f[0]||0)}" style="width:80px"></div>
        <div class="row"><label class="l">Weight:</label><input type="number" id="rw" value="${esc(f[1]||0)}" style="width:80px"></div>
        <div class="row"><label class="l">Port number:</label><input type="number" id="rpo" value="${esc(f[2]||80)}" style="width:80px"></div>
        <div style="margin-top:6px">Host offering this service:</div><input type="text" id="rd" style="width:100%" value="${esc(f[3]||"")}">` + ttlField(r0?.ttl);
    } else if (type==="NS") {
      title = edit ? `${nm} Properties` : "New Delegation";
      body = nameField("Delegated domain (child of this zone):", nm) +
        `<div style="margin-top:8px">Name server FQDN:</div><input type="text" id="rd" style="width:100%" value="${esc(r0?r0.data:"")}">` + ttlField(r0?.ttl);
    } else if (type==="CAA") {
      title = edit ? `${nm||"(same as parent folder)"} Properties` : "New Resource Record";
      const cm = r0 ? r0.data.match(/^(\d+)\s+(\S+)\s+"?([^"]*)"?$/) || [] : [];
      body = nameField("Record name (uses parent domain if left blank):", nm) +
        `<div class="row" style="margin-top:8px"><label class="l">Flags:</label><select id="rcf"><option value="0">0 (non-critical)</option><option value="128" ${cm[1]==="128"?"selected":""}>128 (critical)</option></select></div>
         <div class="row"><label class="l">Tag:</label><select id="rct">${["issue","issuewild","iodef"].map(t=>`<option ${cm[2]===t?"selected":""}>${t}</option>`).join("")}</select></div>
         <div class="row"><label class="l">Value:</label><input type="text" id="rd" style="flex:1" value="${esc(cm[3]||"letsencrypt.org")}"></div>` + ttlField(r0?.ttl);
    }
    const build = ctx => {
      let name = ctx.$("#rn") ? ctx.$("#rn").value.trim() : "";
      let data = ctx.$("#rd").value.trim();
      if (type==="PTR" && ctx.$("#rip")) {
        const ip = ctx.$("#rip").value.trim(); if (!isIp(ip)) throw new Error("Enter the full host IP address, e.g. 192.168.1.20");
        const rp = ip.split(".").reverse().join(".")+".in-addr.arpa";
        if (!rp.endsWith("."+z.name) && rp!==z.name) throw new Error(`The address ${ip} does not belong to the zone ${z.name}.`);
        name = rp===z.name ? "@" : rp.slice(0, -z.name.length-1);
        if (!data.includes(".")) throw new Error("Enter the full host name, e.g. pc1.home.lan");
      }
      if (type==="SRV") name = `${ctx.$("#rsv").value.trim()}.${ctx.$("#rpr").value}`;
      if (type==="MX") data = {preference:+ctx.$("#rp").value, host:data};
      if (type==="SRV") data = {priority:+ctx.$("#rpri").value, weight:+ctx.$("#rw").value, port:+ctx.$("#rpo").value, target:data};
      if (type==="CAA") data = {flags:+ctx.$("#rcf").value, tag:ctx.$("#rct").value, value:data};
      let t = type;
      if (type==="A" && data.includes(":")) t = "AAAA";
      if ((type==="A"||type==="AAAA") && !data) throw new Error("Enter an IP address.");
      if (sub && type!=="PTR" && !(type==="SRV" && sub.startsWith("_"))) name = name && name!=="@" ? name+"."+sub : sub;
      if (edit) name = r0.name;
      return {name:name||"@", type:t, ttl:+ctx.$("#rttl").value, data};
    };
    const fqUpd = ctx => { const n=ctx.$("#rn"), fq=ctx.$("#rfq"); if(!fq) return;
      if (ctx.$("#rip")) { const ip=ctx.$("#rip").value.trim(); fq.value = isIp(ip)? ip.split(".").reverse().join(".")+".in-addr.arpa" : ""; return; }
      const v=n?n.value.trim():""; fq.value = (v?v+".":"")+(sub?sub+".":"")+z.name+"."; };
    const ttlUpd = ctx => { const e=ctx.$("#rttlh"); if(e) e.textContent = "("+fmtDur(+ctx.$("#rttl").value||0).replace("0 minutes","0 seconds")+")"; };
    await dialog({title, width:420, body:`<div style="width:390px">${body}</div>`,
      buttons: edit ? [{label:"OK",def:true,fn:async ctx=>{ const n=build(ctx);
          await this.recordsCall(z,{delete:[{name:r0.name,type:r0.type,data:r0.data}], add:[n], ptr:ptrOpt&&ctx.$("#rptr")?.checked}, "Record updated"); }},
          {label:"Cancel",value:null}]
        : [{label:type==="A"?"Add Host":"OK",def:true,close:type!=="A",fn:async ctx=>{ const n=build(ctx);
            const r = await this.recordsCall(z,{add:[n], ptr:ptrOpt&&ctx.$("#rptr")?.checked}, "Record created");
            if (type==="A") { await msgBox(`The host record ${ctx.$("#rfq").value.replace(/^\./,"")} was successfully created.`,"info",[{label:"OK",def:true}],"DNS");
              ctx.$("#rn").value=""; ctx.$("#rd").value=""; fqUpd(ctx); ctx.$("#rn").focus(); } }},
           {label:type==="A"?"Done":"Cancel",value:null}],
      onShow: ctx => { ["#rn","#rip"].forEach(s=>{ const e=ctx.$(s); if(e) e.oninput=()=>fqUpd(ctx); }); fqUpd(ctx);
        ctx.$("#rttl").oninput=()=>ttlUpd(ctx); ttlUpd(ctx); }});
  },
  async otherRecords(z, sub){
    const types = (z.reverse ? ["PTR","CNAME","TXT","NS"] : ["A","AAAA","CAA","CNAME","MX","NS","SRV","TXT"]).filter(t => z.kind!=="ad" || t!=="CAA");
    let sel = types[0];
    await dialog({title:"Resource Record Type", width:420, body:`
      <div>Select a resource record type:</div>
      <div class="lst" id="tl" style="height:150px;margin-top:4px">${types.map((t,i)=>`<div class="li${i?"":" sel"}" data-t="${t}">${esc(TYPE_LABEL[t])}</div>`).join("")}</div>
      <div style="margin-top:8px">Description:</div><div class="note" id="tdsc" style="border:1px solid #ccc;background:#fff;padding:6px;height:60px">${esc(TYPE_DESC[sel])}</div>`,
      buttons:[{label:"Create Record...",def:true,fn:()=>{ setTimeout(()=>this.recordDlg(z, sel==="AAAA"?"A":sel, null, sub),10); }},{label:"Done",value:null}],
      onShow: ctx => { ctx.$("#tl").onclick = e => { const li=e.target.closest(".li"); if(!li) return; sel=li.dataset.t;
          ctx.$$("#tl .li").forEach(x=>x.classList.toggle("sel",x===li)); ctx.$("#tdsc").textContent=TYPE_DESC[sel]; };
        ctx.$("#tl").ondblclick = () => $(".btn.def",ctx.el).click(); }});
  },

  /* ---------------- zone wizard ---------------- */
  async zoneWizard(reverse){
    const W = {kind:"primary", reverse: reverse===undefined?null:reverse, name:"", network:"", dynamic:"secure", primaries:[]};
    let p = 0;
    const pages = () => ["welcome","type", ...(reverse===undefined?["dir"]:[]), W.reverse?"rname":"name", ...(W.kind==="primary"?["file","dyn"]:["primaries"]), "finish"];
    const mask=document.createElement("div"); mask.className="mask";
    const dlg=document.createElement("div"); dlg.className="dlg";
    dlg.innerHTML=`<div class="dt"><span>New Zone Wizard</span><span class="x">&#10005;</span></div><div class="wz"></div>`;
    mask.appendChild(dlg); document.body.appendChild(mask);
    const wz=$(".wz",dlg), close=()=>mask.remove(), c={$:s=>dlg.querySelector(s)};
    $(".x",dlg).onclick=close;
    const hdr=(t,s)=>`<div class="wzh"><div style="flex:1"><h3>${t}</h3><p>${s}</p></div>${I.zone.replace('width="16" height="16"','width="40" height="40"')}</div>`;
    const zoneName = () => W.reverse ? W.network.split(".").filter(Boolean).reverse().join(".")+".in-addr.arpa" : W.name;
    let collect = () => {};
    const render = () => {
      const pg = pages()[p]; let h="";
      if (pg==="welcome") h=`<div class="wzw"><div class="side">${I.dnsRoot.replace('width="16" height="16"','width="64" height="64"')}</div><div class="ct">
        <h2>Welcome to the New Zone Wizard</h2><p class="note">This wizard helps you create a new zone for your DNS server.</p>
        <p class="note">A zone translates DNS names to related data, such as IP addresses or network services.</p><p class="note" style="margin-top:40px">To continue, click Next.</p></div></div>`;
      if (pg==="type") h=hdr("Zone Type","The DNS server supports various types of zones and storage.")+`<div class="wzb">
        <p>Select the type of zone you want to create:</p>
        <div class="row"><label><input type="radio" name="zk" value="primary" ${W.kind==="primary"?"checked":""}> <b>Primary zone</b></label></div>
        <div class="note" style="margin-left:24px">Creates a copy of a zone that can be updated directly on this server.</div>
        <div class="row" style="margin-top:10px"><label><input type="radio" name="zk" value="secondary" ${W.kind==="secondary"?"checked":""}> <b>Secondary zone</b></label></div>
        <div class="note" style="margin-left:24px">Creates a copy of a zone that exists on another server. This option helps balance the processing load of primary servers and provides fault tolerance.</div>
        <div class="row" style="margin-top:10px"><label class="muted"><input type="radio" disabled> Stub zone</label></div></div>`;
      if (pg==="dir") h=hdr("Forward or Reverse Lookup Zone","You can use this zone to translate DNS names into IP addresses or IP addresses into DNS names.")+`<div class="wzb">
        <p>Choose whether you want to create a forward lookup zone or a reverse lookup zone.</p>
        <div class="row"><label><input type="radio" name="zd" value="f" ${!W.reverse?"checked":""}> <b>Forward lookup zone</b></label></div>
        <div class="note" style="margin-left:24px">A forward lookup zone translates DNS names into IP addresses and provides information about available network services.</div>
        <div class="row" style="margin-top:10px"><label><input type="radio" name="zd" value="r" ${W.reverse?"checked":""}> <b>Reverse lookup zone</b></label></div>
        <div class="note" style="margin-left:24px">A reverse lookup zone translates IP addresses into DNS names.</div></div>`;
      if (pg==="name") h=hdr("Zone Name","What is the name of the new zone?")+`<div class="wzb">
        <p class="note">The zone name specifies the portion of the DNS namespace for which this server is authoritative. It might be your organization's domain name (for example, example.com) or a portion of the domain name (for example, home.example.com). For a home network a private name such as home.lan or home.arpa works well.</p>
        <div>Zone name:</div><input type="text" id="zn" style="width:100%" value="${esc(W.name)}"></div>`;
      if (pg==="rname") h=hdr("Reverse Lookup Zone Name","A reverse lookup zone translates IP addresses into DNS names.")+`<div class="wzb">
        <p class="note">To identify the reverse lookup zone, type the network ID or the name of the zone.</p>
        <div class="row"><label><input type="radio" checked> Network ID:</label></div>
        <div style="margin-left:24px"><input type="text" id="znet" class="ipf" value="${esc(W.network)}" placeholder="192.168.1">
        <p class="note">The network ID is the portion of the IP addresses that belongs to this zone. Enter the network ID in its normal (not reversed) order, e.g. 192.168.1</p>
        <div>Reverse lookup zone name:</div><input type="text" id="zrn" disabled style="width:100%"></div></div>`;
      if (pg==="file") h=hdr("Zone File","You can create a new zone file or use a file copied from another DNS server.")+`<div class="wzb">
        <p>Do you want to create a new zone file or use an existing file that you have copied from another DNS server?</p>
        <div class="row"><label><input type="radio" checked> Create a new file with this file name:</label></div>
        <div style="margin-left:24px"><input type="text" disabled style="width:100%" value="db.${esc(zoneName())}"></div>
        <div class="row"><label class="muted"><input type="radio" disabled> Use this existing file</label></div></div>`;
      if (pg==="dyn") h=hdr("Dynamic Update","You can specify that this DNS zone accepts secure, nonsecure, or no dynamic updates.")+`<div class="wzb">
        <p class="note">Dynamic updates enable DNS client computers to register and dynamically update their resource records with a DNS server whenever changes occur.</p>
        <div class="row"><label><input type="radio" name="dy" value="secure" ${W.dynamic==="secure"?"checked":""}> <b>Allow only secure dynamic updates (recommended)</b></label></div>
        <div class="note" style="margin-left:24px">Only this server's DHCP service (signed with its TSIG key) can register clients. Choose this so DHCP clients appear in DNS automatically.</div>
        <div class="row" style="margin-top:8px"><label><input type="radio" name="dy" value="nonsecure" ${W.dynamic==="nonsecure"?"checked":""}> Allow both nonsecure and secure dynamic updates</label></div>
        <div class="note" style="margin-left:24px">Dynamic updates of resource records are accepted from any client on the local networks. <b>This option is a significant security vulnerability</b> because updates can be accepted from untrusted sources.</div>
        <div class="row" style="margin-top:8px"><label><input type="radio" name="dy" value="none" ${W.dynamic==="none"?"checked":""}> Do not allow dynamic updates</label></div>
        <div class="note" style="margin-left:24px">Dynamic updates of resource records are not accepted by this zone. You must update these records manually.</div></div>`;
      if (pg==="primaries") h=hdr("Master DNS Servers","The secondary zone is copied from one or more DNS servers.")+`<div class="wzb">
        <p class="note">Specify the DNS servers from which you want to copy the zone. Servers are contacted in the order shown.</p>${ipListWidget("pm",W.primaries)}</div>`;
      if (pg==="finish") h=`<div class="wzw"><div class="side">${I.dnsRoot.replace('width="16" height="16"','width="64" height="64"')}</div><div class="ct">
        <h2>Completing the New Zone Wizard</h2><p class="note">You have successfully completed the New Zone Wizard. You specified the following settings:</p>
        <table class="kv"><tr><td>Name:</td><td>${esc(zoneName())}</td></tr><tr><td>Type:</td><td>${W.kind==="primary"?"Standard Primary":"Secondary"}</td></tr>
        <tr><td>Lookup type:</td><td>${W.reverse?"Reverse":"Forward"}</td></tr>
        ${W.kind==="primary"?`<tr><td>File name:</td><td>db.${esc(zoneName())}</td></tr><tr><td>Dynamic updates:</td><td>${{secure:"Secure only",nonsecure:"Nonsecure and secure",none:"None"}[W.dynamic]}</td></tr>`
          :`<tr><td>Master servers:</td><td>${esc(W.primaries.join(", "))}</td></tr>`}</table>
        <p class="note">To close this wizard and create the new zone, click Finish.</p></div></div>`;
      const last = pg==="finish";
      wz.innerHTML = h + `<div class="wzf"><button class="btn" id="wb" ${p===0?"disabled":""}>&lt; Back</button><button class="btn def" id="wnx">${last?"Finish":"Next &gt;"}</button><button class="btn" id="wc">Cancel</button></div>`;
      c.$("#wc").onclick=close; c.$("#wb").onclick=()=>{ try{collect(true);}catch(e){} p--; render(); };
      c.$("#wnx").onclick=async()=>{ try{ collect(false); } catch(e){ return msgBox(e.message,"err"); } if(last) return finish(); p++; render(); };
      collect = () => {};
      if (pg==="type") collect=()=>{ W.kind=dlg.querySelector("input[name=zk]:checked").value; };
      if (pg==="dir") collect=()=>{ W.reverse=dlg.querySelector("input[name=zd]:checked").value==="r"; };
      if (pg==="name") collect=back=>{ W.name=c.$("#zn").value.trim().toLowerCase().replace(/\.$/,"");
        if(!back && !/^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)*$/.test(W.name)) throw new Error("Enter a valid zone name, for example home.lan"); };
      if (pg==="rname") { const u=()=>{ const v=c.$("#znet").value.trim(); c.$("#zrn").value = /^\d+(\.\d+){0,2}$/.test(v)? v.split(".").reverse().join(".")+".in-addr.arpa":""; };
        c.$("#znet").oninput=u; u();
        collect=back=>{ W.network=c.$("#znet").value.trim(); if(!back && !/^\d{1,3}(\.\d{1,3}){0,2}$/.test(W.network)) throw new Error("Enter the network ID as 1 to 3 octets, for example 192.168.1"); }; }
      if (pg==="dyn") collect=()=>{ W.dynamic=dlg.querySelector("input[name=dy]:checked").value; };
      if (pg==="primaries") { const it=bindIpList(c,"pm"); collect=back=>{ const v=c.$("#pmin").value.trim(); if(isIp(v)&&!it().includes(v)) c.$("#pmadd").click(); W.primaries=it(); if(!back&&!W.primaries.length) throw new Error("Enter at least one master server."); }; }
      { const f=wz.querySelector(".wzb input[type=text]:not([disabled])"); f?f.focus():c.$("#wnx").focus(); }
    };
    dlg.addEventListener("keydown", e=>{ if(e.key==="Escape") close(); if(e.key==="Enter"&&e.target.tagName==="INPUT"&&e.target.type==="text"&&!e.target.id.endsWith("in")){ e.preventDefault(); c.$("#wnx").click(); } });
    const finish = async () => {
      const body = {kind:W.kind, dynamic:W.dynamic, primaries:W.primaries};
      if (W.reverse) body.network=W.network; else body.name=W.name;
      try { const r = await act("Creating zone", ()=>api("POST","/api/dns/zones",body), "Zone created");
        close(); select("z:"+r.name); } catch(e){}
    };
    render();
  },
  async cfDlg(z){
    const edit=!!z;
    await dialog({title: edit?`${z.name} Properties`:"New Conditional Forwarder", width:470, body:`<div style="width:440px">
      <div>DNS Domain:</div><input type="text" id="cfn" style="width:100%" value="${esc(z?z.name:"")}" ${edit?"disabled":""}>
      <div style="margin:10px 0 4px">IP addresses of the master servers:</div>${ipListWidget("cf", z?z.forwarders:[])}
      <p class="note muted">Queries for names in this domain are sent only to these servers (for example a company network over VPN, or a router's own domain).</p></div>`,
      buttons:[{label:"OK",def:true,fn:async ctx=>{
        const pend=ctx.$("#cfin").value.trim(); const lst=[...ctx.$("#cflst").children].map(x=>x.textContent); if(isIp(pend)&&!lst.includes(pend)) lst.push(pend);
        if (!lst.length) throw new Error("Enter at least one IP address.");
        if (edit) await act("Saving", ()=>api("PUT","/api/dns/zones/"+encodeURIComponent(z.name),{forwarders:lst}), "Conditional forwarder saved");
        else { const r = await act("Creating conditional forwarder", ()=>api("POST","/api/dns/zones",{kind:"forward",name:ctx.$("#cfn").value.trim(),forwarders:lst}), "Conditional forwarder created"); select("z:"+r.name); }
      }},{label:"Cancel",value:null}], onShow: ctx=>bindIpList(ctx,"cf")});
  },

  /* ---------------- zone properties ---------------- */
  async zoneProps(z, tab=0){
    const zd = z.kind==="primary" ? await this.zone(z.name, true) : z;
    const s = zd.soa || {};
    const ns = (zd.records||[]).filter(r=>r.type==="NS"&&r.name==="@").map(r=>r.data);
    const tabs = [{name:"General", html:`
      <div class="row"><label class="l">Status:</label><b>${this.ov.info.running?"Running":"Not running"}</b></div>
      <div class="row"><label class="l">Type:</label>${z.kind==="primary"?"Primary":"Secondary"}</div>
      ${z.kind==="primary"?`<div class="row"><label class="l">Zone file name:</label><input type="text" disabled value="db.${esc(z.name)}" style="flex:1"></div>
      <div class="row"><label class="l">Dynamic updates:</label><select id="zdy">
        <option value="secure" ${z.dynamic==="secure"?"selected":""}>Secure only</option>
        <option value="nonsecure" ${z.dynamic==="nonsecure"?"selected":""}>Nonsecure and secure</option>
        <option value="none" ${(z.dynamic||"none")==="none"?"selected":""}>None</option></select></div>
      <p class="note muted">Secure updates are signed with this server's DHCP key, so DHCP clients are registered automatically when DNS dynamic updates are enabled in the DHCP console (IPv4 › Properties › DNS).</p>`
      :`<div style="margin-top:8px">Master servers:</div>${ipListWidget("zpm", z.primaries||[])}`}`}];
    if (z.kind==="primary") {
      tabs.push({name:"Start of Authority (SOA)", html:`
        <div class="row"><label class="l">Serial number:</label><input type="number" id="ss" value="${s.serial}" style="width:130px"> <button class="btn" id="sinc">Increment</button></div>
        <div style="margin-top:6px">Primary server:</div><input type="text" id="sp" style="width:100%" value="${esc(s.primary)}">
        <div style="margin-top:6px">Responsible person:</div><input type="text" id="se" style="width:100%" value="${esc((s.email||"").replace(/\.$/,""))}">
        ${[["Refresh interval:","sr",s.refresh],["Retry interval:","sy",s.retry],["Expires after:","sx",s.expire],["Minimum (default) TTL:","sm",s.minimum],["TTL for this record:","st",s.ttl]]
          .map(([l,i,v])=>`<div class="row"><label class="l" style="width:150px">${l}</label><input type="number" id="${i}" value="${v}" style="width:100px"> seconds <span class="muted" data-h="${i}"></span></div>`).join("")}`});
      tabs.push({name:"Name Servers", html:`<div class="note">To add name servers to the list, type the server's fully qualified domain name and click Add.</div>
        <div class="row" style="margin-top:6px"><input type="text" id="nsin" style="flex:1" placeholder="ns1.${esc(z.name)}"><button class="btn" id="nsadd">Add</button></div>
        <div class="row" style="align-items:flex-start"><div class="lst" id="nsl" style="flex:1;height:150px">${ns.map(n=>`<div class="li">${esc(n)}</div>`).join("")}</div><button class="btn" id="nsrm">Remove</button></div>`});
      tabs.push({name:"Zone Transfers", html:`<div class="note">A zone transfer sends a copy of the zone to the servers that request a copy.</div>
        <div class="row" style="margin-top:10px"><label><input type="checkbox" id="xt" ${(z.transfer||"none")!=="none"?"checked":""}> Allow zone transfers:</label></div>
        <div style="margin-left:24px">
          <div class="row"><label><input type="radio" name="xtm" value="any" ${z.transfer==="any"?"checked":""}> To any server</label></div>
          <div class="row"><label><input type="radio" name="xtm" value="list" ${z.transfer!=="any"?"checked":""}> Only to the following servers</label></div>
          ${ipListWidget("xtl", z.transfer_list||[])}
          <div class="row"><label><input type="checkbox" id="xn" ${z.notify!==false && (z.transfer||"none")!=="none"?"checked":""}> Automatically notify these servers when the zone changes</label></div></div>
          <details style="margin-top:6px"><summary>Recent transfers and notifies (${(zd.transfers||[]).length})</summary>
          <pre class="log" style="height:auto;max-height:130px;margin-top:4px">${(zd.transfers||[]).length ? zd.transfers.map(esc).join("\n") : "Nothing logged recently."}</pre></details>`});
    }
    await dialog({title:`${z.name} Properties`, width:520, tabs, buttons:[
      {label:"OK",def:true,fn:async ctx=>{ await save(ctx); }},{label:"Cancel",value:null},{label:"Apply",close:false,fn:async ctx=>{ await save(ctx); }}],
      onShow: ctx => {
        if (tab) ctx.$$(".tab")[tab].click();
        if (z.kind!=="primary") { bindIpList(ctx,"zpm"); return; }
        bindIpList(ctx,"xtl");
        ctx.$("#sinc").onclick=()=>ctx.$("#ss").value=+ctx.$("#ss").value+1;
        const hint=()=>ctx.$$("[data-h]").forEach(e=>e.textContent="("+fmtDur(+ctx.$("#"+e.dataset.h).value||0)+")");
        ctx.$$("input[type=number]").forEach(i=>i.oninput=hint); hint();
        const nsl=ctx.$("#nsl");
        nsl.onclick=e=>{ const li=e.target.closest(".li"); if(li) [...nsl.children].forEach(x=>x.classList.toggle("sel",x===li)); };
        ctx.$("#nsadd").onclick=()=>{ const v=ctx.$("#nsin").value.trim(); if(!v) return; nsl.insertAdjacentHTML("beforeend",`<div class="li">${esc(v)}</div>`); ctx.$("#nsin").value=""; };
        ctx.$("#nsrm").onclick=()=>{ const s=$(".li.sel",nsl); if(s) s.remove(); };
        const xtUpd=()=>ctx.$$("input[name=xtm], #xn, #xtlin, #xtladd, #xtlrm, #xtlupb, #xtldn").forEach(i=>i.disabled=!ctx.$("#xt").checked);
        ctx.$("#xt").onchange=xtUpd; xtUpd();
      }});
    const self=this;
    async function save(ctx){
      const b={};
      if (z.kind==="secondary") { b.primaries=[...ctx.$("#zpmlst").children].map(x=>x.textContent); }
      else {
        b.dynamic=ctx.$("#zdy").value;
        const newSoa={serial:+ctx.$("#ss").value, primary:ctx.$("#sp").value.trim(), email:ctx.$("#se").value.trim(),
          refresh:+ctx.$("#sr").value, retry:+ctx.$("#sy").value, expire:+ctx.$("#sx").value, minimum:+ctx.$("#sm").value, ttl:+ctx.$("#st").value};
        if (JSON.stringify(newSoa)!==JSON.stringify({serial:s.serial,primary:s.primary,email:(s.email||"").replace(/\.$/,""),refresh:s.refresh,retry:s.retry,expire:s.expire,minimum:s.minimum,ttl:s.ttl})) b.soa=newSoa;
        const newNs=[...ctx.$("#nsl").children].map(x=>x.textContent);
        if (JSON.stringify(newNs)!==JSON.stringify(ns)) b.ns=newNs;
        b.transfer = !ctx.$("#xt").checked ? "none" : ctx.$("input[name=xtm]:checked").value;
        b.transfer_list=[...ctx.$("#xtllst").children].map(x=>x.textContent);
        if (b.transfer==="list" && !b.transfer_list.length) throw new Error("Add at least one server that may receive zone transfers, or choose 'To any server'.");
        b.notify = ctx.$("#xn").checked;
        b.notify_list = b.transfer==="list" && b.notify ? b.transfer_list : [];
      }
      await act("Saving zone properties", ()=>api("PUT","/api/dns/zones/"+encodeURIComponent(z.name), b), "Zone properties saved");
    }
  },

  async adProps(z){
    const zd = await this.zone(z.name, true); const s = zd.soa || {};
    const ns = (zd.records||[]).filter(r=>r.type==="NS"&&r.name==="@").map(r=>r.data);
    dialog({title:`${z.name} Properties`, width:500, tabs:[{name:"General", html:`
      <div class="row"><label class="l">Status:</label><b>${this.ov.info.running?"Running":"Not running"}</b></div>
      <div class="row"><label class="l">Type:</label>Active Directory-Integrated Primary</div>
      <div class="row"><label class="l">Replication:</label>All DNS servers running on domain controllers in this domain</div>
      <div class="row"><label class="l">Dynamic updates:</label>Secure only</div>
      <p class="note muted">This zone is stored in the Active Directory database of the Samba domain controller and replicated to every domain controller automatically. Records you add or delete here are written straight into AD. Domain members register themselves securely.</p>`},
      {name:"Start of Authority (SOA)", html:`<table class="kv">
        <tr><td>Serial number</td><td>${s.serial??""}</td></tr><tr><td>Primary server</td><td>${esc(s.primary||"")}</td></tr>
        <tr><td>Responsible person</td><td>${esc(s.email||"")}</td></tr><tr><td>Refresh interval</td><td>${esc(fmtDur(s.refresh))}</td></tr>
        <tr><td>Retry interval</td><td>${esc(fmtDur(s.retry))}</td></tr><tr><td>Expires after</td><td>${esc(fmtDur(s.expire))}</td></tr>
        <tr><td>Minimum (default) TTL</td><td>${esc(fmtDur(s.minimum))}</td></tr></table>
        <p class="note muted">The SOA of an Active Directory zone is maintained by Samba.</p>`},
      {name:"Name Servers", html:`<div class="lst" style="height:120px">${ns.map(n=>`<div class="li">${esc(n)}</div>`).join("")}</div>
        <p class="note muted">Every domain controller that runs DNS is listed here automatically.</p>`}],
      buttons:[{label:"OK",def:true,value:null}]});
  },

  /* ---------------- server properties ---------------- */
  async serverProps(){
    const sv = this.ov.server;
    let ifs=[]; try { ifs=(await api("GET","/api/interfaces")).interfaces; } catch(e){}
    const addrs = ifs.flatMap(i=>i.addresses.map(a=>({ip:a.split("/")[0], ifn:i.name})));
    const all = (sv.listen||["any"]).includes("any");
    await dialog({title:`${this.ov.hostname.toUpperCase()} Properties`, width:540, tabs:[
      {name:"Interfaces", html:`<div class="note">Select the IP addresses that will serve DNS requests. The server can listen for DNS queries on all IP addresses defined on this computer, or you can limit it to selected IP addresses.</div>
        <div style="margin-top:10px">Listen on:</div>
        <div class="row"><label><input type="radio" name="lo" value="all" ${all?"checked":""}> All IP addresses</label></div>
        <div class="row"><label><input type="radio" name="lo" value="sel" ${all?"":"checked"}> Only the following IP addresses:</label></div>
        <div class="lst" id="ll" style="height:120px;margin-left:24px">${addrs.map(a=>`<div class="li"><label><input type="checkbox" value="${esc(a.ip)}" ${!all&&sv.listen.includes(a.ip)?"checked":""}> ${esc(a.ip)} <span class="muted">(${esc(a.ifn)})</span></label></div>`).join("")}</div>
        <div class="row"><label><input type="checkbox" id="l6" ${sv.listen_v6!==false?"checked":""}> Also listen on IPv6</label></div>`},
      {name:"Forwarders", html:`<div class="note">Forwarders are DNS servers that this server can use to resolve DNS queries for records that this server cannot resolve.</div>
        <div style="margin:10px 0 4px">IP Address:</div>${ipListWidget("fw", sv.forwarders||[])}
        <div class="row" style="margin-top:10px"><label><input type="checkbox" id="rh" ${sv.forward_only?"":"checked"}> Use root hints if no forwarders are available</label></div>
        <p class="note muted">Typical choices: your internet provider's DNS, 1.1.1.1 (Cloudflare), 9.9.9.9 (Quad9) or 8.8.8.8 (Google).</p>`},
      {name:"Advanced", html:`<fieldset><legend>Server options</legend>
        <div class="row"><label><input type="checkbox" id="nr" ${sv.recursion===false?"checked":""}> Disable recursion (also disables forwarders)</label></div>
        <div class="row"><label><input type="checkbox" id="dv" ${sv.dnssec!=="no"?"checked":""}> Enable DNSSEC validation for remote responses</label></div></fieldset>
        <div>Allow recursive queries from (one per line: localhost, localnets, any, or a network like 192.168.1.0/24):</div>
        <textarea id="ar" rows="4" style="width:100%;margin-top:4px">${esc((sv.allow_recursion||[]).join("\n"))}</textarea>`},
      {name:"Monitoring", html:`<div class="note">To verify the configuration of the server, perform a test query.</div>
        <div class="row" style="margin-top:10px"><input type="text" id="mq" value="www.example.com" style="flex:1"><select id="mt">${["A","AAAA","MX","PTR","TXT","NS","SOA"].map(t=>`<option>${t}</option>`).join("")}</select><button class="btn" id="mgo">Test Now</button></div>
        <pre class="log" id="mo" style="height:180px;margin-top:6px"></pre>`}],
      buttons:[{label:"OK",def:true,fn:async ctx=>{ await save(ctx); }},{label:"Cancel",value:null},{label:"Apply",close:false,fn:async ctx=>{ await save(ctx); }}],
      onShow: ctx => { bindIpList(ctx,"fw");
        const upd=()=>ctx.$$("#ll input").forEach(i=>i.disabled=ctx.$("input[name=lo]:checked").value==="all"); ctx.$$("input[name=lo]").forEach(r=>r.onchange=upd); upd();
        ctx.$("#mgo").onclick=async()=>{ ctx.$("#mo").textContent="Querying…"; try { ctx.$("#mo").textContent=(await api("POST","/api/dns/test",{name:ctx.$("#mq").value,type:ctx.$("#mt").value})).output||"(no answer)"; } catch(e){ ctx.$("#mo").textContent=e.message; } };
      }});
    async function save(ctx){
      const pend=ctx.$("#fwin").value.trim(); const fw=[...ctx.$("#fwlst").children].map(x=>x.textContent); if(isIp(pend)&&!fw.includes(pend)) fw.push(pend);
      const listen = ctx.$("input[name=lo]:checked").value==="all" ? ["any"] : ctx.$$("#ll input:checked").map(i=>i.value);
      if (!listen.length) throw new Error("Select at least one IP address to listen on.");
      await act("Saving DNS server properties", ()=>api("PUT","/api/dns/server",{listen, listen_v6:ctx.$("#l6").checked, forwarders:fw, forward_only:!ctx.$("#rh").checked,
        recursion:!ctx.$("#nr").checked, dnssec:ctx.$("#dv").checked?"auto":"no", allow_recursion:ctx.$("#ar").value.split(/[\n,;]+/)}), "Server properties saved");
    }
  },
  async testQuery(){
    await dialog({title:"nslookup", width:640, body:`<div class="row"><span>&gt;</span><input type="text" id="q" style="flex:1" placeholder="name or IP address"><select id="t">${["A","AAAA","MX","PTR","CNAME","TXT","NS","SOA","SRV"].map(t=>`<option>${t}</option>`).join("")}</select><button class="btn def" id="go">Query</button></div>
      <pre class="log" id="o" style="height:300px;margin-top:6px">Default Server:  ${esc(this.ov.hostname)}\nAddress:  127.0.0.1\n</pre>`,
      buttons:[{label:"Close",value:null}],
      onShow: ctx => { const run=async()=>{ let n=ctx.$("#q").value.trim(); if(!n) return; let t=ctx.$("#t").value; if(isIp(n)&&t==="A"){ t="PTR"; ctx.$("#t").value="PTR"; }
          ctx.$("#o").textContent += `\n> ${n} (${t})\n`; try { ctx.$("#o").textContent += ((await api("POST","/api/dns/test",{name:n,type:t})).output||"(no answer)")+"\n"; } catch(e){ ctx.$("#o").textContent += e.message+"\n"; }
          ctx.$("#o").scrollTop=1e9; ctx.$("#q").select(); };
        ctx.$("#go").onclick=run; ctx.$("#q").onkeydown=e=>{ if(e.key==="Enter"){ e.preventDefault(); e.stopPropagation(); run(); } }; }});
  },
  async importDlg(){
    let files = [], prev = null;
    const self = this;
    const draw = ctx => {
      ctx.$("#ztab").innerHTML = `<thead><tr><th></th><th>File</th><th>Zone name</th><th>Records</th><th>Status</th><th>Dynamic updates</th></tr></thead><tbody>` +
        prev.zones.map((z,i)=>{ const recs=Object.entries(z.counts).filter(([t])=>t!=="SOA").map(([t,n])=>`${n} ${t}`).join(", ");
          const short = recs.length>30?recs.slice(0,28)+"…":recs;
          return `<tr data-i="${i}"><td style="display:table-cell"><input type="checkbox" class="zc" ${z.error?"disabled":"checked"}></td>
          <td>${esc(z.filename)}</td><td><input type="text" class="zn" value="${esc(z.zone)}" style="width:160px"></td>
          <td title="${esc(recs)}">${esc(short)}</td>
          <td style="color:${z.error?"#c00":"#060"};white-space:normal">${z.error?esc(z.error):z.exists?`<label style="color:#b36b00"><input type="checkbox" class="zo"> Replace existing</label>`:"New zone"}</td>
          <td><select class="zd"><option value="secure">Secure only</option><option value="nonsecure">Nonsecure and secure</option><option value="none">None</option></select></td></tr>`; }).join("") + "</tbody>";
      const notes = prev.zones.flatMap(z=>[...(z.wins?[`${z.zone}: ${z.wins} WINS/WINSR record(s) skipped (not used outside Windows).`]:[]),
        ...Object.entries(z.skipped).map(([t,n])=>`${z.zone}: ${n} ${t} record(s) skipped (type not supported).`)]);
      ctx.$("#znotes").innerHTML = notes.map(n=>`<div>• ${esc(n)}</div>`).join("") || "";
      ctx.$$("#ztab .zn").forEach(inp=>inp.onchange=async()=>{ const i=+inp.closest("tr").dataset.i; files[i].zone=inp.value.trim(); await check(ctx); });
    };
    const check = async ctx => { prev = await api("POST","/api/dns/import/preview",{files}); draw(ctx); ctx.$('[data-id="zbtn"]').disabled=false; };
    await dialog({title:"Import Zones from Windows DNS Server", width:800, body:`<div style="width:770px">
      <div id="zst1">
        <p class="note" style="margin-top:0"><b>Step 1 — on the Windows server</b>, open a Command Prompt as Administrator and export each zone:</p>
        <pre class="log" style="height:auto;user-select:all">dnscmd /ZoneExport corp.lan corp.lan.dns
dnscmd /ZoneExport 1.168.192.in-addr.arpa 1.168.192.in-addr.arpa.dns</pre>
        <p class="note">The files are written to <b>C:\Windows\System32\dns\</b>. In PowerShell you can also use <code>Export-DnsServerZone -Name corp.lan -FileName corp.lan.dns</code>. Active Directory-integrated zones export the same way.</p>
        <p class="note"><b>Step 2 — here:</b> choose one or more exported files.</p>
        <div class="row"><input type="file" id="zfile" multiple accept=".dns,.txt,.zone"></div></div>
      <div id="zst2" style="display:none">
        <div class="lst" style="height:200px"><table class="lv" id="ztab"></table></div>
        <div class="row" style="margin-top:8px"><label><input type="checkbox" id="zns" checked> Make this server the name server of the imported zones (replaces the Windows server in SOA and NS) — recommended</label></div>
        <div id="znotes" class="note muted" style="max-height:80px;overflow:auto"></div>
        <p class="note muted" style="margin-bottom:0">Forwarders are not part of a zone export; set them in the server's Properties › Forwarders.</p></div></div>`,
      buttons:[{label:"Import",def:true,close:false,id:"zbtn",fn:async ctx=>{
          if (!prev) throw new Error("Choose the exported zone files first.");
          const zones = ctx.$$("#ztab tr[data-i]").filter(tr=>tr.querySelector(".zc:checked")).map(tr=>{ const i=+tr.dataset.i;
            return {zone:tr.querySelector(".zn").value.trim(), text:files[i].text, dynamic:tr.querySelector(".zd").value,
                    overwrite:!!tr.querySelector(".zo:checked"), replace_ns:ctx.$("#zns").checked}; });
          if (!zones.length) throw new Error("Select at least one zone.");
          const r = await act("Importing zones", ()=>api("POST","/api/dns/import/apply",{zones}), "Zones imported");
          ctx.close();
          await msgBox("Import finished.\n\n"+r.results.map(x=>`${x.zone}: ${x.records} records (${x.action})`).join("\n"),"info",[{label:"OK",def:true}],"DNS");
          select(r.results.length===1?"z:"+r.results[0].zone:"fwd");
        }},{label:"Cancel",value:null}],
      onShow: ctx => {
        ctx.$('[data-id="zbtn"]').disabled = true;
        ctx.$("#zfile").onchange = async () => {
          const fl = [...ctx.$("#zfile").files]; if (!fl.length) return;
          files = await Promise.all(fl.map(async f=>({filename:f.name, text:await readWinFile(f)})));
          try { await check(ctx); } catch(e){ return msgBox(e.message,"err"); }
          ctx.$("#zst1").style.display="none"; ctx.$("#zst2").style.display="";
        };
      }});
  },
  async logDlg(){
    let t=""; try { t=(await api("GET","/api/dns/log?lines=1000")).log; } catch(e){ t=e.message; }
    dialog({title:"DNS Events", width:900, body:`<pre class="log" id="lg">${esc(t)}</pre>`, buttons:[{label:"Close",def:true}], onShow:c=>c.$("#lg").scrollTop=1e9});
  },
};

function unquoteTxt(s){
  const parts = []; const re = /"((?:[^"\\]|\\.)*)"/g; let m;
  while ((m = re.exec(s))) parts.push(m[1].replace(/\\(.)/g,"$1"));
  return parts.length ? parts.join("") : s;
}
