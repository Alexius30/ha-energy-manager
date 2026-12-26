import test from "node:test";
import assert from "node:assert/strict";
import {matchingEntities, readEV, normalizeEV, createDevice} from "../../custom_components/ha_energy_manager/www/charging.mjs";
const phase={label:"Phasenmodus",domains:["select"],unit:null,modes:["automatic","single_phase","three_phase"],control:true,max_age:300};
const soc={label:"Ladezustand",domains:["sensor"],unit:"%",minimum:0,maximum:100,control:false,max_age:3600,required:true};
const power={label:"Leistung",domains:["sensor"],unit:"W",minimum:0,control:false,max_age:300,required:true};
const fields={vehicles:{soc},charge_points:{power,set_phase:phase}};
const states={"sensor.soc":{state:"45",attributes:{unit_of_measurement:"%"}},
 "sensor.power":{state:"1800",attributes:{unit_of_measurement:"W"}},
 "sensor.mirror":{state:"45",attributes:{unit_of_measurement:"%"}},
 "select.phase":{state:"Auto",attributes:{options:["Auto","Force_1","Force_3"]}}};
test("correct units, no mirror, text modes and unchanged data",()=>{
 assert.deepEqual(matchingEntities(states,soc,["sensor.mirror"]),["sensor.soc"]);
 assert.equal(readEV(states,{entity_id:"select.phase",mapping:{automatic:"Auto"}},phase).value,"automatic");
 assert.equal(readEV(states,{entity_id:"sensor.power"},soc).quality,"unit");
 const stale={...states,"sensor.soc":{...states["sensor.soc"],last_updated:"2025-01-01T00:00:00Z"}};
 assert.equal(readEV(stale,{entity_id:"sensor.soc"},soc,Date.parse("2025-01-01T02:00:00Z")).quality,"valid");
});
test("EV form and dashboard render on empty and filled configuration",()=>{
 const car=createDevice("vehicles",fields);car.name="<Renault>";car.bindings.soc.entity_id="sensor.soc";
 const point=createDevice("charge_points",fields);point.auto_phase=true;point.phases="1,3";point.default_vehicle_id=car.id;point.bindings.power.entity_id="sensor.power";point.bindings.set_phase={entity_id:"select.phase",mapping:{automatic:"Auto"}};
 const config=normalizeEV({vehicles:[car],charge_points:[point]},fields);
 assert.match(evSettingsMarkup(config,fields,states),/Automatisch \(Wallbox\)/);
 assert.match(evLiveMarkup(config,fields,states),/Automatisch \(Wallbox\)/);
 assert.match(evLiveMarkup(config,fields,states),/&lt;Renault&gt;/);
 assert.match(evLiveMarkup(normalizeEV({},fields),fields,states),/Noch keine aktiven/);
});

import {discoverBindings} from "../../custom_components/ha_energy_manager/www/ev-discovery.mjs";
test("device suggestions use registry scope, exact units, preserve existing and textual phase options",()=>{
 const device={auto_phase:true,phases:"1,3",bindings:{}};
 const registry=[{device_id:"wall",entity_id:"sensor.power",name:"Charging power"},{device_id:"wall",entity_id:"select.phase",name:"Phase switch mode"},{device_id:"other",entity_id:"sensor.soc"},{device_id:"wall",entity_id:"sensor.mirror",name:"Charging power"}];
 const suggestions=discoverBindings("wall",registry,states,fields.charge_points,device);
 assert.equal(suggestions.find(s=>s.role==="power").entity_id,"sensor.power");
 assert.deepEqual(suggestions.find(s=>s.role==="set_phase").mapping,{automatic:"Auto",single_phase:"Force_1",three_phase:"Force_3"});
 device.bindings.power={entity_id:"sensor.old"};
 assert.equal(discoverBindings("wall",registry,states,fields.charge_points,device).some(s=>s.role==="power"),false);
 assert.equal(discoverBindings("other",registry,states,fields.charge_points,device).length,0);
});
test("ambiguous equal candidates stay manual",()=>{
 const spec={power};
 const reg=["sensor.first","sensor.second"].map(entity_id=>({device_id:"wall",entity_id,name:"Charging power"}));
 const values=Object.fromEntries(reg.map(e=>[e.entity_id,states["sensor.power"]]));
 assert.deepEqual(discoverBindings("wall",reg,values,spec,{bindings:{}}),[]);
});

import {deviceMatches} from "../../custom_components/ha_energy_manager/www/ev-discovery.mjs";
import {scopeEntities,reviewMarkup} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/device-picker.mjs";
test("device-first scope and automatic review; ambiguous roles stay manual",()=>{
 const registry=[{device_id:"wall",entity_id:"sensor.power",name:"Charging power"},{device_id:"wall",entity_id:"select.phase",name:"Phase switch mode"},{device_id:"other",entity_id:"sensor.soc"}];
 const rows=deviceMatches(["wall"],registry,states,fields.charge_points,{bindings:{}});
 assert.equal(rows.find(r=>r.role==="power").recommended.id,"sensor.power");
 assert.deepEqual(rows.find(r=>r.role==="set_phase").recommended.mapping,{automatic:"Auto",single_phase:"Force_1",three_phase:"Force_3"});
 assert.match(reviewMarkup(rows),/value="sensor.power" selected/);
 assert.deepEqual(scopeEntities(["sensor.power","sensor.soc"],{ha_device_ids:["wall"]},registry,""),["sensor.power"]);
 assert.deepEqual(scopeEntities(["sensor.power","sensor.soc"],{ha_device_ids:["wall"]},registry,"",true),["sensor.power","sensor.soc"]);
 assert.equal(scopeEntities(["sensor.soc"],{ha_device_ids:["wall"]},registry,"")[0],"sensor.__energy_manager_no_matching_entity");
});

import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
const fullSchema=JSON.parse(execFileSync("python",["-c","import json;from entity_bindings import FIELDS;print(json.dumps(FIELDS))"],{cwd:fileURLToPath(new URL("../../custom_components/ha_energy_manager/",import.meta.url)),encoding:"utf8"}));
test("go-e Gemini and Renault actual entity naming, Wh counters and independent controls",()=>{
 const regs=[], vals={};
 const add=(dev,domain,name,value,unit,attrs={})=>{
   const entity_id=domain+"."+(dev==="wall"?"go_echarger_demo_":"r4_")+name;
   regs.push({entity_id,device_id:dev});
   vals[entity_id]={state:String(value),attributes:{unit_of_measurement:unit,...attrs}};
   return entity_id;
 };
 add("wall","sensor","power_total",0,"W");
 for(const i of [1,2,3]){add("wall","sensor","power_l"+i,0,"W");add("wall","sensor","current_l"+i,0,"A");}
 add("wall","sensor","power_n",0,"W");
 add("wall","sensor","energy_charged",8500.5,"Wh");
 add("wall","sensor","total_energy_charged",71200,"Wh",{state_class:"total_increasing"});
 add("wall","sensor","allowed_charge_current",0,"A");
 add("wall","number","set_max_ampere_limit",16,"A",{min:6,max:16,step:1});
 add("wall","binary_sensor","allowed_to_charge","off");
 add("wall","sensor","car_state","Complete",null,{options:["Unknown","Idle","Charging","WaitCar","Complete","Error"]});
 add("wall","sensor","error_state","unknown",null);
 add("wall","select","force_state","Neutral",null,{options:["Neutral","Off","On"]});
 add("wall","select","phase_switch_mode","Auto",null,{options:["Auto","Force_1","Force_3"]});
 add("wall","switch","force_single_phase","unknown",null);
 add("car","sensor","batterie",80,"%",{device_class:"battery"});
 add("car","number","minimaler_ladestand",15,"%",{device_class:"battery"});
 add("car","number","soll_ladestand",80,"%",{device_class:"battery"});
 add("car","sensor","hlk_soc_schwellenwert",15,"%");
 add("car","sensor","batteriereichweite",280,"km");
 add("car","sensor","kilometerstand",7000,"km");
 add("car","sensor","ladezustand","charge_ended",null,{options:["charge_ended","charge_in_progress","charge_completed"]});
 add("car","binary_sensor","ladestatus","off",null,{device_class:"battery_charging"});
 add("car","binary_sensor","stecker","on",null,{device_class:"plug"});
 add("car","sensor","steckerzustand","plugged",null);
 add("car","sensor","verfugbare_energie_der_batterie","unknown","kWh");
 add("car","sensor","zulassige_ladeleistung","unknown","kW");
 add("car","sensor","verbleibende_ladezeit",1,"min");
 const wall=Object.fromEntries(discoverBindings("wall",regs,vals,fullSchema.charge_points,{bindings:{}}).map(b=>[b.role,b]));
 for(const [role,suffix] of Object.entries({power:"power_total",energy_total:"total_energy_charged",energy_session:"energy_charged",set_current:"set_max_ampere_limit",enable:"force_state",allowed:"allowed_to_charge",allowed_current:"allowed_charge_current",status:"car_state",current_l1:"current_l1",current_l2:"current_l2",current_l3:"current_l3",set_phase:"phase_switch_mode"}))assert.ok(wall[role]?.entity_id.endsWith("_"+suffix),role+" "+JSON.stringify(wall[role]));
 assert.equal(wall.connected,undefined);
 assert.equal(wall.available,undefined);
 assert.equal(readEV(vals,wall.energy_total,fullSchema.charge_points.energy_total).value,71.2);
 assert.equal(wall.status.mapping.completed,"Complete");
 assert.equal(wall.set_phase.mapping.automatic,"Auto");
 const car=Object.fromEntries(discoverBindings("car",regs,vals,fullSchema.vehicles,{bindings:{}}).map(b=>[b.role,b]));
 for(const [role,suffix] of Object.entries({soc:"batterie",limit:"soll_ladestand",set_limit:"soll_ladestand",status:"ladezustand",charging:"ladestatus",connected:"stecker",available_energy:"verfugbare_energie_der_batterie",admissible_power:"zulassige_ladeleistung",range:"batteriereichweite",odometer:"kilometerstand",remaining:"verbleibende_ladezeit"}))assert.ok(car[role]?.entity_id.endsWith("_"+suffix),role+" "+JSON.stringify(car[role]));
 assert.equal(car.capacity,undefined);
 const html=evSettingsMarkup({vehicles:[],charge_points:[{id:"p",name:"Gemini",bindings:wall}]},fullSchema,vals);
 assert.match(html,/6 HA-Originalwerte/);
 assert.doesNotMatch(html,/Tatsächlich aktive Phasen/);
});

import * as model from "../../custom_components/ha_energy_manager/www/charging.mjs";
import {chargingViews} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/charging.mjs";
const {evSettingsMarkup,evLiveMarkup}=chargingViews(model);
