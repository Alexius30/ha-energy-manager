/** Device-scoped suggestions only; manual confirmation is mandatory. */
import {matchingEntities, optionsOf} from "./charging.mjs?v=0.9.8b12";

const words = text => String(text||"").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[^a-z0-9]+/g," ").trim();
const terms = {
  start_charge:["ladevorgang starten","start charging","start charge"],
  pv_power_entity:["pv power","solar power","pv leistung","photovoltaik leistung","generation power","ac power","erzeugungsleistung"],
  pv_energy_entity:["pv energy","solar energy","total yield","pv ertrag","erzeugung","yield total","erzeugungszahler"],
  grid_power_entity:["grid power","net power","netzleistung","grid active power","meter power","netz wirk leistung"],
  grid_import_energy_entity:["grid import","import energy","netzbezug","energy imported","import total","bezug"],
  grid_export_energy_entity:["grid export","export energy","netzeinspeisung","energy exported","export total","einspeisung"],
  battery_power_entity:["battery power","storage power","speicherleistung","batterieleistung","battery active power"],
  battery_soc_entity:["battery soc","state of charge","soc","speicher ladezustand","ladezustand"],
  price_price_entity:["electricity price","strompreis","energy price","current price"],
  soc:["state of charge","battery level","battery soc","battery percentage","traction battery","battery charge level","ladezustand","soc","batteriestand","battery charge"],
  available_energy:["battery available energy","available battery energy","verfugbare batterieenergie"],admissible_power:["admissible charging power","zulassige ladeleistung"],capacity:["battery capacity","batteriekapazitat","usable capacity"],range:["remaining range","battery autonomy","autonomy","range","reichweite"],
  power:["charging power","charge power","ladeleistung","power","leistung"],status:["charging status","car state","charge state","ladestatus","charging state","charging status"],
  connected:["cable connected","plug connected","vehicle connected","car connected","plug status","plugged in","plugged","plug state","ladekabel","fahrzeug verbunden"],
  limit:["target charge level","charge limit","charging limit","ladelimit","target soc","charge target","target state of charge","charging target"],set_limit:["target charge level","charge limit","charging limit","ladelimit","target soc","charge target","target state of charge","charging target"],
  remaining:["charging remaining time","remaining charging time","charge remaining","remaining duration","verbleibende ladezeit"],
  location:["location","standort"],odometer:["odometer","mileage","kilometerstand"],
  temperature:["battery temperature","temperature","temperatur"],consumption:["consumption","verbrauch"],
  energy_total:["total energy","energy total","gesamtenergie","total charged energy","energy lifetime","energy total charged","total consumption"],
  energy_session:["session energy","charged energy","energy session","ladeenergie","energy since","energy counter","energy charged"],
  charging:["charging active","is charging","charging","ladt"],allowed:["allowed to charge","charging allowed","ladefreigabe"],
  available:["available","verfugbar"],error:["error","fault","fehler"],
  current_limit:["current limit","charging current","charge current","ladestrom","ampere","amp","ampere setting","current setting"],allowed_current:["allowed current","erlaubter ladestrom"],
  active_phases:["active phases","aktive phasen"],phase_mode:["phase switch mode","phase mode","phasenmodus","phasenumschaltung","phase switch","phase switching"],
  set_phase:["phase switch mode","phase mode","phasenmodus","phasenumschaltung","phase switch","phase switching"],
  rfid:["rfid"],enable:["force state","allow charging","allowed to charge","enable charging","charging enable","ladefreigabe"],
  set_current:["max current","current limit","charging current","charge current","ladestrom","ampere","amp","ampere setting","current setting"],set_power:["power limit","ladeleistung begrenzen"],reset:["reset","zurucksetzen"],
};
for(let i=1;i<=3;i++){
  terms["current_l"+i]=["current l"+i,"l"+i+" current","strom l"+i,"phase "+i+" current"];
  terms["voltage_l"+i]=["voltage l"+i,"l"+i+" voltage","spannung l"+i,"phase "+i+" voltage"];
}
function score(role, entry, state) {
  const name=words([entry.entity_id.split(".")[1],entry.name,entry.original_name,state.attributes?.friendly_name].join(" "));
  const padded=" "+name+" ";
  const hits=(terms[role]||[]).filter(term=>padded.includes(" "+term+" "));
  let points=Math.max(0,...hits.map(term=>term.split(" ").length*10+term.length));
  const cls=state.attributes?.device_class||entry.device_class||entry.original_device_class;
  if(["soc","battery_soc_entity"].includes(role)&&cls==="battery")points=Math.max(points,25);
  if(role==="location"&&entry.entity_id.startsWith("device_tracker."))points=Math.max(points,20);
  if((role==="energy_total"||role==="pv_energy_entity"||role.includes("import_energy")||role.includes("export_energy"))&&state.attributes?.state_class==="total_increasing"&&points)points+=10;
  if((role==="soc"||role==="battery_soc_entity")&&/\b(limit|target|health|soh|12v|auxiliary)\b/.test(name))points=0;
  if(role==="power"&&/\b(l1|l2|l3|phase|limit|maximum|max|admissible)\b/.test(name))points=0;
  if(role==="pv_power_entity"&&/\b(grid|battery|storage|netz|speicher|l1|l2|l3)\b/.test(name))points=0;
  if(role==="grid_power_entity"&&/\b(pv|solar|battery|storage|l1|l2|l3)\b/.test(name))points=0;
  if(role==="battery_power_entity"&&/\b(charge limit|discharge limit|maximum|max)\b/.test(name))points=0;
  if(role==="connected"&&entry.entity_id.startsWith("binary_sensor.")&&points)points+=15;
  if(role==="charging"&&/\b(status|state|allowed|limit|time|power|current)\b/.test(name)&&!name.includes("is charging"))points=0;
  if(role==="energy_session"&&state.attributes?.state_class==="total_increasing"&&!name.includes("session"))points=0;
  const suffixMatches={
    charge_points:{power:"power_total",status:"car_state",allowed:"allowed_to_charge",allowed_current:"allowed_charge_current",current_limit:"set_max_ampere_limit",set_current:"set_max_ampere_limit",enable:"force_state",set_phase:"phase_switch_mode",phase_mode:"phase_switch_mode",energy_total:"total_energy_charged",energy_session:"energy_charged",error:"error_state"},
    vehicles:{soc:"batterie",range:"batteriereichweite",status:"ladezustand",charging:"ladestatus",connected:"stecker",limit:"soll_ladestand",set_limit:"soll_ladestand",remaining:"verbleibende_ladezeit",available_energy:"verfugbare_energie_der_batterie",admissible_power:"zulassige_ladeleistung",temperature:"batterietemperatur",odometer:"kilometerstand",location:"standort"}
  };
  if(role==="power"&&/\b(l1|l2|l3|power n)\b/.test(name))return 0;
  const suffix=entry.entity_id.split(".")[1];
  if(role==="energy_session"&&entry.entity_id.includes("go_echarger")&&suffix.endsWith("_total_energy_charged"))return 0;
  if(entry.entity_id.includes("go_echarger")&&suffixMatches.charge_points[role]&&suffix.endsWith("_"+suffixMatches.charge_points[role]))points+=200;
  if(suffixMatches.vehicles[role]&&suffix.endsWith("_"+suffixMatches.vehicles[role])&&(!entry.entity_id.includes("go_echarger")))points+=150;
  if(role==="charging"&&cls==="battery_charging"&&entry.entity_id.startsWith("binary_sensor."))points+=150;
  if(role==="connected"&&cls==="plug"&&entry.entity_id.startsWith("binary_sensor."))points+=150;
  if(role==="connected"&&entry.entity_id.includes("go_echarger"))return 0;
  if(role==="charging"&&entry.entity_id.includes("go_echarger"))return 0;
  if(role==="available"&&entry.entity_id.includes("go_echarger"))return 0;
  return points;
}
function suggestedMapping(role,spec,state,id,device) {
  if(!spec.modes?.length)return {};
  const reported=optionsOf(state,id);
  const opts=reported.length?reported:!["unknown","unavailable"].includes(state.state)?[state.state]:[];
  const mapping={};
  if(role==="status"&&(["Idle","WaitCar","Charging"].every(v=>opts.includes(v))||(id.includes("go_echarger")&&id.endsWith("_car_state")))){
    return Object.fromEntries(Object.entries({disconnected:"Idle",waiting:"WaitCar",charging:"Charging",completed:"Complete",error:"Error",unavailable:"Unknown"}).filter(([,v])=>!reported.length||opts.includes(v)));
  }
  if(role==="enable"&&opts.includes("On")&&opts.includes("Off"))return {yes:"On",no:"Off",...(opts.includes("Neutral")?{neutral:"Neutral"}:{})};
  if(role==="enable"&&opts.includes("ForceOn")&&opts.includes("ForceOff"))return {yes:"ForceOn",no:"ForceOff",...(opts.includes("Neutral")?{neutral:"Neutral"}:{})};
  if(role==="error"&&spec.fault_enum){const no=opts.find(v=>["none","no error","noerror","0"].includes(words(v)));if(no!==undefined)return {no};if(!opts.length&&id.includes("go_echarger")&&["none","no error","noerror","0"].includes(words(state.state)))return {no:state.state};}

  if(spec.modes.includes("yes")&&opts.includes("on")&&opts.includes("off"))return {yes:"on",no:"off"};
  const aliases={automatic:["auto","automatic","automatisch"],single_phase:["force 1","single phase","1 phase","1 phasig"],three_phase:["force 3","three phase","3 phase","3 phasig"],
    disconnected:["disconnected","not connected","unplugged"],connected:["connected","plugged","plugged in"],waiting:["waiting","ready","wait car","waitcar","waiting for a planned charge","waiting for current charge","waiting for charge","waiting for planned charge"],charging:["charging","charge","in progress","charge in progress"],paused:["paused","pause","suspended"],completed:["completed","complete","finished","charged","charge complete","charge ended"],error:["error","fault"],yes:["yes","true","connected","plugged","plugged in","enabled","allowed"],no:["no","false","disconnected","unplugged","disabled","not allowed"]};
  for(const mode of spec.modes){

    const matches=opts.filter(v=>aliases[mode]?.includes(words(v)));
    if(matches.length===1)mapping[mode]=matches[0];
    else if(spec.multi_mapping&&matches.length>1)mapping[mode]=matches;
  }
  return mapping;
}
export function deviceMatches(deviceIds, entries, states, schema, device, excluded=[], profile="") {
  const selected=new Set(deviceIds);
  const eligible=entries.filter(e=>selected.has(e.device_id)&&!e.disabled_by&&states[e.entity_id]);
  const rows=[];
  for(const [role,spec] of Object.entries(schema)){
    const old=device.bindings?.[role]||{entity_id:device[role]||"",mapping:{}};
    const allowed=new Set(matchingEntities(states,spec,excluded));
    const semanticRole=["pv","grid","battery","price"].includes(profile)?profile+"_"+role:role;
    const candidates=eligible.filter(e=>allowed.has(e.entity_id)).map(e=>{
      const state=states[e.entity_id];
      const mapping=suggestedMapping(role,spec,state,e.entity_id,device);
      return {id:e.entity_id,label:e.name||e.original_name||state.attributes?.friendly_name||e.entity_id,score:score(semanticRole,e,state),mapping,hidden:!!e.hidden_by,value:state.state};
    }).sort((a,b)=>b.score-a.score||a.label.localeCompare(b.label));
    const first=candidates[0], second=candidates[1];
    // Never auto-suggest a weak, ambiguous, or unmapped control.
    const recommended=first?.score>0&&first.score>(second?.score||0)&&(!spec.control||!spec.modes?.length||(role==="enable"?first.mapping.yes&&first.mapping.no:Object.keys(first.mapping).length))?first:null;
    rows.push({role,label:spec.label,unit:spec.unit,control:spec.control,required:spec.required,old,candidates,recommended});
  }
  const proposals=rows.map(r=>({...r}));
  for(const row of rows){
    if(row.old.entity_id){row.recommended=null;continue;}
    const r=row.recommended;
    if(r&&proposals.some(other=>other.role!==row.role&&other.control===row.control&&(other.old.entity_id===r.id||!other.old.entity_id&&other.recommended?.id===r.id&&other.recommended.score>=r.score)))row.recommended=null;
  }
  return rows;
}

export function discoverBindings(deviceId, entries, states, schema, device, excluded=[]) {
  return deviceMatches([deviceId],entries,states,schema,device,excluded).filter(row=>row.recommended).map(row=>({role:row.role,label:row.label,entity_id:row.recommended.id,mapping:row.recommended.mapping,control:row.control,score:row.recommended.score}));
}
