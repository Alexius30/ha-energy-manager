/** Rule editor mounts independently of frequently refreshed charging telemetry. */
import {escape, section, dateTime, formatPrice} from "./ui.mjs?v=0.9.8b4";
import {timelineMarkup, adaptTariffs, wireTimelines} from "./timeline.mjs?v=0.9.8b4";

const route="/api/ha_energy_manager/charging_rules";
const constraints=[["price","Maximaler Strompreis","€/kWh",0,100,.001],["pv","PV-Überschuss mindestens","W",0,100000,1],["soc","Ladeziel Fahrzeug","%",1,100,1]];
export const newRule=()=>({name:"Neue Laderegel",charge_point_id:"",priority:50,conditions:{},start_time:"",end_time:"",phase:"",current_a:null,enabled:false});
const input=(name,label,value,type="text",extra="")=>'<label class="field"><span>'+escape(label)+'</span><input name="'+name+'" type="'+type+'" value="'+escape(value??"")+'" '+extra+'></label>';
const select=(name,label,value,options)=>'<label class="field"><span>'+escape(label)+'</span><select name="'+name+'">'+options.map(([id,text])=>'<option value="'+escape(id)+'" '+(id===value?"selected":"")+'>'+escape(text)+'</option>').join("")+'</select></label>';
export function readRule(form, previous) {
  const values=new FormData(form), val=k=>String(values.get(k)??""), num=k=>val(k)===""?null:Number(val(k));
  return {...previous,name:val("name"),charge_point_id:val("charge_point_id"),priority:num("priority"),current_a:num("current_a"),
    start_time:val("start_time"),end_time:val("end_time"),phase:val("phase"),conditions:Object.fromEntries(constraints.filter(([k])=>val(k)!=="").map(([k])=>[k,num(k)])),enabled:false};
}
export function ruleEditor(rule, points) {
  const opts=[["","Bitte auswählen"],...points.filter(p=>p.enabled).map(p=>[p.id,p.name])];
  if(rule.charge_point_id&&!opts.some(([id])=>id===rule.charge_point_id))opts.push([rule.charge_point_id,"Ladepunkt nicht verfügbar"]);
  return '<form class="rule-editor"><div class="form-grid">'+input("name","Name",rule.name,"text","required maxlength=64")+select("charge_point_id","Ladepunkt",rule.charge_point_id,opts)+input("priority","Priorität (1 = höchste)",rule.priority,"number","required min=1 max=100 step=1")+'</div>'+
    '<h4>Bedingungen · alle angegebenen müssen erfüllt sein</h4><p class="hint">Leere Felder bedeuten keine Einschränkung. Zeitfenster gilt täglich in der HA-Zeitzone.</p><div class="form-grid">'+
    input("start_time","Beginn",rule.start_time,"time")+input("end_time","Ende",rule.end_time,"time")+constraints.map(([k,label,unit,min,max,step])=>input(k,label+" ("+unit+")",rule.conditions[k],"number","min="+min+" max="+max+" step="+step)).join("")+'</div>'+
    '<h4>Aktion · Laden freigeben, wenn Bedingungen erfüllt</h4><div class="form-grid">'+input("current_a","Ladestrom (A)",rule.current_a,"number","min=.1 max=100 step=any")+select("phase","Phasenmodus",rule.phase,[["","Unverändert"],["automatic","Automatik der Wallbox"],["single_phase","Einphasig"],["three_phase","Dreiphasig"]])+'</div>'+
    '<div class="rule-actions"><button type="submit" class="primary">Inaktiv speichern</button><button type="button" class="secondary" data-rule-preview>Vorschau</button><button type="button" class="secondary" data-rule-cancel>Schließen</button></div></form>';
}
const fmt=(x,unit)=>x==null?"—":Number(x).toLocaleString("de-AT",{maximumFractionDigits:2})+" "+unit;
export function previewMarkup(p) {
  const f=p.forecast;
  const windows=p.windows.filter(w=>w.status!=="outside");
  const checks=p.checks.map(c=>'<div class="rule-check"><span class="rule-status '+(c.status==="ready"?"ready":"blocked")+'">'+(c.status==="ready"?"OK":"Prüfen")+'</span><span>'+escape(c.label)+'<small>'+escape(c.detail)+'</small></span></div>').join("");
  return '<div class="rule-preview"><h4>Vorschau · 48 Stunden</h4><p><strong>'+escape(p.rule_name)+'</strong> · '+escape(p.point_name||"Kein Ladepunkt")+'</p><p class="hint">Geplante Aktion: Freigabe · '+escape(fmt(p.action.current_a,"A"))+' · '+escape(({automatic:"Wallbox-Automatik",single_phase:"Einphasig",three_phase:"Dreiphasig"})[p.action.phase]||"Phasenmodus unverändert")+'</p><p class="hint">Grün: zeitlich möglich. Gelb: abhängig von zukünftigen Messwerten. Kein tatsächlicher Ladeplan; Anschluss, Ziel-SoC, verfügbare Leistung, konkurrierende Regeln und Speicherschutz können die Ausführung verhindern.</p>'+
    timelineMarkup({start:f.start,end:f.end,timeZone:f.time_zone,series:adaptTariffs(f.lanes).slice(0,1),tracks:[
      {label:"Zeitlich möglich",segments:windows.filter(w=>w.status==="eligible").map(w=>({...w,label:w.reason}))},
      {label:"Bedingt / unbekannt",conditional:true,segments:windows.filter(w=>w.status==="conditional").map(w=>({...w,label:w.reason}))}],unit:"€/kWh",format:formatPrice})+
    '<div class="form-grid"><div class="rule-check"><span>Momentan</span><strong>'+escape(p.live.reason)+'</strong></div><div class="rule-check"><span>PV-Budget jetzt</span><strong>'+escape(fmt(p.live.pv_w,"W"))+'</strong></div><div class="rule-check"><span>Nennleistung (230 V je Phase)</span><strong>'+escape(fmt(p.power_kw,"kW"))+'</strong></div><div class="rule-check"><span>Rechnerische Energie (nur bekannte Zeitfenster)</span><strong>'+escape(fmt(p.energy_upper_kwh,"kWh"))+'</strong></div><div class="rule-check"><span>Rechnerische Bezugskosten (100 % Netz)</span><strong>'+escape(fmt(p.grid_cost_upper_eur,"€"))+'</strong></div></div>'+
    '<details class="plain-details"><summary>Zeitfenster ('+windows.length+')</summary><div class="forecast-entries">'+windows.map(w=>'<article><small>'+escape(dateTime(w.start,f.time_zone)+" – "+dateTime(w.end,f.time_zone))+'</small><strong>'+escape(w.status==="eligible"?"Freigabe vorgesehen":"Nur wenn Bedingungen erfüllt")+'</strong><span>'+escape(w.reason)+'</span></article>').join("")+'</div></details>'+
    '<h4>Konfigurationsprüfung</h4><div class="rule-checks">'+checks+'</div><p class="hint">'+escape(p.activation_reason)+'</p></div>';
}
export function mountRules(root, api, points) {
  let records=null, draft=null, busy=false, request=0;
  const display=(message="")=>{
    root.innerHTML=section("Laderegeln",'<div role="status" class="hint" data-rule-status>'+escape(message)+'</div>'+
      (records?records.rules.map(r=>'<article class="rule-card"><div><strong>'+escape(r.name)+'</strong><small>'+escape(points.find(p=>p.id===r.charge_point_id)?.name||"Kein verfügbarer Ladepunkt")+' · Priorität '+escape(r.priority)+'</small></div><span class="rule-status">Inaktiv</span><div class="rule-actions"><button class="secondary small" data-rule-edit="'+escape(r.id)+'">Bearbeiten / Vorschau</button><button class="secondary small" data-rule-arm="'+escape(r.id)+'">Aktivieren</button><button class="danger small" data-rule-delete="'+escape(r.id)+'">Entfernen</button></div></article>').join("")||'<p class="empty">Noch keine Laderegeln.</p>':'<p class="hint">Regeln noch nicht geladen.</p>')+
      (draft?ruleEditor(draft,points):"")+'<div data-rule-result></div>',"Neue Regeln sind immer inaktiv. Live-Steuerung ist in dieser Version gesperrt.",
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
    if(!e.target.matches(".rule-editor"))return;e.preventDefault();if(busy)return;
    draft=readRule(e.target,draft);const savedId=draft.id;busy=true;request++;
    const controls=[...e.target.elements];controls.forEach(c=>c.disabled=true);
    try{records=await json(route,{revision:records.revision,action:"save",rule:draft});draft=null;display("Regel dauerhaft inaktiv gespeichert.");}
    catch(err){msg(err.message);controls.forEach(c=>c.disabled=false);return;}
    finally{busy=false;}
    // Preview the exact saved revision, not the pre-save form.
    const saved=savedId?records.rules.find(r=>r.id===savedId):records.rules.at(-1);
    if(saved)await preview(saved);
  });
  root.addEventListener("click",async e=>{
    const b=e.target.closest("button");if(!b||busy)return;
    const d=b.dataset;
    if("ruleRetry" in d){await load();return;}
    if("ruleNew" in d){if(draft&&!confirm("Ungespeicherte Regel verwerfen?"))return;draft=newRule();request++;display();return;}
    if("ruleCancel" in d){if(!confirm("Editor schließen und ungespeicherte Änderungen verwerfen?"))return;draft=null;request++;display();return;}
    if("rulePreview" in d){const form=root.querySelector("form");if(form.reportValidity())await preview(readRule(form,draft));return;}
    if("ruleEdit" in d){if(draft&&!confirm("Ungespeicherte Regel verwerfen?"))return;draft=structuredClone(records.rules.find(r=>r.id===d.ruleEdit));display();await preview(draft);return;}
    if("ruleArm" in d){if(draft){msg("Bitte zuerst den geöffneten Editor speichern oder schließen.");return;}await preview(records.rules.find(r=>r.id===d.ruleArm));msg("Sicherheitsstufe: Prüfung und Vorschau. Aktivierung erst nach Freigabe der Live-Steuerung möglich.");return;}
    if("ruleDelete" in d&&draft){msg("Bitte zuerst den geöffneten Editor speichern oder schließen.");return;}
    if("ruleDelete" in d&&confirm("Diese Laderegel dauerhaft entfernen?")){
      busy=true;try{records=await json(route,{revision:records.revision,action:"delete",rule:{id:d.ruleDelete}});if(draft?.id===d.ruleDelete)draft=null;display("Regel entfernt.");}catch(err){msg(err.message);}finally{busy=false;}
    }
  });
  display();load();
}
