import test from "node:test";
import assert from "node:assert/strict";
import {nextCharge} from "../../custom_components/ha_energy_manager/www/rules.mjs";
import {sourceBar} from "../../custom_components/ha_energy_manager/www/charts.mjs";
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
