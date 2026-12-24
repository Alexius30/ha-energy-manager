import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync,readdirSync} from "node:fs";
import {historyChart} from "../../custom_components/ha_energy_manager/www/timeline.mjs";
const dir=new URL("../../custom_components/ha_energy_manager/www/",import.meta.url);
test("central charts only",()=>{
 for(const f of readdirSync(dir).filter(f=>/\.m?js$/.test(f)&&!["timeline.mjs","charts.mjs"].includes(f))){
   assert.doesNotMatch(readFileSync(new URL(f,dir),"utf8"),/<svg\b|<canvas\b|echarts\.init\(/i,f);
 }
});
test("history uses shared timeline and retains gaps",()=>{
 const html=historyChart("Test",{a:[{start:0,change:1},{start:3600000,change:null}]},[{entity:"a",label:"PV",color:"blue"}],"change","kWh","bar","Europe/Vienna","hour");
 assert.match(html,/data-line="0"/);assert.match(html,/class="guide"/);assert.match(html,/timeline-hit/);
});
