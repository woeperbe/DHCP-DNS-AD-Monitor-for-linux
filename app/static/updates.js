"use strict";
/* ===================================================================
   Updates console: apt update / apt upgrade / restart for an editable
   list of servers. Console servers are reached through their own
   console, other servers over ssh from this server.
   =================================================================== */
Object.assign(I, {
  updates:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="2" y="1.5" width="12" height="13" rx="1.2" fill="#fff" stroke="#6d7680"/><path d="M8 4v6M5.3 7.6L8 10.3l2.7-2.7" stroke="#2b79c2" stroke-width="1.6" fill="none"/><path d="M4.5 12.3h7" stroke="#5aa04a" stroke-width="1.4"/></svg>`,
});

(() => { const st = document.createElement("style"); st.textContent = `
.uhelp{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:8px 18px;background:#f6f8fa;border:1px solid #dde3e8;border-radius:4px;padding:10px 14px;margin-top:12px;font-size:12.5px;line-height:1.45;color:#333}
.uhelp b{display:block;font-size:13px;color:#111;margin-bottom:2px}
`; document.head.appendChild(st); })();

const UPC = {
  list:null, edit:null, upd:{}, updErr:{}, updSel:null, seq:null, home:"upd",
  get ov(){ return this.list ? {} : null; },

  async load(){
    try { S.servers = (await api("GET","/api/servers")).servers; } catch(e){ if (e.message==="Not logged in") throw e; }
    S.srv = "local";
    this.list = await api("GET","/api/updates/servers",undefined,"local");
    const keys = new Set(this.targets().map(t=>t.key));
    for (const k of Object.keys(this.upd)) if (!keys.has(k)) delete this.upd[k];
    $("#whoHost").textContent = (S.servers.find(x=>x.id==="local")||{}).name || "";
    document.title = "Updates - " + $("#whoHost").textContent;
    this.statusBar();
    this.updLoadAll(false);
  },
  statusBar(){
    const T = this.targets(), p = T.filter(t=>this.upd[t.key]?.pending).length, r = T.filter(t=>this.upd[t.key]?.reboot).length;
    $("#sbSvc").innerHTML = ico(p||r?"pauseB":"start") + `${T.length} server${T.length===1?"":"s"}` + (p?` · ${p} with updates`:"") + (r?` · ${r} need a restart`:"");
    $("#sbTime").textContent = new Date().toLocaleTimeString();
  },
  treeModel(){
    const uv = Object.values(this.upd);
    return {id:"updroot", label:"Updates", icon:"updates", kids:[prefixTree({id:"ugrp", label:"Servers", icon:"server", kids:[
      {id:"upd", label:"Install updates", icon:"updates", ov: uv.some(u=>u.job?.running||u.reboot||u.pending) ? "pause" : uv.length ? "ok" : null},
      {id:"ulist", label:"Server list", icon:"opts"}]}, "local")]};
  },
  async detail(){
    if (S.sel==="ulist") return this.listView();
    return this.updView();
  },
  nodeActions(id){
    return [{label:"Check all servers", fn:()=>this.checkAll()}, {label:"Edit server list", fn:()=>select("local~ulist")}, {sep:true},
            {label:"Refresh", key:"refresh", fn:()=>refresh()}, {sep:true}, {label:"About Updates", fn:()=>this.about()}];
  },
  rowActions(rid){ return rid.includes("~") ? [{label:"Open", bold:true, fn:()=>select(rid)}] : []; },
  toolbar(){ return []; },
  about(){ msgBox("Updates\nInstalls Ubuntu package updates (apt update, apt upgrade, apt autoremove) on the servers in the server list, and restarts them when needed.\n\nServers with this console are updated through their console; other servers over ssh from "+($("#whoHost").textContent||"this server")+". Release upgrades are not done here.", "info", [{label:"OK",def:true}], "About Updates"); },
  checkAll(){ for (const x of this.targets()) if (!this.upd[x.key]?.job?.running) this.updRun(x, "refresh"); },

  /* ---------------- server list editor ---------------- */
  listView(){
    if (!this.edit) this.edit = JSON.parse(JSON.stringify(this.list?.servers||[]));
    const cons = S.servers;
    const rows = this.edit.map((s,i) => `<tr data-i="${i}">
      <td><input type="text" data-f="name" value="${esc(s.name)}" style="width:150px"></td>
      <td><select data-f="via">${cons.map(c=>`<option value="console:${esc(c.id)}" ${s.via==="console"&&s.id===c.id?"selected":""}>Console on ${esc(c.name.split(".")[0])}</option>`).join("")}
        <option value="ssh" ${s.via==="ssh"?"selected":""}>ssh (no console)</option></select></td>
      <td><input type="text" data-f="host" value="${esc(s.via==="ssh"?s.host||"":"")}" placeholder="${s.via==="ssh"?"host name or IP":"—"}" style="width:220px" ${s.via==="ssh"?"":"disabled"}></td>
      <td style="white-space:nowrap"><button class="btn" data-u="test" ${s.via==="ssh"?"":"disabled"}>Test</button> <button class="btn" data-u="up" ${i?"":"disabled"}>▲</button> <button class="btn" data-u="del">Remove</button>
        <span class="tres" style="margin-left:6px">${s._test?s._test:""}</span></td></tr>`).join("");
    const dirty = JSON.stringify(this.edit.map(({_test,...x})=>x)) !== JSON.stringify(this.list?.servers||[]);
    return `<div class="sd">
      <div class="sbn ${dirty?"warn":"ok"}"><b>Server list</b>&nbsp; ${dirty?"unsaved changes":this.list?.saved?"saved":"default list, not saved yet"}<span class="t">the servers that Install updates works on</span></div>
      <div class="uhelp">
        <div><b>Name</b>The name shown in the Install updates list. Choose anything, for example wprsvr1.</div>
        <div><b>Connect via</b><i>Console on …</i> for servers that run this console (dns1, dns2): they install their own updates. <i>ssh</i> for every other Ubuntu or Debian server (like wprsvr1): ${esc($("#whoHost").textContent||"this server")} logs in to it as root.</div>
        <div><b>Address</b>Only for ssh: the server's host name or IP address, for example wprsvr1.woeper.lan or 192.168.1.5.</div>
        <div><b>Buttons</b><i>Test</i> checks that ${esc($("#whoHost").textContent||"this server")} can log in over ssh. <i>▲</i> moves a server up (the order of the list). <i>Remove</i> takes it off the list. Nothing changes until you press <i>Save</i>.</div>
      </div>
      <table class="chk" style="margin-top:12px"><tr style="background:#f3f3f3"><td><b>Name</b></td><td><b>Connect via</b></td><td><b>Address (ssh only)</b></td><td></td></tr>${rows||`<tr><td colspan="4" class="muted">The list is empty.</td></tr>`}</table>
      <div class="row" style="margin-top:10px"><button class="btn" data-u="add">Add server</button><button class="btn" data-u="members">Add domain member servers</button>
        <span style="flex:1"></span><button class="btn" data-u="revert" ${dirty?"":"disabled"}>Undo changes</button><button class="btn def" data-u="save" ${dirty?"":"disabled"}>Save</button></div>
      <h2>First time with an ssh server</h2>
      <p style="max-width:80ch;margin:0 0 8px">${esc($("#whoHost").textContent||"this server")} must be allowed to log in to it once. Run this on ${esc($("#whoHost").textContent||"this server")} (replace the name), enter that server's root password, then press <b>Test</b>:</p>
      <pre style="background:#f4f4f4;padding:8px 10px;margin:0;max-width:80ch">ssh-copy-id root@wprsvr1.woeper.lan</pre></div>`;
  },
  readEdit(){
    for (const tr of D.querySelectorAll("tr[data-i]")) {
      const s = this.edit[+tr.dataset.i]; if (!s) continue;
      s.name = tr.querySelector("[data-f=name]").value.trim();
      const v = tr.querySelector("[data-f=via]").value;
      if (v.startsWith("console:")) { s.via = "console"; s.id = v.slice(8); delete s.host; }
      else { s.via = "ssh"; s.host = tr.querySelector("[data-f=host]").value.trim().toLowerCase(); delete s.id; }
    }
  },
  async listAction(a, i){
    this.readEdit();
    const s = this.edit[i];
    if (a==="add") this.edit.push({name:"", via:"ssh", host:""});
    if (a==="del") this.edit.splice(i,1);
    if (a==="up" && i>0) [this.edit[i-1], this.edit[i]] = [this.edit[i], this.edit[i-1]];
    if (a==="revert") this.edit = null;
    if (a==="members") {
      try { const h = (await api("GET","/api/updates/hosts",undefined,"local")).members; let n = 0;
        for (const x of h) if (!this.edit.some(e=>e.via==="ssh" && e.host===x)) { this.edit.push({name:x.split(".")[0], via:"ssh", host:x}); n++; }
        $("#sbMain").textContent = n ? `${n} member server(s) added. Press Save to keep them.` : "All member servers are already in the list.";
      } catch(e){ return msgBox(e.message,"err"); }
    }
    if (a==="test") {
      if (!s.host) return msgBox("Enter the server's host name or IP address first.","warn");
      s._test = "Testing…"; D.innerHTML = this.listView();
      try { const r = await api("POST","/api/updates/test",{host:s.host},"local"); s._test = `<span style="color:#1f7a3d">✓ ${esc(r.hostname)} · ${esc(r.os)}</span>`; if (!s.name) s.name = r.hostname; }
      catch(e){ s._test = `<span style="color:#9c1d17">${esc(e.message)}</span>`; }
    }
    if (a==="save") {
      const clean = this.edit.map(({_test,...x})=>x);
      try { this.list = await api("POST","/api/updates/servers",{servers:clean},"local"); this.edit = null; $("#sbMain").textContent = "Server list saved";
        this.upd = {}; this.updErr = {}; this.updLoadAll(false); renderTree(); }
      catch(e){ return msgBox(e.message,"err"); }
    }
    D.innerHTML = this.listView();
  },

  /* ---------------- updates ---------------- */
  targets(){
    return (this.list?.servers||[]).map(s => s.via==="console"
      ? {key:s.id+"|local", sid:s.id, target:"local", name:s.name, local:s.id==="local", get dc(){ return !!UPC.upd[this.key]?.dc; }}
      : {key:"local|ssh:"+s.host, sid:"local", target:"ssh:"+s.host, name:s.name, member:true, get dc(){ return !!UPC.upd[this.key]?.dc; }});
  },
  async updFetch(t, fresh){
    try { this.upd[t.key] = await api("GET",`/api/updates/info?target=${encodeURIComponent(t.target)}${fresh?"&fresh=1":""}`,undefined,t.sid); delete this.updErr[t.key]; }
    catch(e){ if (e.message==="Not logged in") throw e; this.updErr[t.key] = e.message; }
  },
  async updLoadAll(fresh){ await Promise.all(this.targets().map(t=>this.updFetch(t, fresh))); this.updRender(); renderTree(); },
  updRender(){ if (S.console==="updates" && S.sel==="upd" && !$(".mask")) { const sc = $("#updlog")?.scrollTop; D.innerHTML = this.updView(); const l = $("#updlog"); if (l) l.scrollTop = this.follow ? l.scrollHeight : (sc||0); } },
  updView(){
    const T = this.targets();
    
    const ago = t => { if (!t) return "never"; const s = Date.now()/1000 - t; return s<5400?`${Math.round(s/60)} min ago`:s<172800?`${Math.round(s/3600)} h ago`:`${Math.round(s/86400)} days ago`; };
    const rows = T.map(t => {
      const u = this.upd[t.key], err = this.updErr[t.key], j = u?.job;
      const st = err ? `<span style="color:#9c1d17">${esc(err)}</span>` : !u ? "Checking…" :
        j?.running ? `<b>${j.action==="upgrade"?"Installing updates…":"Checking for updates…"}</b> (started ${ago(j.started)})` :
        j && j.rc ? `<span style="color:#9c1d17">Last ${j.action} failed (code ${j.rc}) ${ago(j.finished)}</span>` :
        j ? `Last ${j.action==="upgrade"?"install":"check"} OK, ${ago(j.finished)}` : "";
      const pend = !u ? "" : u.pending==null ? "?" : u.pending===0 ? `<span style="color:#1f7a3d">Up to date</span>` : `<b>${u.pending}</b>${u.security?` (${u.security} security)`:""}`;
      const busy = !u || err || j?.running || this.seq, cbusy = (!u && !err) || j?.running || this.seq;
      const dot = err ? "err" : !u ? "info" : (u.reboot || u.pending) ? "warn" : "ok";
      return `<tr class="${this.updSel===t.key?"sel":""}" data-k="${esc(t.key)}"><td><span class="dot ${dot}"></span></td>
        <td class="n">${esc(t.name)}<div class="muted" style="font-weight:400;font-size:11px">${esc((t.dc?"domain controller":"server")+(t.member?" · via ssh":" · via console"))}${u?.os?" · "+esc(u.os):""}</div></td>
        <td>${pend}<div class="muted" style="font-size:11px">package list ${u?ago(u.last_refresh):""}</div></td>
        <td>${u ? (u.reboot ? `<b style="color:#b57600">Yes</b><div class="muted" style="font-size:11px">${esc((u.reboot_pkgs||[]).slice(0,3).join(", "))}</div>` : "No") : ""}</td>
        <td>${st}</td>
        <td style="white-space:nowrap"><button class="btn" data-a="refresh" ${cbusy?"disabled":""}>Check</button> <button class="btn" data-a="upgrade" ${busy||u?.pending===0?"disabled":""}>Install updates</button> <button class="btn" data-a="reboot" ${busy?"disabled":""}>Restart</button> <button class="btn" data-a="log" ${j?"":"disabled"}>Log</button></td></tr>`;
    }).join("");
    const sel = this.updSel && this.upd[this.updSel]?.job;
    const anyPend = T.some(t=>this.upd[t.key]?.pending), anyRun = T.some(t=>this.upd[t.key]?.job?.running);
    return `<div class="sd">
      <div class="sbn ${this.seq||anyRun||anyPend||T.some(t=>this.upd[t.key]?.reboot)?"warn":"ok"}">${this.seq ? `<b>Updating all servers</b> ${esc(this.seq)}` : anyRun ? "<b>An update is running</b>" :
        `<b>${T.filter(t=>this.upd[t.key]?.pending).length ? T.filter(t=>this.upd[t.key]?.pending).length+" server(s) have updates" : "All servers up to date"}</b>${T.some(t=>this.upd[t.key]?.reboot)?" · a restart is needed":""}`}
        <span class="t">apt update + apt upgrade · release upgrades (Ubuntu 26.04) are not done here</span></div>
      <div class="row" style="margin:12px 0"><button class="btn" data-a="checkall" ${this.seq||anyRun?"disabled":""}>Check all servers</button>
        <button class="btn" data-a="all" ${this.seq||anyRun||!anyPend?"disabled":""}>Install updates on all servers, one at a time</button>
        ${this.seq?`<button class="btn" data-a="stopseq">Stop after the current server</button>`:""}</div>
      <table class="chk upd"><tr style="background:#f3f3f3"><td></td><td><b>Server</b></td><td><b>Waiting updates</b></td><td><b>Restart needed</b></td><td><b>Last action</b></td><td></td></tr>${rows || `<tr><td></td><td colspan="5">No servers in the list. Add them under Server list.</td></tr>`}</table>
      <div class="uhelp" style="margin-top:10px">
        <div><b>Check</b>Downloads the latest package list (apt update) and counts the waiting updates. Changes nothing.</div>
        <div><b>Install updates</b>Installs all waiting updates (apt upgrade + autoremove). Services that get updated restart for a few seconds.</div>
        <div><b>Restart</b>Reboots the server, needed when "Restart needed" says Yes (usually after a kernel update). Do one domain controller at a time.</div>
        <div><b>Log</b>Shows the output of the last Check or Install on that server, live while it runs.</div>
      </div>
      <p class="muted" style="font-size:12px;margin:8px 0 0">Existing configuration files are always kept. Updates keep running on the server even if you close this page.</p>
      ${sel ? `<h2>Log: ${esc(T.find(t=>t.key===this.updSel)?.name||"")} · ${esc(sel.action)} ${sel.running?"(running)":sel.rc?`(failed, code ${sel.rc})`:"(finished)"}</h2><pre id="updlog" style="background:#1e1e1e;color:#ddd;padding:10px;height:300px;overflow:auto;font-size:12px;margin:0;white-space:pre-wrap">${esc(sel.log||"")}</pre>` : ""}
    </div>`;
  },
  async updPoll(){
    if (this.polling) return; this.polling = true;
    try {
      while (true) {
        const T = this.targets().filter(t=>this.upd[t.key]?.job?.running || this.upd[t.key]?._starting);
        if (!T.length) break;
        await new Promise(r=>setTimeout(r, 3000));
        for (const t of T) {
          try { const r = await api("GET",`/api/updates/job?target=${encodeURIComponent(t.target)}`,undefined,t.sid);
            const u = this.upd[t.key]; u.job = r.job; delete u._starting;
            if (r.job && !r.job.running) await this.updFetch(t, true);
          } catch(e){ if (t.local || t.dc) { /* console restarting during upgrade */ } }
        }
        this.updRender(); renderTree();
      }
    } finally { this.polling = false; }
  },
  async updRun(t, action){
    const u = this.upd[t.key];
    if (action==="reboot") {
      const others = this.targets().filter(x=>x.dc && x.key!==t.key);
      const otherDown = t.dc && others.some(o=>this.upd[o.key]?.job?.running || this.updErr[o.key]);
      if (!await confirmBox(`Restart ${t.name} now?\n\n${t.dc?"This domain controller stops serving DNS, DHCP and logons for 1-2 minutes; the other DC takes over.\n":"File shares on this server are unavailable for 1-2 minutes.\n"}${t.local?"This console runs on "+t.name+": the page will stop responding until the server is back. Press F5 after 2 minutes.\n":""}${otherDown?"\nWARNING: the other domain controller is not ready right now. Restarting this one leaves the network without DNS and logons.":""}`, otherDown?"err":"warn")) return;
      try { await api("POST","/api/updates/run",{target:t.target, action:"reboot"},t.sid); $("#sbMain").textContent = `${t.name} is restarting`; }
      catch(e){ return msgBox(e.message,"err"); }
      delete this.upd[t.key]; this.updErr[t.key] = "Restarting… press Check in 2 minutes";
      this.updRender(); return;
    }
    if (action==="upgrade" && !this.seq && !await confirmBox(`Install ${u?.pending ?? ""} update(s) on ${t.name}?\n\nServices that get updated restart briefly${t.dc?" (DNS, DHCP or logons on this DC pause for a few seconds; the other DC keeps serving)":""}.`, "warn")) return false;
    try { await api("POST","/api/updates/run",{target:t.target, action},t.sid); }
    catch(e){ if (!this.seq) msgBox(e.message,"err"); return false; }
    this.upd[t.key] = {...(u||{}), _starting:true, job:{action, running:true, started:Date.now()/1000, log:""}};
    this.updSel = t.key; this.follow = true;
    this.updRender(); renderTree(); this.updPoll();
    return true;
  },
  async updAll(){
    const T = this.targets().filter(t=>this.upd[t.key]?.pending);
    // the console's own server last, so the page stays usable as long as possible
    T.sort((a,b)=>(a.local?1:0)-(b.local?1:0) || (a.member?0:1)-(b.member?0:1));
    if (!await confirmBox(`Install updates on ${T.map(t=>t.name).join(", ")}, one after the other?\n\nOrder: ${T.map(t=>t.name).join(" → ")}. Each server finishes before the next starts. Keep this page open until it is done. Restarts are not done automatically.`, "warn")) return;
    this.stopSeq = false;
    for (let i=0; i<T.length; i++) {
      const t = T[i];
      if (this.stopSeq) break;
      this.seq = `· ${i+1} of ${T.length}: ${t.name}`; this.updRender();
      if (!await this.updRun(t, "upgrade")) { this.seq = null; msgBox(`Could not start the update on ${t.name}. The remaining servers were not updated.`, "err"); this.updRender(); return; }
      while (this.upd[t.key]?.job?.running) await new Promise(r=>setTimeout(r, 2000));
      if (this.upd[t.key]?.job?.rc) { this.seq = null; this.updRender(); msgBox(`The update on ${t.name} failed. The remaining servers were not updated. Open its log for details.`, "err"); return; }
    }
    this.seq = null; this.updRender(); renderTree();
    const rb = this.targets().filter(t=>this.upd[t.key]?.reboot).map(t=>t.name);
    msgBox(`Updates finished.${rb.length?`\n\nThese servers need a restart: ${rb.join(", ")}. Restart them one at a time.`:""}`, "info", [{label:"OK",def:true}], "Updates");
  },
};

D.addEventListener("click", e => {
  if (S.console!=="updates") return;
  const u = e.target.closest("button[data-u]");
  if (u && !u.disabled) { const tr = u.closest("tr[data-i]"); return UPC.listAction(u.dataset.u, tr ? +tr.dataset.i : -1); }
  const b = e.target.closest("button[data-a]"); if (!b || b.disabled) return;
  const a = b.dataset.a, tr = b.closest("tr[data-k]"), tg = tr && UPC.targets().find(x=>x.key===tr.dataset.k);
  if (a==="checkall") return UPC.checkAll();
  if (a==="all") return UPC.updAll();
  if (a==="stopseq") { UPC.stopSeq = true; $("#sbMain").textContent = "Stopping after the current server"; return; }
  if (!tg) return;
  if (a==="log") { UPC.updSel = tg.key; UPC.follow = true; return UPC.updRender(); }
  UPC.updRun(tg, a);
});
const updEditEv = e => {
  if (S.console!=="updates" || S.sel!=="ulist" || !e.target.matches("[data-f]")) return;
  UPC.readEdit();
  if (e.target.dataset.f==="via") { D.innerHTML = UPC.listView(); return; }
  const dirty = JSON.stringify(UPC.edit.map(({_test,...x})=>x)) !== JSON.stringify(UPC.list?.servers||[]);
  for (const b of D.querySelectorAll("button[data-u=save],button[data-u=revert]")) b.disabled = !dirty;
};
D.addEventListener("change", updEditEv);
D.addEventListener("input", updEditEv);
D.addEventListener("scroll", e => { if (e.target.id==="updlog") { const l = e.target; UPC.follow = l.scrollTop + l.clientHeight >= l.scrollHeight - 20; } }, true);
