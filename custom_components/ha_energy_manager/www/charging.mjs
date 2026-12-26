/** Read-only EV settings and status. Device operations are deliberately absent. */
import {escape, section, metric, icon} from "./ui.mjs?v=0.9.8b14";

import {deviceButton} from "./device-picker.mjs?v=0.9.8b14";

const modeNames = {automatic:"Automatisch (Wallbox)",single_phase:"Einphasig erzwingen",three_phase:"Dreiphasig erzwingen",
  yes:"Ja / aktiv",no:"Nein / inaktiv",neutral:"Neutral / Wallbox-Logik",disconnected:"Nicht verbunden",connected:"Verbunden",waiting:"Wartet",charging:"Lädt",paused:"Pausiert",completed:"Abgeschlossen",error:"Fehler",unavailable:"Nicht verfügbar"};
const qualityNames = {valid:"Verfügbar",unknown:"Unbekannt (HA)",unavailable:"Nicht verfügbar",invalid:"Ungültiger Wert",unit:"Falsche Einheit",unmapped:"Nicht zugeordnet",empty:"Nicht konfiguriert"};
const bindingHelp = {
  soc:"Aktueller Batterie-Ladezustand des Fahrzeugs. Erwartet: 0–100 %.",
  available_energy:"Aktuell gespeicherte Energie (kWh). Nicht mit der Batteriekapazität verwechseln.",
  admissible_power:"Vom Fahrzeug zugelassene Ladeleistung (kW), nicht tatsächlich gemessene Leistung.",
  range:"Geschätzte verbleibende Reichweite. Erwartet: km.",
  power:"Momentane Ladeleistung am Fahrzeug bzw. Ladepunkt. Erwartet: W, nicht kW.",
  status:"Betriebszustand wie verbunden, lädt, pausiert oder Fehler. Originalwerte eindeutig zuordnen.",
  connected:"Erkennt, ob das Fahrzeug physisch angeschlossen ist. Erwartet: Ein/Aus.",
  limit:"Vom Fahrzeug gemeldetes Ladeziel. Erwartet: 0–100 %.",
  remaining:"Vom Fahrzeug geschätzte Restladezeit. Erwartet: Minuten.",
  location:"Fahrzeugposition aus einem device_tracker; nur Zusatzinformation.",
  odometer:"Kilometerstand des Fahrzeugs. Erwartet: km.",
  temperature:"Gemessene Batterietemperatur. Erwartet: °C.",
  consumption:"Durchschnittlicher Verbrauch. Erwartet: kWh/100 km.",
  set_limit:"Steueraktion für das Fahrzeug-Ladelimit. Erwartet: number-Entität in %; keine Messquelle.",
  energy_total:"Kumulativer Energiezähler des Ladepunkts. Erwartet: kWh oder Wh (intern kWh); steigt über mehrere Ladevorgänge.",
  energy_session:"Energie der aktuellen Sitzung. Erwartet: kWh oder Wh (intern kWh); wird pro Ladevorgang zurückgesetzt.",
  charging:"Meldet, ob gerade aktiv geladen wird. Erwartet: Ein/Aus.",
  allowed:"Meldet, ob die Wallbox Laden freigegeben hat. Erwartet: Ein/Aus.",
  available:"Meldet die technische Verfügbarkeit der Wallbox. Erwartet: Ein/Aus.",
  error:"Fehler- oder Störungsmeldung der Wallbox. Ja = Störung, Nein = kein Fehler. Herstellerwerte eindeutig zuordnen.",
  current_limit:"Aktuell eingestellter Ladestrom. Erwartet: A.",
  allowed_current:"Vom Gerät erlaubter Ladestrom. Erwartet: A.",
  current_l1:"Gemessener Strom auf Phase L1. Erwartet: A.",
  current_l2:"Gemessener Strom auf Phase L2. Erwartet: A.",
  current_l3:"Gemessener Strom auf Phase L3. Erwartet: A.",
  voltage_l1:"Gemessene Spannung auf Phase L1. Erwartet: V.",
  voltage_l2:"Gemessene Spannung auf Phase L2. Erwartet: V.",
  voltage_l3:"Gemessene Spannung auf Phase L3. Erwartet: V.",
  phase_mode:"Von der Wallbox gemeldeter Phasenmodus. Originalwerte explizit zuordnen.",
  rfid:"RFID- oder Fahrzeugkennung der Wallbox. Originalwert; nur Zusatzinformation.",
  enable:"Steueraktion: Freigeben/Sperren (switch oder select). go-e Force state: On/Off, Neutral = eigene Wallbox-Logik.",
  set_current:"Steueraktion: maximalen Ladestrom vorgeben. Erwartet: number in A oder select mit eindeutig angegebenen Ampere-Optionen.",
  set_phase:"Steueraktion: Automatik, 1 oder 3 Phasen wählen. Nur für unterstützte Wallboxen.",
  set_power:"Steueraktion: Ladeleistung begrenzen. Erwartet: number-Entität in W; nicht gleichzeitig mit einer konkurrierenden Stromvorgabe.",
  reset:"Wartungsaktion zum Zurücksetzen der Wallbox. Niemals Bestandteil einer automatischen Laderegel."
};
export const optionsOf = (state,id) => ["switch","binary_sensor"].includes(id?.split(".")[0]) ? ["on","off"] : Array.isArray(state?.attributes?.options) ? state.attributes.options : [];
export const defaultProtection = () => ({mode:"buffer",buffer_power_w:500,buffer_duration_s:120,buffer_energy_kwh:0.02,minimum_soc:20});
export const emptyEV = () => ({vehicles:[],charge_points:[],storage_protection:defaultProtection()});
export function createDevice(kind, schema) {
  return {id: (kind==="vehicles"?"ev-":"cp-")+Array.from(crypto.getRandomValues(new Uint32Array(4)),x=>x.toString(16).padStart(8,"0")).join(""), name:kind==="vehicles"?"Neues E-Auto":"Neuer Ladepunkt", enabled:true,
    manufacturer:"",model:"",ha_device_id:"",ha_device_ids:[],max_power_kw:"", min_current_a:"",max_current_a:"",phases:"",
    ...(kind==="vehicles"?{capacity_kwh:"",standard_target:80,year:"",efficiency:"",image:""}:{location:"",auto_phase:false,current_step_a:"",installation_max_current_a:"",installation_max_power_kw:"",default_vehicle_id:"",selected_vehicle_id:""}),
    bindings:Object.fromEntries(Object.keys(schema[kind]||{}).map(k=>[k,{entity_id:"",mapping:{}}]))};
}
export function normalizeEV(value, schema={}) {
  const clean=emptyEV();
  for(const kind of ["vehicles","charge_points"]) clean[kind]=(Array.isArray(value?.[kind])?value[kind]:[]).map(d=>({
    ...d,ha_device_ids:d.ha_device_ids??(d.ha_device_id?[d.ha_device_id]:[]),bindings:{...Object.fromEntries(Object.keys(schema[kind]||{}).map(k=>[k,{entity_id:"",mapping:{}}])),...d.bindings}
  }));
  clean.storage_protection={...defaultProtection(),...value?.storage_protection};
  return clean;
}
export function ampOptions(state){
  const values=optionsOf(state,"select.current");
  const parsed=values.map(v=>{
    const m=String(v).match(/^([0-9]+(?:\.[0-9]+)?)\s*A$/i);
    return m?Number(m[1]):state.attributes?.unit_of_measurement==="A"&&String(v).trim()?Number(v):NaN;
  });
  return parsed.length&&parsed.every(v=>Number.isFinite(v)&&v>0)&&new Set(parsed).size===parsed.length?new Map(values.map((v,i)=>[v,parsed[i]])):new Map();
}
function unitMatches(id,state,spec){
  return spec.unit==null||(spec.amp_select&&id.startsWith("select.")?ampOptions(state).size>0:(spec.accepted_units||[spec.unit]).includes(state.attributes?.unit_of_measurement));
}
export function matchingEntities(states,spec,excluded=[]) {
  const banned=new Set(excluded);
  return Object.entries(states||{}).filter(([id,state])=>!banned.has(id)&&spec.domains.includes(id.split(".")[0])&&
    unitMatches(id,state,spec)).map(([id])=>id);
}
export function readEV(states,binding,spec,now=Date.now()) {
  if(!spec)return {value:null,quality:"empty",id:binding?.entity_id};
  const id=binding?.entity_id,state=states?.[id];
  const base={value:null,quality:id?"unavailable":"empty",id,unit:spec.unit};
  if(!state)return base;
  if(id.startsWith("button.")&&state.state==="unknown")return {...base,quality:"valid",value:"Bereit"};
  if(["unknown","unavailable"].includes(state.state))return {...base,quality:state.state,raw:state.state};
  let value=state.state;
  if(spec.unit!=null){
    if(!unitMatches(id,state,spec))return {...base,quality:"unit"};
    value=spec.amp_select&&id.startsWith("select.")?ampOptions(state).get(value):Number(value);
    if(spec.accepted_units&&state.attributes?.unit_of_measurement==="Wh")value/=1000;
    if(!String(state.state).trim()||!Number.isFinite(value)||(spec.minimum!=null&&value<spec.minimum)||(spec.maximum!=null&&value>spec.maximum))return {...base,quality:"invalid"};
  }else if(spec.modes?.length){
    let mapping=binding.mapping||{};
    if(!Object.keys(mapping).length&&spec.modes.includes("yes")&&["binary_sensor","switch"].includes(id.split(".")[0]))mapping={yes:"on",no:"off"};
    value=Object.keys(mapping).find(key=>(Array.isArray(mapping[key])?mapping[key].includes(state.state):mapping[key]===state.state)||(id.startsWith("number.")&&String(mapping[key]).trim()&&String(state.state).trim()&&Number(mapping[key])===Number(state.state)));
    if(value===undefined&&spec.fault_enum&&mapping.no )value="yes";
    if(value===undefined)return {...base,quality:"unmapped",raw:state.state};
  }
  const time=Date.parse(state.last_reported||state.last_updated||"");
  return {...base,value,raw:state.state,stamp:Number.isFinite(time)?time:null,quality:"valid"};
}
export function readingText(reading) {
  const v=reading.value;
  return v===null ? (reading.raw==null||reading.raw===reading.quality?qualityNames[reading.quality]:reading.raw+" · "+qualityNames[reading.quality]) :
    (typeof v==="number"?v.toLocaleString("de-AT",{maximumFractionDigits:2}):modeNames[v]||v)+(reading.unit?" "+reading.unit:"");
}
const input=(label,path,value,type="text",extra="")=>'<label class="field"><span>'+escape(label)+'</span><input data-field="'+escape(path)+'" type="'+type+'" value="'+escape(value??"")+'" '+extra+'></label>';
const select=(label,path,value,options,extra="")=>'<label class="field"><span>'+escape(label)+'</span><select data-field="'+escape(path)+'" '+extra+'>'+options.map(([v,n])=>'<option value="'+escape(v)+'" '+(String(value??"")===String(v)?"selected":"")+'>'+escape(n)+'</option>').join("")+'</select></label>';
const check=(label,path,value)=>'<label class="field"><span>'+escape(label)+'</span><input type="checkbox" data-field="'+escape(path)+'" '+(value?"checked":"")+'></label>';
const num=(label,path,value,lo,hi,step="any")=>input(label,path,value,"number",'min="'+lo+'" max="'+hi+'" step="'+step+'"');
const details=(label,content,open=false)=>'<details class="tariff-card" '+(open?"open":"")+'><summary class="tariff-summary"><strong>'+escape(label)+'</strong></summary><div class="form-grid">'+content+'</div></details>';

function bindingEditor(path,spec,binding,states,device) {
  const id=binding?.entity_id||"", state=states?.[id], opts=optionsOf(state,id);
  const reading=readEV(states,binding,spec);
  const modes=(spec.modes||[]).filter(mode=>mode!=="neutral"||!id.startsWith("switch."));
  const rawRows=Array.from(new Set([...opts,...Object.values(binding?.mapping||{}).flat(),...(!opts.length&&state&&!["unknown","unavailable"].includes(state.state)?[state.state]:[])]));
  const rawMapping=id&&spec.multi_mapping?'<details class="mapping-card"><summary>'+rawRows.length+' HA-Originalwerte · Zuordnung prüfen</summary><div class="mapping-fields">'+rawRows.map(raw=>{
    const assigned=Object.keys(binding?.mapping||{}).find(mode=>[binding.mapping[mode]].flat().includes(raw))||"";
    return '<label class="field"><span>'+escape(raw)+'</span><select data-raw-mapping="'+escape(path)+'" data-raw-value="'+escape(raw)+'">'+[["","Nicht zugeordnet"],...modes.map(m=>[m,modeNames[m]||m])].map(([m,label])=>'<option value="'+escape(m)+'" '+(m===assigned?"selected":"")+'>'+escape(label)+'</option>').join("")+'</select></label>';
  }).join("")+(opts.length?"":'<small>Nur bekannte Originalwerte werden angezeigt. Weitere Werte erscheinen, sobald HA sie meldet.</small>')+'</div></details>':"";
  const mapping=spec.multi_mapping?rawMapping:id&&modes.length?'<details class="mapping-card"><summary>'+Object.values(binding?.mapping||{}).filter(Boolean).length+' / '+modes.length+' Zustände zugeordnet · Bearbeiten</summary><div class="mapping-fields">'+modes.map(mode=>{
    const v=binding?.mapping?.[mode]||"";
    const field=path+".mapping."+mode;
    // Keep unavailable former selections visible; explicit mapping is never guessed.
    if(opts.length) return select(modeNames[mode]||mode,field,v,[["","Nicht zugeordnet"],...opts.map(x=>[x,x]),...(v&&!opts.includes(v)?[[v,v+" (nicht verfügbar)"]]:[])]);
    return input(modeNames[mode]||mode+" (Originalwert)",field,v,"text",'maxlength="128"');
  }).join("")+'</div></details>':"";
  const role=path.split(".").at(-1);
  const category=spec.control?("Steueraktion"+(spec.required_for?" · "+spec.required_for:" · optional")):spec.required_for?"Messwert · "+spec.required_for:"Zusatzinformation · optional";
  const limitHint=role==="set_current"&&id.startsWith("number.")&&state?.attributes?.min!=null&&state?.attributes?.max!=null?' <small>HA-Grenzen: '+escape(state.attributes.min)+'–'+escape(state.attributes.max)+' A · Schritt '+escape(state.attributes.step??"unbekannt")+' A</small>':"";
  const help=bindingHelp[role]||(spec.control?"Steuerungsentität; wird erst von einer später ausdrücklich aktivierten Regel verwendet.":spec.required?"Für die Grundfunktion erforderlich.":"Optionaler Messwert zur Überwachung.");
  return '<div class="sensor-setting"><div class="field"><span>'+escape(spec.label)+(spec.unit?" ("+escape((spec.accepted_units||[spec.unit]).join(" / "))+")":"")+'</span>'+
    '<small><strong>'+escape(category)+':</strong> '+escape(help)+'</small>'+limitHint+'<ha-entity-picker show-entity-id data-ev-binding="'+escape(path)+'" value="'+escape(id)+'" aria-label="'+escape(spec.label)+'"></ha-entity-picker></div>'+
    '<div class="sensor-live" data-ev-reading="'+escape(path)+'"><span class="live-entity">'+escape(id||"Keine Entität")+'</span><strong>'+escape(readingText(reading))+'</strong></div>'+mapping+'</div>';
}
export function evSettingsMarkup(ev,schema,states) {
  const protection=ev.storage_protection||defaultProtection();
  const policy=select("Hausspeicher für E-Auto", "ev.storage_protection.mode", protection.mode, [["exclude","Nicht für das Auto verwenden"],["buffer","Nur kurzzeitige Schwankungen puffern"],["use","Speicher verfügbar"]], "data-ev-refresh")+
    (protection.mode==="buffer"?num("Maximale Pufferleistung (W)","ev.storage_protection.buffer_power_w",protection.buffer_power_w,0,1000,1)+num("Maximale Pufferdauer (Sekunden)","ev.storage_protection.buffer_duration_s",protection.buffer_duration_s,0,300,1)+num("Maximale Pufferenergie je rollender Stunde (kWh)","ev.storage_protection.buffer_energy_kwh",protection.buffer_energy_kwh,0,.1,.001)+num("Mindest-Ladezustand des Speichers (%)","ev.storage_protection.minimum_soc",protection.minimum_soc,0,100,1):"");
  return section("Hausspeicherschutz",'<div class="form-grid">'+policy+'</div>', "Gemeinsame Einstellung für alle Ladepunkte. Haushalt hat PV-Vorrang. Noch keine aktive Steuerung.")+["vehicles","charge_points"].map(kind=>{
    const isVehicle=kind==="vehicles";
    const items=ev[kind]||[];
    return section(isVehicle?"Fahrzeuge":"Ladepunkte", items.map((d,i)=>{
      const p="ev."+kind+"."+i+".", fields=schema[kind]||{};
      const general=input("Name",p+"name",d.name,"text",'maxlength="64"')+input("Hersteller",p+"manufacturer",d.manufacturer)+input("Modell",p+"model",d.model)+check("Aktiv",p+"enabled",d.enabled)+
        (isVehicle?num("Baujahr",p+"year",d.year,1900,2200,1)+input("Optionales Bild unter /local/",p+"image",d.image):input("Standort",p+"location",d.location));
      const technical=(isVehicle?check("Gleiche Werte wie bei der Wallbox verwenden",p+"inherit_limits",d.inherit_limits).replace("data-field","data-ev-refresh data-field"):"")+(isVehicle&&d.inherit_limits?"":num("Maximale AC-Leistung (kW)",p+"max_power_kw",d.max_power_kw,.1,100)+num("Minimaler Ladestrom (A)",p+"min_current_a",d.min_current_a,.1,100)+num("Maximaler Ladestrom (A)",p+"max_current_a",d.max_current_a,.1,100)+
        select("Unterstützte Ladephasen",p+"phases",d.phases,[["","Bitte wählen"],["1","1-phasig"],["3","3-phasig"],["1,3","1- und 3-phasig"]],"data-ev-refresh")+
        (isVehicle?"":
          num("Stromschrittweite (A)",p+"current_step_a",d.current_step_a,.01,100)+num("Installationsgrenze je Phase (A)",p+"installation_max_current_a",d.installation_max_current_a,.1,100)+num("Installationsgrenze (kW)",p+"installation_max_power_kw",d.installation_max_power_kw,.1,100)))+(isVehicle?num("Geschätzter Ladewirkungsgrad (%)",p+"efficiency",d.efficiency||90,1,100)+'<small>Nur für Prognosen. Anteil der Energie, der die Batterie erreicht.</small>':"");
      const fieldsMarkup=control=>{
        const entries=Object.entries(fields).filter(([,spec])=>spec.control===control);
        if(control)return '<div class="binding-group"><h4>Steueraktionen für Laderegeln</h4>'+entries.filter(([,s])=>s.required_for).map(([key,spec])=>bindingEditor(p+"bindings."+key,spec,d.bindings?.[key],states,d)).join("")+'</div><div class="binding-group"><h4>Weitere Aktionen · optional</h4>'+entries.filter(([,s])=>!s.required_for).map(([key,spec])=>bindingEditor(p+"bindings."+key,spec,d.bindings?.[key],states,d)).join("")+'</div>';
        const required=entries.filter(([,spec])=>spec.required_for);
        const optional=entries.filter(([,spec])=>!spec.required_for);
        const render=items=>items.map(([key,spec])=>bindingEditor(p+"bindings."+key,spec,d.bindings?.[key],states,d)).join("");
        return (required.length?'<div class="binding-group"><h4>Steuerrelevante Messwerte</h4>'+render(required)+'</div>':"")+
          (optional.length?'<details class="binding-group"><summary>Zusatzinformationen · optional</summary>'+render(optional)+'</details>':"");
      };
      const vehicles=[["","Keine Zuordnung"],...(ev.vehicles||[]).filter(v=>v.enabled).map(v=>[v.id,v.name])];
      const assignment=isVehicle?"":details("Fahrzeugzuordnung",select("Standardfahrzeug",p+"default_vehicle_id",d.default_vehicle_id,vehicles)+select("Manuelle Auswahl (hat Vorrang)",p+"selected_vehicle_id",d.selected_vehicle_id,[["","Standard verwenden"],...vehicles.slice(1)]));
      return '<article class="plant-edit"><div class="plant-head"><strong>'+escape(d.name)+'</strong><small>'+Object.values(d.bindings||{}).filter(b=>b.entity_id).length+' / '+Object.keys(fields).length+' Entitäten</small><button class="danger small" type="button" data-ev-remove="'+kind+':'+i+'">Entfernen</button></div>'+
        deviceButton(kind,"ev."+kind+"."+i,d)+details("Allgemein",general+(isVehicle?num("Nutzbare Batteriekapazität (kWh) · manuell",p+"capacity_kwh",d.capacity_kwh,.1,300)+num("Standard-Ladeziel (%)",p+"standard_target",d.standard_target,0,100):""),true)+details(isVehicle?"Optionale Fahrzeuggrenzen":"Technische Grenzen · automatisch aus HA, falls leer",technical)+details("Messwerte und Status",fieldsMarkup(false),true)+details("Steueraktionen · nur Zuordnung",fieldsMarkup(true),!isVehicle)+assignment+'</article>';
    }).join("")||'<p class="empty">Noch keine '+(isVehicle?"Fahrzeuge":"Ladepunkte")+' eingerichtet.</p>',
    isVehicle?"Ladezustand aus einer bestehenden HA-Entität ist erforderlich.":"Messwerte und Steueraktionen getrennt. Erforderliche Grundlagen und optionale Zusatzinformationen sind gekennzeichnet.",
    '<button type="button" class="secondary" data-ev-add="'+kind+'">'+(isVehicle?"Fahrzeug":"Ladepunkt")+' hinzufügen</button>');
  }).join("");
}
export function evLiveMarkup(ev,schema,states,snapshot=null){
  function readings(d,kind){
    return Object.entries(schema[kind]||{}).filter(([key,s])=>d.bindings?.[key]?.entity_id&&(!s.control||({set_phase:"phase_mode",set_current:"current_limit",enable:"allowed",set_limit:"limit",set_power:"power_limit"}[key]&&!d.bindings?.[{set_phase:"phase_mode",set_current:"current_limit",enable:"allowed",set_limit:"limit",set_power:"power_limit"}[key]]?.entity_id))).map(([key,s])=>{
      const canonical=kind==="charge_points"?snapshot?.charge_points?.[d.id]?.readings?.[key]:snapshot?.vehicles?.[d.id]?.[key];
      const r=canonical?.entity_id===d.bindings[key]?.entity_id?{...canonical,id:canonical.entity_id,stamp:Date.parse(canonical.updated_at||""),quality:({not_configured:"empty",unsupported_unit:"unit",invalid_value:"invalid"})[canonical.quality]||canonical.quality}:readEV(states,d.bindings[key],s);
      return metric({label:s.label,value:readingText(r),detail:[r.id,qualityNames[r.quality],r.stamp?new Date(r.stamp).toLocaleString("de-AT"):""].filter(Boolean).join(" · "),missing:r.quality!=="valid"});
    }).join("") + (kind==="charge_points"?(()=>{
      const point=snapshot?.charge_points?.[d.id];
      const known=point?.active_phases!=null;
      return metric({label:"Aktive Phasen (Strommessung)",value:known?String(point.active_phases):"Nicht ermittelbar",detail:known?(point.active_lines.join(", ")||"Kein Phasenstrom"):"L1, L2, L3 in A erforderlich",missing:!known})+
        metric({label:"Fahrzeug verbunden",value:point?.connected==null?"Unbekannt":point.connected?"Ja":"Nein",detail:point?.conflict?"Widersprüchliche Messwerte":"Intern aus Ladestatus / Verbindung",missing:point?.connected==null});
    })():"");
  }
  const vehicles=(ev.vehicles||[]).filter(v=>v.enabled);
  const points=(ev.charge_points||[]).filter(p=>p.enabled);
  const assignments=points.map(p=>p.selected_vehicle_id||p.default_vehicle_id).filter(Boolean);
  const protection=ev.storage_protection||defaultProtection();
  const policyLabel={exclude:"Nicht für das Auto verwenden",buffer:"Kurzzeitige Schwankungen puffern",use:"Speicher verfügbar"}[protection.mode];
  return section("Hausspeicherschutz",'<p>'+escape(policyLabel)+'</p>'+(protection.mode==="buffer"?'<p class="hint">'+escape(protection.buffer_power_w+" W · "+protection.buffer_duration_s+" s · "+protection.buffer_energy_kwh+" kWh pro Stunde · Mindest-SoC "+protection.minimum_soc+" %")+'</p>':""),"Vorgabe für spätere Ladesteuerung · keine aktive Steuerung",'<button type="button" class="secondary" data-ev-preview>PV-Budget berechnen</button>')+section("Ladepunkte",points.map(p=>{
    const id=p.selected_vehicle_id||p.default_vehicle_id;
    const vehicle=vehicles.find(v=>v.id===id);
    const conflict=id&&assignments.filter(x=>x===id).length>1;
    return section(p.name,'<div class="form-grid"><label class="field"><span>Fahrzeug auswählen (nur Zuordnung)</span><select data-live-assignment="'+escape(p.id)+'">'+[["","Standard verwenden"],...vehicles.map(v=>[v.id,v.name])].map(([value,label])=>'<option value="'+escape(value)+'" '+(value===(p.selected_vehicle_id||"")?"selected":"")+'>'+escape(label)+'</option>').join("")+'</select></label></div>'+
      '<p class="hint">'+escape(conflict?"Mehrdeutige Zuordnung: "+(vehicle?.name||""):vehicle?("Zugeordnet: "+vehicle.name):"Kein Fahrzeug zugeordnet")+'</p><div class="metric-grid">'+readings(p,"charge_points")+'</div>',
      [p.manufacturer,p.model,p.location].filter(Boolean).join(" · "));
  }).join("")||'<p class="empty">Noch keine aktiven Ladepunkte.</p>',"Live-Daten · Keine aktive Steuerung",'<button class="secondary" data-page="settings" data-target-settings="ev">E-Auto verwalten</button>')+
  section("Fahrzeuge",vehicles.map(v=>section(v.name,(v.image?.startsWith("/local/")?'<img class="ev-photo" src="'+escape(v.image)+'" alt="'+escape(v.name)+'">':"")+'<div class="metric-grid">'+readings(v,"vehicles")+'</div>',[v.manufacturer,v.model].filter(Boolean).join(" · "))).join("")||'<p class="empty">Noch keine aktiven Fahrzeuge.</p>');
}
