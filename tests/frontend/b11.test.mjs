import test from "node:test";
import assert from "node:assert/strict";
import {nextCharge} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/rules.mjs";
import {sourceBar} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/charts.mjs";
test("Nur freigegebene Automatik in der nächsten Ladung",()=>{
 const start="2026-12-25T12:00:00Z",end="2026-12-25T13:00:00Z";
 const rule={name:"Nacht",car:"R4",point:"Garage",priority:1,ready:true,enabled:true,automatic:true,action:{phase:"single_phase",current_a:6},windows:[{start,end,status:"eligible",price:.18,tariff:"Nachtpreis",reason:"Zeit"}]};
 const plan={start,end,time_zone:"Europe/Vienna",rules:[rule]};
 assert.doesNotMatch(nextCharge(plan),/Garage/);
 rule.approved=true;
 assert.match(nextCharge(plan),/Garage/);
 assert.match(nextCharge(plan),/Nachtpreis/);
});
test("Keine erfundene Energieherkunft",()=>{
 assert.equal(sourceBar({grid:0,pv:0,battery:0}),"");
 assert.match(sourceBar({grid:1,pv:2,battery:1}),/PV 50 %/);
});
test("Überwachter Test erscheint ohne Automatik",()=>{
 const start="2026-12-25T12:00:00Z",end="2026-12-25T13:00:00Z";
 const html=nextCharge({start,end,time_zone:"Europe/Vienna",session:{owner:"test"},rules:[{id:"test",enabled:true,name:"R4",action:{current_a:6,phase:"single_phase"},power_kw:1.38,windows:[{start:"2026-12-25T12:15:00Z",end,status:"eligible"}]}]});
 assert.match(html,/Wartet auf Beginn/);
 assert.match(html,/1,38/);
});
import {toleranceChart} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/charts.mjs";
test("Asymmetrische Grenzen, Protokoll und Haltezeit",()=>{
 const html=toleranceChart(6,.4,.5,90,50);
 assert.match(html,/5,8 A oder über 6,25 A/);
 assert.match(html,/90 s/);
});
import {previewMarkup} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/rules.mjs";
test("Zeit- und Tarifvorschau funktionieren ohne aktive Ladesitzung",()=>{
 const start="2026-12-25T12:00:00Z",end="2026-12-25T13:00:00Z";
 const preview={uses_time:true,forecast:{start,end,time_zone:"Europe/Vienna",lanes:[]},
   windows:[{start,end,status:"eligible",reason:"Fenster aktiv"}],checks:[],action:{},live:{}};
 for(const uses_price of [false,true]){
   const html=previewMarkup({...preview,uses_price});
   assert.match(html,/Fenster aktiv/);
   if(!uses_price)assert.match(html,/rule-timebar/);
 }
});
import {ruleEditor,newRule,readRule} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/rules.mjs";
test("Manuelles Programm blendet Automatik aus und entwertet versteckte Optionen",()=>{
 const html=ruleEditor({...newRule(),manual_program:true},[]);
 assert.match(html,/data-conditional hidden/);
 assert.match(html,/Zeit und Ladeziel/);
 const rule=readRule({querySelector:()=>({checked:true,value:""}),querySelectorAll:()=>[]},{});
 assert.equal(rule.manual_program,true);
 assert.deepEqual([rule.automatic,rule.tariff.enabled,rule.pv.enabled,rule.follow_up.enabled],[false,false,false,false]);
});
