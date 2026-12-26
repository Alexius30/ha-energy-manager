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
