import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync,readdirSync} from "node:fs";
import {historyChart} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/timeline.mjs";
const dir=new URL("../../custom_components/ha_energy_manager/www/",import.meta.url);
test("consumer provides no rendering or local dashboard copies",()=>{
 for(const f of readdirSync(dir).filter(f=>/\.m?js$/.test(f))){
   assert.doesNotMatch(readFileSync(new URL(f,dir),"utf8"),/innerHTML|<style|<article|<section|<svg\b|<canvas\b|echarts\.init\(/i,f);
 }
});
test("history uses shared timeline and retains gaps",()=>{
 const html=historyChart("Test",{a:[{start:0,change:1},{start:3600000,change:null}]},[{entity:"a",label:"PV",color:"blue"}],"change","kWh","bar","Europe/Vienna","hour");
 assert.match(html,/data-timeline=/);assert.match(html,/energy-chart/);assert.doesNotMatch(html,/<svg/);
});
