/** Device-scoped suggestions only; manual confirmation is mandatory. */
import {matchingEntities, optionsOf} from "./charging.mjs?v=0.9.8b2";

const words = text => String(text||"").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[^a-z0-9]+/g," ").trim();
const terms = {
  soc:["state of charge","battery level","battery soc","ladezustand","soc","batteriestand"],
  capacity:["battery capacity","batteriekapazitat","usable capacity"],range:["remaining range","range","reichweite"],
  power:["charging power","charge power","ladeleistung","power","leistung"],status:["charging status","car state","charge state","ladestatus"],
  connected:["cable connected","plug connected","vehicle connected","car connected","ladekabel","fahrzeug verbunden"],
  limit:["charge limit","charging limit","ladelimit","target soc"],set_limit:["charge limit","charging limit","ladelimit","target soc"],
  remaining:["remaining charging time","charge remaining","remaining duration","verbleibende ladezeit"],
  location:["location","standort"],odometer:["odometer","mileage","kilometerstand"],
  temperature:["battery temperature","temperature","temperatur"],consumption:["consumption","verbrauch"],
  energy_total:["total energy","energy total","gesamtenergie","total charged energy"],
  energy_session:["session energy","charged energy","energy session","ladeenergie","energy since"],
  charging:["charging active","is charging","charging","ladt"],allowed:["allowed to charge","charging allowed","ladefreigabe"],
  available:["available","verfugbar"],error:["error","fault","fehler"],
  current_limit:["current limit","charging current","charge current","ladestrom","ampere"],allowed_current:["allowed current","erlaubter ladestrom"],
  active_phases:["active phases","aktive phasen"],phase_mode:["phase switch mode","phase mode","phasenmodus","phasenumschaltung"],
  set_phase:["phase switch mode","phase mode","phasenmodus","phasenumschaltung"],
  rfid:["rfid"],enable:["allowed to charge","enable charging","charging enable","ladefreigabe"],
  set_current:["current limit","charging current","charge current","ladestrom","ampere"],set_power:["power limit","ladeleistung begrenzen"],reset:["reset","zurucksetzen"],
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
  if(role==="soc"&&cls==="battery")points=Math.max(points,25);
  if(role==="location"&&entry.entity_id.startsWith("device_tracker."))points=Math.max(points,20);
  if(role==="energy_total"&&state.attributes?.state_class==="total_increasing"&&points)points+=10;
  if(role==="energy_session"&&state.attributes?.state_class==="total_increasing"&&!name.includes("session"))points=0;
  return points;
}
function suggestedMapping(role,spec,state,id,device) {
  if(!spec.modes?.length)return {};
  const opts=optionsOf(state,id);
  const mapping={};
  if(spec.modes.includes("yes")&&opts.includes("on")&&opts.includes("off"))return {yes:"on",no:"off"};
  const aliases={automatic:["auto","automatic","automatisch"],single_phase:["force 1","single phase","1 phase","1 phasig"],three_phase:["force 3","three phase","3 phase","3 phasig"],
    disconnected:["disconnected","wait car"],connected:["connected"],waiting:["waiting"],charging:["charging"],paused:["paused"],completed:["completed"],error:["error"]};
  for(const mode of spec.modes){
    if(mode==="automatic"&&!device.auto_phase||mode==="single_phase"&&!device.phases?.includes("1")||mode==="three_phase"&&!device.phases?.includes("3"))continue;
    const matches=opts.filter(v=>aliases[mode]?.includes(words(v)));
    if(matches.length===1)mapping[mode]=matches[0];
  }
  return mapping;
}
export function discoverBindings(deviceId, entries, states, schema, device, excluded=[]) {
  const eligible=entries.filter(e=>e.device_id===deviceId&&!e.disabled_by&&!e.hidden_by&&states[e.entity_id]);
  const suggestions=[];
  for(const [role,spec] of Object.entries(schema)){
    if(device.bindings?.[role]?.entity_id)continue;
    const allowed=new Set(matchingEntities(states,spec,excluded));
    const ranked=eligible.filter(e=>allowed.has(e.entity_id)).map(e=>({id:e.entity_id,score:score(role,e,states[e.entity_id])})).filter(e=>e.score>0).sort((a,b)=>b.score-a.score);
    if(!ranked.length||ranked[0].score===ranked[1]?.score)continue;
    const id=ranked[0].id, mapping=suggestedMapping(role,spec,states[id],id,device);
    // Control modes must be mapped. Never guess a numeric mode.
    if(spec.control&&spec.modes?.length&&!Object.keys(mapping).length)continue;
    suggestions.push({role,label:spec.label,entity_id:id,mapping,control:spec.control,score:ranked[0].score});
  }
  // An entity may legitimately be a read/control alias, but not two read roles
  // or two controls. Leave ties to manual assignment.
  return suggestions.filter(s=>!suggestions.some(other=>other!==s&&other.entity_id===s.entity_id&&other.control===s.control&&other.score>=s.score));
}
