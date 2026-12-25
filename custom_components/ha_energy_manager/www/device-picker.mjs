import {escape} from "./ui.mjs?v=0.9.8b13";
export const selectedDevices = d => Array.isArray(d?.ha_device_ids)?d.ha_device_ids:d?.ha_device_id?[d.ha_device_id]:[];
export const deviceButton = (profile,path,d) => '<button class="secondary" type="button" data-device-select="'+escape(profile+":"+path)+'">'+(selectedDevices(d).length?"Geräte & Zuordnungen prüfen":"HA-Gerät auswählen und Entitäten erkennen")+'</button>';
export function scopeEntities(ids, target, entries, current, all=false){
  const devices=selectedDevices(target);
  if(all||!devices.length)return ids;
  const within=new Set((entries||[]).filter(e=>devices.includes(e.device_id)).map(e=>e.entity_id));
  const result=ids.filter(id=>within.has(id)||id===current);
  // Native HA pickers may interpret an empty list as unrestricted.
  return result.length?result:["sensor.__energy_manager_no_matching_entity"];
}
export function reviewMarkup(rows){
  return rows.map(row=>{
    const recommended=row.recommended?.id||"", old=row.old.entity_id||"";
    const choices=[["","Nicht zugeordnet"],...(old&&!row.candidates.some(c=>c.id===old)?[[old,old+" (bisherige Zuordnung)"]]:[]),...row.candidates.map(c=>[c.id,c.label+" · "+c.id+" · "+c.value+(c.hidden?" (ausgeblendet)":"")])];
    const proposal=row.recommended?.mapping;
    const hint=proposal&&Object.keys(proposal).length?" · "+Object.values(proposal).flat().join(" / "):"";
    return '<label class="field discovery-row"><span>'+escape(row.label)+(row.unit?' ('+escape(row.unit)+')':'')+(row.required?' · benötigt':'')+'</span><select data-discovery-role="'+escape(row.role)+'">'+choices.map(([id,label])=>'<option value="'+escape(id)+'" '+(id===(old||recommended)?"selected":"")+'>'+escape(label)+'</option>').join("")+'</select><small>'+escape(old?"Bestehend · bleibt erhalten":recommended?"Automatisch vorausgewählt"+hint:row.candidates.length?"Manuell prüfen – nicht eindeutig":"Keine passende Entität")+'</small></label>';
  }).join("");
}
