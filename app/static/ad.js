"use strict";
/* ===================================================================
   Active Directory Users and Computers console (Windows "dsa.msc" look)
   for Samba AD. Uses the shared framework from index.html.
   =================================================================== */
Object.assign(I, {
  adRoot:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="1.5" y="2" width="13" height="12" rx="1" fill="#e7eef7" stroke="#5f7894"/><circle cx="6" cy="7" r="2" fill="#2b79c2"/><path d="M2.8 12.5c.4-2 1.7-3 3.2-3s2.8 1 3.2 3z" fill="#2b79c2"/><circle cx="11" cy="7.5" r="1.6" fill="#5aa04a"/><path d="M8.6 12.5c.3-1.6 1.3-2.4 2.4-2.4s2.1.8 2.4 2.4z" fill="#5aa04a"/></svg>`,
  domain:`<svg width="16" height="16" viewBox="0 0 16 16"><path d="M8 1.5l6 3.2v6.6L8 14.5 2 11.3V4.7z" fill="#5b8fd1" stroke="#2c5a95" stroke-width=".8"/><path d="M2 4.7l6 3.2 6-3.2M8 7.9v6.6" stroke="#dbe8f8" stroke-width=".8" fill="none"/></svg>`,
  ou:`<svg width="16" height="16" viewBox="0 0 16 16"><path d="M1 3.5h5l1.3 1.5H15v8.5H1z" fill="#e8b54a"/><path d="M1 6h14v7.5H1z" fill="#f8d775"/><rect x="9" y="7.5" width="5" height="5" rx=".6" fill="#fff" stroke="#6d7680" stroke-width=".7"/><path d="M10.2 9.2h2.6M10.2 10.8h2.6" stroke="#2b79c2" stroke-width=".8"/></svg>`,
  cont:`<svg width="16" height="16" viewBox="0 0 16 16"><path d="M1 3.5h5l1.3 1.5H15v8.5H1z" fill="#d9a63a"/><path d="M1 6h14v7.5H1z" fill="#f2cd68"/></svg>`,
  user:`<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="5" r="3" fill="#e9b88f" stroke="#a5764f" stroke-width=".6"/><path d="M2.5 15c.4-3.6 2.6-5.3 5.5-5.3s5.1 1.7 5.5 5.3z" fill="#2b79c2"/></svg>`,
  group:`<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="5.3" cy="5.2" r="2.3" fill="#e9b88f" stroke="#a5764f" stroke-width=".5"/><path d="M1 13.5c.3-2.8 2-4.1 4.3-4.1s4 1.3 4.3 4.1z" fill="#5aa04a"/><circle cx="10.8" cy="5.8" r="2.3" fill="#e9b88f" stroke="#a5764f" stroke-width=".5"/><path d="M6.5 14.5c.3-2.8 2-4.1 4.3-4.1s4 1.3 4.3 4.1z" fill="#2b79c2"/></svg>`,
  comp:`<svg width="16" height="16" viewBox="0 0 16 16"><rect x="1.5" y="2" width="13" height="9" rx="1" fill="#5b6570"/><rect x="2.7" y="3.2" width="10.6" height="6.6" fill="#8fc3f0"/><path d="M6 11h4l.6 2.5H5.4z" fill="#7d8893"/><rect x="4" y="13.3" width="8" height="1.2" fill="#5b6570"/></svg>`,
  newUser:`<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="6.5" cy="5" r="2.8" fill="#e9b88f" stroke="#a5764f" stroke-width=".6"/><path d="M1.5 15c.4-3.4 2.4-5 5-5s4.6 1.6 5 5z" fill="#2b79c2"/><path d="M13 1v5M10.5 3.5h5" stroke="#d4a017" stroke-width="1.6"/></svg>`,
  newGroup:`<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="4.8" cy="6" r="2.1" fill="#e9b88f"/><path d="M1 14c.3-2.6 1.8-3.8 3.8-3.8s3.5 1.2 3.8 3.8z" fill="#5aa04a"/><circle cx="9.6" cy="6.6" r="2.1" fill="#e9b88f"/><path d="M5.8 15c.3-2.6 1.8-3.8 3.8-3.8s3.5 1.2 3.8 3.8z" fill="#2b79c2"/><path d="M13 .8v5M10.5 3.3h5" stroke="#d4a017" stroke-width="1.6"/></svg>`,
  newOu:`<svg width="16" height="16" viewBox="0 0 16 16"><path d="M1 4.5h4.5l1.2 1.4H12v8.1H1z" fill="#e8b54a"/><path d="M1 7h11v7H1z" fill="#f8d775"/><path d="M13 .8v5M10.5 3.3h5" stroke="#d4a017" stroke-width="1.6"/></svg>`,
  find:`<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="6.5" cy="6.5" r="4.3" fill="#e4f1fc" stroke="#2b79c2" stroke-width="1.5"/><path d="M9.8 9.8l4.5 4.5" stroke="#5b6570" stroke-width="2.2" stroke-linecap="round"/></svg>`,
});

const ADC = {
  ovs:{}, t:null, lc:{},
  get ov(){ return this.ovs.local; },
  get dom(){ return (this.t && this.t.domain_dn) || ""; },

  /* ---------------- loading ---------------- */
  async load(){
    try { this.ovs.local = await api("GET","/api/ad/overview",undefined,"local"); }
    catch(e){ if (e.message==="Not logged in") throw e; this.ovs.local = {error:e.message}; }
    const o = this.ovs.local;
    this.t = null; this.lc = {};
    if (o.is_dc) { try { this.t = await api("GET","/api/ad/tree",undefined,"local"); } catch(e){ o.error = e.message; } }
    S.srv = "local";
    $("#whoHost").textContent = o.fqdn || "";
    document.title = "Active Directory Users and Computers - " + (o.hostname || "");
    this.statusBar();
  },
  statusBar(){
    const o = this.ov;
    if (!o || o.error || !o.is_dc) { $("#sbSvc").innerHTML = ico("stop") + esc(o?.error || o?.error_msg || "Not a domain controller"); return; }
    $("#sbSvc").innerHTML = ico("start") + "Domain " + esc(o.realm) + (o.dcs?.length ? ` &nbsp;·&nbsp; Domain controllers: ${esc(o.dcs.map(d=>d.split(".")[0]).join(", "))}` : "");
    $("#sbTime").textContent = new Date().toLocaleTimeString();
  },

  /* ---------------- tree ---------------- */
  treeModel(){
    const o = this.ov || {};
    const label = "Active Directory Users and Computers" + (o.fqdn ? ` [${o.fqdn}]` : "");
    let dom;
    if (!o.is_dc || !this.t) dom = {id:"adom", label:(o.hostname||"server")+(o.error?" (cannot read the directory)":" (not a domain controller)"), icon:"domain", ov:"down"};
    else {
      const by = {};
      for (const c of this.t.containers) (by[c.parent.toLowerCase()] ||= []).push(c);
      const kids = p => (by[p.toLowerCase()]||[]).slice().sort((a,b)=>a.name.localeCompare(b.name)).map(c=>({id:"c:"+c.dn, label:c.name, icon:c.kind==="ou"?"ou":"cont", kids:kids(c.dn)}));
      dom = {id:"adom", label:o.realm, icon:"domain", kids:kids(this.t.domain_dn)};
    }
    return {id:"adroot", label, icon:"adRoot", kids:[prefixTree(dom, "local")]};
  },
  selDn(id){ id = id || S.sel; return id==="adom" ? this.dom : id.startsWith("c:") ? id.slice(2) : null; },
  cont(dn){ return this.t?.containers.find(c=>c.dn.toLowerCase()===dn.toLowerCase()); },

  /* ---------------- list ---------------- */
  typeLabel(i){
    return {user:"User", computer:"Computer", ou:"Organizational Unit", container:"Container", builtin:"builtinDomain", fsp:"Foreign Security Principal"}[i.kind]
      || (i.kind==="group" ? `${i.gtype} Group - ${i.scope}` : i.kind);
  },
  icon(i){ return {user:"user", computer:"comp", group:"group", ou:"ou", container:"cont", builtin:"cont"}[i.kind] || "opt"; },
  rowOf(i){
    const flags = [i.disabled?"disabled":"", i.locked?"locked out":""].filter(Boolean).join(", ");
    return {id:"o:"+i.dn, icon:this.icon(i), ov:(i.disabled||i.locked)?"down":null,
      cells:{n:i.name, t:this.typeLabel(i), d:i.description + (flags?(i.description?"  ":"")+`(${flags})`:""), l:i.sam||""},
      sortv:{t:({ou:"0",container:"0",builtin:"0"}[i.kind]||"1")+this.typeLabel(i)}};
  },
  async detail(fromCache){
    if (S.sel==="adroot") {
      const o = this.ov||{};
      return listView([{k:"n",label:"Name",w:260},{k:"t",label:"Type",w:160},{k:"d",label:"Description"}],
        [{id:"local~adom", icon:"domain", ov:o.is_dc?null:"down", cells:{n:o.realm||o.hostname||"", t:"Domain", d:o.is_dc?(o.netbios?`NetBIOS name ${o.netbios}`:""):(o.error||o.error_msg||"")}}]);
    }
    const o = this.ov||{};
    if (!o.is_dc || !this.t) return `<div class="mb" style="margin:20px">${I.warn}<div class="msg">${esc(o.error || o.error_msg || "This server is not a domain controller.")}\n\nOpen this console on a Samba AD domain controller (dns1 or dns2) to manage users and groups.</div></div>`;
    const dn = this.selDn(); if (!dn) return "";
    if (!fromCache || !this.lc[dn]) {
      D.innerHTML = `<div class="splash">Loading…</div>`;
      try { this.lc[dn] = await api("GET","/api/ad/list?dn="+encodeURIComponent(dn),undefined,"local"); }
      catch(e){ return `<div class="splash">${esc(e.message)}</div>`; }
      if (this.selDn() !== dn) return null;
    }
    const items = this.lc[dn].items;
    return listView([{k:"n",label:"Name",w:240},{k:"t",label:"Type",w:190},{k:"l",label:"Logon name",w:140},{k:"d",label:"Description"}],
      items.map(i=>this.rowOf(i)), {empty:"There are no items to show in this view."});
  },
  item(rid){ const dn = rid.slice(2); const l = this.lc[this.selDn()]; return l && l.items.find(i=>i.dn===dn); },
  selected(){ return [...S.listSel].filter(x=>x.startsWith("o:")).map(x=>this.item(x)).filter(Boolean); },

  /* ---------------- actions ---------------- */
  newMenu(dn){
    const c = dn===this.dom ? null : this.cont(dn);
    const kind = dn===this.dom ? "domain" : c?.kind;
    if (kind==="builtin") return [];
    const sub = [{label:"User...", fn:()=>this.newUser(dn)}, {label:"Group...", fn:()=>this.newGroup(dn)}];
    if (kind==="domain" || kind==="ou") sub.unshift({label:"Organizational Unit...", fn:()=>this.newOu(dn)}, {sep:true});
    return [{label:"New", sub}];
  },
  nodeActions(id){
    const R = {label:"Refresh", key:"refresh", fn:()=>refresh()}, E = {label:"Export List...", fn:exportList}, sep = {sep:true};
    if (id==="adroot") return [R, E, sep, {label:"About Active Directory Users and Computers", fn:()=>this.about()}];
    const dn = this.selDn(id); if (!dn || !this.t) return [R];
    const c = this.cont(dn);
    const a = [...this.newMenu(dn), {label:"Find...", fn:()=>this.findDlg()}, sep];
    if (c && c.kind==="ou") a.push({label:"Move...", fn:()=>this.moveDlg([{dn:c.dn,name:c.name,kind:"ou"}])},
      {label:"Rename", fn:()=>this.renameDlg({dn:c.dn,name:c.name,kind:"ou"})},
      {label:"Delete", key:"delete", disabled:c.critical, fn:()=>this.deleteObjs([{dn:c.dn,name:c.name,kind:"ou"}])}, sep);
    a.push(R, E);
    if (c) a.push(sep, {label:"Properties", key:"props", fn:()=>this.props({dn:c.dn, kind:c.kind, name:c.name})});
    return a;
  },
  rowActions(rid){
    if (rid.includes("~")) return [{label:"Open", bold:true, fn:()=>select(rid)}];
    const i = this.item(rid); if (!i) return [];
    let sel = this.selected(); if (!sel.some(x=>x.dn===i.dn)) sel = [i];
    const sep = {sep:true}, multi = sel.length > 1;
    const del = {label:"Delete", key:"delete", disabled:sel.some(x=>x.critical||x.dc), fn:()=>this.deleteObjs(sel)};
    const mv = {label:"Move...", disabled:sel.some(x=>x.critical&&x.kind!=="user"), fn:()=>this.moveDlg(sel)};
    const addg = {label:"Add to a group...", disabled:sel.some(x=>!["user","group","computer"].includes(x.kind)), fn:()=>this.addToGroup(sel)};
    if (["ou","container","builtin"].includes(i.kind)) {
      const a = [{label:"Open", bold:true, fn:()=>select("local~c:"+i.dn)}, sep];
      if (i.kind==="ou") a.push(mv, {label:"Rename", disabled:multi, fn:()=>this.renameDlg(i)}, del, sep);
      a.push({label:"Properties", key:"props", fn:()=>this.props(i)});
      return a;
    }
    const en = sel.every(x=>x.disabled);
    const a = [];
    if (i.kind==="user") a.push({label:"Reset Password...", disabled:multi, fn:()=>this.resetPw(i)});
    if (i.kind==="user" || i.kind==="computer")
      a.push({label:en?"Enable Account":"Disable Account", disabled:sel.some(x=>x.dc), fn:()=>this.setEnabled(sel, en)});
    if (sel.some(x=>x.locked)) a.push({label:"Unlock Account", fn:()=>this.unlock(sel.filter(x=>x.locked))});
    a.push(addg, sep, mv);
    if (i.kind!=="computer") a.push({label:"Rename", disabled:multi||i.critical, fn:()=>this.renameDlg(i)});
    a.push(del, sep, {label:"Properties", key:"props", bold:true, disabled:multi, fn:()=>this.props(i)});
    return a;
  },
  toolbar(){
    const dn = this.selDn(), c = dn && dn!==this.dom ? this.cont(dn) : null, ok = !!(dn && this.t) && c?.kind!=="builtin";
    const ouOk = ok && (dn===this.dom || c?.kind==="ou");
    return ["|",
      ["newUser","Create a new user in the current container",()=>this.newUser(dn),!ok],
      ["newGroup","Create a new group in the current container",()=>this.newGroup(dn),!ok],
      ["newOu","Create a new organizational unit in the current container",()=>this.newOu(dn),!ouOk],
      ["find","Find objects in Active Directory",()=>this.findDlg(),!this.t]];
  },
  async op(label, body, okMsg){ return act(label, () => api("POST","/api/ad/op",body,"local"), okMsg); },

  /* ---------------- dialogs ---------------- */
  pathOf(dn){ return dn.split(/,(?=(?:OU|CN|DC)=)/i).filter(p=>!/^DC=/i.test(p)).reverse().map(p=>p.split("=").slice(1).join("=").replace(/\\(.)/g,"$1")).join("/"); },
  where(dn){ return esc(this.ov.realm + (this.pathOf(dn)?"/"+this.pathOf(dn):"")); },
  pwRules(){ return `<p class="note muted" style="margin:6px 0 0">At least 7 characters, with three of: uppercase, lowercase, digits, symbols. It may not contain the user name.</p>`; },

  async newUser(dn){
    dn = dn || this.dom;
    if (dn===this.dom) dn = "CN=Users,"+this.dom;
    await dialog({title:"New Object - User", width:470, body:`<div style="width:440px">
      <div class="row">${I.user}<span>Create in: ${this.where(dn)}</span></div>
      <fieldset style="margin-top:8px"><legend>Name</legend>
        <div class="row"><label class="l">First name:</label><input type="text" id="ug" style="width:150px"><label style="margin-left:6px">Initials:</label><input type="text" id="ui" style="width:40px" maxlength="6"></div>
        <div class="row"><label class="l">Last name:</label><input type="text" id="us" style="flex:1"></div>
        <div class="row"><label class="l">Full name:</label><input type="text" id="ud" style="flex:1"></div>
        <div class="row"><label class="l">User logon name:</label><input type="text" id="un" style="width:170px"><span class="muted">@${esc(this.ov.realm)}</span></div>
        <div class="row"><label class="l">E-mail:</label><input type="text" id="um" style="flex:1" placeholder="optional"></div></fieldset>
      <fieldset><legend>Password</legend>
        <div class="row"><label class="l">Password:</label><input type="password" id="up1" style="flex:1" autocomplete="new-password"></div>
        <div class="row"><label class="l">Confirm password:</label><input type="password" id="up2" style="flex:1" autocomplete="new-password"></div>
        ${this.pwRules()}
        <div class="row" style="margin-top:8px"><label><input type="checkbox" id="umc" checked> User must change password at next logon</label></div>
        <div class="row"><label><input type="checkbox" id="une"> Password never expires</label></div>
        <div class="row"><label><input type="checkbox" id="udi"> Account is disabled</label></div></fieldset></div>`,
      onShow:ctx=>{
        let touchedD=false, touchedN=false;
        const auto = () => { const g=ctx.$("#ug").value.trim(), i=ctx.$("#ui").value.trim(), s=ctx.$("#us").value.trim();
          if (!touchedD) ctx.$("#ud").value = [g, i?i+".":"", s].filter(Boolean).join(" ");
          if (!touchedN) ctx.$("#un").value = (g && s ? g+"."+s : g||s).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[^a-z0-9._-]/g,""); };
        ["#ug","#ui","#us"].forEach(s=>ctx.$(s).oninput=auto);
        ctx.$("#ud").oninput=()=>touchedD=true; ctx.$("#un").oninput=()=>touchedN=true;
        const mx = () => { if (ctx.$("#une").checked) ctx.$("#umc").checked=false; }, mc = () => { if (ctx.$("#umc").checked) ctx.$("#une").checked=false; };
        ctx.$("#une").onchange=mx; ctx.$("#umc").onchange=mc;
      },
      buttons:[{label:"OK", def:true, fn:async ctx=>{
        const g=v=>ctx.$(v).value.trim(), p1=ctx.$("#up1").value;
        if (!g("#ud")) throw new Error("Enter a full name.");
        if (!g("#un")) throw new Error("Enter a user logon name.");
        if (p1 !== ctx.$("#up2").value) throw new Error("The passwords do not match.");
        if (!p1) throw new Error("Enter a password.");
        await this.op("Creating user", {op:"user-create", container:dn, sam:g("#un"), given:g("#ug"), initials:g("#ui"), sn:g("#us"), display:g("#ud"),
          mail:g("#um"), password:p1, must_change:ctx.$("#umc").checked, never_expires:ctx.$("#une").checked, disabled:ctx.$("#udi").checked}, "User created");
      }}, {label:"Cancel", value:null}]});
  },
  async newGroup(dn){
    dn = dn || this.dom;
    if (dn===this.dom) dn = "CN=Users,"+this.dom;
    await dialog({title:"New Object - Group", width:420, body:`<div style="width:390px">
      <div class="row">${I.group}<span>Create in: ${this.where(dn)}</span></div>
      <div class="row" style="margin-top:10px"><label class="l">Group name:</label><input type="text" id="gn" style="flex:1"></div>
      <div class="row"><label class="l">Description:</label><input type="text" id="gd" style="flex:1"></div>
      <div style="display:flex;gap:10px;margin-top:8px">
        <fieldset style="flex:1"><legend>Group scope</legend>
          <div class="row"><label><input type="radio" name="gs" value="Domain"> Domain local</label></div>
          <div class="row"><label><input type="radio" name="gs" value="Global" checked> Global</label></div>
          <div class="row"><label><input type="radio" name="gs" value="Universal"> Universal</label></div></fieldset>
        <fieldset style="flex:1"><legend>Group type</legend>
          <div class="row"><label><input type="radio" name="gt" value="Security" checked> Security</label></div>
          <div class="row"><label><input type="radio" name="gt" value="Distribution"> Distribution</label></div></fieldset></div></div>`,
      buttons:[{label:"OK", def:true, fn:async ctx=>{
        const n = ctx.$("#gn").value.trim(); if (!n) throw new Error("Enter a group name.");
        await this.op("Creating group", {op:"group-create", container:dn, name:n, description:ctx.$("#gd").value.trim(),
          scope:ctx.$("input[name=gs]:checked").value, gtype:ctx.$("input[name=gt]:checked").value}, "Group created");
      }}, {label:"Cancel", value:null}]});
  },
  async newOu(dn){
    dn = dn || this.dom;
    await dialog({title:"New Object - Organizational Unit", width:420, body:`<div style="width:390px">
      <div class="row">${I.ou}<span>Create in: ${this.where(dn)}</span></div>
      <div class="row" style="margin-top:10px"><label class="l">Name:</label><input type="text" id="on" style="flex:1"></div>
      <div class="row"><label class="l">Description:</label><input type="text" id="od" style="flex:1"></div></div>`,
      buttons:[{label:"OK", def:true, fn:async ctx=>{
        const n = ctx.$("#on").value.trim(); if (!n) throw new Error("Enter a name.");
        const r = await this.op("Creating organizational unit", {op:"ou-create", container:dn, name:n, description:ctx.$("#od").value.trim()}, "Organizational unit created");
        if (r?.dn) { S.expanded.add(full(S.sel)); renderTree(); }
      }}, {label:"Cancel", value:null}]});
  },
  async resetPw(u){
    await dialog({title:"Reset Password", width:400, body:`<div style="width:370px">
      <div class="row"><label class="l">New password:</label><input type="password" id="p1" style="flex:1" autocomplete="new-password"></div>
      <div class="row"><label class="l">Confirm password:</label><input type="password" id="p2" style="flex:1" autocomplete="new-password"></div>
      ${this.pwRules()}
      <div class="row" style="margin-top:8px"><label><input type="checkbox" id="pmc"> User must change password at next logon</label></div>
      <p class="note" style="margin:10px 0 4px">Account Lockout Status on this Domain Controller: ${u.locked?"<b>Locked out</b>":"Unlocked"}</p>
      <div class="row"><label><input type="checkbox" id="pul" ${u.locked?"checked":"disabled"}> Unlock the user's account</label></div></div>`,
      buttons:[{label:"OK", def:true, fn:async ctx=>{
        const p1 = ctx.$("#p1").value;
        if (!p1) throw new Error("Enter a password.");
        if (p1 !== ctx.$("#p2").value) throw new Error("The passwords do not match.");
        await this.op("Resetting password", {op:"user-password", dn:u.dn, password:p1, must_change:ctx.$("#pmc").checked, unlock:ctx.$("#pul").checked},
          `The password for ${u.name} has been changed`);
        msgBox(`The password for ${u.name} has been changed.`, "info", [{label:"OK",def:true}], "Active Directory Domain Services");
      }}, {label:"Cancel", value:null}]});
  },
  async setEnabled(sel, enable){
    for (const x of sel) await this.op(enable?"Enabling":"Disabling", {op:enable?"enable":"disable", dn:x.dn}, enable?"Account enabled":"Account disabled");
    msgBox(sel.length===1 ? `Object ${sel[0].name} has been ${enable?"enabled":"disabled"}.` : `${sel.length} objects have been ${enable?"enabled":"disabled"}.`,
      "info", [{label:"OK",def:true}], "Active Directory Domain Services");
  },
  async unlock(sel){ for (const x of sel) await this.op("Unlocking", {op:"unlock", dn:x.dn}, "Account unlocked"); },
  async deleteObjs(sel){
    const txt = sel.length===1 ? `Are you sure you want to delete the ${this.typeLabel(sel[0]).split(" ")[0].toLowerCase()==="organizational"?"organizational unit":this.typeLabel(sel[0]).toLowerCase().split(" - ")[0]} named '${sel[0].name}'?`
                               : `Are you sure you want to delete these ${sel.length} objects?`;
    if (!await confirmBox(txt+"\n\nThis cannot be undone.","warn")) return;
    await this.op("Deleting", {op:"delete", dns:sel.map(x=>x.dn)}, "Deleted");
    if (sel.some(x=>"c:"+x.dn===S.sel)) select("adom");
  },
  async renameDlg(i){
    await dialog({title:"Rename", width:380, body:`<div style="width:350px"><div class="row"><label class="l">New name:</label><input type="text" id="rn" style="flex:1" value="${esc(i.name)}"></div>
      ${i.kind==="user"?`<p class="note muted">This changes the name shown in the list (cn). The user logon name stays the same.</p>`:""}</div>`,
      buttons:[{label:"OK", def:true, fn:async ctx=>{
        const n = ctx.$("#rn").value.trim(); if (!n || n===i.name) return;
        const r = await this.op("Renaming", {op:"rename", dn:i.dn, name:n}, "Renamed");
        if (S.sel==="c:"+i.dn && r?.dn) { S.sel = "c:"+r.dn; await refresh(true); }
      }}, {label:"Cancel", value:null}]});
  },
  containerPicker(ctx, exclude){
    const ex = (exclude||[]).map(d=>d.toLowerCase());
    const rows = [], by = {};
    for (const c of this.t.containers) (by[c.parent.toLowerCase()] ||= []).push(c);
    const walk = (dn, name, icon, depth) => {
      if (ex.some(e=>dn.toLowerCase()===e || dn.toLowerCase().endsWith(","+e))) return;
      rows.push(`<div class="li" data-dn="${esc(dn)}" style="padding-left:${4+depth*16}px">${I[icon]}<span>${esc(name)}</span></div>`);
      (by[dn.toLowerCase()]||[]).slice().sort((a,b)=>a.name.localeCompare(b.name)).filter(c=>c.kind!=="builtin").forEach(c=>walk(c.dn, c.name, c.kind==="ou"?"ou":"cont", depth+1));
    };
    walk(this.dom, this.ov.realm, "domain", 0);
    return rows.join("");
  },
  async moveDlg(sel){
    await dialog({title:"Move", width:400, body:`<div style="width:370px"><p class="note" style="margin:0 0 6px">Move object into container:</p>
      <div class="lst" id="mv" style="height:260px">${this.containerPicker(null, sel.filter(x=>x.kind==="ou").map(x=>x.dn))}</div></div>`,
      onShow:ctx=>{ const l=ctx.$("#mv"); l.onclick=e=>{ const li=e.target.closest(".li"); if(!li) return; [...l.children].forEach(x=>x.classList.toggle("sel",x===li)); };
        l.ondblclick=()=>ctx.$(".btn.def").click(); },
      buttons:[{label:"OK", def:true, fn:async ctx=>{
        const li = ctx.$("#mv .li.sel"); if (!li) throw new Error("Select a container.");
        await this.op("Moving", {op:"move", dns:sel.map(x=>x.dn), target:li.dataset.dn}, "Moved");
      }}, {label:"Cancel", value:null}]});
  },

  /* object picker: search users / groups / computers */
  async pick(title, kind){
    return dialog({title, width:500, body:`<div style="width:470px">
      <div class="row"><label class="l" style="width:auto">Enter part of a name:</label><input type="text" id="pq" style="flex:1"><button class="btn" id="pgo">Search</button></div>
      <div class="lst" id="pl" style="height:230px;margin-top:6px"><div class="li muted">Type a name and press Search, or search with an empty box to list all.</div></div>
      <p class="note muted" style="margin:6px 0 0">Ctrl-click to select several.</p></div>`,
      onShow:ctx=>{
        const go = async () => { const q = ctx.$("#pq").value.trim() || "*";
          ctx.$("#pl").innerHTML = `<div class="li muted">Searching…</div>`;
          try { const r = await api("GET",`/api/ad/search?kind=${kind||""}&q=${encodeURIComponent(q)}`,undefined,"local");
            const items = r.items.filter(i=>!kind || i.kind===kind).sort((a,b)=>a.name.localeCompare(b.name));
            ctx.$("#pl").innerHTML = items.length ? items.map(i=>`<div class="li" data-dn="${esc(i.dn)}" data-n="${esc(i.name)}">${I[this.icon(i)]}<span>${esc(i.name)}</span><span class="muted">${esc(this.pathOf(i.dn.split(/,(.+)/)[1]||""))}</span></div>`).join("")
                                                : `<div class="li muted">No matches.</div>`;
          } catch(e){ ctx.$("#pl").innerHTML = `<div class="li muted">${esc(e.message)}</div>`; } };
        ctx.$("#pgo").onclick = go;
        ctx.$("#pq").onkeydown = e => { if (e.key==="Enter") { e.preventDefault(); e.stopPropagation(); go(); } };
        const l = ctx.$("#pl");
        l.onclick = e => { const li=e.target.closest(".li[data-dn]"); if(!li) return; if(!(e.ctrlKey||e.metaKey)) [...l.children].forEach(x=>x.classList.remove("sel")); li.classList.toggle("sel"); };
        l.ondblclick = e => { if (e.target.closest(".li[data-dn]")) ctx.$(".btn.def").click(); };
        go();
      },
      buttons:[{label:"OK", def:true, fn:ctx=>{ const s = ctx.$$("#pl .li.sel"); if (!s.length) throw new Error("Select at least one object.");
        return s.map(li=>({dn:li.dataset.dn, name:li.dataset.n})); }}, {label:"Cancel", value:null}]});
  },
  async addToGroup(sel){
    const gs = await this.pick("Select Groups", "group"); if (!gs) return;
    for (const g of gs) await this.op("Adding to group", {op:"members-add", group:g.dn, members:sel.map(x=>x.dn)}, "Added to group");
    msgBox("The Add to Group operation was successfully completed.", "info", [{label:"OK",def:true}], "Active Directory Domain Services");
  },
  async findDlg(){
    await dialog({title:"Find Users, Contacts, and Groups", width:620, body:`<div style="width:590px">
      <div class="row"><label class="l" style="width:50px">Find:</label><select id="fk"><option value="">Users and groups</option><option value="user">Users</option><option value="group">Groups</option></select>
        <label style="margin-left:10px">Name:</label><input type="text" id="fq" style="flex:1"><button class="btn" id="fgo">Find Now</button></div>
      <div class="lst" id="fl" style="height:280px;margin-top:8px"></div>
      <p class="note muted" style="margin:6px 0 0">Searches name, logon name, display name, e-mail and description. Double-click a result to open its properties.</p></div>`,
      onShow:ctx=>{
        let res = [];
        const go = async () => { const q = ctx.$("#fq").value.trim(); if (!q) return;
          ctx.$("#fl").innerHTML = `<div class="li muted">Searching…</div>`;
          try { res = (await api("GET",`/api/ad/search?kind=${ctx.$("#fk").value}&q=${encodeURIComponent(q)}`,undefined,"local")).items.sort((a,b)=>a.name.localeCompare(b.name));
            ctx.$("#fl").innerHTML = res.length ? res.map((i,n)=>`<div class="li" data-n="${n}">${ico(this.icon(i), i.disabled||i.locked?"down":null)}<span style="width:170px;overflow:hidden">${esc(i.name)}</span><span style="width:150px" class="muted">${esc(this.typeLabel(i))}</span><span class="muted">${esc(this.pathOf(i.dn.split(/,(.+)/)[1]||""))}</span></div>`).join("")
              : `<div class="li muted">No matches found.</div>`;
          } catch(e){ ctx.$("#fl").innerHTML = `<div class="li muted">${esc(e.message)}</div>`; } };
        ctx.$("#fgo").onclick = go;
        ctx.$("#fq").onkeydown = e => { if (e.key==="Enter") { e.preventDefault(); e.stopPropagation(); go(); } };
        const l = ctx.$("#fl");
        l.onclick = e => { const li=e.target.closest(".li[data-n]"); if(!li) return; [...l.children].forEach(x=>x.classList.toggle("sel",x===li)); };
        l.ondblclick = e => { const li=e.target.closest(".li[data-n]"); if (li) this.props(res[+li.dataset.n]); };
      },
      buttons:[{label:"Close", value:null}]});
  },

  /* ---------------- properties ---------------- */
  memberList(id, arr, extra){
    return `<div class="lst" id="${id}" style="height:200px">${(extra||"")+arr.map(m=>`<div class="li" data-dn="${esc(m.dn)}">${I.group}<span>${esc(m.name)}</span><span class="muted">${esc(this.pathOf(m.dn.split(/,(.+)/)[1]||""))}</span></div>`).join("")}</div>`;
  },
  wireList(ctx, id, arr, kind, addLabel){
    const l = ctx.$("#"+id);
    const paint = () => { l.innerHTML = arr.map(m=>`<div class="li" data-dn="${esc(m.dn)}">${I[m.icon||"group"]}<span>${esc(m.name)}</span><span class="muted">${esc(this.pathOf(m.dn.split(/,(.+)/)[1]||""))}</span></div>`).join("") || `<div class="li muted">(none)</div>`; };
    paint();
    l.onclick = e => { const li=e.target.closest(".li[data-dn]"); if(!li) return; if(!(e.ctrlKey||e.metaKey)) [...l.children].forEach(x=>x.classList.remove("sel")); li.classList.toggle("sel"); };
    ctx.$("#"+id+"a").onclick = async () => { const p = await this.pick(addLabel, kind); if (!p) return;
      for (const x of p) if (!arr.some(m=>m.dn.toLowerCase()===x.dn.toLowerCase())) arr.push({...x, icon:kind==="group"?"group":"user"});
      arr.sort((a,b)=>a.name.localeCompare(b.name)); paint(); };
    ctx.$("#"+id+"r").onclick = () => { const s = ctx.$$("#"+id+" .li.sel").map(li=>li.dataset.dn);
      for (const d of s) { const k = arr.findIndex(m=>m.dn===d); if (k>=0) arr.splice(k,1); } paint(); };
  },
  diffMembers(before, after){
    const b = new Set(before.map(m=>m.dn.toLowerCase())), a = new Set(after.map(m=>m.dn.toLowerCase()));
    return {add:after.filter(m=>!b.has(m.dn.toLowerCase())).map(m=>m.dn), del:before.filter(m=>!a.has(m.dn.toLowerCase())).map(m=>m.dn)};
  },
  objectTab(o){
    const f = t => t ? fmtDate(t) : "—";
    return `<div class="row"><label class="l">Canonical name:</label><input type="text" disabled style="flex:1" value="${esc(this.ov.realm+"/"+this.pathOf(o.dn))}"></div>
      <div class="row"><label class="l">Distinguished name:</label><input type="text" readonly style="flex:1" value="${esc(o.dn)}"></div>
      <div class="row"><label class="l">Created:</label><span>${f(o.created)}</span></div>
      <div class="row"><label class="l">Modified:</label><span>${f(o.changed)}</span></div>
      ${o.kind==="user"||o.kind==="computer"?`<div class="row"><label class="l">Last logon:</label><span>${o.last_logon?fmtDate(o.last_logon):"never or not yet replicated"}</span></div>`:""}`;
  },
  async props(i){
    let o;
    try { o = await api("GET","/api/ad/object?dn="+encodeURIComponent(i.dn),undefined,"local"); }
    catch(e){ return msgBox(e.message,"err"); }
    const A = o.attrs, inp = (id, v, w) => `<input type="text" id="${id}" value="${esc(v||"")}" style="${w?`width:${w}px`:"flex:1"}">`;
    const row = (l, h) => `<div class="row"><label class="l">${l}</label>${h}</div>`;
    const head = (ic) => `<div class="row" style="margin-bottom:8px">${I[ic]}<b>${esc(o.name)}</b></div>`;
    const title = o.name + " Properties";
    if (o.kind==="user") {
      const mo = o.member_of.map(m=>({...m})), mo0 = o.member_of.slice();
      const exp = o.account_expires ? new Date(o.account_expires*1000) : null;
      const ymd = d => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
      await dialog({title, width:520, tabs:[
        {name:"General", html:head("user")+row("First name:", inp("ag",A.givenName,150)+`<label style="margin-left:6px">Initials:</label>`+inp("ai",A.initials,40))+
          row("Last name:", inp("as",A.sn))+row("Display name:", inp("ad",A.displayName))+row("Description:", inp("ade",A.description))+
          row("Office:", inp("aof",A.physicalDeliveryOfficeName))+row("Telephone:", inp("at",A.telephoneNumber))+row("E-mail:", inp("am",A.mail))},
        {name:"Account", html:row("User logon name:", `<input type="text" disabled style="flex:1" value="${esc(A.userPrincipalName||A.sAMAccountName+"@"+this.ov.realm)}">`)+
          row("Pre-Windows 2000:", `<input type="text" disabled style="flex:1" value="${esc(this.ov.netbios+"\\"+A.sAMAccountName)}">`)+
          (o.locked?`<div class="row"><label><input type="checkbox" id="xul"> Unlock account. This account is currently locked out.</label></div>`:"")+
          `<fieldset style="margin-top:8px"><legend>Account options</legend>
            <div class="row"><label><input type="checkbox" id="xmc" ${o.must_change?"checked":""}> User must change password at next logon</label></div>
            <div class="row"><label><input type="checkbox" id="xne" ${o.never_expires_pwd?"checked":""}> Password never expires</label></div>
            <div class="row"><label><input type="checkbox" id="xdi" ${o.disabled?"checked":""}> Account is disabled</label></div></fieldset>
          <fieldset><legend>Account expires</legend>
            <div class="row"><label><input type="radio" name="xe" value="0" ${exp?"":"checked"}> Never</label></div>
            <div class="row"><label><input type="radio" name="xe" value="1" ${exp?"checked":""}> End of:</label><input type="date" id="xed" value="${exp?ymd(new Date(exp.getTime()-86400000)):""}" style="height:22px"></div></fieldset>
          <p class="note muted">Failed logon attempts since last success: ${esc(o.bad_pwd||"0")}</p>`},
        {name:"Profile", html:`<fieldset><legend>User profile</legend>${row("Profile path:", inp("app",A.profilePath))}${row("Logon script:", inp("asp",A.scriptPath))}</fieldset>
          <fieldset><legend>Home folder</legend>${row("Connect:", `<select id="ahd"><option value="">(none)</option>${"DEFGHIJKLMNOPQRSTUVWXYZ".split("").map(c=>`<option ${A.homeDrive===c+":"?"selected":""}>${c}:</option>`).join("")}</select><label style="margin-left:6px">To:</label>`+inp("ahp",A.homeDirectory))}</fieldset>
          <p class="note muted">Example: To \\\\wprsvr1\\VOL1\\%username%</p>`},
        {name:"Organization", html:row("Job title:", inp("ajt",A.title))+row("Department:", inp("adp",A.department))+row("Company:", inp("aco",A.company))},
        {name:"Member Of", html:`<div class="lst" id="mo" style="height:200px"></div>
          <div class="row"><button class="btn" id="moa">Add...</button><button class="btn" id="mor">Remove</button></div>
          <div class="row"><label class="l">Primary group:</label><span>${esc(o.primary_group||"")}</span></div>`},
        {name:"Object", html:this.objectTab(o)}],
        onShow:ctx=>{ this.wireList(ctx, "mo", mo, "group", "Select Groups");
          ctx.$("#xne").onchange=()=>{ if(ctx.$("#xne").checked) ctx.$("#xmc").checked=false; };
          ctx.$("#xmc").onchange=()=>{ if(ctx.$("#xmc").checked) ctx.$("#xne").checked=false; };
          ctx.$("#xed").onchange=()=>{ ctx.$("input[name=xe][value='1']").checked=true; }; },
        buttons:[{label:"OK", def:true, fn:async ctx=>{
          const v = id => ctx.$("#"+id).value;
          let expires = null;
          if (ctx.$("input[name=xe]:checked").value==="1") { const d = v("xed"); if (!d) throw new Error("Choose the date the account expires.");
            const [y,m,dd] = d.split("-").map(Number); expires = Math.floor(new Date(y, m-1, dd+1).getTime()/1000); }
          await this.op("Saving", {op:"modify", dn:o.dn, was_must_change:o.must_change,
            attrs:{givenName:v("ag"), initials:v("ai"), sn:v("as"), displayName:v("ad"), description:v("ade"), physicalDeliveryOfficeName:v("aof"),
                   telephoneNumber:v("at"), mail:v("am"), profilePath:v("app"), scriptPath:v("asp"), homeDrive:v("ahd"), homeDirectory:v("ahp"),
                   title:v("ajt"), department:v("adp"), company:v("aco")},
            account:{must_change:ctx.$("#xmc").checked, never_expires:ctx.$("#xne").checked, disabled:ctx.$("#xdi").checked,
                     expires, unlock:!!ctx.$("#xul")?.checked}}, "Saved");
          const d = this.diffMembers(mo0, mo);
          for (const g of d.add) await this.op("Updating groups", {op:"members-add", group:g, members:[o.dn]}, "Saved");
          for (const g of d.del) await this.op("Updating groups", {op:"members-remove", group:g, members:[o.dn]}, "Saved");
        }}, {label:"Cancel", value:null}]});
    } else if (o.kind==="group") {
      const mem = o.members.map(m=>({...m, icon:"user"})), mem0 = o.members.slice();
      const mo = o.member_of.map(m=>({...m})), mo0 = o.member_of.slice();
      await dialog({title, width:500, tabs:[
        {name:"General", html:head("group")+row("Group name:", `<input type="text" disabled style="flex:1" value="${esc(A.sAMAccountName||o.name)}">`)+
          row("Description:", inp("gde",A.description))+row("E-mail:", inp("gm",A.mail))+
          row("Group scope:", `<span>${esc(o.scope)}</span>`)+row("Group type:", `<span>${esc(o.gtype)}</span>`)},
        {name:"Members", html:`<div class="lst" id="gm1" style="height:220px"></div><div class="row"><button class="btn" id="gm1a">Add...</button><button class="btn" id="gm1r">Remove</button></div>`},
        {name:"Member Of", html:`<div class="lst" id="gm2" style="height:220px"></div><div class="row"><button class="btn" id="gm2a">Add...</button><button class="btn" id="gm2r">Remove</button></div>`},
        {name:"Object", html:this.objectTab(o)}],
        onShow:ctx=>{ this.wireList(ctx, "gm1", mem, "", "Select Users, Computers, or Groups"); this.wireList(ctx, "gm2", mo, "group", "Select Groups"); },
        buttons:[{label:"OK", def:true, fn:async ctx=>{
          await this.op("Saving", {op:"modify", dn:o.dn, attrs:{description:ctx.$("#gde").value, mail:ctx.$("#gm").value}}, "Saved");
          const d = this.diffMembers(mem0, mem);
          if (d.add.length) await this.op("Adding members", {op:"members-add", group:o.dn, members:d.add}, "Saved");
          if (d.del.length) await this.op("Removing members", {op:"members-remove", group:o.dn, members:d.del}, "Saved");
          const e = this.diffMembers(mo0, mo);
          for (const g of e.add) await this.op("Updating groups", {op:"members-add", group:g, members:[o.dn]}, "Saved");
          for (const g of e.del) await this.op("Updating groups", {op:"members-remove", group:g, members:[o.dn]}, "Saved");
        }}, {label:"Cancel", value:null}]});
    } else if (o.kind==="computer") {
      await dialog({title, width:480, tabs:[
        {name:"General", html:head("comp")+row("Computer name:", `<input type="text" disabled style="flex:1" value="${esc((A.sAMAccountName||"").replace(/\$$/,""))}">`)+
          row("DNS name:", `<input type="text" disabled style="flex:1" value="${esc(A.dNSHostName)}">`)+
          row("Role:", `<span>${o.dc?"Domain controller":"Workstation or server"}</span>`)+row("Description:", inp("cde",A.description))},
        {name:"Operating System", html:row("Name:", `<input type="text" disabled style="flex:1" value="${esc(A.operatingSystem)}">`)+row("Version:", `<input type="text" disabled style="flex:1" value="${esc(A.operatingSystemVersion)}">`)},
        {name:"Member Of", html:`<div class="lst" style="height:200px">${o.member_of.map(m=>`<div class="li">${I.group}<span>${esc(m.name)}</span></div>`).join("")||`<div class="li muted">(only the primary group)</div>`}</div>
          <div class="row"><label class="l">Primary group:</label><span>${esc(o.primary_group||"")}</span></div>`},
        {name:"Object", html:this.objectTab(o)}],
        buttons:[{label:"OK", def:true, fn:async ctx=>{ await this.op("Saving", {op:"modify", dn:o.dn, attrs:{description:ctx.$("#cde").value}}, "Saved"); }}, {label:"Cancel", value:null}]});
    } else {
      const canEdit = o.kind==="ou" || !o.critical;
      await dialog({title, width:460, tabs:[
        {name:"General", html:head(o.kind==="ou"?"ou":"cont")+row("Description:", `<input type="text" id="ode" value="${esc(A.description||"")}" style="flex:1" ${canEdit?"":"disabled"}>`)},
        {name:"Object", html:this.objectTab(o)}],
        buttons:[{label:"OK", def:true, fn:async ctx=>{ if (canEdit) await this.op("Saving", {op:"modify", dn:o.dn, attrs:{description:ctx.$("#ode").value}}, "Saved"); }}, {label:"Cancel", value:null}]});
    }
  },
  about(){
    const o = this.ov||{};
    msgBox(`Active Directory Users and Computers\nPart of DHCP/DNS Manager ${o.app_version||""}\n\nDomain: ${o.realm||"-"} (${o.netbios||"-"})\nConnected to: ${o.fqdn||"-"}\nDomain controllers: ${(o.dcs||[]).join(", ")||"-"}\n\nChanges are made on this domain controller and replicate to the others automatically.`,
      "info", [{label:"OK",def:true}], "About Active Directory Users and Computers");
  },
};
