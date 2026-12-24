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
