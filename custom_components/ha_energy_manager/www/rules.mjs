/** Rule editor mounts independently of frequently refreshed charging telemetry. */
import {escape, section, dateTime, formatPrice} from "./ui.mjs?v=0.9.8b6";
import {timelineMarkup, adaptTariffs, wireTimelines} from "./timeline.mjs?v=0.9.8b6";

const route="/api/ha_energy_manager/charging_rules";
const constraints=[["price","Maximaler Strompreis","€/kWh",0,100,.001],["pv","PV-Überschuss mindestens","W",0,100000,1],["soc","Ladeziel Fahrzeug","%",1,100,1]];
export const newRule=()=>({name:"Neue Laderegel",charge_point_id:"",priority:null,conditions:{},start_time:"",end_time:"",phase:"",current_a:null,enabled:false});
const input=(name,label,value,type="text",extra="")=>'<label class="field"><span>'+escape(label)+'</span><input name="'+name+'" type="'+type+'" value="'+escape(value??"")+'" '+extra+'></label>';
const select=(name,label,value,options)=>'<label class="field"><span>'+escape(label)+'</span><select name="'+name+'">'+options.map(([id,text])=>'<option value="'+escape(id)+'" '+(id===value?"selected":"")+'>'+escape(text)+'</option>').join("")+'</select></label>';
export function readRule(form, previous) {
  const val=k=>String(form.querySelector('[name="'+k+'"]')?.value??""), num=k=>val(k)===""?null:Number(val(k));
  return {...previous,name:val("name"),charge_point_id:val("charge_point_id"),priority:num("priority"),current_a:num("current_a"),
    start_time:val("start_time"),end_time:val("end_time"),phase:val("phase"),conditions:Object.fromEntries(constraints.filter(([k])=>val(k)!=="").map(([k])=>[k,num(k)])),enabled:false};
}
export function priorityOptions(rules, current) {
  const used=new Map(rules.filter(r=>r.id!==current?.id).map(r=>[r.priority,r.name||"Unbenannte Regel"]));
  return [["","Automatisch freie Priorität"],...Array.from({length:100},(_,i)=>i+1).filter(n=>!used.has(n)).map(n=>[String(n),String(n)])];
}
export function priorityList(rules) {
  return '<details class="plain-details rule-priorities"><summary>Prioritäten ('+rules.length+' / 100 vergeben)</summary><div class="priority-list">'+
    [...rules].sort((a,b)=>a.priority-b.priority).map(r=>'<div><strong>'+escape(r.priority)+'</strong><span>'+escape(r.name||"Unbenannte Regel")+'</span><small>Inaktiv</small></div>').join("")+'</div></details>';
}
export function ruleEditor(rule, points, rules=[]) {
  const opts=[["","Bitte auswählen"],...points.filter(p=>p.enabled).map(p=>[p.id,p.name])];
  if(rule.charge_point_id&&!opts.some(([id])=>id===rule.charge_point_id))opts.push([rule.charge_point_id,"Ladepunkt nicht verfügbar"]);
  return '<form class="rule-editor" novalidate><div class="form-grid">'+input("name","Name",rule.name,"text","maxlength=64")+select("charge_point_id","Ladepunkt",rule.charge_point_id,opts)+select("priority","Priorität (1 = höchste)",String(rule.priority??""),priorityOptions(rules,rule))+'</div>'+
    '<h4>Bedingungen · alle angegebenen müssen erfüllt sein</h4><p class="hint">Alle Felder optional. Ohne Bedingungen: Sofortladen. Unvollständige Regeln können gespeichert werden.</p><div class="form-grid">'+
    input("start_time","Beginn",rule.start_time,"time")+input("end_time","Ende",rule.end_time,"time")+constraints.map(([k,label,unit,min,max,step])=>input(k,label+" ("+unit+")",rule.conditions[k],"number","min="+min+" max="+max+" step="+step)).join("")+'</div>'+
    '<h4>Aktion · Laden freigeben, wenn Bedingungen erfüllt</h4><div class="form-grid">'+input("current_a","Ladestrom (A)",rule.current_a,"number","min=.1 max=100 step=any")+select("phase","Phasenmodus",rule.phase,[["","Unverändert"],["automatic","Automatik der Wallbox"],["single_phase","Einphasig"],["three_phase","Dreiphasig"]])+'</div>'+
    '<div class="rule-actions"><button type="submit" class="primary">Inaktiv speichern</button><button type="button" class="secondary" data-rule-preview>Vorschau</button><button type="button" class="secondary" data-rule-cancel>Schließen</button></div></form>';
}
const fmt=(x,unit)=>x==null?"—":Number(x).toLocaleString("de-AT",{maximumFractionDigits:2})+" "+unit;
export function previewMarkup(p) {
  const f=p.forecast;
  const windows=p.windows.filter(w=>w.status!=="outside");
  const checks=p.checks.map(c=>'<div class="rule-check"><span class="rule-status '+(c.status==="ready"?"ready":"blocked")+'">'+(c.status==="ready"?"OK":"Prüfen")+'</span><span>'+escape(c.label)+'<small>'+escape(c.detail)+'</small>'+(c.status!=="ready"&&c.solution?'<small class="rule-solution"><strong>Lösung:</strong> '+escape(c.solution)+'</small>':'')+(c.status!=="ready"&&c.page?'<button type="button" class="secondary small" data-page="settings" data-target-settings="'+escape(c.page)+'">Zur Einrichtung</button>':'')+'</span></div>').join("");
  const temporal=p.uses_price||p.uses_time;
  const reactive=p.uses_pv||p.uses_soc;
  const lead=!temporal&&!reactive?"Sofortladen · ohne Tarif-, Zeit- oder PV-Bedingung":reactive?"Bedingungen werden anhand aktueller Messwerte bewertet.":"Zeitliche Vorschau der konfigurierten Bedingungen.";
  const diagram=temporal?(p.uses_price?timelineMarkup({start:f.start,end:f.end,timeZone:f.time_zone,series:adaptTariffs(f.lanes).slice(0,1),tracks:[
      {label:"Zeitlich möglich",segments:windows.filter(w=>w.status==="eligible").map(w=>({...w,label:w.reason}))},
      {label:"Bedingt / unbekannt",conditional:true,segments:windows.filter(w=>w.status==="conditional").map(w=>({...w,label:w.reason}))}],unit:"€/kWh",format:formatPrice}):
      '<div class="rule-timebar"><div class="rule-time-track">'+windows.map(w=>'<span class="'+(w.status==="conditional"?"conditional":"eligible")+'" style="left:'+((Date.parse(w.start)-Date.parse(f.start))/(Date.parse(f.end)-Date.parse(f.start))*100)+'%;width:'+((Date.parse(w.end)-Date.parse(w.start))/(Date.parse(f.end)-Date.parse(f.start))*100)+'%" title="'+escape(w.reason)+'"></span>').join("")+'</div><div class="rule-time-labels"><span>Jetzt</span><span>+24 h</span><span>+48 h</span></div></div>'):"";
  const metric=(label,value)=>'<div class="rule-check"><span>'+escape(label)+'</span><strong>'+escape(value)+'</strong></div>';
  return '<div class="rule-preview"><h4>Vorschau'+(temporal?" · 48 Stunden":"")+'</h4><p><strong>'+escape(p.rule_name)+'</strong> · '+escape(p.point_name||"Kein Ladepunkt")+'</p><p class="hint">Geplante Aktion: Freigabe · '+escape(fmt(p.action.current_a,"A"))+' · '+escape(({automatic:"Wallbox-Automatik",single_phase:"Einphasig",three_phase:"Dreiphasig"})[p.action.phase]||"Phasenmodus unverändert")+'</p><p class="hint">'+escape(lead)+'</p>'+
    diagram+'<div class="form-grid">'+metric("Bedingungen jetzt",p.live.reason)+(p.live.effect?metric("Auswirkung jetzt",p.live.effect):"")+(p.uses_pv?metric("PV-Budget jetzt",fmt(p.live.pv_w,"W")):"")+metric("Nennleistung (230 V je Phase)",fmt(p.power_kw,"kW"))+
    (temporal?metric("Rechnerische Energie (bekannte Zeitfenster)",fmt(p.energy_upper_kwh,"kWh")):"")+(p.uses_price?metric("Rechnerische Bezugskosten (100 % Netz)",fmt(p.grid_cost_upper_eur,"€")):"")+'</div>'+
    (temporal?'<details class="plain-details"><summary>Zeitfenster ('+windows.length+')</summary><div class="forecast-entries">'+windows.map(w=>'<article><small>'+escape(dateTime(w.start,f.time_zone)+" – "+dateTime(w.end,f.time_zone))+'</small><strong>'+escape(w.status==="eligible"?"Freigabe vorgesehen":"Nur wenn Bedingungen erfüllt")+'</strong><span>'+escape(w.reason)+'</span></article>').join("")+'</div></details>':"")+
    '<h4>Konfigurationsprüfung · '+(p.ready?"Grundlagen vorhanden":"Noch nicht bereit")+'</h4><div class="rule-checks">'+checks+'</div><p class="hint">'+escape(p.activation_reason)+'</p></div>';
}
export function mountRules(root, api, points) {
  let records=null, draft=null, busy=false, request=0;
  const display=(message="")=>{
    root.innerHTML=section("Laderegeln",'<div role="status" class="hint" data-rule-status>'+escape(message)+'</div>'+
      (records?[...records.rules].sort((a,b)=>a.priority-b.priority).map(r=>'<article class="rule-card"><div><strong>'+escape(r.name||"Unbenannte Regel")+'</strong><small>'+escape(points.find(p=>p.id===r.charge_point_id)?.name||"Kein verfügbarer Ladepunkt")+' · Priorität '+escape(r.priority)+'</small></div><span class="rule-status">Inaktiv</span><div class="rule-actions"><button class="secondary small" data-rule-edit="'+escape(r.id)+'">Bearbeiten / Vorschau</button><button class="secondary small" data-rule-arm="'+escape(r.id)+'">Aktivieren</button><button class="danger small" data-rule-delete="'+escape(r.id)+'">Entfernen</button></div></article>').join("")||'<p class="empty">Noch keine Laderegeln.</p>':'<p class="hint">Regeln noch nicht geladen.</p>')+
      (records?priorityList(records.rules)+(records.priority_notice?'<p class="hint">'+escape(records.priority_notice)+'</p>':""):"")+(draft?ruleEditor(draft,points,records.rules):"")+'<div data-rule-result></div>',"Neue Regeln sind immer inaktiv. Live-Steuerung ist in dieser Version gesperrt.",
      records?'<button class="secondary" data-rule-new>Regel hinzufügen</button>':'<button class="secondary" data-rule-retry>Neu laden</button>');
  };
  const msg=text=>{const el=root.querySelector("[data-rule-status]");if(el)el.textContent=text;};
  const json=async(path,payload)=>(await api(path,payload===undefined?{}:{method:"POST",body:JSON.stringify(payload)})).json();
  const load=async()=>{if(busy)return;busy=true;try{records=await json(route);display();}catch(e){display(e.message);}finally{busy=false;}};
  const preview=async(rule)=>{
    const seq=++request;
    const target=root.querySelector("[data-rule-result]");
    if(!target)return;
    target.textContent="Vorschau wird berechnet …";
    try{const p=await json("/api/ha_energy_manager/charging_preview",rule);if(seq!==request||!root.contains(target))return;
      target.innerHTML=previewMarkup(p);wireTimelines(target);
    }catch(e){if(seq===request)target.textContent=e.message;}
  };
  root.addEventListener("input",e=>{if(e.target.closest(".rule-editor")){request++;const result=root.querySelector("[data-rule-result]");if(result)result.textContent="Einstellungen geändert – Vorschau neu berechnen."; }});
  root.addEventListener("submit",async e=>{
    const form=e.target;
    if(!form.matches(".rule-editor"))return;e.preventDefault();if(busy)return;
    let savedId,controls=[];
    busy=true;request++;
    try{
      draft=readRule(form,draft);savedId=draft.id;
      controls=[...form.querySelectorAll("input,select,textarea,button")];
      controls.forEach(c=>c.disabled=true);
      form.setAttribute("aria-busy","true");
      records=await json(route,{revision:records.revision,action:"save",rule:draft});
      draft=null;display("Regel dauerhaft inaktiv gespeichert.");
    }catch(err){
      msg(err.message||"Speichern fehlgeschlagen.");
      return;
    }finally{
      busy=false;
      for(const c of controls)try{c.disabled=false;}catch(_){}
      try{form.removeAttribute("aria-busy");}catch(_){}
    }
    // Preview the exact saved revision, not the pre-save form.
    const saved=savedId?records.rules.find(r=>r.id===savedId):records.rules.at(-1);
    if(saved)await preview(saved);
  });
  root.addEventListener("click",async e=>{
    const b=e.target.closest("button");if(!b||busy)return;
    const d=b.dataset;
    if("ruleRetry" in d){await load();return;}
    if("ruleNew" in d){if(draft&&!confirm("Ungespeicherte Regel verwerfen?"))return;if(records.rules.length>=100){msg("Maximal 100 Regeln. Bitte zuerst eine Regel entfernen.");return;}draft=newRule();request++;display();return;}
    if("ruleCancel" in d){if(!confirm("Editor schließen und ungespeicherte Änderungen verwerfen?"))return;draft=null;request++;display();return;}
    if("rulePreview" in d){try{const form=root.querySelector(".rule-editor");await preview(readRule(form,draft));}catch(err){msg(err.message);}return;}
    if("ruleEdit" in d){if(draft&&!confirm("Ungespeicherte Regel verwerfen?"))return;draft=structuredClone(records.rules.find(r=>r.id===d.ruleEdit));display();await preview(draft);return;}
    if("ruleArm" in d){if(draft){msg("Bitte zuerst den geöffneten Editor speichern oder schließen.");return;}await preview(records.rules.find(r=>r.id===d.ruleArm));msg("Sicherheitsstufe: Prüfung und Vorschau. Aktivierung erst nach Freigabe der Live-Steuerung möglich.");return;}
    if("ruleDelete" in d&&draft){msg("Bitte zuerst den geöffneten Editor speichern oder schließen.");return;}
    if("ruleDelete" in d&&confirm("Diese Laderegel dauerhaft entfernen?")){
      busy=true;try{records=await json(route,{revision:records.revision,action:"delete",rule:{id:d.ruleDelete}});if(draft?.id===d.ruleDelete)draft=null;display("Regel entfernt.");}catch(err){msg(err.message);}finally{busy=false;}
    }
  });
  display();load();
}
