import {wizard,monitor} from "./activation.mjs?v=0.9.8b14";
/** Rule editor mounts independently of frequently refreshed charging telemetry. */
import {editorSection, icon, escape, section, dateTime, formatPrice} from "./ui.mjs?v=0.9.8b14";
import {timelineMarkup, adaptTariffs, wireTimelines} from "./timeline.mjs?v=0.9.8b14";

const route="/api/ha_energy_manager/charging_rules";
export const newRule=()=>({tariff:{enabled:false,zone_ids:[],max_price:null},pv:{enabled:false,start_w:null,stop_w:null,start_min:5,stop_min:5,grid_kw:0,protection:"inherit"},follow_up:{enabled:false,time:"",minimum_soc:null,rule_id:""},ha_control:"",name:"Neue Laderegel",charge_point_id:"",priority:null,conditions:{},start_time:"",end_time:"",phase:"",current_a:null,enabled:false});
const input=(name,label,value,type="text",extra="")=>'<label class="field"><span>'+escape(label)+'</span><input name="'+name+'" type="'+type+'" value="'+escape(value??"")+'" '+extra+'></label>';
const select=(name,label,value,options)=>'<label class="field"><span>'+escape(label)+'</span><select name="'+name+'">'+options.map(([id,text])=>'<option value="'+escape(id)+'" '+(id===value?"selected":"")+'>'+escape(text)+'</option>').join("")+'</select></label>';
export function readRule(form, previous) {
  const val=k=>String(form.querySelector('[name="'+k+'"]')?.value??""), num=k=>val(k)===""?null:Number(val(k));
  const checked=k=>!!form.querySelector('[name="'+k+'"]')?.checked;
  const manual_program=checked("manual_program");
  return {...previous,manual_program,automatic:!manual_program&&checked("automatic"),name:val("name"),charge_point_id:val("charge_point_id"),priority:num("priority"),current_a:num("current_a"),
    start_time:val("start_time"),end_time:val("end_time"),phase:val("phase"),conditions:num("soc")==null?{}:{soc:num("soc")},
    tariff:{enabled:!manual_program&&checked("tariff_enabled"),zone_ids:val("tariff_scope")==="all"?null:[...form.querySelectorAll('[name="tariff_zone"]:checked')].map(e=>e.value),max_price:num("price")},
    pv:{enabled:!manual_program&&checked("pv_enabled"),dynamic_phase:checked("pv_dynamic"),start_w:num("pv"),stop_w:num("pv_stop"),start_min:num("pv_start_min"),stop_min:num("pv_stop_min"),grid_kw:num("pv_grid"),protection:val("pv_protection")},
    follow_up:{enabled:!manual_program&&checked("follow_enabled"),time:val("follow_time"),minimum_soc:num("follow_soc"),rule_id:val("follow_rule")},
    ha_control:val("ha_control"),enabled:false};
}
export function priorityOptions(rules, current) {
  const used=new Map(rules.filter(r=>r.id!==current?.id).map(r=>[r.priority,r.name||"Unbenannte Regel"]));
  return [["","Automatisch freie Priorität"],...Array.from({length:100},(_,i)=>i+1).filter(n=>!used.has(n)).map(n=>[String(n),String(n)])];
}
export function priorityList(rules) {
  return '<details class="plain-details rule-priorities"><summary>Prioritäten ('+rules.length+' / 100 vergeben)</summary><div class="priority-list">'+
    [...rules].sort((a,b)=>a.priority-b.priority).map(r=>'<div><strong>'+escape(r.priority)+'</strong><span>'+escape(r.name||"Unbenannte Regel")+'</span><small>'+(r.enabled?"Aktiv":"Inaktiv")+'</small></div>').join("")+'</div></details>';
}
const check=(name,label,checked,value="on")=>'<label class="rule-toggle"><input type="checkbox" name="'+name+'" value="'+escape(value)+'" '+(checked?"checked":"")+'><span>'+escape(label)+'</span></label>';
const block=(title,name,enabled,body,hint)=>'<div class="rule-module"><h4>'+check(name,title,enabled)+'</h4><p class="hint">'+escape(hint)+'</p><div data-rule-module="'+name+'" '+(enabled?"":"hidden")+'>'+body+'</div></div>';
const phases=[["","Unverändert"],["automatic","Automatik der Wallbox"],["single_phase","Einphasig"],["three_phase","Dreiphasig"]];
export function setpointMarkup(rule,caps){
  const point=caps[rule.charge_point_id],modes=point?.modes||{};
  const selected=Object.hasOwn(modes,rule.phase)?rule.phase:"";
  const values=modes[selected]?.currents||[];
  const valid=values.some(v=>v===rule.current_a);
  return select("phase","Phasenmodus",selected,phases.filter(([v])=>v===""||Object.hasOwn(modes,v)))+
    select("current_a","Ladestrom / PV-Obergrenze (A)",valid?String(rule.current_a):"",[["","Nicht eingestellt"],...values.map(v=>[String(v),v+" A"])])+
    (rule.current_a!=null&&!valid?'<p class="hint">Bisheriger Wert '+escape(rule.current_a)+' A ist nicht mehr zulässig. Eine neue Auswahl ist nötig.</p>':"")+
    (!values.length?'<p class="hint">Ladepunkt auswählen und technische Grenzen konfigurieren. '+escape(point?.reason||"")+'</p>':"");
}
export function ruleEditor(rule, points, rules=[], priceConfig={},caps={}) {
  const opts=[["","Bitte auswählen"],...points.filter(p=>p.enabled).map(p=>[p.id,p.name])];
  if(rule.charge_point_id&&!opts.some(([id])=>id===rule.charge_point_id))opts.push([rule.charge_point_id,"Ladepunkt nicht verfügbar"]);
  const tariff=rule.tariff||{enabled:"price" in rule.conditions,zone_ids:null,max_price:rule.conditions.price};
  const pv=rule.pv||{enabled:"pv" in rule.conditions,start_w:rule.conditions.pv,stop_w:rule.conditions.pv,start_min:0,stop_min:0,grid_kw:0,protection:"inherit"};
  const follow=rule.follow_up||{};
  const zones=[["base_import","Grundtarif · "+(priceConfig.source==="ha_entity"?"Preissensor (aktuell: "+(Number.isFinite(priceConfig.live_price)?formatPrice(priceConfig.live_price)+" €/kWh":"unbekannt")+", Fallback: ":"")+formatPrice(priceConfig.import_price)+" €/kWh"+(priceConfig.source==="ha_entity"?")":"")],...(priceConfig.tariff_profiles||[]).filter(p=>p.direction==="import").map(p=>[p.id,p.name+" · "+p.start_time+"–"+p.end_time+" · "+formatPrice(p.price_eur_kwh)+" €/kWh"+(p.enabled===false?" · deaktiviert":"")])];
  for(const id of tariff.zone_ids||[])if(!zones.some(([z])=>z===id))zones.push([id,"Nicht mehr vorhandener Tarif"]);
  const zoneList='<div class="rule-zones" data-rule-zones '+(tariff.zone_ids===null?"hidden":"")+'>'+zones.map(([id,label])=>check("tariff_zone",label,(tariff.zone_ids||[]).includes(id),id)).join("")+'</div>';
  const followOptions=[["","Bitte auswählen"],...rules.filter(r=>r.id!==rule.id).map(r=>[r.id,r.name||"Unbenannte Regel"])];
  if(follow.rule_id&&!followOptions.some(([id])=>id===follow.rule_id))followOptions.push([follow.rule_id,"Regel nicht mehr vorhanden"]);
  const hidden=rule.manual_program?"hidden":"";
  return '<form class="rule-editor" novalidate><h3>Laderegel bearbeiten</h3>'+input("name","Name",rule.name,"text","maxlength=64")+'<div class="editor-pair">'+select("charge_point_id","Ladepunkt",rule.charge_point_id,opts)+select("priority","Priorität (1 = höchste)",String(rule.priority??""),priorityOptions(rules,rule))+'</div>'+
    check("manual_program","Vordefiniertes Ladeprogramm ohne Bedingungen",rule.manual_program)+
    '<small data-manual-hint '+(hidden?"":"hidden")+'>Dieses Ladeprogramm wird ausschließlich manuell gestartet.</small>'+
    '<div data-conditional '+hidden+'><label><input type="checkbox" name="automatic" '+(rule.automatic?'checked':'')+'> Automatisch starten, sobald alle Bedingungen erfüllt sind</label><h4>Bedingungen</h4><p class="hint">Nur aktivierte Bedingungen gelten (gemeinsam erfüllt). Ohne Bedingungen: direkte Freigabe. Entwürfe bleiben speicherbar.</p>'+
    block("Stromtarife","tariff_enabled",tariff.enabled,select("tariff_scope","Tarifwahl",tariff.zone_ids===null?"all":"selected",[["selected","Nur ausgewählte Tarifzonen"],["all","Alle Tarifzonen · nur Preisobergrenze"]])+zoneList+input("price","Maximaler Strompreis (€/kWh, optional bei Tarifwahl)",tariff.max_price,"number","min=0 max=100 step=.001"),"Tarifzonen aus der Preisverwaltung auswählen; Preisobergrenze optional ergänzen.")+
    '</div>'+editorSection("Zeit und Ladeziel",'<div class="editor-pair">'+input("start_time","Beginn (optional)",rule.start_time,"time")+input("end_time","Ende (optional)",rule.end_time,"time")+'</div>'+input("soc","Ladeziel Fahrzeug (%)",rule.conditions.soc,"number","min=1 max=100 step=1"))+
    '<div data-conditional '+hidden+'>'+
    block("PV-Überschuss","pv_enabled",pv.enabled,'<div class="form-grid">'+input("pv","Start ab Überschuss (W)",pv.start_w,"number","min=0 max=100000")+input("pv_start_min","Für mindestens (min)",pv.start_min,"number","min=0 max=180")+input("pv_stop","Stopp unter Überschuss (W)",pv.stop_w,"number","min=0 max=100000")+input("pv_stop_min","Für mindestens (min)",pv.stop_min,"number","min=0 max=180")+input("pv_grid","Max. zusätzlicher Netzbezug fürs Auto (kW)",pv.grid_kw,"number","min=0 max=100 step=.1")+select("pv_protection","Hausspeicher",pv.protection,[["inherit","Globalen Speicherschutz übernehmen"],["exclude","Speicher vollständig ausschließen"]])+'</div><label><input type="checkbox" name="pv_dynamic" '+(pv.dynamic_phase?'checked':'')+'> Phasen nach PV-Budget wechseln (1 ↔ 3)</label><p>Mit Phasenmodus Automatik wählt der Energy Manager die Phasen. Ohne Haken entscheidet die Wallbox.</p>',"Haushalt hat Vorrang. Unterschiedliche Start- und Stoppschwellen vermeiden häufige Wechsel.")+
    block("Folgeregel bei zu niedrigem Ladestand","follow_enabled",follow.enabled,'<div class="form-grid">'+input("follow_time","Prüfzeit",follow.time,"time")+input("follow_soc","Mindestladestand (%)",follow.minimum_soc,"number","min=1 max=100")+select("follow_rule","Andere Laderegel",follow.rule_id||"",followOptions)+'</div>',"Zuerst die Folgeregel am selben Ladepunkt prüfen, freigeben und beenden. Beim Wechsel gelten ihre eigenen Bedingungen.")+
    '</div>'+editorSection("Aktionen",'<div class="rule-setpoints" data-setpoints>'+setpointMarkup(rule,caps)+'</div>')+
    editorSection("Home-Assistant-Bedienung",select("ha_control","Bedienung",rule.ha_control||"",[["","Keine Entität"],["button","Button · Regel starten"],["switch","Schalter · Regel ein/aus"],["both","Button und Schalter"]])+
    '<small data-button-hint '+(["button","both"].includes(rule.ha_control)?"":"hidden")+'>'+icon("mdi:check-circle-outline")+' Manueller Start per HA-Button nach Freigabe möglich</small>')+
    '<div class="rule-actions"><button type="submit" class="primary">Inaktiv speichern</button><button type="button" class="secondary" data-rule-preview>Vorschau</button><button type="button" class="secondary" data-rule-cancel>Schließen</button></div></form>';
}
const fmt=(x,unit)=>x==null?"—":Number(x).toLocaleString("de-AT",{maximumFractionDigits:2})+" "+unit;
export function simulationMarkup(s,zone){
  if(!s)return "";
  const e=s.estimate;
  return '<section class="rule-module"><h4>Simulation · keine Hardwarebefehle</h4>'+(e?'<div class="form-grid"><div><strong>'+escape(e.finish?dateTime(e.finish,zone):"Ziel nicht im Vorschaufenster erreichbar")+'</strong><small>Voraussichtlich fertig</small></div><div><strong>'+escape(fmt(e.energy_kwh,"kWh"))+'</strong><small>AC-Energie · '+escape(e.duration_min)+' min Ladezeit</small></div></div><p class="hint">'+escape(e.soc+" → "+e.target+" % · "+e.capacity_kwh+" kWh · "+e.efficiency+" % Wirkungsgrad")+'</p>':"")+'<ol class="simulation-steps">'+s.trace.map(t=>'<li class="simulation-'+escape(t.status)+'"><strong>'+escape(t.label)+'</strong><span>'+escape(t.detail||"")+'</span>'+(t.entity_id?'<small>'+escape(t.entity_id)+'</small>':"")+(t.solution?'<small>'+escape(t.solution)+'</small>':"")+'</li>').join("")+'</ol><details><summary>Beteiligte HA-Entitäten</summary>'+Object.entries(s.readings).map(([k,v])=>'<p class="hint">'+escape(k+": "+v.entity_id+" · "+(v.value??"unbekannt")+" · "+v.quality)+'</p>').join("")+'</details></section>';
}
export function previewMarkup(p) {
  const f=p.forecast;
  const windows=p.windows.filter(w=>w.status!=="outside");
  const checks=p.checks.map(c=>'<div class="rule-check"><span class="rule-status '+(c.status==="ready"?"ready":"blocked")+'">'+(c.status==="ready"?"OK":"Prüfen")+'</span><span>'+escape(c.label)+'<small>'+escape(c.detail)+'</small>'+(c.status!=="ready"&&c.solution?'<small class="rule-solution"><strong>Lösung:</strong> '+escape(c.solution)+'</small>':'')+(c.status!=="ready"&&c.page?'<button type="button" class="secondary small" data-page="settings" data-target-settings="'+escape(c.page)+'">Zur Einrichtung</button>':'')+'</span></div>').join("");
  const temporal=p.uses_price||p.uses_time;
  const reactive=p.uses_pv||p.uses_soc;
  const lead=!temporal&&!reactive?"Sofortladen · ohne Tarif-, Zeit- oder PV-Bedingung":reactive?"Bedingungen werden anhand aktueller Messwerte bewertet.":"Zeitliche Vorschau der konfigurierten Bedingungen.";
  const diagram=temporal?(p.uses_price?timelineMarkup({start:f.start,end:f.end,timeZone:f.time_zone,series:adaptTariffs(f.lanes).slice(0,1),decisions:p.simulation?.windows||p.windows,unit:"€/kWh",format:formatPrice})+ '<p class="hint">Grün: im Modell freigegeben · Rot: keine Freigabe · Gelb: bedingt</p>':
      '<div class="rule-timebar"><div class="rule-time-track">'+p.windows.map(w=>'<span class="decision-'+escape(w.status)+'" style="left:'+((Date.parse(w.start)-Date.parse(f.start))/(Date.parse(f.end)-Date.parse(f.start))*100)+'%;width:'+((Date.parse(w.end)-Date.parse(w.start))/(Date.parse(f.end)-Date.parse(f.start))*100)+'%" title="'+escape(w.reason)+'"></span>').join("")+'</div><div class="rule-time-labels"><span>Jetzt</span><span>+24 h</span><span>+48 h</span></div></div>'):"";
  const metric=(label,value)=>'<div class="rule-check"><span>'+escape(label)+'</span><strong>'+escape(value)+'</strong></div>';
  return '<div class="rule-preview"><h4>Vorschau'+(temporal?" · 48 Stunden":"")+'</h4><p><strong>'+escape(p.rule_name)+'</strong> · '+escape(p.point_name||"Kein Ladepunkt")+'</p><p class="hint">Geplante Aktion: Freigabe · '+escape(fmt(p.action.current_a,"A"))+' · '+escape(({automatic:"Wallbox-Automatik",single_phase:"Einphasig",three_phase:"Dreiphasig"})[p.action.phase]||"Phasenmodus unverändert")+'</p><p class="hint">'+escape(lead)+'</p>'+
    diagram+'<div class="form-grid">'+metric("Bedingungen jetzt",p.live.reason)+(p.live.effect?metric("Auswirkung jetzt",p.live.effect):"")+(p.uses_pv?metric("PV-Budget jetzt",fmt(p.live.pv_w,"W"))+metric("Möglicher Nenn-Ladestrom (PV + Netz)",(p.live.pv_options||[]).map(o=>fmt(o.current_a,"A")+" · "+o.phases+"P").join(" / ")||"Kein zulässiger Sollwert"):"")+(p.follow_up?metric("Folgeregel",p.follow_up.detail):"")+metric("Nennleistung (230 V je Phase)",fmt(p.power_kw,"kW"))+
    (temporal?metric("Rechnerische Energie (bekannte Zeitfenster)",fmt(p.energy_upper_kwh,"kWh")):"")+(p.uses_price?metric("Rechnerische Bezugskosten (100 % Netz)",fmt(p.grid_cost_upper_eur,"€")):"")+'</div>'+
    (temporal?'<details class="plain-details"><summary>Zeitfenster ('+windows.length+')</summary><div class="forecast-entries">'+windows.map(w=>'<article><small>'+escape(dateTime(w.start,f.time_zone)+" – "+dateTime(w.end,f.time_zone))+'</small><strong>'+escape(w.status==="eligible"?"Freigabe vorgesehen":"Nur wenn Bedingungen erfüllt")+'</strong><span>'+escape(w.reason)+'</span></article>').join("")+'</div></details>':"")+
    simulationMarkup(p.simulation,f.time_zone)+'<h4>Konfigurationsprüfung · '+(p.ready?"Grundlagen vorhanden":"Noch nicht bereit")+'</h4><div class="rule-checks">'+checks+'</div><p class="hint">'+escape(p.activation_reason)+'</p></div>';
}
import {metricGrid} from "./charts.mjs?v=0.9.8b14";
export function nextCharge(p){
 const session=p.session||{};
 const list=p.rules.filter(r=>r.enabled&&(r.id!=null&&session.owner===r.id||r.ready&&r.automatic&&r.approved)).map(r=>[r,(r.simulation?.windows||r.windows).find(w=>w.status==="eligible"||w.status==="conditional")]).filter(x=>x[1]).sort((a,b)=>Number(!!session.owner&&b[0].id===session.owner)-Number(!!session.owner&&a[0].id===session.owner)||Date.parse(a[1].start)-Date.parse(b[1].start)||a[0].priority-b[0].priority);
 if(!list.length)return section("Nächster Ladevorgang","Keine freigegebene Automatik mit passendem Zeitfenster in den nächsten 48 Stunden.");
 const [r,w]=list[0],x=r.simulation?.estimate;
 const owned=!!session.owner&&session.owner===r.id;
 const waiting=Date.parse(w.start)>Date.parse(p.start);
 const end=w.end;
 const rows=[["clock-start","Start",dateTime(w.start,p.time_zone)],["clock-end","Fensterende",dateTime(end,p.time_zone)],["current-ac","Ladestrom",r.uses_pv?"Variabel":fmt(r.action.current_a,"A")],["power-plug","Phasen",({single_phase:"1",three_phase:"3"})[r.action.phase]||"Auto"],["flash","Sollleistung",r.uses_pv?"PV-abhängig":fmt(r.power_kw,"kW")],["battery-charging","Energiebedarf",fmt(x?.energy_kwh,"kWh")],["timer","Ladedauer",fmt(x?.duration_min,"min")],["cash","Starttarif",(w.tariff||"–")+" · "+fmt(w.price,"€/kWh")]];
 if(x?.finish)rows.push(["clock-end","Prognose Ladeende",dateTime(x.finish,p.time_zone)]);
 if(x)rows.push(["battery","Batterie",x.soc+" → "+x.target+" %"]);
 if(x?.finish&&w.price!=null&&Date.parse(x.finish)<=Date.parse(w.end))rows.push(["currency-eur","Netzkosten ca.",fmt(x.energy_kwh*w.price,"€")]);
 return section("Nächster Ladevorgang · Vorschau",'<strong><ha-icon icon="mdi:car-electric"></ha-icon> '+escape([r.car,r.point,r.name,"Priorität "+r.priority].join(" · "))+'</strong><p>'+escape(owned&&session.running?(session.confirmed?"Lädt":"Startet"):waiting?"Wartet auf Beginn des Ladezeitfensters":r.live?.reason||w.reason)+'</p>'+metricGrid(rows)+timelineMarkup({start:p.start,end:p.end,timeZone:p.time_zone,series:p.forecast?adaptTariffs(p.forecast.lanes).slice(0,1):[],tracks:[{label:"Laden",segments:(r.simulation?.windows||r.windows).map(v=>({...v,label:v.reason}))}],unit:"€/kWh"}));
}
export function planMarkup(p){
  const tracks=p.rules.filter(r=>r.automatic&&r.approved||p.session?.owner===r.id).map(r=>({label:r.priority+" · "+r.name,segments:(r.simulation?.windows||r.windows).map(w=>({...w,label:w.reason}))}));
  const diagram=timelineMarkup({start:p.start,end:p.end,timeZone:p.time_zone,series:p.forecast?adaptTariffs(p.forecast.lanes).slice(0,1):[],tracks,unit:"€/kWh",format:formatPrice});
  return section("Gemeinsame Ladeplanung · 48 Stunden",'<p class="hint">Freie Zeitfenster aller Regeln, nach Priorität sortiert. Grün: geplante Freigabe. Rot: keine Freigabe. Gelb: bedingt. Keine echte Ladefreigabe.</p>'+diagram+'<div class="rule-plan-stats">'+p.rules.map(r=>'<article class="rule-card"><div><strong>'+escape(r.priority+" · "+r.name)+'</strong><small>'+escape(r.point||"Kein Ladepunkt")+' · '+(r.ready?"Konfiguration OK":"Konfiguration prüfen")+'</small><small>'+escape(r.live.reason)+'</small>'+(r.simulation?.estimate?.finish?'<small>Fertig (geschätzt): '+escape(dateTime(r.simulation.estimate.finish,p.time_zone))+'</small>':'')+'</div><div><strong>'+escape(fmt(r.hours.eligible,"h"))+'</strong><small>Zeitlich möglich</small></div><div><strong>'+escape(fmt(r.hours.conditional,"h"))+'</strong><small>Bedingt</small></div><div><strong>'+escape(fmt(r.grid_cost_upper_eur,"€"))+'</strong><small>Rechnerische Netzbezugskosten</small></div><div><strong>'+escape(fmt(r.price_stats?.average,"€/kWh"))+'</strong><small>Ø bekannter Preis · '+escape(fmt(r.price_stats?.min,"")+ " – "+fmt(r.price_stats?.max,"€/kWh"))+'</small></div></article>').join("")+'</div>');
}
export function mountRules(root, api, points, priceConfig={}) {
  let records=null, draft=null, busy=false, request=0, planData=null;
  const display=(message="")=>{
    root.innerHTML=section("Laderegeln",'<div role="status" class="hint" data-rule-status>'+escape(message)+'</div>'+
      (records?[...records.rules].sort((a,b)=>a.priority-b.priority).map(r=>'<article class="rule-card"><div><strong>'+escape(r.name||"Unbenannte Regel")+'</strong><small>'+escape(points.find(p=>p.id===r.charge_point_id)?.name||"Kein verfügbarer Ladepunkt")+' · Priorität '+escape(r.priority)+'</small></div><span class="rule-status" data-auto="'+!!r.automatic+'" data-approval="'+escape(r.id)+'">'+(r.enabled?"Aktiv":"Inaktiv")+'</span><div class="rule-actions"><button class="secondary small" data-rule-edit="'+escape(r.id)+'">Bearbeiten / Vorschau</button><button class="secondary small" data-rule-arm="'+escape(r.id)+'">'+(r.enabled?"Deaktivieren":"Aktivieren")+'</button>'+'<button class="secondary small" data-test-rule="'+escape(r.id)+'">Hardware prüfen</button>'+'<button class="danger small" data-rule-delete="'+escape(r.id)+'">Entfernen</button></div></article>').join("")||'<p class="empty">Noch keine Laderegeln.</p>':'<p class="hint">Regeln noch nicht geladen.</p>')+
      (records?priorityList(records.rules)+(records.priority_notice?'<p class="hint">'+escape(records.priority_notice)+'</p>':""):"")+(draft?ruleEditor(draft,points,records.rules,priceConfig,records.capabilities||{}):"")+'<div data-rule-result></div><div data-rule-plan>'+(planData?planMarkup(planData):'')+'</div>',"Neue Regeln sind immer inaktiv. Hardwaretest und Erstfreigabe erfolgen separat.",
      records?'<div class="rule-actions"><button class="secondary" data-rule-new>Regel hinzufügen</button><button class="secondary" data-rule-plan-refresh>Ladeplanung aktualisieren</button></div>':'<button class="secondary" data-rule-retry>Neu laden</button>');
    wireTimelines(root);
  };
  const msg=text=>{const el=root.querySelector("[data-rule-status]");if(el)el.textContent=text;};
  const json=async(path,payload)=>(await api(path,payload===undefined?{}:{method:"POST",body:JSON.stringify(payload)})).json();
  monitor(root.parentNode.querySelector("#session"),json);
  const plan=async()=>{
    const target=root.querySelector("[data-rule-plan]");
    if(!target||!records?.rules.length)return;
    target.textContent="Ladeplanung wird berechnet …";
    try{const p=await json(route,{action:"plan"});if(!root.contains(target))return;
      planData=p;const next=root.parentElement?.querySelector("[data-next-charge]");if(next){next.innerHTML=nextCharge(p);wireTimelines(next);}target.innerHTML=planMarkup(p);wireTimelines(target);
    }catch(e){if(root.contains(target))target.textContent=e.message;}
  };
  const load=async()=>{if(busy)return;busy=true;try{records=await json(route);planData=null;display();}catch(e){display(e.message);}finally{busy=false;}await plan();};
  const preview=async(rule)=>{
    const seq=++request;
    const target=root.querySelector("[data-rule-result]");
    if(!target)return;
    target.textContent="Vorschau wird berechnet …";
    try{const p=await json("/api/ha_energy_manager/charging_preview",rule);if(seq!==request||!root.contains(target))return;
      target.innerHTML=previewMarkup(p);wireTimelines(target);
    }catch(e){if(seq===request)target.textContent=e.message;}
  };
  root.addEventListener("change",e=>{
    if(e.target.name==="manual_program"){
      root.querySelectorAll("[data-conditional]").forEach(x=>x.hidden=e.target.checked);
      root.querySelector("[data-manual-hint]").hidden=!e.target.checked;
    }
    if(e.target.name==="ha_control")root.querySelector("[data-button-hint]").hidden=!["button","both"].includes(e.target.value);
    if(e.target.matches('[name="charge_point_id"],[name="phase"]')){
      const form=e.target.closest(".rule-editor");
      if(form)form.querySelector("[data-setpoints]").innerHTML=setpointMarkup(readRule(form,draft),records?.capabilities||{});
    }
  });
  root.addEventListener("change",e=>{const el=e.target;if(el.matches("[name=tariff_scope]")){root.querySelector("[data-rule-zones]").hidden=el.value==="all";}else if(el.matches("input[type=checkbox]")){const module=root.querySelector('[data-rule-module="'+el.name+'"]');if(module)module.hidden=!el.checked;}});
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
      draft=null;planData=null;display("Regel dauerhaft inaktiv gespeichert.");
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
    if(saved)await preview(saved);await plan();
  });
  root.addEventListener("click",async e=>{
    const b=e.target.closest("button");if(!b||busy)return;
    const d=b.dataset;
    if("rulePlanRefresh" in d){if(draft){msg("Bitte zuerst speichern oder schließen.");return;}await load();return;}
    if("ruleRetry" in d){await load();return;}
    if("ruleNew" in d){if(draft&&!confirm("Ungespeicherte Regel verwerfen?"))return;if(records.rules.length>=100){msg("Maximal 100 Regeln. Bitte zuerst eine Regel entfernen.");return;}draft=newRule();request++;display();return;}
    if("ruleCancel" in d){if(!confirm("Editor schließen und ungespeicherte Änderungen verwerfen?"))return;draft=null;request++;display();return;}
    if("rulePreview" in d){try{const form=root.querySelector(".rule-editor");await preview(readRule(form,draft));}catch(err){msg(err.message);}return;}
    if("ruleEdit" in d){if(draft&&!confirm("Ungespeicherte Regel verwerfen?"))return;draft=structuredClone(records.rules.find(r=>r.id===d.ruleEdit));display();await preview(draft);return;}
    if("testRule" in d){
      if(draft){msg("Bitte zuerst speichern oder schließen.");return;}
      await wizard(root,json,records.rules.find(r=>r.id===d.testRule),load);return;
    }
    if("ruleArm" in d){
      if(draft){msg("Bitte zuerst den geöffneten Editor speichern oder schließen.");return;}
      const rule=records.rules.find(r=>r.id===d.ruleArm);
      if(!rule.enabled){await preview(rule);if(!confirm(rule.automatic?"Aktivieren? Bei gültiger Hardwarefreigabe und erfüllten Bedingungen kann die Ladung sofort starten.":"Regel für manuellen Start aktivieren?")){msg("Aktivierung abgebrochen.");return;}}
      busy=true;try{records=await json(route,{revision:records.revision,action:"set_preview_enabled",rule:{id:rule.id,enabled:!rule.enabled},confirm:true});planData=null;display(rule.enabled?"Regel deaktiviert.":"Regel aktiviert.");await plan();}
      catch(err){msg(err.message);}finally{busy=false;}return;
    }
    if("ruleDelete" in d&&draft){msg("Bitte zuerst den geöffneten Editor speichern oder schließen.");return;}
    if("ruleDelete" in d&&confirm("Diese Laderegel dauerhaft entfernen?")){
      busy=true;try{records=await json(route,{revision:records.revision,action:"delete",rule:{id:d.ruleDelete}});if(draft?.id===d.ruleDelete)draft=null;planData=null;display("Regel entfernt.");await plan();}catch(err){msg(err.message);}finally{busy=false;}
    }
  });
  display();load();
}
