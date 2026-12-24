import test from "node:test";
import assert from "node:assert/strict";
import {matchingEntities, readEV, normalizeEV, evLiveMarkup, evSettingsMarkup, createDevice} from "../../custom_components/ha_energy_manager/www/charging.mjs";
const phase={label:"Phasenmodus",domains:["select"],unit:null,modes:["automatic","single_phase","three_phase"],control:true,max_age:300};
const soc={label:"Ladezustand",domains:["sensor"],unit:"%",minimum:0,maximum:100,control:false,max_age:3600,required:true};
const power={label:"Leistung",domains:["sensor"],unit:"W",minimum:0,control:false,max_age:300,required:true};
const fields={vehicles:{soc},charge_points:{power,set_phase:phase}};
const states={"sensor.soc":{state:"45",attributes:{unit_of_measurement:"%"}},
 "sensor.power":{state:"1800",attributes:{unit_of_measurement:"W"}},
 "sensor.mirror":{state:"45",attributes:{unit_of_measurement:"%"}},
 "select.phase":{state:"Auto",attributes:{options:["Auto","Force_1","Force_3"]}}};
test("correct units, no mirror, text modes and stale data",()=>{
 assert.deepEqual(matchingEntities(states,soc,["sensor.mirror"]),["sensor.soc"]);
 assert.equal(readEV(states,{entity_id:"select.phase",mapping:{automatic:"Auto"}},phase).value,"automatic");
 assert.equal(readEV(states,{entity_id:"sensor.power"},soc).quality,"unit");
 const stale={...states,"sensor.soc":{...states["sensor.soc"],last_updated:"2025-01-01T00:00:00Z"}};
 assert.equal(readEV(stale,{entity_id:"sensor.soc"},soc,Date.parse("2025-01-01T02:00:00Z")).quality,"stale");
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
import {scopeEntities,reviewMarkup} from "../../custom_components/ha_energy_manager/www/device-picker.mjs";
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
